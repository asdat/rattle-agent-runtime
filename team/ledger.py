"""One ordered stream per immutable workflow. No external calls inside transactions."""

import json
import re
from functools import lru_cache
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from engine import POLICY, REQUEST, STATE, concrete
from gateway import CONTEXT, gate, outcome
from server import parse_ticket
from store import validate
from team import receipts


class Conflict(Exception):
    """The operation no longer matches the workflow."""


def connect(dsn):
    return psycopg.connect(
        dsn,
        connect_timeout=5,
        row_factory=dict_row,
        options="-c lock_timeout=5000 -c statement_timeout=15000",
    )


def check_name(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", name):
        raise ValueError("invalid workflow name")


def initial_state(manifest):
    validate(manifest["policy"], POLICY)
    state = dict.fromkeys(STATE, 0)
    state.update(personal=manifest["personal"], shared=manifest["shared"])
    validate(state, STATE)
    seen = set()
    for req in manifest["requests"]:
        validate(req, REQUEST)
        key = str(req["ticket"])
        if not req["ticket"] or key in seen:
            raise ValueError("duplicate or zero ticket")
        seen.add(key)
        route = manifest["routes"][key]
        validate(route["context"], CONTEXT)
        if (
            not isinstance(route["tool"], str)
            or not route["tool"]
            or not isinstance(route["arguments"], dict)
        ):
            raise ValueError("invalid route")
    if not seen or seen != set(manifest["routes"]):
        raise ValueError("unbound routes")
    return state


def initialize(dsn, name, manifest, command=None):
    check_name(name)
    state = initial_state(manifest)
    receipts.validate(manifest["routes"], command is not None)
    with connect(dsn) as db:
        db.execute(Path(__file__).with_name("schema.sql").read_text())
        db.execute(
            "INSERT INTO rattle_workflow(name,manifest,state,phase,command) VALUES (%s,%s,%s,'idle',%s)",
            (
                name,
                Jsonb(manifest),
                Jsonb(state),
                Jsonb(command) if command is not None else None,
            ),
        )


@lru_cache(maxsize=512)
def decision_bits(votes):
    """Pure nine-bit truth table for this immutable build. Never cache a grant."""
    return concrete({"decision": votes})["decision"]


def audited_gate(audit, *args):
    """Run the cursor rule with the fresh policy votes in one driver process."""
    position = None

    def evaluate(batch):
        nonlocal position
        if set(batch) == {"decision"}:
            return {"decision": decision_bits(tuple(batch["decision"]))}
        results = concrete({**batch, "audit": audit})
        position = results.pop("audit")
        return results

    result = gate(*args, call=evaluate)
    if position is None:
        raise RuntimeError("missing audit result")
    return result, position


def execute(dsn, name, role, caller, action, body, *, receipt=None):
    check_name(name)
    caller_id = parse_ticket(caller)
    privileged = role == "operator"
    if not (
        (
            privileged
            and action
            in ("approve", "success", "failure", "recover", "pause", "resume")
        )
        or (role == "agent" and action in ("dry-run", "admit", "unknown"))
        or (role == "worker" and action in ("admit", "success", "unknown"))
    ):
        raise PermissionError
    fields = {"ticket", "cursor"} if privileged else {"ticket"}
    if type(body) is not dict or set(body) != fields:
        raise ValueError
    key = body["ticket"]
    control = action in ("recover", "pause", "resume")
    if control and key != "0":
        raise ValueError("control actions require ticket zero")
    ticket = 0 if control else parse_ticket(key)
    with connect(dsn) as db:
        row = db.execute(
            "SELECT * FROM rattle_workflow WHERE name=%s FOR UPDATE", (name,)
        ).fetchone()
        if not row:
            if role == "agent":
                raise PermissionError
            raise LookupError
        manifest, state, cursor, phase = (
            row[k] for k in ("manifest", "state", "cursor", "phase")
        )
        bound = row["command"] is not None
        if role == "worker" and not bound:
            raise Conflict("no bound upstream")
        if bound and role == "agent" and action != "dry-run":
            raise PermissionError
        if bound and privileged and action in ("success", "failure"):
            active = db.execute(
                "SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0)) AS ok",
                (name,),
            ).fetchone()
            if not active["ok"]:
                raise Conflict("worker in flight")
        policy = manifest["policy"]
        validate(state, STATE)
        validate(policy, POLICY)
        if privileged and (type(body["cursor"]) is not int or body["cursor"] != cursor):
            raise Conflict("stale cursor")
        paused = row["paused"]
        if not control:
            route = manifest["routes"].get(key)
            if not route:
                if role == "agent":
                    raise PermissionError
                raise LookupError
            if not privileged and route["context"]["sender"] != caller_id:
                raise PermissionError
        # A separate statement after FOR UPDATE sees the previous writer's commit.
        facts = db.execute(
            """SELECT floor(extract(epoch from clock_timestamp()))::bigint AS tick,
               EXISTS(SELECT 1 FROM rattle_event
                      WHERE workflow=%s AND ticket=%s AND kind='approve') AS approved,
               (SELECT coalesce(max(seq),0) FROM rattle_event WHERE workflow=%s) AS prior""",
            (name, key, name),
        ).fetchone()
        tick, approved = facts["tick"], facts["approved"]
        audit = [cursor, facts["prior"], cursor + 1]
        position = None
        kind, blocked = action, []
        if action in ("admit", "dry-run"):
            req = next(r for r in manifest["requests"] if r["ticket"] == ticket)
            inputs = (
                state,
                policy,
                req,
                route["context"],
                caller_id,
                ticket if approved else 0,
                tick,
            )
            if action == "admit":
                (ok, updated, gates), position = audited_gate(audit, *inputs)
            else:
                ok, updated, gates = gate(*inputs)
            blocked = [k for k, v in gates.items() if not v[-1]]
            if paused:
                blocked.append("paused")
                ok = False
            if action == "dry-run":
                return {
                    "kind": action,
                    "ticket": key,
                    "allowed": False,
                    "would_allow": bool(ok),
                    "blocked": blocked,
                }
            kind = "grant" if ok else "deny"
            if ok:
                state, phase = updated, "pending"
        elif action in ("pause", "resume"):
            if paused == (action == "pause"):
                raise Conflict("control already applied")
            paused = action == "pause"
        elif action == "approve":
            if paused:
                raise Conflict("workflow paused")
            if approved or ticket <= state["last"]:
                raise Conflict("already approved or stale")
        elif action == "unknown":
            if phase != "pending" or ticket != state["last"]:
                raise Conflict("no matching in-flight ticket")
            phase = "unknown"
        elif action in ("success", "failure"):
            if not state["pending"] or state["last"] != ticket:
                raise Conflict("no matching pending ticket")
            if action == "success" and "receipt" in route:
                expected = {**route["arguments"], "status": route["receipt"]["status"]}
                if json.dumps(receipt, sort_keys=True, allow_nan=False) != json.dumps(
                    expected, sort_keys=True, allow_nan=False
                ):
                    raise Conflict(
                        "Provider lookup required. Use the operator receipt CLI."
                    )
            state = outcome(state, ticket, action == "success")
            phase = "idle"
        else:
            if (
                ticket != 0
                or state["pending"]
                or state["failures"] < policy["threshold"]
            ):
                raise Conflict("breaker unavailable")
            state["failures"] = 0
        validate(state, STATE)
        seq, valid = (
            position if position is not None else concrete({"audit": audit})["audit"]
        )
        if not valid:
            raise RuntimeError("inconsistent audit cursor")
        db.execute(
            "INSERT INTO rattle_event VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (name, seq, kind, key, caller, tick, Jsonb(blocked), Jsonb(state)),
        )
        db.execute(
            "UPDATE rattle_workflow SET state=%s,phase=%s,cursor=%s,paused=%s WHERE name=%s",
            (Jsonb(state), phase, seq, paused, name),
        )
        response = {
            "kind": kind,
            "ticket": key,
            "allowed": kind == "grant",
            "blocked": blocked,
            "cursor": seq,
            "phase": phase,
        }
        if role == "agent":
            del response["cursor"]
            if kind == "deny":
                del response["phase"]
        if kind == "grant":
            response.update(tool=route["tool"], arguments=route["arguments"])
            if role == "worker":
                response["command"] = row["command"]
                if "receipt" in route:
                    response["receipt"] = route["receipt"]
        return response


def events(db, name, after=None):
    cols = "SELECT seq,kind,ticket,caller,tick AS time,blocked FROM rattle_event WHERE workflow=%s"
    if after is None:
        return db.execute(cols + " ORDER BY seq DESC LIMIT 100", (name,)).fetchall()
    return db.execute(
        cols + " AND seq>%s ORDER BY seq LIMIT 100", (name, after)
    ).fetchall()


def status(dsn, role, caller):
    workflows = []
    result = {"role": role, "caller": caller, "workflows": workflows}
    if role not in ("operator", "auditor"):
        return result
    with connect(dsn) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for row in db.execute("SELECT * FROM rattle_workflow ORDER BY name"):
            name, m, s = row["name"], row["manifest"], row["state"]
            totals = {
                e["kind"]: e["n"]
                for e in db.execute(
                    "SELECT kind,count(*) AS n FROM rattle_event WHERE workflow=%s GROUP BY kind",
                    (name,),
                )
            }
            approved = {
                e["ticket"]
                for e in db.execute(
                    "SELECT ticket FROM rattle_event WHERE workflow=%s AND kind='approve'",
                    (name,),
                )
            }
            tickets = []
            for req in m["requests"]:
                key = str(req["ticket"])
                route = m["routes"][key]
                ctx = route["context"]
                tickets.append(
                    {
                        "ticket": key,
                        "tool": route["tool"],
                        "cost": str(req["cost"]),
                        "caller": str(ctx["sender"]),
                        "approved": key in approved,
                        "requires_lookup": "receipt" in route,
                        "risk": str(ctx["risk"]),
                        "threshold": str(ctx["threshold"]),
                        "stage": str(req["stage"]),
                    }
                )
                if role == "operator":
                    tickets[-1].update(
                        arguments=route["arguments"],
                        arguments_json=json.dumps(route["arguments"], sort_keys=True),
                    )
            spent = m["personal"] + m["shared"] - s["personal"] - s["shared"]
            workflows.append(
                {
                    "name": name,
                    "cursor": row["cursor"],
                    "phase": row["phase"],
                    "paused": row["paused"],
                    "failure_threshold": str(m["policy"]["threshold"]),
                    "state": {k: str(v) for k, v in s.items()},
                    "spent": str(spent),
                    "tickets": tickets,
                    "events": events(db, name),
                    "totals": totals,
                }
            )
    return result
