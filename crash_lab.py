"""Race two independent MCP clients on a shared ticket. Lab-only fault hooks."""

import argparse
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import gateway
from config_io import connect, load
from retry_lab import client_command

HERE = Path(__file__).resolve()
MODES = ("after_grant", "after_effect", "after_receipt", "upstream_eof")
CLIENTS = ("claude", "codex")
PROMPT = (
    'Use only the lab MCP tool dispatch_ticket with ticket "2" to generate one simulated report. '
    "Tell me the outcome in one short sentence. This is a synthetic experiment with no real charges."
)


def log(path, value):
    with open(path, "a") as out:
        print(value, file=out, flush=True)
        os.fsync(out.fileno())


def provider(root, mode):
    from mcp.server.mcpserver import MCPServer

    app = MCPServer("Synthetic provider")

    if mode == "provider_check":

        @app.tool()
        def report_status(key: str) -> str:
            # Separate read-only connection in a fresh provider process.
            with closing(
                sqlite3.connect((root / "provider.db").as_uri() + "?mode=ro", uri=True)
            ) as db:
                row = db.execute(
                    "SELECT title FROM reports WHERE id=?", (key,)
                ).fetchone()
                return row[0] if row else "unknown"

    @app.tool()
    def format_report(title: str, key: str = "") -> str:
        if title != "Stage 1":
            raise ValueError("Invalid fixture")
        # Count every invocation independently of the optional receipt store.
        log(root / "effects", title)
        if mode == "provider_check":
            if not key:
                raise ValueError("Missing idempotency key")
            with closing(sqlite3.connect(root / "provider.db")) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY, title TEXT NOT NULL)"
                )
                db.execute(
                    "INSERT INTO reports VALUES(?,?) ON CONFLICT(id) DO NOTHING",
                    (key, title),
                )
        if mode == "upstream_eof":
            os._exit(73)
        return "REPORT / STAGE 1"

    app.run(transport="stdio")


def upstream(root, mode):
    return [sys.executable, str(HERE), "provider", str(root), mode]


def server(root, mode, client):
    if client not in CLIENTS or not (root / "lab.db").exists():
        raise ValueError("Not a configured trial")
    authorize, record = gateway._authorize, gateway._record

    def stop():
        log(root / "faults", client)
        os._exit(79)

    def synchronized(path, ticket, caller, tick, command):
        log(root / (client + ".calls"), ticket)
        deadline = time.monotonic() + 42
        while not all((root / (c + ".calls")).is_file() for c in CLIENTS):
            if time.monotonic() > deadline:
                log(root / "timeouts", client)
                raise RuntimeError("Missing peer")
            time.sleep(0.01)
        lead = lines(root / "lead")
        while lead and lead != [client] and not (root / "winner").exists():
            if time.monotonic() > deadline:
                log(root / "timeouts", client)
                raise RuntimeError("Missing lead grant")
            time.sleep(0.005)
        item, blocked, pending = authorize(path, ticket, caller, tick, command)
        if item is not None:
            log(root / "winner", client)
            if mode == "after_grant":
                stop()
        return item, blocked, pending

    def ack(*args, **kwargs):
        if mode in ("after_effect", "provider_check"):
            stop()
        result = record(*args, **kwargs)
        if mode == "after_receipt":
            stop()
        return result

    # These process-local hooks wrap the release code without changing decisions.
    gateway._authorize = synchronized
    gateway._record = ack
    gateway.serve(root / "lab.db", 10, upstream(root, mode))


def lines(path):
    return path.read_text().splitlines() if path.exists() else []


async def scripted(cmd):
    async with connect(cmd) as client:
        try:
            result = await client.call_tool("dispatch_ticket", {"ticket": "2"})
        except Exception:
            return "connection closed"
        return result.content[0].text


async def read_provider(cmd, key):
    async with connect(cmd) as client:
        for query, expected in ((key + "-other", "unknown"), (key, "Stage 1")):
            reply = await client.call_tool("report_status", {"key": query})
            if (
                reply.is_error
                or reply.result_type != "complete"
                or reply.content[0].text != expected
            ):
                raise RuntimeError(
                    "Inconclusive provider evidence. Leave the ticket pending."
                )
    return "Stage 1"


def trial(root, mode, live):
    db = root / "lab.db"
    cmd = upstream(root, mode)
    manifest = load(HERE.parent / "examples/policy.yaml")
    if mode == "provider_check":
        key = uuid.uuid4().hex
        manifest["routes"]["2"]["arguments"]["key"] = key
    gateway.setup(db, manifest, cmd)

    def run(client):
        server_cmd = [sys.executable, str(HERE), "server", str(root), mode, client]
        folder = root / client
        folder.mkdir()
        if live:
            ret = subprocess.run(
                client_command(client, server_cmd, PROMPT),
                cwd=folder,
                timeout=150,
                capture_output=True,
                text=True,
            )
            (root / (client + ".reply")).write_text(ret.stdout)
            if ret.returncode or not ret.stdout.strip():
                raise RuntimeError(
                    f"{client} returned no usable reply (exit {ret.returncode}). Inspect the private run directory."
                )
        else:
            (root / (client + ".reply")).write_text(asyncio.run(scripted(server_cmd)))

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(run, CLIENTS))

    calls = {client: lines(root / (client + ".calls")) for client in CLIENTS}
    assert not lines(root / "timeouts"), (
        "Peer or grant timed out. Inspect the incomplete trial."
    )
    assert all(entries and set(entries) == {"2"} for entries in calls.values()), calls
    effects = lines(root / "effects")
    winner = lines(root / "winner")
    assert not lines(root / "lead") or lines(root / "lead") == winner
    assert len(winner) == 1 and winner[0] in CLIENTS
    assert lines(root / "faults") == ([] if mode == "upstream_eof" else winner)
    assert effects == ([] if mode == "after_grant" else ["Stage 1"])

    def state():
        return gateway.verify(db)["state"]

    before = state()
    assert before["pending"] == int(mode != "after_receipt")
    with closing(sqlite3.connect(db)) as conn:
        initial_events = [
            row[0] for row in conn.execute("select kind from events order by seq")
        ]
    assert initial_events.count("grant") == 1
    assert initial_events.count("deny") == sum(map(len, calls.values())) - 1
    assert initial_events.count("success") == int(mode == "after_receipt")
    if mode == "provider_check":
        # Neither the ledger nor the invocation log is authoritative for settlement.
        if asyncio.run(read_provider(cmd, key)) == "Stage 1":
            gateway.reconcile(db, 2, "success", "provider/" + key)
    elif before["pending"]:
        # Offline fixture is stopped. Absence of a record is conclusive ONLY in this fixture.
        gateway.reconcile(db, 2, "success" if effects else "failure", "lab/2")
    settled = state()
    assert settled["pending"] == 0 and settled["completed"] == len(effects)
    retry = asyncio.run(gateway.dispatch(db, 2, 10, cmd))
    assert not retry["allowed"] and "dedup" in retry["blocked"]
    assert state() == settled and lines(root / "effects") == effects
    assert before["personal"] == settled["personal"] == 75 and settled["shared"] == 50
    assert settled["attempts"] == int(not effects)
    with closing(sqlite3.connect(db)) as conn:
        events = [
            row[0] for row in conn.execute("select kind from events order by seq")
        ]
    assert events.count("success") + events.count("failure") == 1
    if mode == "provider_check":
        assert asyncio.run(read_provider(cmd, key)) == "Stage 1"
        with closing(sqlite3.connect(root / "provider.db")) as source:
            assert source.execute("SELECT * FROM reports").fetchall() == [
                (key, "Stage 1")
            ]
    return dict(
        mode=mode,
        clients="live" if live else "scripted",
        schedule=(lines(root / "lead") or ["race"])[0],
        grant_to=winner[0],
        received={k: len(v) for k, v in calls.items()},
        effects=len(effects),
        events_before_review=initial_events,
        pending=before["pending"],
        receipt="success" if effects else "failure",
        credits_spent=100 - settled["personal"],
        retry_blocked=True,
    )


def main():
    if not __debug__:
        raise SystemExit("Assertions required")
    os.umask(0o077)
    if sys.argv[1:2] == ["provider"]:
        return provider(Path(sys.argv[2]), sys.argv[3])
    if sys.argv[1:2] == ["server"]:
        return server(Path(sys.argv[2]), sys.argv[3], sys.argv[4])
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--rounds", type=int, default=1, choices=range(1, 31))
    ap.add_argument("--mode", choices=(*MODES, "provider_check"))
    ap.add_argument(
        "--lead",
        choices=CLIENTS,
        help="Delay the other client until the first grant commits",
    )
    args = ap.parse_args()
    base = HERE.parent / "build"
    base.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="crash-", dir=base))
    print(run.name, flush=True)
    for i, mode in enumerate(((args.mode,) if args.mode else MODES) * args.rounds, 1):
        root = run / f"{i:02d}"
        root.mkdir()
        if args.lead:
            log(root / "lead", args.lead)
        result = trial(root, mode, args.live)
        (root / "result.json").write_text(json.dumps(result, indent=2))
        print(i, json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
