import hashlib
import hmac
import time
import unittest
from uuid import uuid4

from tests.test_team import DSN, IDS

if DSN:
    from starlette.testclient import TestClient

    from config_io import load
    from team.approvals import create_app
    from team.ledger import execute, initialize


@unittest.skipUnless(DSN, "requires PostgreSQL")
class Chat(unittest.TestCase):
    def setUp(self):
        self.name = "flow" + uuid4().hex
        initialize(DSN, self.name, load("examples/firewall.json"))
        self.key = "a" * 32
        bindings = [
            dict(
                channel=c,
                workspace="W1" if c == "slack" else "",
                room="123",
                user="77",
                operator="11",
            )
            for c in ["slack", "telegram"]
        ]
        self.client = TestClient(
            create_app(DSN, IDS, bindings, dict(slack=self.key, telegram=self.key))
        )
        self.addCleanup(self.client.close)
        execute(DSN, self.name, "agent", "10", "admit", {"ticket": "2"})
        execute(
            DSN, self.name, "operator", "11", "success", {"ticket": "2", "cursor": 1}
        )
        r = execute(DSN, self.name, "agent", "10", "admit", {"ticket": "5"})
        self.assertIn("escalation", r["blocked"])
        self.assertNotIn("cursor", r)

    def test_slack(self):
        stamp = str(int(time.time()))
        raw = f"team_id=W1&channel_id=123&user_id=77&command=/rattle-approve&text={self.name}+5+3".encode()
        sig = hmac.new(
            self.key.encode(), b"v0:" + stamp.encode() + b":" + raw, hashlib.sha256
        ).hexdigest()

        def send(body):
            return self.client.post(
                "/approvals/slack",
                content=body,
                headers={
                    "X-Slack-Signature": "v0=" + sig,
                    "X-Slack-Request-Timestamp": stamp,
                },
            )

        self.assertEqual(send(raw + b"x").status_code, 403)
        self.assertIn("Approval recorded", send(raw).json()["text"])
        self.assertIn("No change", send(raw).json()["text"])

    def test_telegram(self):
        def send(who=77, ticket=5, age=0):
            msg = {
                "from": {"id": who, "is_bot": False},
                "chat": {"id": 123},
                "date": int(time.time()) - age,
                "text": f"/rattle_approve {self.name} {ticket} 3",
            }
            return self.client.post(
                "/approvals/telegram",
                json={"message": msg},
                headers={"X-Telegram-Bot-Api-Secret-Token": self.key},
            )

        self.assertEqual(send(78).status_code, 403)
        self.assertEqual(send(age=400).status_code, 403)
        self.assertIn("No change", send(ticket=6).json()["text"])
        self.assertIn("Approval recorded", send().json()["text"])
        self.assertIn("No change", send().json()["text"])
