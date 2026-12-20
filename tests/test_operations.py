"""Revoke synthetic identities across two replicas and deliver to a loopback sink."""

import json
import secrets
import sqlite3
import threading
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError
from uuid import uuid4

from tests.test_team import DSN

if DSN:
    from starlette.testclient import TestClient

    from config_io import load
    from team.ledger import initialize
    from team.service import create_app
    from team_ops import poll, request


@unittest.skipUnless(DSN, "requires disposable PostgreSQL")
class Operations(unittest.TestCase):
    def test_rotate_and_notify(self):
        name = "ops" + uuid4().hex
        manifest = load("examples/firewall.json")
        marker = secrets.token_hex(18)
        manifest["routes"]["2"]["arguments"]["title"] = marker
        initialize(DSN, name, manifest)
        base = "https://sandbox.invalid"

        def identities():
            return [
                dict(role=role, caller=str(i), token=secrets.token_urlsafe(32))
                for i, role in enumerate(("agent", "operator", "auditor"), 10)
            ]

        old, fresh = identities(), identities()

        def auth(identity):
            return {"Authorization": "Bearer " + identity["token"]}

        def replica(ids):
            client = TestClient(create_app(DSN, ids))
            self.addCleanup(client.close)
            return client

        first, second = replica(old), replica(old)

        def action(client, verb, identity, ticket="2", **kwargs):
            return client.post(
                f"/v1/{name}/{verb}",
                json=dict(ticket=ticket, **kwargs),
                headers=auth(identity),
            )

        self.assertTrue(action(first, "admit", old[0]).json()["allowed"])
        self.assertEqual(action(second, "unknown", old[0]).json()["phase"], "unknown")
        # A stale replica still accepts the old token until replaced.
        first = replica(fresh)
        self.assertEqual(first.get("/v1/status", headers=auth(old[1])).status_code, 401)
        self.assertEqual(
            second.get("/v1/status", headers=auth(old[1])).status_code, 200
        )
        second = replica(fresh)
        for client in (first, second):
            for who in old:
                self.assertEqual(
                    client.get("/v1/status", headers=auth(who)).status_code, 401
                )
            self.assertEqual(
                action(client, "pause", old[1], "0", cursor=2).status_code, 401
            )
            self.assertEqual(action(client, "admit", old[0]).status_code, 401)
        self.assertEqual(
            action(first, "pause", fresh[1], "0", cursor=2).status_code, 200
        )
        self.assertEqual(
            action(second, "resume", fresh[1], "0", cursor=3).status_code, 200
        )
        received = []

        class Inbox(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                received.append(
                    json.loads(self.rfile.read(int(self.headers["content-length"])))
                )
                self.send_response(503 if len(received) == 1 else 200)
                self.end_headers()

        def fetch(url, token):
            self.assertEqual(token, fresh[2]["token"])
            response = second.get(url.removeprefix(base), headers=auth(fresh[2]))
            response.raise_for_status()
            if url.endswith("/status"):
                snapshot = response.json()
                snapshot["workflows"] = [
                    w for w in snapshot["workflows"] if w["name"] == name
                ]
                self.assertNotIn(marker, json.dumps(snapshot))
                return json.dumps(snapshot)
            return response.content

        with (
            HTTPServer(("127.0.0.1", 0), Inbox) as sink,
            closing(sqlite3.connect(":memory:")) as db,
        ):

            def send(channel, text):
                request(f"http://127.0.0.1:{sink.server_port}", {"text": text})

            thread = threading.Thread(target=sink.serve_forever, daemon=True)
            thread.start()
            try:
                args = (db, "fixture", base, fresh[2]["token"], send, fetch)
                with self.assertRaises(HTTPError) as error:
                    poll(*args)
                self.assertEqual(error.exception.code, 503)
                poll(*args)
                poll(*args)
            finally:
                sink.shutdown()
                thread.join(5)
        self.assertEqual(len(received), 4)
        self.assertEqual(received[0], received[1])
        for item, kind in zip(
            received[1:], ("unknown", "pause", "resume"), strict=True
        ):
            self.assertIn(f"· {kind}.", item["text"])
        for secret in [marker] + [i["token"] for i in old + fresh]:
            self.assertNotIn(secret, json.dumps(received))
