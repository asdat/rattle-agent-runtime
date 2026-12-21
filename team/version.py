"""Offline release comparison for team containers. No network or database access."""

import argparse
import hashlib
import importlib.metadata
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROLES = {"api", "worker", "approvals", "operator"}


def inventory(root):
    paths = [
        *root.glob("*.py"),
        *(root / "team").glob("*.py"),
        *(root / "team").glob("*.sql"),
        root / "build/rules",
        *(root / "web").glob("*.html"),
        *(root / "examples").glob("*"),
        *(root / "team").glob("*.txt"),
    ]
    files = {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(paths)
        if path.is_file()
    }
    if "build/rules" not in files or "web/team.html" not in files:
        raise ValueError("Missing runtime files")
    packages = sorted(
        (dist.metadata["Name"], dist.version)
        for dist in importlib.metadata.distributions()
    )
    files["@packages"] = hashlib.sha256(
        json.dumps(packages).encode("ascii")
    ).hexdigest()
    return files


def check(root, expected):
    manifest = json.loads((root / "release.json").read_text())
    if not re.fullmatch("[0-9a-f]{40}", expected) or manifest["revision"] != expected:
        raise ValueError("Wrong release revision")
    if manifest["files"] != inventory(root):
        raise ValueError("Runtime files differ from image build")
    return hashlib.sha256(
        json.dumps(manifest, sort_keys=True).encode("ascii")
    ).hexdigest()


def compare(expected, roster, reports):
    if not re.fullmatch("[0-9a-f]{40}", expected) or set(roster.values()) != ROLES:
        raise ValueError("Require a revision and a complete four-role roster")
    seen = set()
    fingerprints = set()
    for row in reports:
        host = row["instance"]
        if (
            host in seen
            or host not in roster
            or roster[host] != row["role"]
            or row["revision"] != expected
            or not re.fullmatch("[0-9a-f]{64}", row["fingerprint"])
        ):
            raise ValueError("Unexpected, duplicate or outdated instance")
        seen.add(host)
        fingerprints.add(row["fingerprint"])
    if seen != set(roster) or len(fingerprints) != 1:
        raise ValueError("Missing instance or mixed runtime files")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    sub = parser.add_subparsers(dest="action", required=True)
    report = sub.add_parser("report")
    report.add_argument("role", choices=sorted(ROLES))
    report.add_argument("instance")
    verify = sub.add_parser("compare")
    verify.add_argument("roster", type=Path)
    verify.add_argument("reports", type=Path)
    args = parser.parse_args()
    if args.action == "report":
        print(
            json.dumps(
                {
                    "instance": args.instance,
                    "role": args.role,
                    "revision": args.revision,
                    "fingerprint": check(ROOT, args.revision),
                }
            )
        )
    else:
        compare(
            args.revision,
            json.loads(args.roster.read_text()),
            [json.loads(row) for row in args.reports.read_text().splitlines()],
        )
        print("All listed instances match.")


if __name__ == "__main__":
    main()
