import asyncio
import json
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import uvicorn
from config_io import upstream, discover, load
from gateway import setup, dispatch, verify
from examples.upstream import app
from team_ops import poll, metrics, notify


class Integration(unittest.TestCase):
    def test_http(self):
        with socket.socket() as sock, tempfile.TemporaryDirectory() as root:
            sock.bind(("127.0.0.1", 0))
            config = uvicorn.Config(
                app.streamable_http_app(stateless_http=True, json_response=True),
                log_level="error",
            )
            server = uvicorn.Server(config)
            thread = threading.Thread(
                target=server.run, kwargs={"sockets": [sock]}, daemon=True
            )
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(0.05)
                self.assertTrue(server.started)
                cfg = Path(root) / "profile.json"

                def select(url, **extra):
                    cfg.write_text(
                        json.dumps(
                            {"mcpServers": {"x": {"type": "http", "url": url, **extra}}}
                        )
                    )
                    return upstream(cfg, "x")

                for url in [
                    "http://example.org/mcp",
                    "https://user@example.com",
                    "https://example.org?token=a",
                    "https://example.org#x",
                ]:
                    self.assertRaises(ValueError, select, url)
                url = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
                self.assertRaises(ValueError, select, url, token_file="/tmp/unused")
                cmd = select(url)
                self.assertEqual(
                    asyncio.run(discover(cmd))["tools"][0]["name"], "format_report"
                )
                db = Path(root) / "state.db"
                setup(db, load("examples/policy.yaml"), cmd)
                result = asyncio.run(dispatch(db, 2, 10, cmd))
                self.assertEqual(result["content"], ["REPORT / STAGE 1"])
                self.assertEqual(verify(db)["state"]["completed"], 1)
            finally:
                server.should_exit = True
                thread.join(5)

    def test_delivery(self):
        flow = {
            "name": "reports",
            "state": {"pending": "1"},
            "phase": "unknown",
            "totals": {"grant": 1},
            "spent": "25",
            "cursor": 2,
        }
        status = {"role": "auditor", "workflows": [flow]}
        self.assertIn('rattle_unknown{workflow="reports"} 1', metrics(status))

        def get(url, token):
            if url.endswith("/status"):
                return json.dumps(status)
            return json.dumps(
                {
                    "events": [
                        {"kind": "grant", "ticket": "2", "seq": 1},
                        {"kind": "unknown", "ticket": "2", "seq": 2},
                    ]
                    if url.endswith("=0")
                    else [{"kind": "unknown", "ticket": "2", "seq": 2}]
                }
            )

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        send = Mock(side_effect=[RuntimeError(), None])
        args = db, "slack", "https://team.example", "test", send, get
        self.assertRaises(RuntimeError, poll, *args)
        poll(*args)
        poll(*args)
        self.assertEqual(send.call_count, 2)
        self.assertIn("https://team.example/#reports/2", send.call_args.args[1])
        self.assertRaises(
            ValueError, poll, db, "slack", "http://team.example", "test", send, get
        )

    @patch.dict(
        "os.environ",
        {
            "SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/x/y/z",
            "TELEGRAM_CHAT_ID": "1",
            "TELEGRAM_BOT_TOKEN": "1:mock",
        },
    )
    @patch("team_ops.request", side_effect=[b"ok", b'{"ok":true}'])
    def test_mock_channels(self, req):
        notify("slack", "alert")
        notify("telegram", "alert")
        self.assertEqual(req.call_count, 2)
