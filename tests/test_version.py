import json
import tempfile
import unittest
from pathlib import Path

from team.version import check, compare, inventory


class Release(unittest.TestCase):
    def test_inventory(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "build").mkdir()
            (root / "web").mkdir()
            (root / "build/rules").write_bytes(b"fixture")
            (root / "web/team.html").write_bytes(b"fixture")
            (root / "release.json").write_text(
                json.dumps({"revision": "a" * 40, "files": inventory(root)})
            )
            check(root, "a" * 40)
            with self.assertRaises(ValueError):
                check(root, "b" * 40)
            (root / "web/index.html").write_text("extra")
            with self.assertRaises(ValueError):
                check(root, "a" * 40)
            (root / "web/index.html").unlink()
            (root / "build/rules").write_bytes(b"other")
            with self.assertRaises(ValueError):
                check(root, "a" * 40)

    def test_roster(self):
        roster = {
            "a": "api",
            "b": "api",
            "c": "operator",
            "d": "approvals",
            "e": "worker",
        }
        rows = [
            {"instance": k, "role": v, "revision": "a" * 40, "fingerprint": "f" * 64}
            for k, v in roster.items()
        ]
        compare("a" * 40, roster, rows)
        for bad in [
            rows[1:],
            rows + rows[:1],
            *[
                [{**rows[0], k: v}, *rows[1:]]
                for k, v in [
                    ("revision", "b" * 40),
                    ("role", "worker"),
                    ("instance", "x"),
                    ("fingerprint", "e" * 64),
                ]
            ],
        ]:
            with self.assertRaises(ValueError):
                compare("a" * 40, roster, bad)
