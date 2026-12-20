"""Read-only loopback view of decisions. No upstream arguments or command lines."""

import json
import hmac
import sqlite3
import secrets
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def snapshot(path):
    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("BEGIN")
        cursor = db.execute("SELECT cursor FROM proxy").fetchone()[0]
        state = json.loads(db.execute("SELECT state FROM workflow").fetchone()[0])
        rows = db.execute(
            "SELECT seq,kind,ticket,detail FROM events ORDER BY seq DESC LIMIT 100"
        )
        events = []
        for seq, kind, ticket, detail in rows:
            info = json.loads(detail)
            events.append(
                dict(
                    seq=str(seq),
                    kind=kind,
                    ticket=ticket,
                    caller=str(info.get("caller", "—")),
                    time=info.get("tick"),
                    blocked=info.get("blocked", []),
                )
            )
        # The grant can be older than the visible event window.
        pending = None
        if state["pending"]:
            ticket = str(state["last"])
            grant = db.execute(
                "SELECT seq,detail FROM events WHERE kind='grant' AND ticket=? "
                "ORDER BY seq DESC LIMIT 1",
                (ticket,),
            ).fetchone()
            if grant is None:
                raise ValueError("unmatched pending ticket")
            seq, detail = grant
            info = json.loads(detail)
            pending = dict(ticket=ticket, seq=str(seq), caller=str(info["caller"]))
        totals = dict(db.execute("SELECT kind,count(*) FROM events GROUP BY kind"))
    return dict(
        pending=pending,
        cursor=str(cursor),
        state={k: str(v) for k, v in state.items()},
        events=events,
        totals=totals,
    )


def dashboard(path, port, token):
    page = Path(__file__).with_name("web").joinpath("dashboard.html").read_bytes()

    class ReadOnly(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                return self.send_error(403)
            if self.path == "/":
                data, mime = page, "text/html; charset=utf-8"
            elif self.path == "/events":
                if not hmac.compare_digest(
                    self.headers.get("Authorization", "").encode(),
                    ("Bearer " + token).encode(),
                ):
                    return self.send_error(401)
                data, mime = json.dumps(snapshot(path)).encode(), "application/json"
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
            )
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return ThreadingHTTPServer(("127.0.0.1", port), ReadOnly)


def run(path, port):
    snapshot(path)
    token = secrets.token_urlsafe(32)
    with dashboard(path, port, token) as server:
        print(f"http://127.0.0.1:{server.server_port}/#{token}", flush=True)
        server.serve_forever()
