"""Integration with an isolated PostgreSQL database and two ASGI instances."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

DSN = os.environ.get("RATTLE_TEST_DATABASE_URL")
if DSN:
    from starlette.testclient import TestClient

    from config_io import load
    from team.ledger import connect, initialize
    from team.service import create_app

IDS = [
    {"role": role, "caller": str(i), "token": str(i) * 20}
    for i, role in enumerate(("agent", "operator", "auditor", "agent"), 10)
]


def auth(n):
    return {"Authorization": "Bearer " + IDS[n]["token"]}


@unittest.skipUnless(DSN, "requires RATTLE_TEST_DATABASE_URL")
class Team(unittest.TestCase):
    def setUp(self):
        self.name = "demo" + uuid4().hex
        self.base = "/v1/" + self.name + "/"
        initialize(DSN, self.name, load("examples/firewall.json"))
        self.app = TestClient(create_app(DSN, IDS))
        self.peer = TestClient(create_app(DSN, IDS))
        self.addCleanup(self.app.close)
        self.addCleanup(self.peer.close)

    def workflow(self, role=1):
        info = self.peer.get("/v1/status", headers=auth(role)).json()
        return next(w for w in info["workflows"] if w["name"] == self.name)

    def post(self, action, ticket="2", role=0, **extra):
        return self.app.post(
            self.base + action, json={"ticket": ticket, **extra}, headers=auth(role)
        )

    def test_control(self):
        for role in (0, 2):
            for action in ("pause", "resume"):
                self.assertEqual(
                    self.post(action, "0", role, cursor=0).status_code, 403
                )
        self.assertEqual(self.post("pause", "2", 1, cursor=0).status_code, 400)
        self.assertEqual(self.post("pause", "0", 1, cursor=0).status_code, 200)
        self.assertTrue(self.workflow(2)["paused"])
        self.assertEqual(self.post("approve", "5", 1, cursor=1).status_code, 409)
        self.assertFalse(self.post("dry-run").json()["would_allow"])
        other = self.peer.post(
            self.base + "admit", headers=auth(0), json={"ticket": "2"}
        )
        self.assertEqual(other.json()["blocked"], ["paused"])
        self.assertEqual(self.workflow()["spent"], "0")
        self.assertEqual(self.post("resume", "0", 1, cursor=1).status_code, 409)
        self.assertEqual(self.post("resume", "0", 1, cursor=2).status_code, 200)
        self.assertTrue(self.post("admit").json()["allowed"])
        self.assertEqual(self.post("pause", "0", 1, cursor=4).status_code, 200)
        self.assertEqual(self.post("unknown").json()["phase"], "unknown")
        self.assertEqual(self.post("success", role=1, cursor=6).status_code, 200)
        w = self.workflow()
        self.assertTrue(w["paused"])
        self.assertEqual(w["spent"], "25")
        self.assertEqual(w["phase"], "idle")
        self.assertEqual(w["totals"]["pause"], 2)

    def test_auth(self):
        self.assertEqual(self.app.get("/healthz").status_code, 200)
        self.assertEqual(self.app.get("/v1/status").status_code, 401)
        self.assertEqual(self.app.get("/metrics", headers=auth(0)).status_code, 403)
        self.assertEqual(
            self.app.get("/v1/status", headers=auth(0)).json()["workflows"], []
        )
        self.assertNotIn("arguments", self.workflow(2)["tickets"][0])
        self.assertIn("arguments_json", self.workflow()["tickets"][0])
        with self.assertRaises(ValueError):
            create_app(DSN, IDS + [IDS[0]])
        for i in [1, 2, 3]:
            self.assertEqual(self.post("admit", role=i).status_code, 403)
        for i in [0, 2]:
            self.assertEqual(self.post("approve", role=i, cursor=0).status_code, 403)
        self.assertEqual(self.post("admit", caller="10").status_code, 400)
        self.assertEqual(self.post("admit", 2).status_code, 400)
        self.assertEqual(self.workflow()["cursor"], 0)

    def test_concurrent_retry(self):
        def send(i):
            client = self.app if i % 2 else self.peer
            return client.post(
                self.base + "admit", headers=auth(0), json={"ticket": "2"}
            ).json()

        with ThreadPoolExecutor(max_workers=8) as pool:
            deliveries = list(pool.map(send, range(12)))
        self.assertEqual(sum(r["allowed"] for r in deliveries), 1)
        self.assertEqual(sum("tool" in r for r in deliveries), 1)
        w = self.workflow()
        self.assertEqual(w["spent"], "25")
        self.assertEqual(w["totals"], {"grant": 1, "deny": 11})
        self.assertEqual(w["phase"], "pending")
        events = self.app.get(self.base + "events?after=7", headers=auth(2)).json()[
            "events"
        ]
        self.assertEqual([e["seq"] for e in events], list(range(8, 13)))

    def test_unknown_and_approval(self):
        dry = self.post("dry-run").json()
        self.assertTrue(dry["would_allow"])
        self.assertFalse(dry["allowed"])
        self.assertEqual(self.workflow()["cursor"], 0)
        self.assertTrue(self.post("admit").json()["allowed"])
        self.assertEqual(self.post("unknown").json()["phase"], "unknown")
        self.assertFalse(self.post("admit", "3").json()["allowed"])
        self.assertEqual(self.workflow()["phase"], "unknown")
        self.assertEqual(self.post("success", role=1, cursor=1).status_code, 409)
        self.assertEqual(self.post("failure", "3", 1, cursor=3).status_code, 409)
        self.assertEqual(self.post("success", role=1, cursor=3).json()["phase"], "idle")
        self.assertIn("escalation", self.post("admit", "5").json()["blocked"])
        self.assertEqual(self.post("approve", "5", 1, cursor=5).status_code, 200)
        self.assertIn("escalation", self.post("dry-run", "6").json()["blocked"])
        self.assertEqual(self.post("approve", "5", 1, cursor=6).status_code, 409)
        grant = self.post("admit", "5").json()
        self.assertNotIn("cursor", grant)
        self.assertTrue(grant["allowed"])
        self.assertEqual(self.workflow()["state"]["completed"], "1")

    def test_atomic_rollback(self):
        with connect(DSN) as db:
            db.execute(
                "UPDATE rattle_workflow SET cursor=3 WHERE name=%s", (self.name,)
            )
        self.assertEqual(self.post("admit").status_code, 503)
        self.assertEqual(self.workflow()["spent"], "0")
        self.assertEqual(self.workflow()["events"], [])

    def test_receipt_recovery_and_retry_limit(self):
        for start, ticket in [(0, "2"), (2, "3")]:
            self.assertTrue(self.post("admit", ticket).json()["allowed"])
            self.assertEqual(
                self.post("recover", "0", 1, cursor=start + 1).status_code, 409
            )
            self.assertEqual(
                self.post("failure", ticket, 1, cursor=start + 1).status_code, 200
            )
        self.assertIn("breaker", self.post("admit", "4").json()["blocked"])
        self.assertEqual(self.post("recover", "0", 1, cursor=5).status_code, 200)
        self.assertTrue(self.post("admit", "4").json()["allowed"])
        flow = self.workflow()
        self.assertEqual(flow["state"]["attempts"], "3")
        self.assertEqual(flow["spent"], "75")
        self.assertEqual(flow["state"]["completed"], "0")
        self.assertEqual(flow["state"]["failures"], "0")


@unittest.skipUnless(DSN, "requires RATTLE_TEST_DATABASE_URL")
class Upgrade(unittest.TestCase):
    def test_existing_rows(self):
        from pathlib import Path

        with connect(DSN) as db:
            db.autocommit = True
            db.execute("CREATE TEMP TABLE rattle_workflow (name text PRIMARY KEY)")
            db.execute(
                "CREATE TEMP TABLE rattle_event (kind text CHECK (kind IN ('grant','deny')))"
            )
            db.execute("INSERT INTO rattle_workflow VALUES ('existing')")
            db.execute("INSERT INTO rattle_event VALUES ('grant')")
            db.execute(Path("team/upgrade-pause.sql").read_text())
            self.assertFalse(
                db.execute("SELECT paused FROM rattle_workflow").fetchone()["paused"]
            )
            db.execute("INSERT INTO rattle_event VALUES ('pause'), ('resume')")
            self.assertEqual(
                db.execute("SELECT count(*) AS n FROM rattle_event").fetchone()["n"], 3
            )
