"""Concurrent PostgreSQL admissions and a separate worker crash/restart check."""

import asyncio
import json
import os
import resource
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path
from statistics import median
from unittest.mock import patch
from uuid import uuid4

from config_io import load
from team import ledger, worker

CLIENTS = 100
WIDTH = 5
SLOTS = 32
TICKET = {"ticket": "2"}
IDS = [{"role": "agent", "caller": "10", "token": "test" * 10}]


def fixture(group):
    manifest = load("examples/firewall.json")
    request, route = manifest["requests"][1], manifest["routes"]["2"]
    manifest["requests"], manifest["routes"] = [], {}
    for slot in range(WIDTH):
        caller = 1000 + group * WIDTH + slot
        ticket = 2 + slot
        manifest["requests"].append(
            dict(request, ticket=ticket, voter_a=ticket, voter_b=ticket)
        )
        manifest["routes"][str(ticket)] = dict(
            route, context=dict(route["context"], sender=caller)
        )
    return manifest


def relation_sizes(dsn):
    with ledger.connect(dsn) as db:
        return db.execute("""
            SELECT pg_total_relation_size('rattle_workflow') AS workflow,
                   pg_total_relation_size('rattle_event') AS event
        """).fetchone()


def growth(dsn, before):
    return {k: v - before[k] for k, v in relation_sizes(dsn).items()}


def p95(values):
    return round(sorted(values)[ceil(len(values) * 0.95) - 1], 2)


def burst(dsn, prefix, rounds=100):
    groups = CLIENTS // WIDTH
    names = [prefix + str(i) for i in range(groups)]
    for group, name in enumerate(names):
        ledger.initialize(dsn, name, fixture(group))

    start = threading.Barrier(CLIENTS + 1, timeout=60)

    before = relation_sizes(dsn)
    timing = threading.local()
    connect = ledger.connect

    def timed_connect(*args, **kwargs):
        begin = time.monotonic()
        db = connect(*args, **kwargs)
        timing.connect_ms = (time.monotonic() - begin) * 1000
        return db

    def admit(begin, name, caller, ticket):
        acquired = time.monotonic()
        decision = ledger.execute(
            dsn, name, "agent", caller, "admit", {"ticket": ticket}
        )
        return (
            (time.monotonic() - begin) * 1000,
            decision["allowed"],
            (acquired - begin) * 1000,
            timing.connect_ms,
        )

    def send(i):
        name = names[i // WIDTH]
        caller = str(1000 + i)
        ticket = str(2 + i % WIDTH)
        samples = []
        start.wait()
        for _ in range(rounds):
            # One outstanding request per client. Submit behind already queued peers.
            samples.append(
                slots.submit(admit, time.monotonic(), name, caller, ticket).result()
            )
        return samples

    with (
        patch.object(ledger, "connect", timed_connect),
        ThreadPoolExecutor(SLOTS) as slots,
        ThreadPoolExecutor(CLIENTS) as threads,
    ):
        tasks = [threads.submit(send, i) for i in range(CLIENTS)]
        begin = time.monotonic()
        start.wait()
        results = [task.result() for task in tasks]
        elapsed = time.monotonic() - begin

    delays, allowed, queues, connections = zip(
        *(sample for series in results for sample in series)
    )
    assert len(delays) == CLIENTS * rounds
    grants = sum(allowed)
    assert grants == groups
    per_group = rounds * WIDTH
    with ledger.connect(dsn) as db:
        for index, name in enumerate(names):
            row = db.execute(
                "SELECT state,phase,cursor FROM rattle_workflow WHERE name=%s", (name,)
            ).fetchone()
            assert row["phase"] == "pending" and row["cursor"] == per_group
            state = row["state"]
            assert (
                state["personal"] == 75
                and state["shared"] == 50
                and state["pending"] == 1
            )
            events = db.execute(
                "SELECT seq,kind,caller,ticket,snapshot FROM rattle_event WHERE workflow=%s ORDER BY seq",
                (name,),
            ).fetchall()
            assert len(events) == per_group
            seen = [0] * WIDTH
            for seq, event in enumerate(events, 1):
                slot = int(event["caller"]) - 1000 - index * WIDTH
                assert 0 <= slot < WIDTH and event["ticket"] == str(slot + 2)
                seen[slot] += 1
                assert event["seq"] == seq and event["snapshot"] == state, (
                    event,
                    state,
                )
                assert event["kind"] == ("grant" if seq == 1 else "deny")
                if seq == 1:
                    assert (
                        results[index * WIDTH + slot][0][1]
                        and state["last"] == slot + 2
                    )
            assert seen == [rounds] * WIDTH

    return {
        "clients": CLIENTS,
        "connection_limit": SLOTS,
        "workflows": groups,
        "calls": len(delays),
        "grants": grants,
        "denials": len(delays) - grants,
        "credits_spent": 25 * groups,
        "seconds": round(elapsed, 2),
        "calls_per_sec": round(len(delays) / elapsed, 2),
        "median_ms": round(median(delays), 2),
        "p95_ms": p95(delays),
        "slot_wait_p95_ms": p95(queues),
        "slot_wait_max_ms": round(max(queues), 2),
        "connect_p95_ms": p95(connections),
        "growth_bytes": growth(dsn, before),
    }


def mixed(dsn, prefix):
    """Keep four workflows moving through 50 successful stages apiece."""
    names = [prefix + str(i) for i in range(4)]
    plan = [
        (stage, outcome)
        for stage in range(1, 51)
        for outcome in (("failure", "success") if stage % 5 == 0 else ("success",))
    ]
    manifest = load("examples/policy.yaml")
    req, route = manifest["requests"][0], manifest["routes"]["2"]
    manifest.update(personal=30, shared=1470, requests=[], routes={})
    manifest["policy"]["stages"] = 50
    for ticket, (stage, _) in enumerate(plan, 1):
        manifest["requests"].append(
            dict(req, ticket=ticket, stage=stage, voter_a=ticket, voter_b=ticket)
        )
        manifest["routes"][str(ticket)] = dict(
            route, arguments={"title": f"Stage {stage}"}
        )
    for name in names:
        ledger.initialize(dsn, name, manifest)
    before = relation_sizes(dsn)

    def series(name):
        samples = []
        for ticket, (_, outcome) in enumerate(plan, 1):
            start = time.monotonic()
            body = {"ticket": str(ticket)}
            grant = ledger.execute(dsn, name, "agent", "10", "admit", body)
            assert grant["allowed"]
            receipt = ledger.execute(
                dsn, name, "operator", "11", outcome, dict(body, cursor=ticket * 2 - 1)
            )
            assert receipt["phase"] == "idle" and receipt["cursor"] == ticket * 2
            samples.append((time.monotonic() - start) * 1000)
        return samples

    begin = time.monotonic()
    with ThreadPoolExecutor(len(names)) as threads:
        delays = [t for batch in threads.map(series, names) for t in batch]
    elapsed = time.monotonic() - begin
    with ledger.connect(dsn) as db:
        for name in names:
            events = db.execute(
                "SELECT kind,seq,ticket,snapshot FROM rattle_event WHERE workflow=%s ORDER BY seq",
                (name,),
            ).fetchall()
            assert len(events) == 2 * len(plan)
            for seq, event in enumerate(events, 1):
                ticket = (seq + 1) // 2
                stage, outcome = plan[ticket - 1]
                state = event["snapshot"]
                assert event["seq"] == seq and event["ticket"] == str(ticket)
                assert event["kind"] == ("grant" if seq % 2 else outcome)
                assert state["pending"] == seq % 2 and state["last"] == ticket
                assert state["completed"] == stage - int(
                    seq % 2 or outcome == "failure"
                )
                assert state["personal"] == max(30 - ticket * 25, 0)
                assert state["shared"] == 1470 - max(ticket * 25 - 30, 0)
            row = db.execute(
                "SELECT state,phase,cursor FROM rattle_workflow WHERE name=%s", (name,)
            ).fetchone()
            assert (
                row["phase"] == "idle"
                and row["state"] == events[-1]["snapshot"]
                and row["cursor"] == len(events)
            )
    successes = len(names) * sum(outcome == "success" for _, outcome in plan)
    return {
        "workflows": len(names),
        "grants": len(delays),
        "successes": successes,
        "failures": len(delays) - successes,
        "shared_spent": len(names) * 1470,
        "personal_spent": len(names) * 30,
        "pair_p95_ms": p95(delays),
        "seconds": round(elapsed, 2),
        "growth_bytes": growth(dsn, before),
    }


def report(dsn, prefix):
    contention = burst(dsn, prefix)
    settled = mixed(dsn, prefix + "mixed")
    recovery = restart(dsn, prefix + "worker")
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak = round(rss / (1024**2 if sys.platform == "darwin" else 1024), 2)
    total = sum(sum(case["growth_bytes"].values()) for case in (contention, settled))
    observations = {
        "burst_p95_ms": (contention["p95_ms"], 1000),
        "slot_wait_max_ms": (contention["slot_wait_max_ms"], 5000),
        "slot_wait_p95_ms": (contention["slot_wait_p95_ms"], 750),
        "connect_p95_ms": (contention["connect_p95_ms"], 250),
        "mixed_pair_p95_ms": (settled["pair_p95_ms"], 500),
        "harness_peak_mib": (peak, 512),
        "table_growth_bytes": (total, 64 * 1024**2),
    }
    targets = {
        k: {"value": v, "maximum": m, "met": v <= m}
        for k, (v, m) in observations.items()
    }
    return {
        "burst": contention,
        "mixed": settled,
        "restart": recovery,
        "reference_targets": targets,
    }


def child(dsn, name, crash):
    if crash:

        def inject(*args):
            if args[4] == "success":
                os._exit(79)
            return ledger.execute(*args)

        worker.execute = inject
    result = asyncio.run(worker.dispatch(dsn, IDS, IDS[0]["token"], name, "2"))
    assert not crash and result["kind"] == "deny"


def restart(dsn, name):
    with tempfile.TemporaryDirectory() as root:
        path = Path(root) / "effects"
        cmd = [
            sys.executable,
            str(Path(__file__).with_name("load_provider.py").resolve()),
            str(path),
        ]
        ledger.initialize(dsn, name, load("examples/firewall.json"), cmd)

        def run(mode):
            return subprocess.run(
                [sys.executable, "-m", "tests.load_drill", mode, name],
                check=False,
                timeout=60,
            ).returncode

        assert run("crash") == 79
        assert run("restart") == 0
        assert path.read_text().splitlines() == ["Stage 1"]
        ledger.execute(dsn, name, "operator", "11", "success", dict(TICKET, cursor=2))
        assert run("restart") == 0
        with ledger.connect(dsn) as db:
            events = ledger.events(db, name, 0)
            assert [e["kind"] for e in events] == ["grant", "deny", "success", "deny"]
            row = db.execute(
                "SELECT state,phase,cursor FROM rattle_workflow WHERE name=%s", (name,)
            ).fetchone()
            assert row["cursor"] == 4 and row["phase"] == "idle"
            state = row["state"]
            assert (
                state["personal"] == 75
                and state["shared"] == 50
                and state["completed"] == 1
                and not state["pending"]
            )
        assert path.read_text().splitlines() == ["Stage 1"]
        return {"effects": 1, "replays_denied": 2, "credits_spent": 25}


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    if sys.argv[1:2] in (["crash"], ["restart"]):
        child(
            os.environ["RATTLE_TEST_DATABASE_URL"], sys.argv[2], sys.argv[1] == "crash"
        )
    else:
        dsn = os.environ["RATTLE_TEST_DATABASE_URL"]
        prefix = "load" + uuid4().hex
        print(json.dumps(report(dsn, prefix)))
