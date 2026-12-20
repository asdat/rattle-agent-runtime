"""Reproduce the browser smoke against a disposable PostgreSQL instance.

From the repository root, install team/requirements.txt, run python build.py,
install Playwright for Node and install its Chromium. Export RATTLE_TEST_DATABASE_URL
for the test database, then run python -m tests.team_live. CHROMIUM optionally
overrides Playwright's browser binary. The generated workflow stays in the test DB.
"""

import os
import secrets
import socket
import subprocess
import threading
import time
from uuid import uuid4

import uvicorn

from config_io import load
from team.ledger import initialize, execute, status
from team.service import create_app


def main():
    dsn = os.environ["RATTLE_TEST_DATABASE_URL"]
    name = "reports-" + uuid4().hex
    initialize(dsn, name, load("examples/policy.yaml"))
    for kind in ("admit", "unknown"):
        execute(dsn, name, "agent", "10", kind, {"ticket": "2"})
    token = secrets.token_urlsafe(32)
    app = create_app(dsn, [dict(role="operator", caller="100", token=token)])
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("Team service unavailable")
                time.sleep(0.05)
            env = os.environ.copy()
            del env["RATTLE_TEST_DATABASE_URL"]
            env.update(TEST_PORT=str(sock.getsockname()[1]), TEST_WORKFLOW=name)
            subprocess.run(
                ["node", "tests/team-live.cjs"],
                input=token.encode(),
                env=env,
                check=True,
                timeout=60,
            )
            state = status(dsn, "operator", "100")
            flow = next(w for w in state["workflows"] if w["name"] == name)
            if flow["phase"] != "idle" or not flow["tickets"][1]["approved"]:
                raise RuntimeError("Operator decisions did not persist")
            print("Live PostgreSQL and Chromium passed")
        finally:
            server.should_exit = True
            thread.join(5)


if __name__ == "__main__":
    main()
