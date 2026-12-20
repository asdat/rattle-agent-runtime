"""Offline batch review and create-only PostgreSQL deployment."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

from config_io import load, validate_remote
from team import receipts


def sha(value):
    canonical = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def exact(obj, keys):
    if type(obj) is not dict or set(obj) != set(keys):
        raise ValueError(f"expected exactly {', '.join(keys)}")


def pinned(name, manifest, command):
    return {"name": name, "manifest": manifest, "command": command}


def snapshot(bundle):
    """Read each referenced document once, then use these objects for both review and SQL."""
    from team.ledger import check_name, initial_state

    path = Path(bundle).resolve(strict=True)
    spec = load(path)
    exact(spec, ["version", "workflows"])
    if type(spec["version"]) is not int or spec["version"] != 1:
        raise ValueError("unsupported bundle format")
    entries = spec["workflows"]
    if type(entries) is not dict or not 1 <= len(entries) <= 100:
        raise ValueError("expected 1 to 100 named workflows")
    docs = {}
    rows = []
    for name in sorted(entries):
        check_name(name)
        entry = entries[name]
        exact(
            entry,
            ["manifest", "mode"]
            + (
                ["upstream"]
                if isinstance(entry, dict) and entry.get("mode") == "worker"
                else []
            ),
        )
        source = entry["manifest"]
        if not isinstance(source, str) or Path(source).is_absolute():
            raise ValueError("expected a relative manifest path")
        file = (path.parent / source).resolve(strict=True)
        if not file.is_relative_to(path.parent) or not file.is_file():
            raise ValueError("manifest must stay inside the bundle directory")
        if file not in docs:
            docs[file] = load(file)
        manifest = docs[file]
        exact(manifest, ["policy", "personal", "shared", "requests", "routes"])
        if (
            type(manifest["requests"]) is not list
            or type(manifest["routes"]) is not dict
        ):
            raise ValueError("expected request list and route map")
        for route in manifest["routes"].values():
            exact(
                route,
                ["tool", "arguments", "context"]
                + (
                    ["receipt"]
                    if isinstance(route, dict) and "receipt" in route
                    else []
                ),
            )
        initial_state(manifest)
        command = None
        if entry["mode"] == "worker":
            upstream = entry["upstream"]
            exact(upstream, ["url", "token_file"])
            command = ["mcp+http", upstream["url"], upstream["token_file"]]
            validate_remote(command)
        elif entry["mode"] != "decision":
            raise ValueError("explicit decision or worker mode required")
        receipts.validate(manifest["routes"], command is not None)
        rows.append(pinned(name, manifest, command))
    return {"version": 1, "workflows": rows}


def summary(batch):
    workflows = []
    for row in batch["workflows"]:
        manifest = row["manifest"]
        routes = manifest["routes"]
        workflows.append(
            {
                "name": row["name"],
                "manifest_sha256": sha(manifest),
                "mode": "worker" if row["command"] else "decision",
                "endpoint": row["command"][1] if row["command"] else None,
                "personal": str(manifest["personal"]),
                "shared": str(manifest["shared"]),
                "tickets": len(routes),
                "tools": sorted({r["tool"] for r in routes.values()}),
                "senders": sorted(
                    {str(r["context"]["sender"]) for r in routes.values()}
                ),
            }
        )
    return {"digest": sha(batch), "workflows": workflows}


def plan(bundle):
    return summary(snapshot(bundle))


def apply(bundle, digest, dsn):
    from psycopg import errors
    from psycopg.types.json import Jsonb

    from team.ledger import connect, initial_state

    batch = snapshot(bundle)
    review = summary(batch)
    if review["digest"] != digest:
        raise ValueError("review digest mismatch, no changes applied")
    try:
        with connect(dsn) as db:
            db.execute("SELECT pg_advisory_xact_lock(182931, 1)")
            db.execute(Path(__file__).with_name("schema.sql").read_text())
            db.execute("""
                CREATE TABLE IF NOT EXISTS rattle_deployment (
                    digest text PRIMARY KEY,
                    deployed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                    db_role text NOT NULL DEFAULT current_user,
                    review jsonb NOT NULL
                )""")
            for row in batch["workflows"]:
                manifest = row["manifest"]
                command = row["command"]
                saved = db.execute(
                    "INSERT INTO rattle_workflow(name,manifest,state,phase,command) "
                    "VALUES (%s,%s,%s,'idle',%s) RETURNING name,manifest,command",
                    (
                        row["name"],
                        Jsonb(manifest),
                        Jsonb(initial_state(manifest)),
                        Jsonb(command) if command else None,
                    ),
                ).fetchone()
                if sha(saved) != sha(row):
                    raise ValueError("stored data differs from reviewed configuration")
            db.execute(
                "INSERT INTO rattle_deployment(digest,review) VALUES (%s,%s)",
                (digest, Jsonb(review)),
            )
    except errors.UniqueViolation as exc:
        raise ValueError("workflow or deployment exists, batch rolled back") from exc
    return review


def inspect_deployment(digest, dsn):
    from team.ledger import connect

    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("invalid digest")
    with connect(dsn) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        record = db.execute(
            "SELECT deployed_at,db_role,review FROM rattle_deployment WHERE digest=%s",
            (digest,),
        ).fetchone()
        if not record:
            raise ValueError("unknown deployment")
        names = [entry["name"] for entry in record["review"]["workflows"]]
        rows = db.execute(
            "SELECT name,manifest,command FROM rattle_workflow WHERE name=ANY(%s)",
            (names,),
        ).fetchall()
        batch = {"version": 1, "workflows": sorted(rows, key=lambda row: row["name"])}
        if sha(batch) != digest or summary(batch) != record["review"]:
            raise ValueError("stored deployment differs from reviewed configuration")
        return {
            **record["review"],
            "db_role": record["db_role"],
            "deployed_at": record["deployed_at"].isoformat(),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("plan").add_argument("bundle")
    deploy = sub.add_parser("apply")
    deploy.add_argument("bundle")
    deploy.add_argument("--digest", required=True)
    sub.add_parser("inspect").add_argument("digest")
    args = parser.parse_args()
    try:
        if args.action == "plan":
            result = plan(args.bundle)
        elif args.action == "apply":
            result = apply(args.bundle, args.digest, os.environ["RATTLE_DATABASE_URL"])
        else:
            result = inspect_deployment(args.digest, os.environ["RATTLE_DATABASE_URL"])
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
