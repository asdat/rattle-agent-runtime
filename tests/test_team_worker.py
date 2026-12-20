"""Integration with a real MCP formatter, plus an ambiguous post-effect reply."""

import sys
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from tests.test_team import DSN, IDS

if DSN:
    from config_io import load
    from team.ledger import Conflict, execute, initialize, status
    from team.worker import dispatch


@unittest.skipUnless(DSN, "requires RATTLE_TEST_DATABASE_URL")
class Worker(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.name = "worker" + uuid4().hex
        self.cmd = [sys.executable, str(Path("examples/upstream.py").resolve())]
        initialize(DSN, self.name, load("examples/firewall.json"), self.cmd)

    def workflow(self):
        return next(
            w
            for w in status(DSN, "auditor", "12")["workflows"]
            if w["name"] == self.name
        )

    async def send(self, index=0):
        return await dispatch(DSN, IDS, IDS[index]["token"], self.name, "2")

    async def test_paused(self):
        execute(DSN, self.name, "operator", "11", "pause", {"ticket": "0", "cursor": 0})
        r = await self.send()
        self.assertEqual(r["kind"], "deny")
        self.assertIn("paused", r["blocked"])
        self.assertNotIn("command", r)
        self.assertEqual(self.workflow()["spent"], "0")

    async def test_real_mcp(self):
        with self.assertRaises(PermissionError):
            await self.send(1)
        for action in ("admit", "unknown", "success", "failure", "recover", "approve"):
            with self.assertRaises(PermissionError):
                execute(DSN, self.name, "agent", "10", action, {"ticket": "2"})
        result = await self.send()
        self.assertEqual(result["kind"], "success")
        self.assertEqual(result["content"], ["REPORT / STAGE 1"])
        self.assertEqual((await self.send())["kind"], "deny")
        self.assertEqual(self.workflow()["spent"], "25")

    async def test_lost_reply(self):
        effects = []

        def settle(cursor):
            return execute(
                DSN,
                self.name,
                "operator",
                "11",
                "success",
                {"ticket": "2", "cursor": cursor},
            )

        class LostReply:
            async def call_tool(self, tool, arguments):
                effects.append((tool, arguments))
                raise TimeoutError

        @asynccontextmanager
        async def upstream(command):
            self.assertEqual(command, self.cmd)
            with self.assertRaises(Conflict):
                settle(1)
            with self.assertRaises(Conflict):
                await self.send()
            yield LostReply()

        with patch("config_io.connect", upstream):
            self.assertEqual((await self.send())["kind"], "unknown")
            self.assertEqual((await self.send())["kind"], "deny")
        self.assertEqual(effects, [("format_report", {"title": "Stage 1"})])
        self.assertEqual(self.workflow()["phase"], "unknown")
        settle(3)
        self.assertEqual(self.workflow()["state"]["completed"], "1")
