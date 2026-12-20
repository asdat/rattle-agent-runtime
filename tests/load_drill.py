"""Concurrent PostgreSQL admissions and a separate worker crash/restart check."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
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


def burst(dsn, prefix, rounds=100):
    groups = CLIENTS // WIDTH
    names = [prefix + str(i) for i in range(groups)]
    for group, name in enumerate(names):
        ledger.initialize(dsn, name, fixture(group))

    start = threading.Barrier(CLIENTS + 1, timeout=60)
    pool = threading.BoundedSemaphore(SLOTS)

    def send(i):
        name = names[i // WIDTH]
        caller = str(1000 + i)
        ticket = str(2 + i % WIDTH)
        samples = []
        start.wait()
        for _ in range(rounds):
            begin = time.monotonic()
            with pool:
                decision = ledger.execute(
                    dsn, name, "agent", caller, "admit", {"ticket": ticket}
                )
            samples.append(((time.monotonic() - begin) * 1000, decision["allowed"]))
        return samples

    with ThreadPoolExecutor(CLIENTS) as threads:
        tasks = [threads.submit(send, i) for i in range(CLIENTS)]
        begin = time.monotonic()
        start.wait()
        results = [task.result() for task in tasks]
        elapsed = time.monotonic() - begin

    delays = sorted(t for series in results for t, _ in series)
    assert len(delays) == CLIENTS * rounds
    grants = sum(ok for series in results for _, ok in series)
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
        "p95_ms": round(delays[len(delays) * 95 // 100 - 1], 2),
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
        print(
            json.dumps(
                {
                    "burst": burst(dsn, prefix),
                    "restart": restart(dsn, prefix + "worker"),
                }
            )
        )
