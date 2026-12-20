"""Read a provider-owned, immutable status before settling a protected grant."""

import argparse
import asyncio
import json
import os

import config_io
from server import parse_ticket


def validate(routes, bound):
    keys = set()
    for route in routes.values():
        if "receipt" not in route:
            continue
        spec = route["receipt"]
        args = route["arguments"]
        key = args.get("key")
        if (
            not bound
            or type(spec) is not dict
            or set(spec) != {"lookup", "status"}
            or not all(type(v) is str and v.strip() for v in spec.values())
            or spec["lookup"] == route["tool"]
            or spec["status"].strip().casefold()
            in {"unknown", "pending", "failed", "failure", "error"}
            or type(key) is not str
            or not key.strip()
            or key in keys
            or "status" in args
        ):
            raise ValueError("Invalid receipt binding")
        keys.add(key)


async def confirm(session, spec, args):
    from mcp.types import CallToolResult

    result = await session.call_tool(spec["lookup"], {"key": args["key"]})
    if (
        not isinstance(result, CallToolResult)
        or result.is_error
        or result.result_type != "complete"
        or len(result.content) != 1
        or result.content[0].type != "text"
    ):
        raise ValueError("Incomplete status")
    data = config_io.plain(
        json.loads(result.content[0].text, object_pairs_hook=config_io.unique)
    )
    expected = {**args, "status": spec["status"]}
    # Canonical JSON keeps true distinct from 1.
    if json.dumps(data, sort_keys=True, allow_nan=False) != json.dumps(
        expected, sort_keys=True, allow_nan=False
    ):
        raise ValueError("Status does not match the grant")
    return data


async def reconcile(dsn, name, caller, ticket, cursor):
    from team import ledger

    ledger.check_name(name)
    number = parse_ticket(ticket)
    parse_ticket(caller)
    with ledger.connect(dsn) as db:
        row = db.execute(
            "SELECT command, manifest, state, cursor FROM rattle_workflow WHERE name=%s",
            (name,),
        ).fetchone()
        if (
            not row
            or not row["state"]["pending"]
            or row["state"]["last"] != number
            or type(cursor) is not int
            or row["cursor"] != cursor
        ):
            raise ledger.Conflict("Refresh the pending grant")
        route = row["manifest"]["routes"][ticket]
        if "receipt" not in route or not row["command"]:
            raise ledger.Conflict("No receipt binding")
    # No database lock during external I/O. execute rechecks the cursor and worker lock.
    try:
        async with asyncio.timeout(30):
            async with config_io.connect(row["command"]) as session:
                receipt = await confirm(session, route["receipt"], route["arguments"])
    except Exception:
        raise ledger.Conflict(
            "Inconclusive lookup. Check the original operation."
        ) from None
    return ledger.execute(
        dsn,
        name,
        "operator",
        caller,
        "success",
        {"ticket": ticket, "cursor": cursor},
        receipt=receipt,
    )


def main():
    from team.service import credentials

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("workflow")
    ap.add_argument("ticket")
    ap.add_argument("cursor", type=int)
    ap.add_argument("--caller", required=True)
    args = ap.parse_args()
    identities = credentials(config_io.load(os.environ["RATTLE_IDENTITIES_FILE"]))
    if ("operator", args.caller) not in identities.values():
        ap.error("requires configured operator")
    result = asyncio.run(
        reconcile(
            os.environ["RATTLE_DATABASE_URL"],
            args.workflow,
            args.caller,
            args.ticket,
            args.cursor,
        )
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
