"""Separate opt-in ASGI receiver for approvals of an exact escalation."""

import hashlib
import hmac
import json
import os
import re
import time
from urllib.parse import parse_qsl

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from config_io import load, unique
from team.ledger import Conflict, connect, execute
from team.service import credentials


def header(headers, key):
    values = headers.getlist(key)
    if len(values) != 1 or not values[0].isascii():
        raise ValueError
    return values[0]


def parse(channel, headers, raw, secret, now):
    if channel == "slack":
        stamp = header(headers, "x-slack-request-timestamp")
        if not re.fullmatch("[0-9]{10}", stamp) or abs(now - int(stamp)) > 300:
            raise ValueError
        expected = (
            "v0="
            + hmac.new(
                secret.encode(), b"v0:" + stamp.encode() + b":" + raw, hashlib.sha256
            ).hexdigest()
        )
        if not hmac.compare_digest(expected, header(headers, "x-slack-signature")):
            raise PermissionError
        form = unique(
            parse_qsl(
                raw.decode(),
                keep_blank_values=True,
                strict_parsing=True,
                max_num_fields=50,
            )
        )
        if form["command"] != "/rattle-approve":
            raise ValueError
        source = ("slack", form["team_id"], form["channel_id"], form["user_id"])
        text = form["text"]
    else:
        if not hmac.compare_digest(
            secret, header(headers, "x-telegram-bot-api-secret-token")
        ):
            raise PermissionError
        msg = json.loads(raw.decode(), object_pairs_hook=unique)["message"]
        if (
            "forward_origin" in msg
            or "sender_chat" in msg
            or msg["from"]["is_bot"] is not False
            or type(msg["date"]) is not int
            or abs(now - msg["date"]) > 300
        ):
            raise ValueError
        source = ("telegram", "", str(msg["chat"]["id"]), str(msg["from"]["id"]))
        prefix = "/rattle_approve "
        if not msg["text"].startswith(prefix):
            raise ValueError
        text = msg["text"][len(prefix) :]
    match = re.fullmatch(
        r"([a-zA-Z0-9][a-zA-Z0-9_-]{0,62}) ([1-9][0-9]{0,19}) ([1-9][0-9]{0,18})", text
    )
    if not match or int(match[3]) > 2**63 - 1:
        raise ValueError
    return source, match[1], match[2], int(match[3])


def create_app(dsn, identities, bindings, secrets):
    operators = {
        caller
        for role, caller in credentials(identities).values()
        if role == "operator"
    }
    mapping = {}
    for b in bindings:
        source = (b["channel"], b["workspace"], b["room"], b["user"])
        if (
            source in mapping
            or b["operator"] not in operators
            or source[0] not in {"slack", "telegram"}
            or not source[2]
            or not source[3]
            or bool(source[1]) != (source[0] == "slack")
        ):
            raise ValueError("invalid or duplicate chat binding")
        mapping[source] = b["operator"]
    for key in mapping:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{32,256}", secrets[key[0]]):
            raise ValueError("invalid webhook configuration")

    def decide(name, ticket, cursor, caller):
        with connect(dsn) as db:
            row = db.execute(
                "SELECT kind,blocked,ticket FROM rattle_event WHERE workflow=%s AND seq=%s",
                (name, cursor),
            ).fetchone()
            if (
                not row
                or row["kind"] != "deny"
                or row["ticket"] != ticket
                or "escalation" not in row["blocked"]
            ):
                raise Conflict("no matching escalation")
        # execute rechecks the exact cursor under row lock. History is append-only.
        execute(
            dsn,
            name,
            "operator",
            caller,
            "approve",
            {"ticket": ticket, "cursor": cursor},
        )

    async def endpoint(request):
        channel = request.path_params["channel"]
        if channel not in {"slack", "telegram"} or channel not in secrets:
            return JSONResponse({}, 404)
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > 16384:
                return JSONResponse({}, 413)
            raw.extend(part)
        try:
            source, name, ticket, cursor = parse(
                channel, request.headers, bytes(raw), secrets[channel], int(time.time())
            )
            caller = mapping[source]
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            RecursionError,
            PermissionError,
        ):
            return JSONResponse({}, 403)
        try:
            await run_in_threadpool(decide, name, ticket, cursor, caller)
            message = "Approval recorded. No tool was called."
        except Conflict:
            message = "No change. Refresh the original ticket in the console."
        except Exception:
            return JSONResponse(
                {"text": "Check the console before any further action."}, 503
            )
        if channel == "telegram":
            return JSONResponse(
                {"method": "sendMessage", "chat_id": source[2], "text": message}
            )
        return JSONResponse({"response_type": "ephemeral", "text": message})

    return Starlette(routes=[Route("/approvals/{channel}", endpoint, methods=["POST"])])


def from_env():
    bindings = load(os.environ["RATTLE_CHAT_BINDINGS"])
    if not bindings:
        raise ValueError("no chat bindings")
    secrets = {
        b["channel"]: os.environ[
            {"slack": "SLACK_SIGNING_SECRET", "telegram": "TELEGRAM_WEBHOOK_SECRET"}[
                b["channel"]
            ]
        ]
        for b in bindings
    }
    return create_app(
        os.environ["RATTLE_DATABASE_URL"],
        load(os.environ["RATTLE_IDENTITIES_FILE"]),
        bindings,
        secrets,
    )
