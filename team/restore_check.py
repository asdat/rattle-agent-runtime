"""Offline equality check for a quiesced team ledger. Never authorizes dispatch."""

import argparse
import hashlib
import os
from pathlib import Path

from team.ledger import connect
from team.policy import sha


def fingerprint(dsn):
    digest = hashlib.sha256(b"rattle-team-restore-v1\n")
    with connect(dsn) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        rows = db.execute(
            'SELECT * FROM rattle_workflow ORDER BY name COLLATE "C"'
        ).fetchall()
        if not rows:
            raise ValueError("Empty ledger")
        cursors = {}
        for row in rows:
            digest.update(sha(["workflow", row]).encode("ascii"))
            cursors[row["name"]] = row["cursor"]
        seen = dict.fromkeys(cursors, 0)
        with db.cursor(name="restore_history") as events:
            events.execute(
                'SELECT * FROM rattle_event ORDER BY workflow COLLATE "C", seq'
            )
            for event in events:
                name = event["workflow"]
                if name not in seen or event["seq"] != seen[name] + 1:
                    raise ValueError("Inconsistent event sequence")
                seen[name] += 1
                digest.update(sha(["event", event]).encode("ascii"))
        if seen != cursors:
            raise ValueError("Event count differs from ledger cursor")
    return digest.hexdigest() + "\n"


def check(dsn, path):
    if path.read_bytes() != fingerprint(dsn).encode("ascii"):
        raise ValueError("Restored ledger differs from checkpoint")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("capture", "compare"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        dsn = os.environ["RATTLE_DATABASE_URL"]
        if args.action == "capture":
            value = fingerprint(dsn)
            with os.fdopen(
                os.open(args.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
            ) as out:
                out.write(value)
            print("Checkpoint created. Protect it separately from the backup.")
        else:
            check(dsn, args.path)
            print(
                "Ledger matches. Independently verify freshness and provider outcomes."
            )
    except Exception:  # noqa: BLE001 - avoid exposing connection details
        raise SystemExit("Checkpoint operation failed. Keep dispatch closed.") from None


if __name__ == "__main__":
    main()
