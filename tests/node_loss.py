"""Abruptly lose a disposable PostgreSQL VM while a warehouse receipt is in flight."""

import asyncio
import json
import multiprocessing
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import psycopg

from config_io import load
from team import ledger, receipts, worker
from tests.host_recovery import NAME, dispatch, join
from tests.pilot import provider


def original(dsn, ready, proceed):
    def intercept(*args, **kwargs):
        if args[4] == "success":
            assert kwargs["receipt"]["status"] == "reserved"
            ready.set()
            assert proceed.wait(60)
        return ledger.execute(*args, **kwargs)

    worker.execute = intercept
    try:
        asyncio.run(dispatch(dsn))
    except psycopg.OperationalError:
        assert ready.is_set() and proceed.is_set()
    else:
        raise AssertionError("Receipt survived loss of the original connection")


def partition(root, dsn, vm):
    """Disconnect only the guest NIC. Never promote on loss of contact alone."""
    with socket.socket(socket.AF_UNIX) as control:
        control.settimeout(8)
        control.connect(str(root / "monitor"))
        with control.makefile("rwb", buffering=0) as qmp:
            assert "QMP" in json.loads(qmp.readline())

            def request(op, **kwargs):
                control.sendall(
                    json.dumps({"execute": op, "arguments": kwargs}).encode() + b"\n"
                )
                while True:
                    message = json.loads(qmp.readline())
                    if "event" not in message:
                        assert "return" in message, message
                        return message["return"]

            request("qmp_capabilities")
            request("set_link", name="nic0", up=False)
            try:
                try:
                    with psycopg.connect(dsn, connect_timeout=3) as db:
                        db.execute("SELECT 1")
                except psycopg.OperationalError:
                    pass
                else:
                    raise AssertionError("Guest still reachable while isolated")
                assert vm.poll() is None and request("query-status")["running"]
            finally:
                request("set_link", name="nic0", up=True)
    deadline = time.monotonic() + 25
    while True:
        try:
            with psycopg.connect(dsn, connect_timeout=3) as db:
                if db.execute(
                    "SELECT 1 FROM pg_stat_replication WHERE state='streaming' AND sync_state='sync'"
                ).fetchone():
                    return
        except psycopg.OperationalError:
            pass
        if time.monotonic() > deadline:
            raise RuntimeError("Replication failed to resume")
        time.sleep(0.2)


def drill(root, image, command):
    pg = Path(shutil.which("pg_ctl")).parent
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    password = (image / "pw").read_text().strip()
    primary = (
        f"host=127.0.0.1 port={port} dbname=postgres user=postgres sslmode=disable"
    )
    standby = f"host={root} port=5433 dbname=postgres user=postgres"
    data = root / "standby"
    ctx = multiprocessing.get_context("spawn")
    child = None

    def ctl(*args):
        subprocess.run(
            [pg / "pg_ctl", "-D", data, "-w", *args],
            check=True,
            timeout=70,
            stdout=subprocess.DEVNULL,
        )

    def snapshot(dsn):
        return ledger.status(dsn, "auditor", "12")["workflows"][0]

    def reject():
        result = asyncio.run(dispatch(standby))
        assert not result["allowed"] and "dedup" in result["blocked"]

    def check_provider():
        with closing(sqlite3.connect(root / "warehouse.db")) as db:
            assert db.execute("SELECT id,quantity FROM bookings").fetchall() == [
                (key, 3)
            ]
            assert db.execute("SELECT id FROM attempts").fetchall() == [(key,)]

    vm = subprocess.Popen(
        [
            "qemu-system-x86_64",
            "-accel",
            "tcg",
            "-cpu",
            "max",
            "-m",
            "768M",
            "-smp",
            "2",
            "-no-reboot",
            "-display",
            "none",
            "-monitor",
            "none",
            "-serial",
            f"file:{image}/serial.log",
            "-kernel",
            image / "kernel",
            "-initrd",
            image / "initrd.gz",
            "-append",
            "console=ttyS0 rdinit=/init net.ifnames=0 panic=1 quiet",
            "-netdev",
            f"user,id=lab,restrict=on,hostfwd=tcp:127.0.0.1:{port}-:5432",
            "-device",
            "virtio-net-pci,netdev=lab,id=nic0",
            "-qmp",
            f"unix:{root}/monitor,server=on,wait=off",
        ],
        stdin=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 120
        while vm.poll() is None and time.monotonic() < deadline:
            if (
                subprocess.run(
                    [pg / "pg_isready", "-d", primary, "-t", "1"],
                    stdout=subprocess.DEVNULL,
                ).returncode
                == 0
            ):
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("PostgreSQL guest did not start")
        # Only the isolated guest needs this random password. Never pass it in argv.
        passfile = root / "pgpass"
        passfile.write_text(f"127.0.0.1:{port}:*:postgres:{password}\n")
        passfile.chmod(0o600)
        primary += f" passfile={passfile}"
        subprocess.run(
            [
                pg / "pg_basebackup",
                "-D",
                data,
                "-d",
                primary,
                "-R",
                "-X",
                "stream",
                "-c",
                "fast",
                "-w",
            ],
            check=True,
            timeout=150,
        )
        ctl(
            "-l",
            root / "postgres.log",
            "-o",
            f"-h '' -p 5433 -k {root} -c jit=off",
            "start",
        )
        deadline = time.monotonic() + 45
        with ledger.connect(primary) as db:
            db.autocommit = True
            assert (
                db.execute("SHOW synchronous_commit").fetchone()["synchronous_commit"]
                == "remote_apply"
            )
            while not db.execute(
                "SELECT 1 FROM pg_stat_replication WHERE state='streaming' AND sync_state='sync'"
            ).fetchone():
                if time.monotonic() > deadline:
                    raise RuntimeError("Missing synchronous standby")
                time.sleep(0.1)
        key = uuid4().hex
        manifest = load("examples/policy.yaml")
        manifest["routes"]["2"].update(
            tool="reserve",
            arguments={"key": key, "quantity": 3},
            receipt={"lookup": "lookup", "status": "reserved"},
        )
        ledger.initialize(primary, NAME, manifest, command)
        partition(root, primary, vm)
        assert snapshot(standby)["cursor"] == 0
        ready, proceed = ctx.Event(), ctx.Event()
        child = ctx.Process(target=original, args=(primary, ready, proceed))
        child.start()
        assert ready.wait(50), "Missing provider confirmation"
        # The provider has already reserved stock. Isolate the live primary
        # while the original worker is held before its ledger write.
        partition(root, primary, vm)
        assert snapshot(standby)["phase"] == "pending"
        assert snapshot(standby)["cursor"] == 1
        check_provider()
        begin = time.monotonic()
        vm.kill()
        assert vm.wait(10) == -signal.SIGKILL
        proceed.set()
        join(child)
        check_provider()
        before = snapshot(standby)
        assert (
            before["phase"] == "pending"
            and before["cursor"] == 1
            and before["spent"] == "25"
        )
        ctl("promote")
        assert snapshot(standby) == before
        promoted = time.monotonic()
        reject()
        assert snapshot(standby)["phase"] == "pending"
        try:
            asyncio.run(receipts.reconcile(standby, NAME, "11", "2", 1))
        except ledger.Conflict:
            pass
        else:
            raise AssertionError("Stale receipt accepted")
        asyncio.run(receipts.reconcile(standby, NAME, "11", "2", 2))
        settled = time.monotonic()
        reject()
        check_provider()
        final = snapshot(standby)
        assert final["totals"] == {"grant": 1, "success": 1, "deny": 2}
        assert (
            final["phase"] == "idle"
            and final["state"]["completed"] == "1"
            and final["spent"] == "25"
        )
        return dict(
            primary="qemu-tcg",
            synchronous_commit="remote_apply",
            vm_killed=True,
            isolated_then_reconnected=True,
            isolated_after_effect=True,
            bookings=1,
            units=3,
            credits=25,
            stale_rejected=True,
            replays_denied=2,
            loss_to_promotion_ms=round((promoted - begin) * 1000, 2),
            loss_to_resolution_ms=round((settled - begin) * 1000, 2),
        )
    finally:
        if vm.poll() is None:
            vm.kill()
            vm.wait()
        if child and child.is_alive():
            child.kill()
            child.join()
        if (data / "postmaster.pid").exists():
            ctl("-m", "immediate", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    for k in list(os.environ):
        if k.startswith(("PG", "RATTLE_")):
            del os.environ[k]
    with tempfile.TemporaryDirectory(dir="/tmp") as work, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(16)
        with provider(Path(work), "none", listener) as (command, _):
            print(json.dumps(drill(Path(work), Path(sys.argv[1]).resolve(), command)))
