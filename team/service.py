"""Authenticated team admission service. Keep the ASGI listener behind TLS."""

import argparse
import hmac
import json
import os
import re
import subprocess
from pathlib import Path

import psycopg
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.routing import Route

from config_io import load, unique, upstream
from server import parse_ticket
from team.ledger import (
    Conflict,
    check_name,
    connect,
    events,
    execute,
    initialize,
    status,
)


def credentials(identities):
    if not isinstance(identities, list) or not identities:
        raise ValueError("missing identities")
    tokens = {}
    callers = set()
    for entry in identities:
        if set(entry) != {"role", "caller", "token"}:
            raise ValueError("invalid identity")
        role, caller, token = (entry[k] for k in ("role", "caller", "token"))
        parse_ticket(caller)
        if (
            role not in ("agent", "auditor", "operator")
            or caller in callers
            or not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", token)
            or token in tokens
        ):
            raise ValueError("duplicate or invalid identity")
        callers.add(caller)
        tokens[token] = (role, caller)
    return tokens


def problem(code, reason):
    return JSONResponse(
        {"error": reason}, status_code=code, headers={"Cache-Control": "no-store"}
    )


def create_app(dsn, identities):
    tokens = credentials(identities)

    def serve(request, body):
        path = request.url.path
        if path == "/healthz":
            with connect(dsn) as db:
                db.execute("SELECT 1")
            return JSONResponse({"ok": True})
        if path == "/":
            page = Path(__file__).resolve().parents[1] / "web/team.html"
            if not page.exists():
                return problem(404, "console unavailable")
            return FileResponse(
                page,
                headers={
                    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                    "Referrer-Policy": "no-referrer",
                    "X-Content-Type-Options": "nosniff",
                },
            )
        auth = request.headers.getlist("authorization")
        if len(auth) != 1 or not auth[0].isascii():
            return problem(401, "invalid bearer token")
        identity = None
        for secret, pair in tokens.items():
            if hmac.compare_digest(auth[0], "Bearer " + secret):
                identity = pair
        if identity is None:
            return problem(401, "invalid bearer token")
        role, caller = identity
        if path == "/v1/status":
            return JSONResponse(status(dsn, role, caller))
        if path == "/metrics":
            if role == "agent":
                raise PermissionError
            from team_ops import metrics

            return PlainTextResponse(
                metrics(status(dsn, role, caller)),
                media_type="text/plain; version=0.0.4",
            )
        name = request.path_params["workflow"]
        check_name(name)
        if request.method in ("GET", "HEAD"):
            if role == "agent":
                raise PermissionError
            after = request.query_params.get("after", "0")
            if not re.fullmatch(r"[0-9]{1,19}", after) or int(after) > 2**63 - 1:
                raise ValueError
            with connect(dsn) as db:
                return JSONResponse({"events": events(db, name, int(after))})
        payload = json.loads(body.decode(), object_pairs_hook=unique)
        return JSONResponse(
            execute(dsn, name, role, caller, request.path_params["action"], payload)
        )

    async def endpoint(request):
        try:
            body = bytearray()
            if request.method == "POST":
                if (
                    request.headers.get("content-type", "")
                    .split(";")[0]
                    .strip()
                    .lower()
                    != "application/json"
                ):
                    return problem(415, "expected JSON")
                async for chunk in request.stream():
                    if len(body) + len(chunk) > 2048:
                        return problem(413, "request too large")
                    body.extend(chunk)
            response = await run_in_threadpool(serve, request, body)
            response.headers["Cache-Control"] = "no-store"
            return response
        except PermissionError:
            return problem(403, "forbidden")
        except Conflict as exc:
            return problem(409, str(exc))
        except LookupError:
            return problem(404, "unknown workflow or ticket")
        except (ValueError, RecursionError):
            return problem(400, "invalid request")
        except (psycopg.Error, RuntimeError, subprocess.SubprocessError, OSError):
            return problem(
                503, "service unavailable, check the original operation before retrying"
            )

    return Starlette(
        routes=[
            Route("/", endpoint),
            Route("/healthz", endpoint),
            Route("/metrics", endpoint),
            Route("/v1/status", endpoint),
            Route("/v1/{workflow}/events", endpoint),
            Route("/v1/{workflow}/{action}", endpoint, methods=["POST"]),
        ]
    )


def from_env():
    return create_app(
        os.environ["RATTLE_DATABASE_URL"], load(os.environ["RATTLE_IDENTITIES_FILE"])
    )


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    init = sub.add_parser("init")
    init.add_argument("workflow")
    init.add_argument("manifest")
    init.add_argument("--upstream")
    init.add_argument("--profile")
    resolve = sub.add_parser("resolve")
    resolve.add_argument("workflow")
    resolve.add_argument("ticket")
    resolve.add_argument("cursor", type=int)
    resolve.add_argument("outcome", choices=["success", "failure"])
    resolve.add_argument("--caller", required=True)
    args = parser.parse_args()
    dsn = os.environ["RATTLE_DATABASE_URL"]
    if args.cmd == "init":
        if args.profile and not args.upstream:
            parser.error("--profile requires --upstream")
        initialize(
            dsn,
            args.workflow,
            load(args.manifest),
            upstream(args.upstream, args.profile) if args.upstream else None,
        )
    else:
        identities = credentials(load(os.environ["RATTLE_IDENTITIES_FILE"]))
        if ("operator", args.caller) not in identities.values():
            parser.error("requires a configured operator")
        print(
            json.dumps(
                execute(
                    dsn,
                    args.workflow,
                    "operator",
                    args.caller,
                    args.outcome,
                    {"ticket": args.ticket, "cursor": args.cursor},
                )
            )
        )


if __name__ == "__main__":
    main()
