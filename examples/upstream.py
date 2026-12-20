"""Harmless MCP fixture with no filesystem or network actions."""

from mcp.server.mcpserver import MCPServer

app = MCPServer("Demo formatter")


@app.tool()
def format_report(title: str) -> str:
    """Format one report title."""
    return "REPORT / " + title.upper()


if __name__ == "__main__":
    app.run(transport="stdio")
