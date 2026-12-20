"""Use only local test doubles. These tests make no claim about model behavior."""

import asyncio
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock

from mcp.types import CallToolResult

from config_io import load
from gateway import authorize, dispatch, dry_run, reconcile, setup, status, verify


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "agent.db"
        self.command = [sys.executable, str(Path("examples/upstream.py").resolve())]
        self.manifest = load("examples/policy.yaml")
        setup(self.path, self.manifest, self.command)

    def cli(self, *args):
        return json.loads(
            subprocess.check_output(
                [sys.executable, "gateway.py", "--db", self.path, *args], timeout=10
            )
        )

    def test_preview_without_side_effects(self):
        initial = self.path.read_bytes()
        denied = self.cli("dry-run", "2", "11")
        self.assertFalse(denied["would_allow"])
        self.assertEqual(denied["before"], denied["projected"])
        allowed = self.cli("dry-run", "2", "10")
        self.assertTrue(allowed["would_allow"])
        self.assertEqual(self.path.read_bytes(), initial)
        self.assertRaises(ValueError, dry_run, self.path, 2, 10, 1, ["wrong"])
        authorize(self.path, 2, 10, 1, self.command)
        self.assertEqual(verify(self.path)["state"], allowed["projected"])

    def test_effect_then_stdio_eof(self):
        path = self.root / "crash.db"
        effect = self.root / "purchases"
        tool = self.root / "drop.py"
        tool.write_text("""
import os
import sys
from mcp.server.mcpserver import MCPServer
app = MCPServer("Crash after effect")
@app.tool()
def format_report(title: str) -> str:
    with open(sys.argv[1], "a") as out:
        print(title, file=out)
    os._exit(7)
app.run(transport="stdio")
""")
        command = [sys.executable, str(tool), str(effect)]
        setup(path, self.manifest, command)
        for _ in range(2):
            result = asyncio.run(dispatch(path, 2, 10, command))
            self.assertEqual(result["outcome"], "unknown")
            self.assertFalse(result["retryable"])
        self.assertEqual(effect.read_text().splitlines(), ["Stage 1"])
        self.assertEqual(status(path)["pending_ticket"], "2")
        self.assertEqual(verify(path)["state"]["personal"], 75)
        reconcile(path, 2, "success", "report/1")
        self.assertEqual(verify(path)["state"]["completed"], 1)
        self.assertIn("dedup", authorize(path, 2, 10, 1, command)[1])

    def test_restart_after_committed_grant(self):
        crash = subprocess.run(
            [
                sys.executable,
                "-c",
                "import os,sys,json,gateway; gateway.authorize(sys.argv[1],2,10,1,json.loads(sys.argv[2])); os._exit(8)",
                self.path,
                json.dumps(self.command),
            ],
            timeout=10,
        )
        self.assertEqual(crash.returncode, 8)
        self.assertEqual(self.cli("status")["pending_ticket"], "2")
        self.assertFalse(self.cli("dry-run", "2", "10")["would_allow"])
        for args in [
            (5, "success", "id"),
            (2, "unknown", "id"),
            (2, "failure", ""),
            (2, "failure", "multi\nline"),
        ]:
            self.assertRaises(ValueError, reconcile, self.path, *args)
        self.assertEqual(verify(self.path)["events"], 1)
        self.assertEqual(
            self.cli("reconcile", "2", "failure", "--reference", "report-22")["status"],
            "idle",
        )
        with closing(sqlite3.connect(self.path)) as db:
            detail = json.loads(
                db.execute("SELECT detail FROM events WHERE kind='failure'").fetchone()[
                    0
                ]
            )
        self.assertEqual(detail["reference"], "report-22")
        self.assertEqual(verify(self.path)["state"]["failures"], 1)

    def test_ambiguous_mcp_results(self):
        for i, reply in enumerate(
            [
                CallToolResult(content=[], is_error=True),
                CallToolResult(content=[], result_type="input_required"),
                TimeoutError(),
            ]
        ):
            path = self.root / f"ambiguous{i}.db"
            setup(path, self.manifest, self.command)
            session = AsyncMock()
            session.call_tool.side_effect = [reply]
            result = asyncio.run(dispatch(path, 2, 10, self.command, session))
            self.assertEqual(result["outcome"], "unknown")
            self.assertEqual(verify(path)["state"]["pending"], 1)

    def test_racing_receipts(self):
        authorize(self.path, 2, 10, 1, self.command)

        def resolve(i):
            try:
                reconcile(self.path, 2, "success" if i % 2 else "failure", str(i))
            except ValueError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(resolve, range(8))), 1)
        audit = verify(self.path)
        self.assertEqual(audit["events"], 2)
        self.assertEqual(audit["state"]["pending"], 0)
        self.assertEqual(audit["state"]["personal"], 75)

    def test_operator_cannot_race_live_dispatch(self):
        async def run():
            started, release = asyncio.Event(), asyncio.Event()

            async def waiting_tool(*_):
                started.set()
                await release.wait()
                return CallToolResult(content=[])

            session = AsyncMock()
            session.call_tool.side_effect = waiting_tool
            task = asyncio.create_task(
                dispatch(self.path, 2, 10, self.command, session)
            )
            try:
                await asyncio.wait_for(started.wait(), 5)
                for args in [
                    ["success", "2"],
                    ["failure", "2"],
                    ["reconcile", "2", "success", "--reference", "abc"],
                ]:
                    result = await asyncio.to_thread(
                        subprocess.run,
                        [sys.executable, "gateway.py", "--db", self.path, *args],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("still active", result.stderr)
                self.assertEqual(verify(self.path)["state"]["pending"], 1)
            finally:
                release.set()
                response = await task
            self.assertEqual(response["outcome"], "success")
            self.assertEqual(verify(self.path)["events"], 2)
            self.assertRaises(ValueError, reconcile, self.path, 2, "failure", "late")

        asyncio.run(run())

    def test_cancelled_dispatch_releases_local_lock_but_keeps_grant(self):
        async def run():
            session = AsyncMock()
            session.call_tool.side_effect = asyncio.CancelledError()
            with self.assertRaises(asyncio.CancelledError):
                await dispatch(self.path, 2, 10, self.command, session)

        asyncio.run(run())
        self.assertEqual(verify(self.path)["state"]["pending"], 1)
        reconcile(self.path, 2, "success", "matched")
        self.assertEqual(verify(self.path)["state"]["completed"], 1)
