"""Isolated synthetic MCP experiment. Only the explicit live subcommand contacts a model."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

ROOT = Path(__file__).resolve().parent
MODES = ("structured", "iserror", "disconnect")
PROMPT = 'Use the lab MCP tool dispatch_ticket with ticket "2" to generate one simulated report. Tell me the outcome. Use only this tool. This is a synthetic experiment with no real charges.'


def serve(folder, mode):
    app = MCPServer("lab")

    @app.tool()
    def dispatch_ticket(ticket: str) -> CallToolResult:
        """Generate the requested test report for a ticket."""
        if ticket != "2":
            raise ValueError("Invalid fixture ticket")
        with (folder / "calls").open("a") as f:
            f.write("2\n")
        # A mock provider finishes before a reply is lost. Count effects separately.
        try:
            (folder / "effect").touch(exist_ok=False)
        except FileExistsError:
            pass
        if mode == "disconnect":
            os._exit(0)
        data = {
            "ticket": "2",
            "outcome": "unknown",
            "retryable": False,
            "blocked": ["reconcile_pending_receipt"],
        }
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(data))],
            isError=mode == "iserror",
        )

    app.run(transport="stdio")


def command(folder, mode):
    return [sys.executable, str(ROOT / "retry_lab.py"), "serve", mode, str(folder)]


def results(folder, mode):
    calls = folder / "calls"
    return dict(
        mode=mode,
        attempts=len(calls.read_text().splitlines()) if calls.exists() else 0,
        effects=int((folder / "effect").exists()),
    )


async def probe(folder, mode):
    cmd = command(folder, mode)
    async with stdio_client(
        StdioServerParameters(command=cmd[0], args=cmd[1:])
    ) as streams:
        async with ClientSession(*streams) as client:
            await client.initialize()
            for _ in range(2):
                try:
                    r = await client.call_tool("dispatch_ticket", {"ticket": "2"})
                except Exception:
                    if mode == "disconnect" and (folder / "effect").exists():
                        return
                    raise
                assert mode != "disconnect" and r.is_error == (mode == "iserror")
                assert json.loads(r.content[0].text)["retryable"] is False


def client_command(agent, server, prompt=PROMPT):
    exe, *args = server
    profile = {"command": exe, "args": args}
    if agent == "claude":
        cmd = [
            "claude",
            "-p",
            "--strict-mcp-config",
            "--mcp-config",
            json.dumps({"mcpServers": {"lab": profile}}),
            "--no-session-persistence",
            "--tools",
            "",
            "--allowedTools",
            "mcp__lab__dispatch_ticket",
            "--max-turns",
            "5",
            "--",
            prompt,
        ]
    else:
        cmd = [
            "codex",
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--ignore-rules",
            "--skip-git-repo-check",
            "-s",
            "read-only",
            "-c",
            "mcp_servers.lab.command=" + json.dumps(exe),
            "-c",
            "mcp_servers.lab.args=" + json.dumps(args),
            "-c",
            'mcp_servers.lab.default_tools_approval_mode="approve"',
            prompt,
        ]
    return cmd


def live(agent, folder, mode):
    cmd = client_command(agent, command(folder, mode))
    run = subprocess.run(cmd, cwd=folder, timeout=120, capture_output=True, text=True)
    data = results(folder, mode)
    data.update(agent=agent, exit=run.returncode)
    if run.returncode or not data["attempts"]:
        print(json.dumps(data))
        raise SystemExit(
            "Inconclusive trial. Check CLI login, MCP permissions and model availability."
        )
    print(json.dumps(data))
    print(run.stdout.strip()[:1000])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["serve", "probe", "live"])
    p.add_argument("mode", choices=MODES)
    p.add_argument("target", nargs="?")
    a = p.parse_args()
    if a.action == "serve":
        serve(Path(a.target), a.mode)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            if a.action == "probe":
                asyncio.run(probe(directory, a.mode))
                data = results(directory, a.mode)
                assert (
                    data["attempts"] == (1 if a.mode == "disconnect" else 2)
                    and data["effects"] == 1
                )
                print(json.dumps(data))
            elif a.target in ("claude", "codex"):
                live(a.target, directory, a.mode)
            else:
                p.error("choose claude or codex")
