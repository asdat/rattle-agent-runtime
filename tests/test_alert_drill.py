import os
import unittest
from unittest.mock import patch

from team.alert_drill import run


class Drill(unittest.TestCase):
    @patch.dict(
        os.environ,
        {"SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/production"},
        clear=True,
    )
    @patch("team_ops.request")
    def test_preview_and_no_fallback(self, post):
        self.assertEqual(run("slack")["mode"], "preview")
        for channel in ("slack", "telegram"):
            with self.assertRaises(ValueError):
                run(channel, True)
        post.assert_not_called()

    @patch.dict(
        os.environ,
        {
            "RATTLE_SANDBOX_SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/fixture",
            "RATTLE_SANDBOX_TELEGRAM_BOT_TOKEN": "1:mock",
            "RATTLE_SANDBOX_TELEGRAM_CHAT_ID": "123",
        },
        clear=True,
    )
    @patch("team_ops.request", side_effect=[b"ok", b'{"ok":true}', TimeoutError])
    def test_acceptance_and_timeout(self, post):
        for channel in ("slack", "telegram"):
            result = run(channel, True)
            self.assertFalse(result["human_confirmed"])
            self.assertIn(result["reference"], post.call_args.args[1]["text"])
        self.assertEqual(post.call_args.args[1]["chat_id"], "123")
        with self.assertRaises(TimeoutError):
            run("slack", True)
        self.assertEqual(post.call_count, 3)
        self.assertNotIn("TELEGRAM_BOT_TOKEN", os.environ)

    @patch.dict(
        os.environ,
        {
            "TELEGRAM_CHAT_ID": "production",
            "TELEGRAM_BOT_TOKEN": "9:production",
            "RATTLE_SANDBOX_TELEGRAM_BOT_TOKEN": "1:mock",
        },
        clear=True,
    )
    @patch("team_ops.request")
    def test_telegram_requires_sandbox_and_never_retries(self, post):
        with self.assertRaises(ValueError):
            run("telegram", True)
        post.assert_not_called()
        os.environ["RATTLE_SANDBOX_TELEGRAM_CHAT_ID"] = "-123"
        for error in (b'{"ok":false}', b'{}', b'not-json', TimeoutError()):
            post.reset_mock()
            post.side_effect = [error]
            with self.assertRaises((ValueError, TimeoutError)):
                run("telegram", True)
            post.assert_called_once()
            url, body = post.call_args.args
            self.assertEqual(url, "https://api.telegram.org/bot1:mock/sendMessage")
            self.assertEqual(body["chat_id"], "-123")
            self.assertNotIn("mock", body["text"])
