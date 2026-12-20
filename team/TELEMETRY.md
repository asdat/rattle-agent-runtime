# Optional team HTTP traces

Configure [team mode](README.md) first. Use a private, trusted OpenTelemetry Collector listening for OTLP/HTTP protobuf on a loopback interface or an HTTPS endpoint. Limit collector access and retention. Even aggregate route patterns and precise request timing can reveal operational activity.

Run from the repository root in the team virtual environment. Set the same database and identity variables as in team mode.

```sh
python -m pip install -r team/otel.txt
export OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:4318/v1/traces
uvicorn team.telemetry:from_env --factory --host 127.0.0.1 --port 8793 --no-access-log
```

The normal team factory has no tracing. The optional factory also runs without instrumentation when the explicit traces endpoint is absent or OTEL_SDK_DISABLED is true. Keep ASGI lifespan enabled so the batch processor flushes on graceful shutdown.

The adapter sends batches using HTTP POST to the exact /v1/traces path. It requires HTTPS except on 127.0.0.1 and ::1. Embedded credentials, query strings and redirects are unsupported. It does not import custom headers, resource attributes or proxy settings from the environment. If the destination requires authentication, configure it on a trusted local collector.

Each HTTP request starts a new server span with an allowlisted method and route template. Unknown paths become /other. The only span attributes are the method, route and HTTP status code when available. Server errors and exceptions set error status. Exports include standard span IDs, timestamps, instrumentation scope and the fixed service name rattle-team. The wrapper omits workflow and caller names, ticket IDs, arguments, balances, headers, raw URLs, request and response bodies, stack traces and exception text. It ignores inbound trace context and baggage. Separate server logs and third-party instrumentation require their own privacy review.

The in-memory queue holds up to 512 spans. Each export attempts a batch of at most 128 spans once with a two-second socket timeout and accepts HTTP 200 without inspecting partial acceptance. Slow or offline collectors can lose traces. Use the PostgreSQL event stream for reconciliation.

## Verify the payload

```sh
python -m pip install -r team/requirements.txt -r team/otel.txt
python -m unittest -v tests.test_telemetry
```

The tests use a temporary loopback collector and decode the protobuf payload. They check a rejected request with synthetic sensitive fields and an exceptional request, without a database or external collector.
