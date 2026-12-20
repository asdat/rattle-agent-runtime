"""Local-only HTTP and MCP adapters. Administrative commands stay off both transports."""

import argparse
import hmac
import json
import os
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine import MAX, admit
from store import init, recover, request, settle, transaction

ROOT = Path(__file__).resolve().parent


def parse_ticket(value):
    if (
        type(value) is not str
        or not re.fullmatch("[1-9][0-9]{0,19}", value)
        or int(value) > MAX
    ):
        raise ValueError("expected a positive decimal ticket")
    return int(value)


def mcp_server(path):
    from mcp.server.mcpserver import MCPServer

    app = MCPServer("Rattle Agent Runtime")

    @app.tool()
    def admit_ticket(ticket: str) -> dict:
        """Consume one authorized ticket. Only a fresh allowed response permits dispatch."""
        return request(path, parse_ticket(ticket))

    app.run(transport="stdio")


def simulate(obj):
    from engine import POLICY, REQUEST, STATE
    from store import validate

    for name, fields in [("request", REQUEST), ("policy", POLICY), ("state", STATE)]:
        validate(obj[name], fields)
    ok, updated, gates = admit(obj["state"], obj["policy"], obj["request"])
    return dict(
        allowed=bool(ok),
        after=updated,
        gates={k: bool(v[-1]) for k, v in gates.items()},
    )


def http(path, port, token=None):
    demo = path is None
    if not demo and (not token or len(token) < 24 or not token.isascii()):
        raise ValueError("set RATTLE_TOKEN to a long random ASCII token")

    class Handler(BaseHTTPRequestHandler):
        def send(self, status, data, mime="application/json"):
            raw = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if demo and self.path == "/":
                return self.send(
                    200,
                    (ROOT / "web/index.html").read_bytes(),
                    "text/html; charset=utf-8",
                )
            self.send(404, {})

        def do_POST(self):
            if self.path != ("/simulate" if demo else "/v1/admit"):
                return self.send(404, {})
            if not demo and not hmac.compare_digest(
                self.headers.get("Authorization", "").encode(),
                ("Bearer " + token).encode(),
            ):
                return self.send(401, {})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if (
                    not 0 < size <= 8192
                    or self.headers.get_content_type() != "application/json"
                ):
                    return self.send(400, {})
                obj = json.loads(self.rfile.read(size))
                if demo:
                    result = simulate(obj)
                else:
                    if type(obj) is not dict or set(obj) != {"ticket"}:
                        raise ValueError()
                    result = request(path, parse_ticket(obj["ticket"]))
            except (TypeError, KeyError, ValueError, RecursionError):
                return self.send(400, {"error": "invalid request"})
            except sqlite3.Error:
                return self.send(503, {"error": "storage unavailable"})
            self.send(200, result)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", default="local/workflow.db")
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("init").add_argument("manifest", type=Path)
    sub.add_parser("admit").add_argument("ticket", type=parse_ticket)
    outcome = sub.add_parser("finish")
    outcome.add_argument("ticket", type=parse_ticket)
    outcome.add_argument("result", choices=["success", "failure"])
    for name in ["recover", "status", "mcp"]:
        sub.add_parser(name)
    for name, port in [("demo", 8788), ("serve", 8787)]:
        sub.add_parser(name).add_argument("--port", type=int, default=port)
    args = cli.parse_args()
    db = args.db
    match args.command:
        case "init":
            init(db, json.loads(args.manifest.read_text()))
        case "finish":
            print(json.dumps(settle(db, args.ticket, args.result == "success")))
        case "recover":
            print(json.dumps(recover(db)))
        case "status":
            with transaction(db) as (_, _, state):
                print(json.dumps(state))
        case "admit":
            print(json.dumps(request(db, args.ticket)))
        case "mcp":
            mcp_server(db)
        case "serve" | "demo":
            with http(
                None if args.command == "demo" else db,
                args.port,
                os.getenv("RATTLE_TOKEN"),
            ) as srv:
                print(f"Listening on http://127.0.0.1:{srv.server_port}", flush=True)
                srv.serve_forever()
