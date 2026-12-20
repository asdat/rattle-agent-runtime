"""Generate client entries without changing existing client settings."""

import json
import shlex
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "rattle-firewall"


def generate(out, db):
    out.mkdir(parents=True, exist_ok=True)
    args = [str(ROOT / "gateway.py"), "--db", str(db.resolve()), "serve", "10"]
    entry = {"command": sys.executable, "args": args}
    value = json.dumps({"mcpServers": {NAME: entry}}, indent=2, ensure_ascii=False)
    for filename in ("cursor.json", ".mcp.json", "gemini.json"):
        (out / filename).write_text(value + "\n")
    toml = f"[mcp_servers.{NAME}]\n" + "".join(
        k + " = " + json.dumps(v, ensure_ascii=False) + "\n" for k, v in entry.items()
    )
    assert tomllib.loads(toml)["mcp_servers"][NAME] == entry
    (out / "codex.toml").write_text(toml)
    return [sys.executable, *args]


if __name__ == "__main__":
    out = ROOT / "build/clients"
    command = generate(out, ROOT / "local/proxy.db")
    print("Merge only into trusted workspace settings. Client entries are in", out)
    for cli in ("claude", "codex"):
        print(shlex.join([cli, "mcp", "add", NAME, "--", *command]))
