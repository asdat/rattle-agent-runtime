"""Two immediate PostgreSQL shutdowns on a disposable Unix socket cluster."""

import asyncio
import json
import multiprocessing
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psycopg

from config_io import load
from team import ledger, worker

WORKERS = 4
ATTEMPTS = 125
NAME = "reports"
TOKEN = "fixture_" * 5
IDENTITIES = [{"role": "agent", "caller": "10", "token": TOKEN}]


def dispatch(dsn):
    return worker.dispatch(dsn, IDENTITIES, TOKEN, NAME, "2")


def original(dsn, ready, proceed):
    def intercept(*args):
        if args[4] == "success":
            ready.set()
            assert proceed.wait(60)
        return ledger.execute(*args)

    worker.execute = intercept
    try:
        asyncio.run(dispatch(dsn))
    except psycopg.OperationalError:
        assert ready.is_set() and proceed.is_set()
    else:
        raise AssertionError("Receipt unexpectedly returned during database outage")


def replay(dsn, barrier, target):
    async def run():
        denied = conflicts = 0
        barrier.wait(60)
        for _ in range(ATTEMPTS):
            try:
                reply = await dispatch(dsn)
            except ledger.Conflict as exc:
                assert str(exc) == "worker in flight"
                conflicts += 1
            else:
                assert reply["kind"] == "deny" and not reply["allowed"]
                assert "dedup" in reply["blocked"]
                denied += 1
        target.write_text(json.dumps([denied, conflicts]))

    asyncio.run(run())


def join(child):
    child.join(90)
    if child.is_alive():
        child.kill()
        child.join()
    assert child.exitcode == 0, child.exitcode


def drill(root):
    pg = Path(shutil.which("pg_ctl")).parent
    data = root / "cluster"
    dsn = f"host={root} user=postgres dbname=postgres port=5432"
    ctx = multiprocessing.get_context("spawn")
    effects = root / "reports"
    timings = []

    def run(program, *args):
        subprocess.run(
            [pg / program, "-D", data, *args],
            stdout=subprocess.DEVNULL,
            check=True,
            timeout=60,
        )

    def start():
        run(
            "pg_ctl",
            "-l",
            root / "log",
            "-o",
            f"-h '' -p 5432 -k {root}",
            "-w",
            "start",
        )

    def snapshot():
        return ledger.status(dsn, "auditor", "12")["workflows"][0]

    def crash(child=None):
        before = snapshot()
        begin = time.monotonic()
        run("pg_ctl", "-m", "immediate", "-w", "stop")
        if child is not None:
            proceed.set()
            join(child)
        try:
            asyncio.run(dispatch(dsn))
        except psycopg.OperationalError:
            pass
        else:
            raise AssertionError("New worker did not fail closed during outage")
        start()
        assert snapshot() == before
        timings.append(round((time.monotonic() - begin) * 1000, 2))

    def race(expected_phase):
        barrier = ctx.Barrier(WORKERS)
        results = [root / f"{expected_phase}-{i}" for i in range(WORKERS)]
        jobs = [ctx.Process(target=replay, args=(dsn, barrier, p)) for p in results]
        for job in jobs:
            job.start()
        for job in jobs:
            join(job)
        denied, conflicts = map(sum, zip(*(json.loads(p.read_text()) for p in results)))
        assert denied > 0 and denied + conflicts == WORKERS * ATTEMPTS
        flow = snapshot()
        assert flow["phase"] == expected_phase and flow["spent"] == "25"
        assert flow["state"]["last"] == "2"
        assert flow["state"]["pending"] == str(int(expected_phase == "pending"))
        assert effects.read_text().splitlines() == ["Stage 1"]
        return {"ledger_denials": denied, "lock_conflicts": conflicts}

    run("initdb", "-U", "postgres", "-A", "trust", "-E", "UTF8")
    try:
        start()
        with ledger.connect(dsn) as db:
            for setting in ("fsync", "synchronous_commit", "full_page_writes"):
                assert db.execute("SHOW " + setting).fetchone()[setting] == "on"
        ledger.initialize(
            dsn,
            NAME,
            load("examples/firewall.json"),
            [
                sys.executable,
                str(Path("tests/load_provider.py").resolve()),
                str(effects),
            ],
        )
        ready, proceed = ctx.Event(), ctx.Event()
        child = ctx.Process(target=original, args=(dsn, ready, proceed))
        child.start()
        assert ready.wait(45), "Provider did not finish"
        assert snapshot()["totals"] == {"grant": 1}
        crash(child)
        pending = race("pending")
        assert child.exitcode == 0
        assert effects.read_text().splitlines() == ["Stage 1"]
        ledger.execute(
            dsn,
            NAME,
            "operator",
            "11",
            "success",
            {"ticket": "2", "cursor": snapshot()["cursor"]},
        )
        crash()
        settled = race("idle")
        flow = snapshot()
        assert flow["state"]["completed"] == "1"
        denials = pending["ledger_denials"] + settled["ledger_denials"]
        assert flow["totals"] == {"grant": 1, "success": 1, "deny": denials}
        assert flow["cursor"] == denials + 2
        with ledger.connect(dsn) as db:
            events = db.execute(
                "SELECT seq,kind,snapshot FROM rattle_event WHERE workflow=%s ORDER BY seq",
                (NAME,),
            ).fetchall()
            assert [e["kind"] for e in events] == ["grant"] + ["deny"] * pending[
                "ledger_denials"
            ] + ["success"] + ["deny"] * settled["ledger_denials"]
            for seq, event in enumerate(events, 1):
                assert (
                    seq == event["seq"]
                    and event["snapshot"]["personal"] == 75
                    and event["snapshot"]["shared"] == 50
                )
        print(
            json.dumps(
                dict(
                    workers=WORKERS,
                    replays=2 * WORKERS * ATTEMPTS,
                    pending=pending,
                    settled=settled,
                    effects=1,
                    credits=25,
                    crash_cycle_ms=timings,
                )
            )
        )
    finally:
        for active in multiprocessing.active_children():
            active.kill()
            active.join()
        if (data / "postmaster.pid").exists():
            run("pg_ctl", "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    for key in list(os.environ):
        if key.startswith(("PG", "RATTLE_")):
            del os.environ[key]
    with tempfile.TemporaryDirectory(dir="/tmp") as work:
        drill(Path(work).resolve())
