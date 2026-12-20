"""Isolated duplicate burst, dump and restore using a disposable socket-only cluster."""

import json
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

from team.ledger import execute, status
from team.policy import apply, inspect_deployment, plan


def drill(root):
    pg = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update(PGHOST=str(root), PGUSER="postgres", PGDATABASE="postgres")

    def run(program, *args):
        subprocess.run(
            [pg / program, *args],
            check=True,
            env=env,
            stdout=subprocess.DEVNULL,
            timeout=60,
        )

    data = root / "cluster"
    run("initdb", "-D", data, "-U", "postgres", "-A", "trust", "-E", "UTF8")
    run(
        "pg_ctl",
        "-D",
        data,
        "-l",
        root / "log",
        "-o",
        f"-h '' -k {root}",
        "-w",
        "start",
    )
    try:
        dsn = f"host={root} user=postgres dbname=postgres"
        spec = "examples/policy-bundle.json"
        digest = plan(spec)["digest"]
        apply(spec, digest, dsn)
        name = "daily-reports-v1"
        ticket = {"ticket": "2"}

        def request(_):
            start = time.monotonic()
            ok = execute(dsn, name, "agent", "10", "admit", ticket)["allowed"]
            return ok, (time.monotonic() - start) * 1000

        start = time.monotonic()
        with ThreadPoolExecutor(12) as pool:
            outcomes = list(pool.map(request, range(120)))
        elapsed = time.monotonic() - start
        grants = sum(ok for ok, _ in outcomes)
        assert grants == 1
        times = sorted(duration for _, duration in outcomes)
        execute(dsn, name, "agent", "10", "unknown", ticket)
        before = status(dsn, "auditor", "12")
        backup = root / "snapshot.dump"
        run("pg_dump", "-Fc", "-f", backup, "postgres")
        run("createdb", "restored")
        run("pg_restore", "--exit-on-error", "-d", "restored", backup)
        restored = f"host={root} user=postgres dbname=restored"
        assert inspect_deployment(digest, restored)["digest"] == digest
        assert status(restored, "auditor", "12") == before
        assert not execute(restored, name, "agent", "10", "admit", ticket)["allowed"]
        execute(restored, name, "operator", "11", "success", dict(ticket, cursor=122))
        assert not execute(restored, name, "agent", "10", "admit", ticket)["allowed"]
        result = status(restored, "auditor", "12")["workflows"][0]
        assert (
            result["name"] == name
            and result["spent"] == "25"
            and result["phase"] == "idle"
            and result["totals"]["grant"] == 1
        )
        print(
            json.dumps(
                dict(
                    requests=120,
                    threads=12,
                    grants=grants,
                    median_ms=round(median(times), 2),
                    p95_ms=round(times[113], 2),
                    calls_per_sec=round(120 / elapsed, 2),
                    restored=True,
                    spent=result["spent"],
                )
            )
        )
    finally:
        run("pg_ctl", "-D", data, "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    with tempfile.TemporaryDirectory(dir="/tmp") as work:
        drill(Path(work).resolve())
