import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from agents.tool_context import ToolContext
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from engine import MAX, admit
from sdk.client import Client, langchain_tool, openai_tool
from server import http
from store import init, recover, request, settle, transaction

TOKEN = "test-only-credential-123456789"


@contextmanager
def serve(path):
    with http(path, 0, TOKEN) as srv:
        thread = threading.Thread(target=srv.serve_forever)
        thread.start()
        try:
            yield srv.server_port
        finally:
            srv.shutdown()
            thread.join()


class Runtime(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        self.manifest = json.loads(Path("examples/demo.json").read_text())
        init(self.path, self.manifest)

    def test_race_and_restart(self):
        with ThreadPoolExecutor(12) as pool:
            outcomes = list(
                pool.map(lambda _: request(self.path, 2)["allowed"], range(12))
            )
        self.assertEqual(sum(outcomes), 1)
        self.assertRaises(ValueError, settle, self.path, 3, True)
        settle(self.path, 2, True)
        self.assertRaises(ValueError, settle, self.path, 2, True)
        cmd = [sys.executable, "server.py", "--db", self.path, "admit", "2"]
        self.assertIn("dedup", json.loads(subprocess.check_output(cmd))["blocked"])
        self.assertTrue(request(self.path, 5)["allowed"])
        self.assertEqual(settle(self.path, 5, True)["completed"], 2)
        self.assertIn("workflow", request(self.path, 6)["blocked"])

    def test_failures(self):
        for ticket in (2, 3):
            self.assertTrue(request(self.path, ticket)["allowed"])
            settle(self.path, ticket, False)
        self.assertEqual(request(self.path, 4)["blocked"], ["breaker"])
        recover(self.path)
        self.assertTrue(request(self.path, 4)["allowed"])
        settle(self.path, 4, False)
        self.assertIn("retry", request(self.path, 5)["blocked"])
        with transaction(self.path) as (_, _, s):
            self.assertEqual((s["attempts"], s["personal"], s["completed"]), (3, 25, 0))

    def test_http_and_frameworks(self):
        with serve(self.path) as port:
            with self.assertRaises(HTTPError) as err:
                Client("wrong", port).admit("2")
            self.assertEqual(err.exception.code, 401)
            api = Client(TOKEN, port)
            for bad in [2, "02", str(MAX + 1), False]:
                with self.assertRaises(HTTPError):
                    api.admit(bad)
            with self.assertRaises(HTTPError):
                urlopen(
                    Request(
                        api.url,
                        b'{"ticket":"2","cost":0}',
                        {
                            "Authorization": "Bearer " + TOKEN,
                            "Content-Type": "application/json",
                        },
                    )
                )
            self.assertEqual(api.admit(str(MAX))["blocked"], ["unknown"])
            self.assertEqual(
                langchain_tool(api).invoke({"ticket": "1"})["blocked"], ["firewall"]
            )
            tool = openai_tool(api)
            result = asyncio.run(
                tool.on_invoke_tool(
                    ToolContext(
                        context=None,
                        tool_name="admit",
                        tool_call_id="test",
                        tool_arguments="{}",
                    ),
                    '{"ticket":"2"}',
                )
            )
            self.assertTrue(result["allowed"])

    def test_typescript(self):
        with serve(self.path) as port:
            subprocess.run(
                ["node", "tests/client.cjs", str(port)],
                check=True,
                env=dict(os.environ, TEST_TOKEN=TOKEN),
            )

    def test_mcp(self):
        async def run():
            params = StdioServerParameters(
                command=sys.executable,
                args=["server.py", "--db", str(self.path), "mcp"],
            )
            async with stdio_client(params) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    self.assertEqual(
                        [x.name for x in (await session.list_tools()).tools],
                        ["admit_ticket"],
                    )
                    for expected in [True, False]:
                        result = await session.call_tool(
                            "admit_ticket", {"ticket": "2"}
                        )
                        self.assertEqual(
                            json.loads(result.content[0].text)["allowed"], expected
                        )

        asyncio.run(run())

    def test_simulation(self):
        with transaction(self.path) as (_, policy, state):
            sample = dict(
                state=state, policy=policy, request=self.manifest["requests"][1]
            )
            with serve(None) as port:
                url = f"http://127.0.0.1:{port}/"
                with urlopen(url) as res:
                    self.assertIn(b"Rattle", res.read())
                with urlopen(
                    Request(
                        url + "simulate",
                        json.dumps(sample).encode(),
                        {"Content-Type": "application/json"},
                    )
                ) as res:
                    self.assertTrue(json.load(res)["allowed"])
                self.assertEqual(state["personal"], 100)

    def test_each_gate(self):
        with transaction(self.path) as (_, policy, state):
            good = self.manifest["requests"][1]
            for gate, patch in [
                ("retry", dict(attempts=3)),
                ("breaker", dict(failures=2)),
                ("dedup", dict(last=2)),
                ("secret", dict(category=2)),
                ("sandbox", dict(offset=MAX)),
                ("workflow", dict(stage=2)),
                ("quorum", dict(voter_b=1)),
                ("firewall", dict(label=1)),
                ("quota", dict(cost=151)),
            ]:
                start = state | {k: v for k, v in patch.items() if k in state}
                req = good | {k: v for k, v in patch.items() if k in good}
                ok, after, gates = admit(start, policy, req)
                self.assertFalse(ok)
                self.assertFalse(gates[gate][-1])
                self.assertEqual(after, start)
