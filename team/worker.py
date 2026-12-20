"""One trusted dispatch. Session-level lock spans grant, I/O and receipt."""

import argparse
import asyncio
import hmac
import json
import os

import config_io
from team.ledger import Conflict, check_name, connect, execute
from team.receipts import confirm
from team.service import credentials


async def dispatch(dsn, identities, token, name, ticket):
    from mcp.types import CallToolResult

    check_name(name)
    caller = None
    for secret, (role, who) in credentials(identities).items():
        if hmac.compare_digest(token, secret) and role == "agent":
            caller = who
    if caller is None:
        raise PermissionError("agent identity required")
    with connect(dsn) as lock:
        lock.autocommit = True
        if not lock.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS ok", (name,)
        ).fetchone()["ok"]:
            raise Conflict("worker in flight")

        def record(action, **evidence):
            return execute(
                dsn, name, "worker", caller, action, {"ticket": ticket}, **evidence
            )

        grant = record("admit")
        if not grant["allowed"]:
            return grant
        evidence = {}
        try:
            async with asyncio.timeout(30):
                async with config_io.connect(grant["command"]) as upstream:
                    result = await upstream.call_tool(grant["tool"], grant["arguments"])
                    if (
                        not isinstance(result, CallToolResult)
                        or result.is_error
                        or result.result_type != "complete"
                    ):
                        raise ValueError("ambiguous response")
                    if "receipt" in grant:
                        evidence["receipt"] = await confirm(
                            upstream, grant["receipt"], grant["arguments"]
                        )
                    content = [c.text for c in result.content if c.type == "text"]
        except Exception:  # noqa: BLE001 - ambiguous after grant, never retry
            return record("unknown")
        return {**record("success", **evidence), "content": content}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workflow")
    parser.add_argument("ticket")
    args = parser.parse_args()
    token = os.environ.pop("RATTLE_AGENT_TOKEN")
    result = asyncio.run(
        dispatch(
            os.environ["RATTLE_DATABASE_URL"],
            config_io.load(os.environ["RATTLE_IDENTITIES_FILE"]),
            token,
            args.workflow,
            args.ticket,
        )
    )
    print(json.dumps(result))
    if result["kind"] != "success":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
