"""Read local policy and upstream configuration. No shell expansion."""

import json
import tomllib
from pathlib import Path
import math
import shutil


def unique(items):
    result = {}
    for key, value in items:
        if type(key) is not str or key in result:
            raise ValueError(f"non-string or duplicate key {key!r}")
        result[key] = value
    return result


def plain(value):
    if type(value) is dict:
        return unique((k, plain(v)) for k, v in value.items())
    if type(value) is list:
        return [plain(v) for v in value]
    if (
        value is None
        or type(value) in (str, int, bool)
        or (type(value) is float and math.isfinite(value))
    ):
        return value
    raise ValueError("only finite JSON-compatible values are supported")


def load(path):
    data = Path(path).read_text(encoding="utf-8")
    suffix = Path(path).suffix.lower()
    if suffix in (".yaml", ".yml"):
        import yaml

        class PolicyLoader(yaml.SafeLoader):
            def compose_node(self, parent, index):
                if self.check_event(yaml.AliasEvent):
                    raise ValueError("aliases are unsupported")
                return super().compose_node(parent, index)

            def construct_mapping(self, node, deep=False):
                return unique(self.construct_pairs(node, deep=True))

        return plain(yaml.load(data, Loader=PolicyLoader))
    if suffix == ".toml":
        return plain(tomllib.loads(data))
    return plain(json.loads(data, object_pairs_hook=unique))


def upstream(path, name=None):
    data = load(path)
    if name:
        servers = data.get("mcpServers", data.get("mcp_servers", {}))
        cfg = servers.get(name)
        if not isinstance(cfg, dict) or set(cfg) - {
            "command",
            "args",
            "type",
            "enabled",
        }:
            raise ValueError(
                "select a trusted stdio profile with command and args only"
            )
        if cfg.get("type", "stdio") != "stdio" or cfg.get("enabled", True) is not True:
            raise ValueError("profile is disabled or not stdio")
        args = cfg.get("args", [])
        if type(args) is not list:
            raise ValueError("args must be a list")
        data = [cfg["command"], *args]
    if (
        not isinstance(data, list)
        or not data
        or not all(type(v) is str and "\x00" not in v for v in data)
    ):
        raise ValueError("expected argv or --profile NAME")
    if not Path(data[0]).is_absolute():
        if not name or Path(data[0]).name != data[0]:
            raise ValueError("expected an absolute executable")
        exe = shutil.which(data[0])
        if not exe or not Path(exe).is_absolute():
            raise ValueError("executable not found on trusted PATH")
        data[0] = exe
    return data


async def discover(command):
    """Explicit operator action. Read tool schemas without calling a tool."""
    import asyncio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async with asyncio.timeout(30):
        async with stdio_client(
            StdioServerParameters(command=command[0], args=command[1:])
        ) as streams:
            async with ClientSession(*streams) as client:
                await client.initialize()
                page = await client.list_tools()
                return {
                    "tools": [
                        {"name": tool.name, "schema": tool.input_schema}
                        for tool in page.tools
                    ],
                    "more": bool(page.next_cursor),
                }
