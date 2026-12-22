import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from gateway import authorize, setup
from shadow import Observer, observe, stream


class TestShadow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "proxy.db"
        self.cmd = [sys.executable, "-c", "raise RuntimeError('private')"]
        setup(self.path, json.loads(Path("examples/firewall.json").read_text()), self.cmd)

    def test_read_only_and_fresh(self):
        before = self.path.read_bytes()
        with patch("gateway.dispatch", side_effect=AssertionError) as dispatch:
            for _ in range(2):
                self.assertEqual(observe(self.path, self.cmd, "2", "10", 1),
                                 {"verdict": "would_allow", "blocked": []})
            self.assertEqual(observe(self.path, self.cmd, "1", "10", 1),
                             {"verdict": "would_deny", "blocked": ["firewall"]})
            self.assertEqual(observe(self.path, self.cmd, "2", "10", 4102444800)["blocked"],
                             ["delegation"])
            dispatch.assert_not_called()
        self.assertEqual(self.path.read_bytes(), before)
        authorize(self.path, 2, 10, 1, self.cmd)
        self.assertIn("breaker", observe(self.path, self.cmd, "2", "10", 1)["blocked"])

    def test_errors_are_not_votes(self):
        for path, cmd, ticket in [
            (self.path, ["wrong"], "2"),
            (self.path, self.cmd, "999"),
            (self.path.with_name("missing"), self.cmd, "2"),
        ]:
            self.assertEqual(observe(path, cmd, ticket, "10", 1), {"verdict": "unavailable"})
        self.assertFalse(self.path.with_name("missing").exists())

    def test_stream(self):
        source = io.BytesIO(
            b'{"ticket":"1","ticket":"2","caller":"10"}\n'
            b'{"ticket":"2","caller":"10","extra":"private"}\n'
            b'{"ticket":true,"caller":"10"}\n'
            b'\xff\n' + b'x' * 3000 + b'\n'
            b'{"ticket":"1","caller":"10"}\n{"ticket":"2","caller":"10"}'
        )
        output = io.StringIO()
        counts = stream(source, output, self.path, self.cmd)
        self.assertEqual(counts, {"invalid": 5, "would_deny": 1, "would_allow": 1})
        self.assertEqual(len(output.getvalue().splitlines()), 7)
        self.assertNotIn("private", output.getvalue())

    def test_slow_broken_sink_and_queue_limit(self):
        entered, release = Event(), Event()
        reports = []

        def sink(report):
            reports.append(report)
            if len(reports) == 1:
                entered.set()
                release.wait(5)
                raise RuntimeError("sink down")

        worker = Observer(self.path, self.cmd, sink, capacity=1)
        try:
            self.assertFalse(worker.submit("02", "10"))
            self.assertTrue(worker.submit("2", "10"))
            self.assertTrue(entered.wait(5))
            self.assertTrue(worker.submit("1", "10"))
            self.assertFalse(worker.submit("2", "10"))
        finally:
            release.set()
            worker.close()
        self.assertEqual([r["verdict"] for r in reports], ["would_allow", "would_deny"])
        self.assertEqual(worker.counts(), {"invalid": 1, "dropped": 1, "would_allow": 1,
                                           "would_deny": 1, "report_errors": 1})
        self.assertRaises(RuntimeError, worker.submit, "1", "10")
        self.assertRaises(ValueError, Observer, self.path, self.cmd, sink, 0)
