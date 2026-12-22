import json
import tempfile
import unittest
from pathlib import Path

from tests.soak24 import run


class SoakTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "soak.jsonl"
        self.now = 0
        self.duration = 600
        self.ok = True

    def batch(self, prefix):
        self.now += self.duration
        return dict(burst=dict(calls=10000), mixed=dict(grants=240),
                    reference_targets={"p95": dict(value=123, met=self.ok)})

    def simulate(self, smoke=False, probe=lambda: 1):
        run(self.path, self.batch, probe, smoke, lambda: self.now)

    def last(self):
        return json.loads(self.path.read_text().splitlines()[-1])

    def test_day(self):
        self.simulate()
        self.assertEqual(self.last()["event"], "passed")
        self.assertEqual(self.last()["elapsed"], 86400)
        self.assertEqual(self.last()["admissions"], 1440000)

    def test_smoke_is_never_day_or_resumable(self):
        self.simulate(True)
        self.assertEqual(self.last()["event"], "smoke_complete")
        with self.assertRaises(FileExistsError):
            self.simulate()

    def test_restart(self):
        with self.assertRaisesRegex(RuntimeError, "database restarted"):
            self.simulate(probe=iter([1, 2]).__next__)
        self.assertEqual(self.last()["event"], "failed")

    def test_slow_batch(self):
        self.duration = 601
        with self.assertRaisesRegex(RuntimeError, "deadline"):
            self.simulate()
        self.assertEqual(self.last()["event"], "failed")

    def test_missed_target(self):
        self.ok = False
        with self.assertRaisesRegex(RuntimeError, "target"):
            self.simulate()
        self.assertEqual(self.last()["batches"], 1)
        self.assertEqual(self.last()["event"], "failed")
