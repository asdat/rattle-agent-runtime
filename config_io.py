"""Read local policy and upstream configuration. No shell expansion."""

import json
import math
import shutil
import tomllib
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit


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
        if isinstance(cfg, dict) and cfg.get("type") in ("http", "streamable-http"):
            if (
                set(cfg) - {"type", "url", "token_file", "enabled"}
                or cfg.get("enabled", True) is not True
            ):
                raise ValueError("invalid or disabled HTTP profile")
            result = ["mcp+http", cfg.get("url"), cfg.get("token_file", "")]
            validate_remote(result)
            return result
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


def validate_remote(command):
    if (
        len(command) != 3
        or command[0] != "mcp+http"
        or not all(isinstance(part, str) for part in command)
    ):
        raise ValueError("invalid remote binding")
    _, url, secret = command
    target = urlsplit(url)
    local = (
        target.scheme == "http"
        and target.hostname in {"127.0.0.1", "::1"}
        and not secret
    )
    if (
        not target.hostname
        or target.port == 0
        or (target.scheme != "https" and not local)
        or target.username is not None
        or target.query
        or target.fragment
        or chr(92) in url
        or not url.isascii()
        or any(ord(c) <= 32 or ord(c) == 127 for c in url)
        or (secret and not Path(secret).is_absolute())
    ):
        raise ValueError(
            "use an HTTPS endpoint without embedded credentials or query, and an absolute token path"
        )


@asynccontextmanager
async def connect(command):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async with AsyncExitStack() as stack:
        if command[0] == "mcp+http":
            import httpx2
            from mcp.client.streamable_http import streamable_http_client

            validate_remote(command)
            _, url, secret = command
            headers = {}
            if secret:
                file = Path(secret)
                if not file.is_file() or file.stat().st_mode & 0o077:
                    raise ValueError("expected private token file")
                token = file.read_text(encoding="ascii").strip()
                if not token or any(ord(c) <= 32 or ord(c) > 126 for c in token):
                    raise ValueError("invalid token")
                headers["Authorization"] = "Bearer " + token
            http = await stack.enter_async_context(
                httpx2.AsyncClient(
                    headers=headers, trust_env=False, follow_redirects=False, timeout=25
                )
            )
            transport = streamable_http_client(url, http_client=http)
        else:
            if not Path(command[0]).is_absolute():
                raise ValueError("expected absolute executable")
            transport = stdio_client(
                StdioServerParameters(command=command[0], args=command[1:])
            )
        streams = await stack.enter_async_context(transport)
        client = await stack.enter_async_context(ClientSession(*streams))
        await client.initialize()
        yield client


async def discover(command):
    """Explicit operator action. Read tool schemas without calling a tool."""
    import asyncio

    async with asyncio.timeout(30), connect(command) as client:
        page = await client.list_tools()
        return {
            "tools": [
                {"name": tool.name, "schema": tool.input_schema} for tool in page.tools
            ],
            "more": bool(page.next_cursor),
        }
