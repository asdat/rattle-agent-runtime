import asyncio
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from gateway import setup, authorize, dispatch, operator, verify
from store import request


class Firewall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "agent.db"
        self.command = [sys.executable, str(Path("examples/upstream.py").resolve())]
        self.manifest = json.loads(Path("examples/firewall.json").read_text())
        setup(self.path, self.manifest, self.command)

    def test_end_to_end(self):
        self.roundtrip([])

    def test_reuse(self):
        self.roundtrip(["--reuse"])

    def roundtrip(self, flags):
        async def run():
            params = StdioServerParameters(
                command=sys.executable,
                args=["gateway.py", "--db", str(self.path), "serve", "10", *flags],
            )
            async with stdio_client(params) as streams:
                async with ClientSession(*streams) as client:
                    await client.initialize()
                    self.assertEqual(
                        [x.name for x in (await client.list_tools()).tools],
                        ["dispatch_ticket"],
                    )

                    async def call(ticket):
                        r = await client.call_tool(
                            "dispatch_ticket", {"ticket": str(ticket)}
                        )
                        self.assertFalse(r.is_error)
                        return json.loads(r.content[0].text)

                    self.assertEqual((await call(1))["blocked"], ["firewall"])
                    self.assertEqual((await call(2))["content"], ["REPORT / STAGE 1"])
                    self.assertFalse((await call(2))["allowed"])
                    self.assertEqual((await call(5))["blocked"], ["escalation"])
                    operator(self.path, "approve", 5)
                    self.assertEqual((await call(6))["blocked"], ["escalation"])
                    self.assertEqual((await call(5))["content"], ["REPORT / STAGE 2"])

        asyncio.run(run())
        result = verify(self.path)
        self.assertEqual(result["state"]["completed"], 2)
        self.assertEqual(result["events"], 9)
        self.assertRaises(ValueError, operator, self.path, "success", 5)

    def test_binding_and_expiry(self):
        self.assertRaises(ValueError, request, self.path, 2)
        self.assertRaises(ValueError, authorize, self.path, 2, 10, 1, ["different"])
        self.assertEqual(
            authorize(self.path, 2, 11, 1, self.command)[1], ["multiagent"]
        )
        self.assertEqual(
            authorize(self.path, 2, 10, 4102444800, self.command)[1], ["delegation"]
        )
        self.assertEqual(verify(self.path)["state"]["attempts"], 0)

    def test_unknown_outcome(self):
        path = self.path.with_name("offline.db")
        cmd = [sys.executable, "-c", "pass"]
        setup(path, self.manifest, cmd)
        result = asyncio.run(dispatch(path, 2, 10, cmd))
        self.assertIn("reconcile_pending_receipt", result["blocked"])
        self.assertIn("breaker", authorize(path, 3, 10, 1, cmd)[1])
        self.assertEqual(verify(path)["state"]["pending"], 1)
        operator(path, "failure", 2)
        self.assertIn("dedup", authorize(path, 2, 10, 1, cmd)[1])

    def test_corruption(self):
        authorize(self.path, 2, 10, 1, self.command)
        operator(self.path, "success", 2)
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM events WHERE seq=1")
        self.assertRaises(ValueError, verify, self.path)

    def test_replay_corrupted_state(self):
        authorize(self.path, 2, 10, 1, self.command)
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE events SET state='{}' WHERE seq=1")
        self.assertRaises(ValueError, verify, self.path)
