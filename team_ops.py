"""Prometheus exposition and opt-in outbound operator notifications."""

import argparse
import json
import os
import re
import sqlite3
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


def metrics(snapshot):
    lines = []
    for field, kind in [
        ("events_total", "counter"),
        ("credits_spent", "gauge"),
        ("pending", "gauge"),
        ("paused", "gauge"),
        ("unknown", "gauge"),
    ]:
        key = "rattle_" + field
        lines.append(f"# TYPE {key} {kind}")
        for flow in snapshot["workflows"]:
            base = "workflow=" + json.dumps(flow["name"])
            if field == "events_total":
                for event, count in sorted(flow["totals"].items()):
                    lines.append(
                        f"{key}{{{base},event={json.dumps(event)}}} {int(count)}"
                    )
            else:
                value = (
                    flow["spent"]
                    if field == "credits_spent"
                    else flow["state"]["pending"]
                    if field == "pending"
                    else flow.get("paused", False)
                    if field == "paused"
                    else flow["phase"] == "unknown"
                )
                lines.append(f"{key}{{{base}}} {int(value)}")
    return "\n".join(lines) + "\n"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, data=None, token=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(
        url, data=None if data is None else json.dumps(data).encode(), headers=headers
    )
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=10) as response:
        return response.read(8 * 1024 * 1024)


def notify(channel, text, *, credentials=None):
    config = os.environ if credentials is None else credentials
    if channel == "slack":
        url = config["SLACK_WEBHOOK_URL"]
        if not re.fullmatch(
            r"https://hooks[.]slack[.]com/services/[A-Za-z0-9_/-]+", url
        ):
            raise ValueError("invalid Slack URL")
        if request(url, {"text": text, "unfurl_links": False}).strip() != b"ok":
            raise ValueError("delivery failed")
    else:
        key = config["TELEGRAM_BOT_TOKEN"]
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", key):
            raise ValueError("invalid Telegram token")
        result = request(
            f"https://api.telegram.org/bot{key}/sendMessage",
            {
                "chat_id": config["TELEGRAM_CHAT_ID"],
                "text": text,
                "link_preview_options": {"is_disabled": True},
            },
        )
        if not json.loads(result).get("ok"):
            raise ValueError("delivery failed")


def poll(db, channel, base, token, send=notify, fetch=request):
    target = urlsplit(base)
    if (
        not (
            target.scheme == "https"
            or (target.scheme == "http" and target.hostname in ("127.0.0.1", "::1"))
        )
        or not target.hostname
        or target.username is not None
        or target.query
        or target.fragment
        or target.path
    ):
        raise ValueError("expected HTTPS origin")

    def get(path):
        return json.loads(fetch(base + path, token=token))

    status = get("/v1/status")
    if status["role"] != "auditor":
        raise PermissionError("use auditor credentials")
    db.execute(
        "CREATE TABLE IF NOT EXISTS progress(origin TEXT, channel TEXT, workflow TEXT, seq INTEGER, PRIMARY KEY(origin,channel,workflow))"
    )
    for flow in status["workflows"]:
        name = flow["name"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
            raise ValueError("unsafe workflow")
        key = (base, channel, name)
        row = db.execute(
            "SELECT seq FROM progress WHERE origin=? AND channel=? AND workflow=?", key
        ).fetchone()
        seq = row[0] if row else 0
        if seq > flow["cursor"]:
            raise RuntimeError("workflow history rewound")
        while seq < flow["cursor"]:
            events = get(f"/v1/{name}/events?after={seq}")["events"]
            if not events:
                raise RuntimeError("missing events")
            for event in events:
                if event["seq"] != seq + 1:
                    raise RuntimeError("event gap")
                kind = event["kind"]
                if kind in {
                    "unknown",
                    "approve",
                    "failure",
                    "recover",
                    "pause",
                    "resume",
                } or (kind == "deny" and "escalation" in event["blocked"]):
                    reason = "approval required" if kind == "deny" else kind
                    send(
                        channel,
                        f"Rattle {name} #{event['seq']} · ticket {int(event['ticket'])} · {reason}. Review {base}/#{name}/{int(event['ticket'])}",
                    )
                seq = event["seq"]
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO progress VALUES(?,?,?,?)", (*key, seq)
                    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("channel", choices=["slack", "telegram"])
    parser.add_argument("--db", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        with sqlite3.connect(args.db) as db:
            poll(
                db,
                args.channel,
                os.environ["RATTLE_ORIGIN"],
                os.environ["RATTLE_AUDITOR_TOKEN"],
            )
    except Exception:
        raise SystemExit(
            "Notification run failed. Check credentials, endpoint and cursor. Delivery may be incomplete."
        ) from None


if __name__ == "__main__":
    main()
