"""Inspect a serialized OTLP batch at a disposable loopback collector."""

import importlib.util
import os
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch


def available():
    try:
        return (
            importlib.util.find_spec("opentelemetry.sdk.trace") is not None
            and importlib.util.find_spec("opentelemetry.exporter.otlp.proto.common")
            is not None
            and importlib.util.find_spec("psycopg") is not None
        )
    except ModuleNotFoundError:
        return False


@unittest.skipUnless(available(), "requires team/requirements.txt and team/otel.txt")
class Telemetry(unittest.TestCase):
    def test_explicit_endpoint(self):
        from team.telemetry import _collector, from_env

        for bad in [
            "http://example.org/v1/traces",
            "https://user:token@collector/v1/traces",
            "https://collector/v1/traces?token=123",
            "https://collector/v1/traces#x",
            "http://127.0.0.1/other",
        ]:
            with self.assertRaises(ValueError):
                _collector(bad)
        self.assertEqual(
            _collector("https://collector/v1/traces").hostname, "collector"
        )
        with (
            patch("team.telemetry.plain_app", return_value=self),
            patch.dict(os.environ, {}, clear=True),
        ):
            self.assertIs(from_env(), self)
            os.environ.update(
                OTEL_SDK_DISABLED="true", OTEL_EXPORTER_OTLP_TRACES_ENDPOINT="bad"
            )
            self.assertIs(from_env(), self)

    def test_allowlist(self):
        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
            ExportTraceServiceRequest,
        )
        from starlette.testclient import TestClient

        from team.service import create_app
        from team.telemetry import from_env

        batches = []

        class Sink(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                batches.append(
                    (
                        self.path,
                        self.headers,
                        self.rfile.read(int(self.headers["Content-Length"])),
                    )
                )
                self.send_response(200)
                self.end_headers()

        app = create_app(
            "unused", [{"role": "agent", "caller": "10", "token": "a" * 32}]
        )

        async def wrapped(scope, receive, send):
            if scope.get("path") == "/boom":
                raise RuntimeError("private-exception")
            return await app(scope, receive, send)

        with HTTPServer(("127.0.0.1", 0), Sink) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with (
                    patch("team.telemetry.plain_app", return_value=wrapped),
                    patch.dict(
                        os.environ,
                        OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=f"http://127.0.0.1:{server.server_port}/v1/traces",
                        OTEL_RESOURCE_ATTRIBUTES="name=private-resource",
                        OTEL_SDK_DISABLED="false",
                    ),
                    TestClient(from_env()) as client,
                ):
                    result = client.post(
                        "/v1/private-name/admit?k=private-query",
                        json={"ticket": "private-body"},
                        headers={
                            "Authorization": "Bearer private-secret",
                            "baggage": "test=private-context",
                            "traceparent": "00-" + "a" * 32 + "-" + "b" * 16 + "-01",
                        },
                    )
                    self.assertEqual(result.status_code, 401)
                    with self.assertRaisesRegex(RuntimeError, "private-exception"):
                        client.get("/boom")
            finally:
                server.shutdown()
                thread.join()
        spans = []
        for path, headers, raw in batches:
            self.assertEqual(path, "/v1/traces")
            self.assertNotIn("Authorization", headers)
            self.assertEqual(headers["Content-Type"], "application/x-protobuf")
            self.assertNotIn(b"private-", raw)
            for resource in ExportTraceServiceRequest.FromString(raw).resource_spans:
                self.assertEqual(
                    [a.key for a in resource.resource.attributes], ["service.name"]
                )
                for scope in resource.scope_spans:
                    spans.extend(scope.spans)
        self.assertEqual(
            [s.name for s in spans], ["POST /v1/{workflow}/admit", "GET /other"]
        )
        self.assertFalse(spans[0].parent_span_id)
        self.assertFalse(spans[1].events)
        self.assertEqual(spans[1].status.code, 2)
        self.assertEqual(
            {a.key for a in spans[0].attributes},
            {"http.request.method", "http.route", "http.response.status_code"},
        )
