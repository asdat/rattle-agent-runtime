"""Opt-in MCP pilot. One unauthenticated GET of this project's public release."""

import asyncio
import json
import sys
import tempfile
import time
from http.client import HTTPSConnection
from pathlib import Path

TAG = "v1.0.0-rc.5"
REPO = "asdat/rattle-agent-runtime"


def serve(counter):
    from mcp.server.mcpserver import MCPServer

    app = MCPServer("Public release lookup")

    @app.tool()
    def release_tag() -> str:
        """Read a single fixed public release. No caller-supplied arguments."""
        # Fail before a second GET even if the gateway regresses.
        with counter.open("a") as log:
            log.write("attempt\n")
        if counter.read_text().splitlines() != ["attempt"]:
            raise RuntimeError("duplicate invocation")
        conn = HTTPSConnection("api.github.com", timeout=10)
        try:
            conn.request("GET", f"/repos/{REPO}/releases/tags/{TAG}",
                         headers={"User-Agent": "rattle-public-read-pilot"})
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"GitHub HTTP {response.status}")
            data = json.loads(response.read(1024 * 1024))
            if data["tag_name"] != TAG:
                raise ValueError("unexpected release")
            return TAG
        finally:
            conn.close()

    app.run(transport="stdio")


async def pilot(folder):
    from gateway import dispatch, setup, verify
    from shadow import observe

    db, counter = folder / "test.db", folder / "calls"
    command = [sys.executable, str(Path(__file__).resolve()), "--server", str(counter)]
    policy = json.loads(Path("examples/firewall.json").read_text())
    policy["requests"] = policy["requests"][:2]
    policy["routes"] = {key: dict(policy["routes"][key], tool="release_tag", arguments={})
                        for key in ("1", "2")}
    setup(db, policy, command)
    results = []
    for ticket, expected in [(1, "denied"), (2, "success"), (2, "denied")]:
        before = verify(db)
        preview = observe(db, command, str(ticket), "10", int(time.time()))
        if verify(db) != before or preview["verdict"] != (
            "would_allow" if expected == "success" else "would_deny"
        ):
            raise RuntimeError("shadow check failed")
        actual = await dispatch(db, ticket, 10, command)
        if actual["outcome"] != expected or (
            expected == "success" and actual["content"] != [TAG]
        ):
            raise RuntimeError(f"unexpected outcome for ticket {ticket}: {actual['outcome']}")
        results.append([ticket, preview["verdict"], actual["outcome"]])
    audit = verify(db)
    if (counter.read_text().splitlines() != ["attempt"] or audit["events"] != 4
            or audit["state"]["personal"] != 75 or audit["state"]["shared"] != 50):
        raise RuntimeError("audit mismatch")
    print(json.dumps(dict(tag=TAG, results=results, calls=1, credits=25)))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--server":
        serve(Path(sys.argv[2]))
    elif sys.argv[1:] == ["--live"]:
        with tempfile.TemporaryDirectory() as work:
            asyncio.run(pilot(Path(work)))
    else:
        sys.exit("Run python -m tests.public_read --live to contact GitHub")
