"""Launch the argv parsed from each profile against a fresh synthetic workflow."""

import json
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from config_io import connect, load
from examples.connect import NAME, ROOT, generate
from gateway import setup, verify


class Profiles(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        for profile in (".mcp.json", "codex.toml", "cursor.json", "gemini.json"):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                db = root / "report with spaces.db"
                setup(
                    db,
                    load(ROOT / "examples/firewall.json"),
                    [sys.executable, str(ROOT / "examples/upstream.py")],
                )
                generate(root, db)
                data = (root / profile).read_text()
                servers = (
                    tomllib.loads(data)["mcp_servers"]
                    if profile.endswith(".toml")
                    else json.loads(data)["mcpServers"]
                )
                self.assertEqual(list(servers), [NAME])
                entry = servers[NAME]
                self.assertEqual(set(entry), {"command", "args"})
                async with connect([entry["command"], *entry["args"]]) as session:
                    self.assertEqual(
                        [t.name for t in (await session.list_tools()).tools],
                        ["dispatch_ticket"],
                    )

                    async def send():
                        result = await session.call_tool(
                            "dispatch_ticket", {"ticket": "2"}
                        )
                        self.assertFalse(result.is_error)
                        return json.loads(result.content[0].text)

                    self.assertEqual((await send())["content"], ["REPORT / STAGE 1"])
                    self.assertIn("dedup", (await send())["blocked"])
                self.assertEqual(verify(db)["state"]["completed"], 1)
