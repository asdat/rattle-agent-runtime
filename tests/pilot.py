"""Check loss of a Streamable HTTP response before and after a reservation."""

import asyncio
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

import gateway
from config_io import connect, load


def invoke(*args):
    return [sys.executable, "-m", "tests.pilot", *map(str, args)]


@contextmanager
def provider(root, fault, sock):
    port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "tests.pilot_provider",
            str(root / "warehouse.db"),
            str(sock.fileno()),
            fault,
        ],
        pass_fds=(sock.fileno(),),
    )
    try:
        yield ["mcp+http", f"http://127.0.0.1:{port}/mcp", ""], proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


async def operator(db):
    # Read the original immutable arguments. Never inspect the provider's files.
    assert gateway.status(db)["pending_ticket"] == "2"
    with closing(sqlite3.connect(Path(db).as_uri() + "?mode=ro", uri=True)) as conn:
        _, route, command = gateway.route_for(conn, 2)
    assert route["tool"] == "reserve"
    args = route["arguments"]
    async with connect(command) as session:
        result = await session.call_tool("lookup", {"key": args["key"]})
        if result.is_error or result.result_type != "complete":
            raise RuntimeError("Status unavailable")
        receipt = json.loads(result.content[0].text)
    if receipt == {"status": "unknown"}:
        return
    if receipt != {**args, "status": "reserved"}:
        raise RuntimeError("Receipt mismatch")
    gateway.reconcile(db, 2, "success", "warehouse/" + args["key"])


async def check_idempotency(command, args):
    # Only the harness probes the provider directly, after the firewall checks.
    async with connect(command) as session:
        repeat = await session.call_tool("reserve", args)
        assert not repeat.is_error and repeat.content[0].text == args["key"]
        conflict = await session.call_tool("reserve", dict(args, quantity=4))
        assert conflict.is_error


def run(root, fault, sock):
    db = root / "ledger.db"
    args = {"key": uuid.uuid4().hex, "quantity": 3}
    manifest = load("examples/policy.yaml")
    manifest["routes"]["2"].update(tool="reserve", arguments=args)
    with provider(root, fault, sock) as (command, proc):
        gateway.setup(db, manifest, command)
        response = subprocess.check_output(invoke("dispatch", db), timeout=45)
        assert proc.wait(5) == (71 if fault == "before" else 72)
        assert json.loads(response) == gateway.unresolved(2)
    prior = gateway.verify(db)
    assert prior["state"]["pending"] == 1 and prior["state"]["personal"] == 75
    with provider(root, "none", sock) as (fresh, _):
        assert command == fresh
        subprocess.run(invoke("operator", db), check=True, timeout=40)
        retry = json.loads(subprocess.check_output(invoke("dispatch", db), timeout=45))
        assert not retry["allowed"]
        if fault == "before":
            assert retry["outcome"] == "unknown"
        else:
            assert "dedup" in retry["blocked"]
        result = gateway.verify(db)
        state = result["state"]
        assert state["pending"] == int(fault == "before")
        assert state["completed"] == int(fault == "after")
        assert state["personal"] == 75 and state["shared"] == 50
        with closing(sqlite3.connect(db)) as ledger:
            events = [
                row[0] for row in ledger.execute("SELECT kind FROM events ORDER BY seq")
            ]
            assert events == (
                ["grant", "success", "deny"] if fault == "after" else ["grant", "deny"]
            )
        with closing(sqlite3.connect(root / "warehouse.db")) as source:
            attempts = source.execute("SELECT count(*) FROM attempts").fetchone()[0]
            assert attempts == int(fault == "after")
            if fault == "after":
                asyncio.run(check_idempotency(fresh, args))
            bookings = source.execute("SELECT * FROM bookings").fetchall()
            assert bookings == ([(args["key"], 3)] if fault == "after" else [])
    return dict(
        disconnect=fault,
        events=events,
        bookings=len(bookings),
        pending=state["pending"],
        credits=25,
        attempts_before_direct_probe=attempts,
    )


def main():
    if not __debug__:
        raise SystemExit("Assertions required")
    os.umask(0o077)
    if sys.argv[1:2] == ["operator"]:
        asyncio.run(operator(*sys.argv[2:]))
    elif sys.argv[1:2] == ["dispatch"]:
        db = sys.argv[2]
        with closing(sqlite3.connect(db)) as conn:
            _, _, command = gateway.route_for(conn, 2)
        print(json.dumps(asyncio.run(gateway.dispatch(db, 2, 10, command))))
    else:
        results = []
        for fault in ("before", "after"):
            with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
                # The harness owns the listener across provider restarts. Accepted
                # connections belong only to the provider and die with it.
                sock.bind(("127.0.0.1", 0))
                sock.listen(16)
                results.append(run(Path(folder).resolve(), fault, sock))
        print(json.dumps(results))


if __name__ == "__main__":
    main()
