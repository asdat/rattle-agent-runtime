"""Opt-in OTLP/HTTP spans with an explicit, low-cardinality field allowlist."""

import http.client
import logging
import os
import re
from urllib.parse import urlsplit

from team.service import from_env as plain_app


def _collector(endpoint):
    parts = urlsplit(endpoint)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.port == 0
        or parts.path != "/v1/traces"
        or any(c in endpoint for c in ("?", "#", chr(92)))
        or not re.fullmatch(r"[!-~]+", endpoint)
        or (parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "::1"))
    ):
        raise ValueError("use an HTTPS collector or loopback IP at /v1/traces")
    return parts


def _provider(endpoint):
    from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import (
        BatchSpanProcessor,
        SpanExporter,
        SpanExportResult,
    )

    target = _collector(endpoint)
    client = (
        http.client.HTTPSConnection
        if target.scheme == "https"
        else http.client.HTTPConnection
    )

    class Exporter(SpanExporter):
        def export(self, spans):
            # One request per batch. Never follow redirects or copy ambient headers.
            conn = client(target.hostname, target.port, timeout=2)
            try:
                payload = encode_spans(spans).SerializeToString()
                conn.request(
                    "POST",
                    target.path,
                    body=payload,
                    headers={"Content-Type": "application/x-protobuf"},
                )
                with conn.getresponse() as response:
                    if response.status == 200:
                        return SpanExportResult.SUCCESS
            except (OSError, http.client.HTTPException):
                pass
            finally:
                conn.close()
            logging.getLogger(__name__).warning("OTLP batch delivery failed")
            return SpanExportResult.FAILURE

    provider = TracerProvider(
        resource=Resource({"service.name": "rattle-team"}), shutdown_on_exit=False
    )
    provider.add_span_processor(
        BatchSpanProcessor(
            Exporter(),
            max_queue_size=512,
            max_export_batch_size=128,
            schedule_delay_millis=2000,
        )
    )
    return provider


def _route(path):
    if path in ("/", "/healthz", "/metrics", "/v1/status"):
        return path
    match = re.fullmatch(
        r"/v1/[^/]+/(events|admit|dry-run|unknown|approve|success|failure|recover)",
        path,
    )
    return "/v1/{workflow}/" + match[1] if match else "/other"


def instrument(app, provider):
    from opentelemetry.context import Context
    from opentelemetry.trace import SpanKind, StatusCode

    tracer = provider.get_tracer("rattle.team")

    async def traced(scope, receive, send):
        if scope["type"] == "lifespan":
            try:
                await app(scope, receive, send)
            finally:
                provider.shutdown()
            return
        if scope["type"] != "http":
            return await app(scope, receive, send)
        method = scope["method"]
        if method not in ("GET", "POST", "HEAD"):
            method = "OTHER"
        route = _route(scope["path"])
        # New root without baggage, traceparent, exception recording or ambient context.
        span = tracer.start_span(
            method + " " + route,
            context=Context(),
            kind=SpanKind.SERVER,
            attributes={"http.route": route, "http.request.method": method},
        )
        completed = False

        async def relay(message):
            if message["type"] == "http.response.start":
                status = message["status"]
                span.set_attribute("http.response.status_code", status)
                if status >= 500:
                    span.set_status(StatusCode.ERROR)
            await send(message)

        try:
            await app(scope, receive, relay)
            completed = True
        finally:
            if not completed:
                span.set_status(StatusCode.ERROR)
            span.end()

    return traced


def from_env():
    app = plain_app()
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    if not endpoint or os.environ.get("OTEL_SDK_DISABLED", "").lower() == "true":
        return app
    return instrument(app, _provider(endpoint))
