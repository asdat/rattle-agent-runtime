"""Append one durable record per synthetic report."""

import os
import sys


def provider(path):
    from mcp.server.mcpserver import MCPServer

    app = MCPServer("Synthetic formatter")

    @app.tool()
    def format_report(title: str) -> str:
        with open(path, "a") as out:
            print(title, file=out, flush=True)
            os.fsync(out.fileno())
        return "saved"

    app.run(transport="stdio")


if __name__ == "__main__":
    provider(sys.argv[1])
