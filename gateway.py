"""The proxy owns an isolated workflow. Only an operator may create or modify it."""

import argparse
import asyncio
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing, contextmanager
from pathlib import Path

from engine import FIELDS, POLICY, STATE, admit, choose, concrete, finish
from server import parse_ticket
from store import init, transaction, validate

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


def evaluate_ticket(db, policy, state, ticket, caller, tick, command):
    validate(
        dict(ticket=ticket, caller=caller, tick=tick), ["ticket", "caller", "tick"]
    )
    req, item, expected = route_for(db, ticket)
    if expected != command:
        raise ValueError("wrong upstream")
    ok, updated, gates = gate(
        state, policy, req, item["context"], caller, approvals(db, ticket), tick
    )
    blocked = [name for name, value in gates.items() if not value[-1]]
    return ok, item, updated, blocked


def dry_run(path, ticket, caller, tick, command):
    """Read one consistent snapshot. This preview never reserves a grant."""
    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("BEGIN")
        policy, state = map(json.loads, db.execute("SELECT * FROM workflow").fetchone())
        validate(state, STATE)
        validate(policy, POLICY)
        ok, _, updated, blocked = evaluate_ticket(
            db, policy, state, ticket, caller, tick, command
        )
        return dict(
            ticket=str(ticket),
            would_allow=bool(ok),
            blocked=blocked,
            before=state,
            projected=updated,
        )


def _authorize(path, ticket, caller, tick, command):
    with transaction(path, gateway=True) as (db, policy, state):
        ok, item, updated, blocked = evaluate_ticket(
            db, policy, state, ticket, caller, tick, command
        )
        state.update(updated)
        append(
            db,
            "grant" if ok else "deny",
            ticket,
            dict(caller=caller, tick=tick, blocked=blocked),
            state,
        )
        unresolved_retry = (
            not ok
            and state["pending"] == 1
            and state["last"] == ticket
            and caller == item["context"]["sender"]
        )
        return (item if ok else None), blocked, unresolved_retry


def authorize(path, ticket, caller, tick, command):
    item, blocked, _ = _authorize(path, ticket, caller, tick, command)
    return item, blocked


def outcome(state, ticket, success):
    validate({"ticket": ticket}, ["ticket"])
    pending = state["last"] if state["pending"] else 0
    held, accepted = concrete({"recovery": [pending, ticket, 1 if success else 2]})[
        "recovery"
    ]
    if held or not accepted:
        raise ValueError("receipt does not resolve the pending ticket")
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


def validate_reference(reference):
    if not isinstance(reference, str) or not re.fullmatch(
        r"[a-zA-Z0-9._:/-]{1,128}", reference
    ):
        raise ValueError("expected a non-secret receipt reference, 1–128 characters")


def reconcile(path, ticket, result, reference):
    """Operator has stopped the original dispatch and confirmed its outcome."""
    validate_reference(reference)
    if result not in ("success", "failure"):
        raise ValueError("inconclusive receipt")
    operator(path, result, ticket, reference=reference)


class ReceiptBusy(ValueError):
    """The original operation or another reconciliation is still active."""


@contextmanager
def receipt_guard(path, *, exclusive):
    """Local POSIX coordination only. Keep the sidecar beside the SQLite DB."""
    import fcntl

    # A separate inode avoids interfering with SQLite's record locks. Do not
    # unlink the file on release: another process may already have it open.
    guard = str(Path(path).resolve(strict=True)) + ".receipt.lock"
    fd = os.open(guard, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            fcntl.flock(fd, mode | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ReceiptBusy("dispatch or reconciliation still active") from exc
        yield
    finally:
        os.close(fd)


def operator(path, kind, ticket, *, reference=None):
    if kind in ("success", "failure"):
        with receipt_guard(path, exclusive=True):
            _record(path, kind, ticket, reference=reference)
    else:
        _record(path, kind, ticket, reference=reference)


def _record(path, kind, ticket, *, reference=None):
    detail = {}
    if reference is not None:
        validate_reference(reference)
        if kind not in ("success", "failure"):
            raise ValueError("only receipts accept a reference")
        detail = {"reference": reference, "tick": int(time.time())}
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
        append(db, kind, ticket, detail, state)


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
                if detail:
                    if set(detail) != {"reference", "tick"}:
                        raise ValueError("invalid receipt detail")
                    validate_reference(detail["reference"])
                    validate({"tick": detail["tick"]}, ["tick"])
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


def unresolved(ticket):
    return {
        "ticket": str(ticket),
        "outcome": "unknown",
        "retryable": False,
        "allowed": False,  # legacy clients must stop, even though a grant was reserved
        "blocked": ["reconcile_pending_receipt"],
        "instruction": "Do not retry. Ask an operator to check the original action.",
    }


async def dispatch(path, ticket, caller, command, session=None):
    # Cover the full interval from before grant commit through receipt commit.
    try:
        with receipt_guard(path, exclusive=False):
            return await _dispatch(path, ticket, caller, command, session)
    except ReceiptBusy:
        return {
            "ticket": str(ticket),
            "allowed": False,
            "outcome": "denied",
            "retryable": False,
            "blocked": ["reconciliation_in_progress"],
        }


async def _dispatch(path, ticket, caller, command, session):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.types import CallToolResult

    try:
        item, blocked, pending = _authorize(
            path, ticket, caller, int(time.time()), command
        )
    except ValueError:
        return {
            "allowed": False,
            "blocked": ["binding"],
            "outcome": "denied",
            "ticket": str(ticket),
        }
    if item is None:
        if pending:
            return unresolved(ticket)
        return {
            "allowed": False,
            "blocked": blocked,
            "outcome": "denied",
            "ticket": str(ticket),
        }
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
        # A tool may report an error *after* committing an external effect.
        if result.is_error or result.result_type != "complete":
            return unresolved(ticket)
        _record(path, "success", ticket)
        return {
            "allowed": True,
            "success": True,
            "ticket": str(ticket),
            "outcome": "success",
            "content": [c.text for c in result.content if c.type == "text"],
        }
    except Exception:
        return unresolved(ticket)


def status(path):
    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        state = json.loads(
            db.execute("SELECT state FROM workflow CROSS JOIN proxy").fetchone()[0]
        )
        validate(state, STATE)
        return {
            "pending_ticket": str(state["last"]) if state["pending"] else None,
            "status": "in_flight_or_unknown" if state["pending"] else "idle",
        }


def serve(path, caller, command, reuse=False):
    from contextlib import asynccontextmanager

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.server.mcpserver import MCPServer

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
        """Execute the exact operator-bound action once. Supply a decimal ticket ID. Stop on unknown outcomes, never retry them."""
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
    sub.add_parser("status")
    preview = sub.add_parser("dry-run")
    preview.add_argument("ticket", type=parse_ticket)
    preview.add_argument("caller", type=parse_ticket)
    resolve = sub.add_parser(
        "reconcile",
        description="Stop the original dispatch and confirm its actual result independently first.",
    )
    resolve.add_argument("ticket", type=parse_ticket)
    resolve.add_argument("result", choices=["success", "failure"])
    resolve.add_argument("--reference", required=True, help="Non-secret receipt ID")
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
    from config_io import discover, load, upstream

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
    elif args.cmd == "dry-run":
        print(
            json.dumps(
                dry_run(args.db, args.ticket, args.caller, int(time.time()), command)
            )
        )
    elif args.cmd == "status":
        print(json.dumps(status(args.db)))
    elif args.cmd == "reconcile":
        reconcile(args.db, args.ticket, args.result, args.reference)
        print(json.dumps(status(args.db)))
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
