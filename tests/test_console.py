import asyncio
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import urlopen, Request
from urllib.error import HTTPError
import sys
import yaml
from config_io import load, upstream, discover
from gateway import authorize, setup, operator
from dashboard import dashboard, snapshot


class Console(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "test.db"
        self.argv = [sys.executable, str(Path("examples/upstream.py").resolve())]
        setup(self.db, load("examples/policy.yaml"), self.argv)

    def test_strict_files(self):
        for suffix, content in [
            ("yaml", "risk: 1\nrisk: 9"),
            ("yaml", "x: &foo [1]\ny: *foo"),
            ("yaml", "!unknown x"),
            ("yaml", "x: 2000-01-01"),
            ("json", '{"risk":2,"risk":0}'),
        ]:
            p = self.root / ("bad." + suffix)
            p.write_text(content)
            with self.assertRaises((ValueError, yaml.YAMLError)):
                load(p)

    def test_profiles(self):
        p = self.root / "config.toml"
        p.write_text(
            "[mcp_servers.tool]\ncommand="
            + json.dumps(self.argv[0])
            + "\nargs="
            + json.dumps(self.argv[1:])
        )
        self.assertEqual(upstream(p, "tool"), self.argv)
        p = self.root / "config.json"
        entry = dict(command=self.argv[0], args=self.argv[1:])
        p.write_text(json.dumps({"mcpServers": {"tool": entry}}))
        self.assertEqual(
            asyncio.run(discover(upstream(p, "tool")))["tools"][0]["name"],
            "format_report",
        )
        for change in [dict(env={"A": "demo"}), dict(enabled=False), dict(type="http")]:
            p.write_text(json.dumps({"mcpServers": {"tool": entry | change}}))
            self.assertRaises(ValueError, upstream, p, "tool")

    def test_pending_receipt_beyond_log_window(self):
        self.assertIsNone(snapshot(self.db)["pending"])
        authorize(self.db, 2, 10, 100, self.argv)
        for i in range(101):
            authorize(self.db, 2, 10, 101 + i, self.argv)
        view = snapshot(self.db)
        self.assertEqual(len(view["events"]), 100)
        self.assertEqual(view["pending"], dict(ticket="2", caller="10", seq="1"))
        self.assertNotIn("format_report", json.dumps(view))
        operator(self.db, "success", 2)
        self.assertIsNone(snapshot(self.db)["pending"])

    def test_dashboard(self):
        authorize(self.db, 2, 11, 100, self.argv)
        view = snapshot(self.db)
        self.assertEqual(view["events"][0]["blocked"], ["multiagent"])
        self.assertNotIn("format_report", json.dumps(view))
        with dashboard(self.db, 0, "local-test") as srv:
            th = threading.Thread(target=srv.serve_forever)
            th.start()
            try:
                url = f"http://127.0.0.1:{srv.server_port}/events"
                for headers, status in [({}, 401), ({"Host": "wrong"}, 403)]:
                    with self.assertRaises(HTTPError) as err:
                        urlopen(Request(url, headers=headers))
                    self.assertEqual(err.exception.code, status)
                with urlopen(
                    Request(url, headers={"Authorization": "Bearer local-test"})
                ) as r:
                    self.assertEqual(json.load(r), view)
            finally:
                srv.shutdown()
                th.join()
