"""Use an isolated PostgreSQL instance. The immutable test batches are retained."""

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

DSN = os.environ.get("RATTLE_TEST_DATABASE_URL")
if DSN:
    from team.ledger import connect, execute, initialize
    from team.policy import apply, inspect_deployment, plan


@unittest.skipUnless(DSN, "requires RATTLE_TEST_DATABASE_URL")
class Policy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bundle = Path(tmp.name) / "bundle.json"
        self.manifest = self.bundle.with_name("manifest.json")
        self.manifest.write_bytes(Path("examples/firewall.json").read_bytes())
        self.first = "a" + uuid4().hex
        self.second = "z" + uuid4().hex
        self.spec = {
            "version": 1,
            "workflows": {
                self.first: {"mode": "decision", "manifest": "manifest.json"},
                self.second: {
                    "mode": "worker",
                    "manifest": "manifest.json",
                    "upstream": {
                        "url": "https://example.org/mcp",
                        "token_file": "/private/secret",
                    },
                },
            },
        }
        self.save()

    def save(self):
        self.bundle.write_text(json.dumps(self.spec))

    def test_digest_covers_inputs(self):
        digest = plan(self.bundle)["digest"]
        entry = self.spec["workflows"][self.second]
        entry["upstream"]["url"] = "https://example.org/v2"
        self.save()
        self.assertRaises(ValueError, apply, self.bundle, digest, "invalid DSN")
        digest = plan(self.bundle)["digest"]
        doc = json.loads(self.manifest.read_text())
        doc["routes"]["2"]["arguments"]["title"] = "Changed"
        self.manifest.write_text(json.dumps(doc))
        self.assertRaises(ValueError, apply, self.bundle, digest, "invalid DSN")
        self.assertNotIn("Changed", json.dumps(plan(self.bundle)))

    def test_input_boundaries(self):
        entry = self.spec["workflows"][self.second]
        entry["upstream"]["url"] = "https://user:pass@example.org/mcp"
        self.save()
        self.assertRaises(ValueError, plan, self.bundle)
        entry["upstream"]["url"] = "https://example.org/mcp"
        entry["manifest"] = "../" + self.bundle.parent.name + "/manifest.json"
        entry["extra"] = 1
        self.save()
        self.assertRaises(ValueError, plan, self.bundle)
        del entry["extra"]
        entry["manifest"] = str(Path("examples/firewall.json").resolve())
        self.save()
        self.assertRaises(ValueError, plan, self.bundle)
        entry["manifest"] = "manifest.json"
        self.save()
        self.manifest.write_text('{"a":1,"a":2}')
        self.assertRaises(ValueError, plan, self.bundle)

    def test_racing_apply_and_check(self):
        batch = plan(self.bundle)
        digest = batch["digest"]

        def deploy(_):
            try:
                return apply(self.bundle, digest, DSN)
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(deploy, range(4))).count(batch), 1)
        self.assertTrue(
            execute(DSN, self.first, "agent", "10", "admit", {"ticket": "2"})["allowed"]
        )
        info = inspect_deployment(digest, DSN)
        self.assertEqual(info["workflows"], batch["workflows"])
        self.assertEqual(info["digest"], digest)
        self.assertRaises(ValueError, apply, self.bundle, digest, DSN)
        with connect(DSN) as db:
            row = db.execute(
                "SELECT state,phase FROM rattle_workflow WHERE name=%s", (self.first,)
            ).fetchone()
            self.assertEqual(row["phase"], "pending")
            self.assertEqual(row["state"]["personal"], 75)

    def test_partial_conflict_rolls_back(self):
        initialize(DSN, self.second, json.loads(self.manifest.read_text()))
        self.assertRaises(
            ValueError, apply, self.bundle, plan(self.bundle)["digest"], DSN
        )
        with connect(DSN) as db:
            self.assertIsNone(
                db.execute(
                    "SELECT name FROM rattle_workflow WHERE name=%s", (self.first,)
                ).fetchone()
            )
