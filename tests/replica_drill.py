"""Promote a caught-up physical standby of a disposable socket-only primary."""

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

from config_io import load
from team import ledger
from tests.host_recovery import NAME, dispatch, join, original


def drill(root):
    pg = Path(shutil.which("pg_ctl")).parent
    primary, standby = root / "primary", root / "standby"
    effects = root / "reports"
    ctx = multiprocessing.get_context("spawn")
    child = None

    def dsn(data):
        port = 5432 if data == primary else 5433
        return f"host={root} user=postgres dbname=postgres port={port}"

    def run(program, data, *args):
        subprocess.run(
            [pg / program, "-D", data, *args],
            stdout=subprocess.DEVNULL,
            check=True,
            timeout=60,
        )

    def start(data, port):
        run(
            "pg_ctl",
            data,
            "-w",
            "-l",
            root / (data.name + ".log"),
            "-o",
            f"-h '' -p {port} -k {root}",
            "start",
        )

    def snapshot(data):
        return ledger.status(dsn(data), "auditor", "12")["workflows"][0]

    def reject():
        reply = asyncio.run(dispatch(dsn(standby)))
        assert reply["kind"] == "deny" and "dedup" in reply["blocked"]
        assert effects.read_text().splitlines() == ["Stage 1"]

    run("initdb", primary, "-U", "postgres", "-A", "trust", "-E", "UTF8")
    try:
        start(primary, 5432)
        ledger.initialize(
            dsn(primary),
            NAME,
            load("examples/firewall.json"),
            [
                sys.executable,
                str(Path("tests/load_provider.py").resolve()),
                str(effects),
            ],
        )
        run(
            "pg_basebackup",
            standby,
            "-d",
            dsn(primary),
            "-R",
            "-X",
            "stream",
            "-c",
            "fast",
            "-w",
        )
        start(standby, 5433)
        assert snapshot(standby)["cursor"] == 0
        ready, proceed = ctx.Event(), ctx.Event()
        child = ctx.Process(target=original, args=(dsn(primary), ready, proceed))
        child.start()
        assert ready.wait(45), "Provider did not finish"
        before = snapshot(primary)
        assert before["phase"] == "pending" and before["totals"] == {"grant": 1}
        with ledger.connect(dsn(primary)) as db:
            lsn = db.execute(
                "SELECT pg_current_wal_flush_lsn()::text AS lsn"
            ).fetchone()["lsn"]
        deadline = time.monotonic() + 30
        with ledger.connect(dsn(standby)) as db:
            db.autocommit = True
            while not db.execute(
                "SELECT pg_is_in_recovery() AND pg_last_wal_replay_lsn() >= %s::pg_lsn AS caught_up",
                (lsn,),
            ).fetchone()["caught_up"]:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Standby has not replayed the grant")
                time.sleep(0.1)
        assert snapshot(standby) == before
        run("pg_ctl", primary, "-m", "immediate", "-w", "stop")
        proceed.set()
        join(child)
        assert not (primary / "postmaster.pid").exists()
        begin = time.monotonic()
        run("pg_ctl", standby, "-w", "promote")
        with ledger.connect(dsn(standby)) as db:
            assert not db.execute(
                "SELECT pg_is_in_recovery() AS recovering"
            ).fetchone()["recovering"]
        assert snapshot(standby) == before
        elapsed = round((time.monotonic() - begin) * 1000, 2)
        reject()
        assert snapshot(standby)["phase"] == "pending"
        try:
            ledger.execute(
                dsn(standby),
                NAME,
                "operator",
                "11",
                "success",
                {"ticket": "2", "cursor": before["cursor"]},
            )
        except ledger.Conflict as exc:
            assert str(exc) == "stale cursor"
        else:
            raise AssertionError("Stale receipt accepted")
        # Only this isolated provider has a unique log file for exactly one ticket.
        assert effects.read_text().splitlines() == ["Stage 1"]
        ledger.execute(
            dsn(standby),
            NAME,
            "operator",
            "11",
            "success",
            {"ticket": "2", "cursor": snapshot(standby)["cursor"]},
        )
        reject()
        after = snapshot(standby)
        assert (
            after["spent"] == "25"
            and after["phase"] == "idle"
            and after["state"]["completed"] == "1"
        )
        assert [e["kind"] for e in reversed(after["events"])] == [
            "grant",
            "deny",
            "success",
            "deny",
        ]
        assert after["cursor"] == 4
        print(
            json.dumps(
                dict(
                    replayed_through=lsn,
                    promote_and_check_ms=elapsed,
                    stale_rejected=True,
                    replays_denied=2,
                    effects=1,
                    credits=25,
                )
            )
        )
    finally:
        if child and child.is_alive():
            child.kill()
            child.join()
        for data in (standby, primary):
            if (data / "postmaster.pid").exists():
                run("pg_ctl", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    for key in list(os.environ):
        if key.startswith(("PG", "RATTLE_")):
            del os.environ[key]
    with tempfile.TemporaryDirectory(dir="/tmp") as work:
        drill(Path(work).resolve())
