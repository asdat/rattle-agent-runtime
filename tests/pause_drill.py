"""Race operator controls and admissions in a disposable PostgreSQL ledger."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from config_io import load
from team.ledger import Conflict, connect, execute, initialize


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def race(*actions):
    start = Barrier(len(actions), timeout=15)

    def invoke(action):
        start.wait()
        return action()

    with ThreadPoolExecutor(max_workers=len(actions)) as pool:
        return list(pool.map(invoke, actions))


def drill(dsn):
    name = "pause_" + uuid4().hex
    initialize(dsn, name, load("examples/firewall.json"))

    def read():
        with connect(dsn) as db:
            return db.execute(
                "SELECT cursor, paused, phase, state FROM rattle_workflow WHERE name=%s",
                (name,),
            ).fetchone()

    def control(action, cursor):
        try:
            return execute(
                dsn, name, "operator", "11", action, {"ticket": "0", "cursor": cursor}
            )["kind"]
        except Conflict as exc:
            if str(exc) != "stale cursor":
                raise
            return "stale"

    def denied_by_policy():
        return execute(dsn, name, "agent", "10", "admit", {"ticket": "1"})

    def eligible():
        return execute(dsn, name, "agent", "10", "admit", {"ticket": "2"})

    clients = 16
    initial = read()
    # Even a denied admission invalidates the operator's last observation.
    require(denied_by_policy()["kind"] == "deny", "fixture ticket 1 is eligible")
    stale, *first = race(
        lambda: control("pause", initial["cursor"]), *([denied_by_policy] * clients)
    )
    before = read()
    require(stale == "stale" and not before["paused"], "stale pause took effect")
    require(before["cursor"] == clients + 1, "unexpected cursor after stale pause")

    # A fresh pause may lose the race. Drain ingress before retrying in that case.
    outcome, *second = race(
        lambda: control("pause", before["cursor"]), *([denied_by_policy] * clients)
    )
    require(all(r["kind"] == "deny" for r in first + second), "unexpected grant")
    if outcome == "stale":
        drained = read()
        require(not drained["paused"], "conflicted pause changed state")
        require(control("pause", drained["cursor"]) == "pause", "pause retry failed")
    paused = read()
    require(paused["paused"] and paused["cursor"] == 2 * clients + 2, "pause missing")

    # Ticket 2 has no other blocker. The stale resume must not reopen admission.
    blocked = race(*([eligible] * clients))
    resume, *more = race(
        lambda: control("resume", paused["cursor"]), *([eligible] * clients)
    )
    require(resume == "stale", "stale resume accepted")
    for result in blocked + more:
        require(
            result["kind"] == "deny" and not result["allowed"]
            and result["blocked"] == ["paused"] and "tool" not in result,
            "eligible ticket was not denied solely by pause",
        )
    final = read()
    require(final["paused"] and final["phase"] == "idle", "pause did not persist")
    require(final["state"] == initial["state"], "budget or execution state changed")
    with connect(dsn) as db:
        events = db.execute(
            "SELECT seq,kind,blocked,snapshot FROM rattle_event "
            "WHERE workflow=%s ORDER BY seq", (name,)
        ).fetchall()
    require(len(events) == final["cursor"] == 4 * clients + 2, "audit count mismatch")
    pause_seq, = [e["seq"] for e in events if e["kind"] == "pause"]
    for seq, event in enumerate(events, 1):
        require(event["seq"] == seq and event["snapshot"] == initial["state"],
                "audit gap or state change")
        if seq != pause_seq:
            require(event["kind"] == "deny", "non-denial event")
            require(("paused" in event["blocked"]) == (seq > pause_seq),
                    "denial reasons disagree with committed order")

    require(control("resume", final["cursor"]) == "resume", "fresh resume failed")
    require(eligible()["kind"] == "grant", "positive control failed")
    return {
        "concurrent_admissions_per_wave": clients,
        "stale_pause_rejected": True,
        "pause_race": outcome,
        "pause_sequence": pause_seq,
        "eligible_denials_while_paused": len(blocked + more),
        "stale_resume_rejected": True,
        "grants_before_resume": 0,
        "grant_after_resume": True,
    }


if __name__ == "__main__":
    print(json.dumps(drill(os.environ["RATTLE_TEST_DATABASE_URL"]), sort_keys=True))
