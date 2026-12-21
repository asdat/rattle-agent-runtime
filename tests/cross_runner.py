"""Transfer a synthetic, quiesced backup across disposable runners of one CI run."""

import asyncio
import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from config_io import load
from team import ledger, receipts
from team.restore_check import fingerprint
from tests.host_recovery import NAME, dispatch
from tests.pilot import provider


def verify_stock(folder, key):
    with closing(sqlite3.connect(folder / "warehouse.db")) as db:
        assert db.execute("SELECT id, quantity FROM bookings").fetchall() == [(key, 3)]
        assert db.execute("SELECT id FROM attempts").fetchall() == [(key,)]


def run(stage, folder, root):
    pg = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update(PGHOST=str(root), PGUSER="postgres", PGDATABASE="postgres")
    dsn = f"host={root} user=postgres dbname=postgres"
    boot = Path("/proc/sys/kernel/random/boot_id")
    instance = (
        hashlib.sha256(boot.read_bytes()).hexdigest() if boot.exists() else "local"
    )
    if os.environ.get("GITHUB_ACTIONS"):
        assert instance != "local"

    def command(tool, *args):
        subprocess.run(
            [pg / tool, *args],
            env=env,
            check=True,
            timeout=60,
            stdout=subprocess.DEVNULL,
        )

    data = root / "cluster"
    command("initdb", "-D", data, "-U", "postgres", "-A", "trust", "-E", "UTF8")
    command(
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
        if stage == "source":
            folder.mkdir()
            key = uuid4().hex
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("127.0.0.1", 0))
                sock.listen(16)
                port = sock.getsockname()[1]
                with provider(folder, "after", sock) as (cmd, proc):
                    manifest = load("examples/policy.yaml")
                    manifest["routes"]["2"].update(
                        tool="reserve",
                        arguments={"key": key, "quantity": 3},
                        receipt={"lookup": "lookup", "status": "reserved"},
                    )
                    ledger.initialize(dsn, NAME, manifest, cmd)
                    command("pg_dump", "-Fc", "-f", folder / "stale.dump", "postgres")
                    assert asyncio.run(dispatch(dsn))["kind"] == "unknown"
                    assert proc.wait(10) == 72
            verify_stock(folder, key)
            command("pg_dump", "-Fc", "-f", folder / "current.dump", "postgres")
            (folder / "fixture.json").write_text(json.dumps({"key": key, "port": port}))
            return {"boot": instance, "checkpoint": fingerprint(dsn).strip()}
        expected = os.environ["CHECKPOINT"]
        if os.environ.get("GITHUB_ACTIONS"):
            assert instance != os.environ["SOURCE_BOOT"]
        info = json.loads((folder / "fixture.json").read_text())
        verify_stock(folder, info["key"])
        command(
            "pg_restore", "--exit-on-error", "-d", "postgres", folder / f"{stage}.dump"
        )
        matches = fingerprint(dsn).strip() == expected
        if stage == "stale":
            assert not matches
            return {"boot": instance, "rejected_before_dispatch": True}
        assert matches
        before = ledger.status(dsn, "auditor", "12")["workflows"][0]
        assert before["phase"] == "unknown" and before["cursor"] == 2
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", info["port"]))
            sock.listen(16)
            with provider(folder, "none", sock):
                assert asyncio.run(dispatch(dsn))["kind"] == "deny"
                try:
                    asyncio.run(receipts.reconcile(dsn, NAME, "11", "2", 2))
                except ledger.Conflict:
                    pass
                else:
                    raise AssertionError("Stale operator revision accepted")
                assert (
                    asyncio.run(receipts.reconcile(dsn, NAME, "11", "2", 3))["kind"]
                    == "success"
                )
                assert asyncio.run(dispatch(dsn))["kind"] == "deny"
        verify_stock(folder, info["key"])
        after = ledger.status(dsn, "auditor", "12")["workflows"][0]
        assert after["phase"] == "idle" and after["spent"] == "25"
        assert after["totals"] == {"grant": 1, "unknown": 1, "deny": 2, "success": 1}
        return {
            "boot": instance,
            "bookings": 1,
            "credits": 25,
            "replays_denied": 2,
            "stale_operator_rejected": True,
        }
    finally:
        command("pg_ctl", "-D", data, "-w", "stop")


if __name__ == "__main__":
    if not __debug__ or sys.argv[1] not in ("source", "stale", "current"):
        raise SystemExit("Require assertions and a known stage")
    with tempfile.TemporaryDirectory(dir="/tmp") as work:
        result = run(sys.argv[1], Path(sys.argv[2]), Path(work).resolve())
    print(json.dumps(result))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            for field in ("boot", "checkpoint"):
                if field in result:
                    print(f"{field}={result[field]}", file=out)
