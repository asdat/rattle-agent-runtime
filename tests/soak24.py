"""One uninterrupted PostgreSQL run. Never stitch reports together."""

import argparse
import json
import os
import shutil
import time
from pathlib import Path
from uuid import uuid4

DAY = 86400
MAX_BATCH = 600


def run(path, batch, probe, smoke=False, clock=time.monotonic):
    run_id = "day" + uuid4().hex
    start = clock()
    count = calls = grants = 0
    worst = {}
    with path.open("x", encoding="utf-8") as log:
        def record(event, **details):
            row = dict(event=event, run=run_id, unix=time.time(),
                       elapsed=clock() - start, **details)
            print(json.dumps(row, allow_nan=False), file=log, flush=True)
            os.fsync(log.fileno())

        record("start", mode="smoke" if smoke else "24h")
        try:
            server = probe()
            record("database", started=server)
            previous = start
            while True:
                result = batch(run_id + "_" + str(count) + "_")
                count += 1
                calls += result["burst"]["calls"]
                grants += result["mixed"]["grants"]
                targets = result["reference_targets"]
                if not targets:
                    raise ValueError("empty reference targets")
                misses = [key for key, value in targets.items() if not value["met"]]
                for key, value in targets.items():
                    worst[key] = max(worst.get(key, 0), value["value"])
                record("batch", number=count, misses=misses, sample=result)
                if probe() != server:
                    raise RuntimeError("database restarted")
                now = clock()
                if now - previous > MAX_BATCH:
                    raise RuntimeError("batch deadline exceeded")
                if misses:
                    raise RuntimeError("reference target missed")
                if smoke or now - start >= DAY:
                    break
                previous = now
        except BaseException as exc:
            record("failed", error=type(exc).__name__, batches=count)
            raise
        record("smoke_complete" if smoke else "passed", batches=count,
               admissions=calls, mixed_grants=grants, worst=worst)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--day", action="store_true")
    parser.add_argument("--pgdata", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
        parser.error("assertions required in parent and workers")

    from tests.load_drill import ledger, report

    dsn = os.environ["RATTLE_TEST_DATABASE_URL"]

    def probe():
        if shutil.disk_usage(args.pgdata).free < 2 * 1024**3:
            raise RuntimeError("less than 2 GiB free")
        with ledger.connect(dsn) as db:
            row = db.execute("""
                SELECT current_database() AS name,
                       current_setting('data_directory') AS root,
                       extract(epoch FROM pg_postmaster_start_time()) AS boot
            """).fetchone()
            if row["name"] != "rattle_soak" or not args.pgdata.samefile(row["root"]):
                raise RuntimeError("expected local disposable rattle_soak database")
            return str(row["boot"])

    run(args.output, lambda prefix: report(dsn, prefix), probe, args.smoke)


if __name__ == "__main__":
    main()
