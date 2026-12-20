"""Real Gemini CLI against a local scripted model endpoint and fresh demo database."""

import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import gateway
from examples.connect import ROOT, generate


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["content-length"])))
        names = [
            d["name"]
            for t in data.get("tools", [])
            for d in t.get("functionDeclarations", [])
        ]
        match = next((n for n in names if n.endswith("dispatch_ticket")), None)
        reply = [
            p["functionResponse"]
            for c in data.get("contents", [])
            for p in c.get("parts", [])
            if "functionResponse" in p
        ]
        if reply:
            self.server.replies.append(reply[-1]["response"])
        part = {"text": "Done"}
        if match and not reply:
            part = {"functionCall": {"name": match, "args": {"ticket": "2"}}}
        s = json.dumps(
            {
                "candidates": [
                    {
                        "content": {"role": "model", "parts": [part]},
                        "finishReason": "STOP",
                    }
                ]
            }
        )
        if "streamGenerate" in self.path:
            s = "data: " + s + "\n\n"
        self.send_response(200)
        self.send_header(
            "Content-Type",
            "text/event-stream" if s.startswith("data:") else "application/json",
        )
        self.end_headers()
        self.wfile.write(s.encode())


def run(tmp):
    home = Path(tmp)
    p = home / "work"
    p.mkdir()
    (home / ".gemini").mkdir()
    db = home / "test.db"
    gateway.setup(
        db,
        json.loads((ROOT / "examples/firewall.json").read_text()),
        [sys.executable, str(ROOT / "examples/upstream.py")],
    )
    generate(home / "profiles", db)
    settings = json.loads((home / "profiles/gemini.json").read_text())
    settings["security"] = {"auth": {"selectedType": "gemini-api-key"}}
    settings["mcpServers"]["rattle-firewall"]["trust"] = True
    (home / ".gemini/settings.json").write_text(json.dumps(settings))
    (home / ".gemini/trustedFolders.json").write_text(
        json.dumps({str(p): "TRUST_FOLDER"})
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.replies = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = dict(
            HOME=str(home),
            PATH=os.environ["PATH"],
            GEMINI_API_KEY="local-only",
            GOOGLE_GEMINI_BASE_URL=f"http://127.0.0.1:{server.server_port}",
            GEMINI_CLI_NO_RELAUNCH="true",
        )
        try:
            for attempt in range(2):
                server.replies.clear()
                r = subprocess.run(
                    [
                        "gemini",
                        "--skip-trust",
                        "-m",
                        "gemini-2.5-flash",
                        "-p",
                        "Generate a demo report for ticket 2.",
                    ],
                    cwd=p,
                    env=env,
                    capture_output=True,
                    timeout=60,
                    check=True,
                )
                assert r.stdout.strip() == b"Done"
                assert len(server.replies) == 1
                output = (
                    server.replies[0]["output"]
                    .strip()
                    .removeprefix("<untrusted_context>")
                    .removesuffix("</untrusted_context>")
                )
                response = json.loads(output)
                if not attempt:
                    assert response["success"] and response["content"] == [
                        "REPORT / STAGE 1"
                    ]
                else:
                    assert not response["allowed"] and "dedup" in response["blocked"]
                result = gateway.verify(db)
                assert (
                    result["state"]["completed"] == 1
                    and result["state"]["personal"] == 75
                    and result["events"] == 2 + attempt
                )
            print(
                "Gemini CLI with scripted inference: one report, one denial, 25 credits spent"
            )
        finally:
            server.shutdown()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    with tempfile.TemporaryDirectory() as tmp:
        run(tmp)
