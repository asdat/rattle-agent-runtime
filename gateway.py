"""The proxy owns an isolated workflow. Only an operator may create or modify it."""

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

from engine import FIELDS, STATE, admit, concrete, finish, choose
from store import transaction, validate, init
from server import parse_ticket

CONTEXT = "owner delegated requested expires until risk threshold sender receiver peer channel route".split()


def policy_vote(context, ticket, caller, approval, tick, call=concrete):
    env = {
        **context,
        "ticket": ticket,
        "caller": caller,
        "approval": approval,
        "tick": tick,
    }
    return call(
        {
            k: [env[x] for x in FIELDS[k]]
            for k in ("delegation", "escalation", "multiagent")
        }
    )


def gate(
    state, policy, req, context, caller, approval, tick, call=concrete, select=choose
):
    ok, proposal, results = admit(state, policy, req, call, select)
    extra = policy_vote(context, req["ticket"], caller, approval, tick, call)
    accepted = (
        (ok == 1)
        & (extra["delegation"][1] == 1)
        & (extra["escalation"][1] == 1)
        & (extra["multiagent"][1] == 1)
    )
    return (
        accepted,
        {k: select(accepted, proposal[k], state[k]) for k in STATE},
        {**results, **extra},
    )


def setup(path, manifest, command):
    routes = manifest["routes"]
    if set(routes) != {str(r["ticket"]) for r in manifest["requests"]}:
        raise ValueError("each ticket requires an exact route")
    for item in routes.values():
        validate(item["context"], CONTEXT)
        if (
            not isinstance(item["tool"], str)
            or not item["tool"]
            or not isinstance(item["arguments"], dict)
        ):
            raise ValueError("invalid route")
    if not command or not Path(command[0]).is_absolute():
        raise ValueError("use an absolute upstream command")
    init(path, manifest, proxy=(routes, command))


def append(db, kind, ticket, detail, state):
    cursor = db.execute("SELECT cursor FROM proxy").fetchone()[0]
    prior = db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]
    seq, ok = concrete({"audit": [cursor, prior, cursor + 1]})["audit"]
    if not ok:
        raise ValueError("audit cursor mismatch")
    db.execute(
        "INSERT INTO events VALUES(?,?,?,?,?)",
        (seq, kind, str(ticket), json.dumps(detail), json.dumps(state)),
    )
    db.execute("UPDATE proxy SET cursor=?", (seq,))


def route_for(db, ticket):
    row = db.execute(
        "SELECT payload FROM requests WHERE ticket=?", (str(ticket),)
    ).fetchone()
    if not row:
        raise ValueError("unknown ticket")
    req = json.loads(row[0])
    if req["ticket"] != ticket:
        raise ValueError("invalid binding")
    routes, command = db.execute("SELECT routes,command FROM proxy").fetchone()
    return req, json.loads(routes)[str(ticket)], json.loads(command)


def approvals(db, ticket):
    return (
        ticket
        if db.execute(
            "SELECT 1 FROM events WHERE kind='approve' AND ticket=?", (str(ticket),)
        ).fetchone()
        else 0
    )


def authorize(path, ticket, caller, tick, command):
    validate(
        dict(ticket=ticket, caller=caller, tick=tick), ["ticket", "caller", "tick"]
    )
    with transaction(path, gateway=True) as (db, policy, state):
        req, item, expected = route_for(db, ticket)
        if expected != command:
            raise ValueError("wrong upstream")
        ok, updated, gates = gate(
            state, policy, req, item["context"], caller, approvals(db, ticket), tick
        )
        blocked = [name for name, value in gates.items() if not value[-1]]
        state.update(updated)
        append(
            db,
            "grant" if ok else "deny",
            ticket,
            dict(caller=caller, tick=tick, blocked=blocked),
            state,
        )
        return (item if ok else None), blocked


def outcome(state, ticket, success):
    active, updated = finish(state, ticket, success)
    step, advanced = concrete(
        {
            "transaction": [
                state["completed"],
                state["last"] if state["pending"] else 0,
                ticket,
                int(success),
            ]
        }
    )["transaction"]
    if not active or step != updated["completed"] or advanced != int(success):
        raise ValueError("no matching pending transaction")
    return updated


def operator(path, kind, ticket):
    with transaction(path, gateway=True) as (db, policy, state):
        if kind == "recover":
            if (
                ticket != 0
                or state["pending"]
                or state["failures"] < policy["threshold"]
            ):
                raise ValueError("breaker not available for recovery")
            state["failures"] = 0
        elif kind == "approve":
            route_for(db, ticket)
            if ticket <= state["last"] or approvals(db, ticket):
                raise ValueError("stale or approved")
        elif kind in ("success", "failure"):
            state.update(outcome(state, ticket, kind == "success"))
        else:
            raise ValueError("unknown action")
        append(db, kind, ticket, {}, state)


def verify(path):
    with transaction(path, gateway=True) as (db, policy, current):
        seq = 0
        initial, count = db.execute("SELECT initial,cursor FROM proxy").fetchone()
        state = json.loads(initial)
        approved = set()
        for ordinal, kind, key, raw, snapshot in db.execute(
            "SELECT * FROM events ORDER BY seq"
        ):
            ticket = int(key)
            seq, valid = concrete({"audit": [seq, ordinal - 1, ordinal]})["audit"]
            detail = json.loads(raw)
            if not valid:
                raise ValueError("event gap")
            if (
                kind == "recover"
                and ticket == 0
                and not state["pending"]
                and state["failures"] >= policy["threshold"]
            ):
                state["failures"] = 0
            elif (
                kind == "approve" and ticket > state["last"] and ticket not in approved
            ):
                route_for(db, ticket)
                approved.add(ticket)
            elif kind in ("success", "failure"):
                state = outcome(state, ticket, kind == "success")
            elif kind in ("grant", "deny"):
                req, item, _ = route_for(db, ticket)
                ok, state, gates = gate(
                    state,
                    policy,
                    req,
                    item["context"],
                    detail["caller"],
                    ticket if ticket in approved else 0,
                    detail["tick"],
                )
                if ok != (kind == "grant") or detail["blocked"] != [
                    k for k, v in gates.items() if not v[-1]
                ]:
                    raise ValueError("decision mismatch")
            else:
                raise ValueError("invalid event")
            if state != json.loads(snapshot):
                raise ValueError("state mismatch")
        if seq != count or state != current:
            raise ValueError("incomplete history")
        return dict(events=count, state=state)


async def dispatch(path, ticket, caller, command, session=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.types import CallToolResult

    try:
        item, blocked = authorize(path, ticket, caller, int(time.time()), command)
    except ValueError:
        return {"allowed": False, "blocked": ["binding"]}
    if item is None:
        return {"allowed": False, "blocked": blocked}
    # The grant has committed. A timeout or crash must never trigger automatic redelivery.
    try:
        async with asyncio.timeout(30):
            if session is None:
                async with stdio_client(
                    StdioServerParameters(command=command[0], args=command[1:])
                ) as streams:
                    async with ClientSession(*streams) as upstream:
                        await upstream.initialize()
                        result = await upstream.call_tool(
                            item["tool"], item["arguments"]
                        )
            else:
                result = await session.call_tool(item["tool"], item["arguments"])
            if not isinstance(result, CallToolResult):
                raise ValueError("ambiguous outcome")
        operator(path, "failure" if result.is_error else "success", ticket)
        return {
            "allowed": True,
            "success": not result.is_error,
            "content": [c.text for c in result.content if c.type == "text"],
        }
    except Exception:
        return {"allowed": False, "blocked": ["reconcile_pending_receipt"]}


def serve(path, caller, command, reuse=False):
    from mcp.server.mcpserver import MCPServer

    from contextlib import asynccontextmanager
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    shared = []

    @asynccontextmanager
    async def connected(app):
        with transaction(path, gateway=True) as (db, _, _):
            if (
                json.loads(db.execute("SELECT command FROM proxy").fetchone()[0])
                != command
            ):
                raise ValueError("wrong upstream")
        async with stdio_client(
            StdioServerParameters(command=command[0], args=command[1:])
        ) as streams:
            async with ClientSession(*streams) as client:
                await client.initialize()
                shared.append(client)
                try:
                    yield {}
                finally:
                    shared.clear()

    app = MCPServer("Rattle Agent Firewall", lifespan=connected if reuse else None)

    @app.tool()
    async def dispatch_ticket(ticket: str) -> dict:
        """Execute the exact operator-bound action once. Supply a decimal ticket ID."""
        return await dispatch(
            path, parse_ticket(ticket), caller, command, shared[0] if reuse else None
        )

    app.run(transport="stdio")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="local/proxy.db")
    parser.add_argument(
        "--upstream",
        type=Path,
        help="Trusted JSON array with absolute executable and arguments",
    )
    parser.add_argument(
        "--profile", help="Named stdio server from a trusted MCP configuration"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").add_argument("manifest", type=Path)
    for name in ["approve", "success", "failure", "inspect"]:
        sub.add_parser(name).add_argument("ticket", type=parse_ticket)
    for name in ["recover", "verify", "audit"]:
        sub.add_parser(name)
    start = sub.add_parser("serve")
    start.add_argument("caller", type=parse_ticket)
    start.add_argument(
        "--reuse",
        action="store_true",
        help="Keep a single trusted MCP process alive for this session",
    )
    sub.add_parser("discover")
    sub.add_parser("dashboard").add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    from config_io import load, upstream, discover

    if args.profile and not args.upstream:
        parser.error("--profile requires --upstream")
    command = (
        upstream(args.upstream, args.profile)
        if args.upstream
        else [
            sys.executable,
            str(Path(__file__).resolve().parent / "examples/upstream.py"),
        ]
    )
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(s, str) for s in command)
    ):
        raise ValueError("invalid upstream")
    if args.cmd == "serve":
        serve(args.db, args.caller, command, args.reuse)
    elif args.cmd == "init":
        setup(args.db, load(args.manifest), command)
    elif args.cmd == "discover":
        print(json.dumps(asyncio.run(discover(command)), indent=2))
    elif args.cmd == "dashboard":
        from dashboard import run

        run(args.db, args.port)
    elif args.cmd == "verify":
        print(json.dumps(verify(args.db)))
    elif args.cmd == "inspect":
        with transaction(args.db, gateway=True) as (db, _, _):
            print(json.dumps(route_for(db, args.ticket), indent=2))
    elif args.cmd == "audit":
        with transaction(args.db, gateway=True) as (db, _, _):
            for seq, kind, key, detail, state in db.execute(
                "SELECT * FROM events ORDER BY seq"
            ):
                print(
                    json.dumps(
                        dict(
                            seq=seq,
                            event=kind,
                            ticket=key,
                            detail=json.loads(detail),
                            state=json.loads(state),
                        )
                    )
                )
    else:
        operator(args.db, args.cmd, getattr(args, "ticket", 0))
