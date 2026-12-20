"""Cross-check PostgreSQL admissions with the warehouse's independent HTTP receipts."""

import socket
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from tests.test_team import DSN, IDS

if DSN:
    from config_io import load
    from team.ledger import Conflict, execute, initialize, status
    from team.receipts import reconcile
    from team.worker import dispatch
    from tests.pilot import provider


@unittest.skipUnless(DSN, "requires RATTLE_TEST_DATABASE_URL")
class WarehouseReceipts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.name = "warehouse" + uuid4().hex
        self.key = uuid4().hex
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sock = self.enterContext(socket.socket())
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.manifest = load("examples/policy.yaml")
        self.manifest["routes"]["2"].update(
            tool="reserve",
            arguments={"key": self.key, "quantity": 3},
            receipt={"lookup": "lookup", "status": "reserved"},
        )

    def start(self, fault):
        return provider(self.root, fault, self.sock)

    async def send(self):
        return await dispatch(DSN, IDS, IDS[0]["token"], self.name, "2")

    def snapshot(self):
        return next(
            w
            for w in status(DSN, "auditor", "12")["workflows"]
            if w["name"] == self.name
        )

    def verify(self, *, saved, settled, denials):
        w = self.snapshot()
        self.assertEqual(w["phase"], "idle" if settled else "unknown")
        self.assertEqual(w["spent"], "25")
        self.assertEqual(w["state"]["completed"], str(int(settled)))
        self.assertEqual(w["state"]["pending"], str(int(not settled)))
        self.assertEqual(w["totals"]["grant"], 1)
        self.assertEqual(w["totals"].get("success", 0), int(settled))
        self.assertEqual(w["totals"].get("deny", 0), denials)
        with closing(sqlite3.connect(self.root / "warehouse.db")) as db:
            self.assertEqual(
                db.execute("SELECT id, quantity FROM bookings").fetchall(),
                [(self.key, 3)] if saved else [],
            )
            self.assertEqual(
                db.execute("SELECT id FROM attempts").fetchall(),
                [(self.key,)] if saved else [],
            )

    async def test_complete(self):
        with self.start("none") as (cmd, _):
            initialize(DSN, self.name, self.manifest, cmd)
            self.assertEqual((await self.send())["kind"], "success")
            self.assertEqual((await self.send())["kind"], "deny")
            self.verify(saved=True, settled=True, denials=1)

    async def interrupt(self, fault):
        with self.start(fault) as (cmd, proc):
            initialize(DSN, self.name, self.manifest, cmd)
            self.assertEqual((await self.send())["kind"], "unknown")
            self.assertEqual(proc.wait(5), 71 if fault == "before" else 72)
        self.verify(saved=fault == "after", settled=False, denials=0)
        with self.assertRaises(Conflict):
            execute(
                DSN,
                self.name,
                "operator",
                "11",
                "success",
                {"ticket": "2", "cursor": 2},
            )
        self.assertEqual(self.snapshot()["cursor"], 2)
        self.assertEqual((await self.send())["kind"], "deny")
        self.assertEqual(self.snapshot()["cursor"], 3)

    async def test_missing_receipt(self):
        await self.interrupt("before")
        with self.start("none"):
            with self.assertRaises(Conflict):
                await reconcile(DSN, self.name, "11", "2", 3)
            self.assertEqual((await self.send())["kind"], "deny")
            self.verify(saved=False, settled=False, denials=2)

    async def test_operator_recovery(self):
        await self.interrupt("after")
        with self.start("none"):
            with self.assertRaises(Conflict):
                await reconcile(DSN, self.name, "11", "2", 2)
            result = await reconcile(DSN, self.name, "11", "2", 3)
            self.assertEqual(result["kind"], "success")
            self.assertEqual((await self.send())["kind"], "deny")
            self.verify(saved=True, settled=True, denials=2)

    async def test_mismatched_quantity(self):
        await self.interrupt("after")
        # Simulate a provider returning the right key with the wrong payload.
        with closing(sqlite3.connect(self.root / "warehouse.db")) as db, db:
            db.execute("UPDATE bookings SET quantity=7 WHERE id=?", (self.key,))
        with self.start("none"):
            with self.assertRaises(Conflict):
                await reconcile(DSN, self.name, "11", "2", 3)
            self.assertEqual((await self.send())["kind"], "deny")
            w = self.snapshot()
            self.assertEqual(
                (w["phase"], w["cursor"], w["spent"]), ("unknown", 4, "25")
            )
            self.assertNotIn("success", w["totals"])

    async def test_unconfirmed_tool_success(self):
        # The provider accepts the reservation but cannot attest delivery.
        self.manifest["routes"]["2"]["receipt"]["status"] = "delivered"
        with self.start("none") as (cmd, _):
            initialize(DSN, self.name, self.manifest, cmd)
            self.assertEqual((await self.send())["kind"], "unknown")
            with self.assertRaises(Conflict):
                await reconcile(DSN, self.name, "11", "2", 2)
            self.assertEqual((await self.send())["kind"], "deny")
            self.verify(saved=True, settled=False, denials=1)
