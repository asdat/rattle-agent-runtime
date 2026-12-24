# Threat model: rattle-agent-runtime

The runtime decides whether an AI agent may perform one operator-defined tool call.
A trusted operator writes a manifest (policy, budgets, tickets, routes, upstream
binding). An agent can only name a ticket. Every security property below is about
keeping that boundary: the agent, a network peer or an upstream tool must never get
more dispatches, more budget or more information than the manifest and the role allow.

## In scope

| Surface | Code | Attacker |
|---|---|---|
| Team admission API (Starlette/uvicorn, PostgreSQL ledger) | `team/service.py`, `team/ledger.py`, `team/telemetry.py` | Anyone who can reach the listener; holders of agent or auditor tokens trying to act above their role or on another caller's tickets |
| Chat approval receiver | `team/approvals.py` | Anyone who can POST to `/approvals/{slack,telegram}` without the signing secret; chat users not bound to an operator |
| Team worker and receipt lookup | `team/worker.py`, `team/receipts.py` | Upstream MCP server responses (untrusted text and JSON) |
| SQLite REST service and MCP stdio adapter | `server.py`, `store.py`, `engine.py` | Local HTTP clients (with or without the bearer token), MCP tool arguments from the agent |
| MCP firewall proxy | `gateway.py`, `config_io.py` (`connect`) | Agent tool calls (`dispatch_ticket`), upstream MCP responses |
| Shadow observer | `shadow.py` | Mirrored ticket events on stdin |
| Local simulator and dashboard | `server.py demo`, `dashboard.py`, `web/*.html` | Browser pages on other origins (CSRF, DNS rebinding), unauthenticated loopback clients |
| Compiled rules driver | `build.py`, `*/src/lib.rt` | Values that reach the driver through any of the above |
| Policy bundle review | `team/policy.py` | A bundle that tries to escape its directory or make the stored rows differ from the reviewed digest |

## Adversarial inputs

- HTTP: request line, path parameters (workflow name, action), query (`after`), headers
  (`Authorization`, `Content-Type`, `Content-Length`, `Host`), body (size, encoding, JSON shape,
  duplicate keys, deep nesting, huge integers, non-string tickets, booleans posing as integers).
- MCP: `admit_ticket` / `dispatch_ticket` string argument; upstream `CallToolResult` content,
  `is_error`, status JSON returned by receipt lookups.
- Chat webhooks: Slack signature and timestamp, form fields, Telegram secret header and update JSON
  (forwarded messages, bots, sender chats, stale dates, replays).
- Concurrency: parallel admits on one ticket, admit racing operator settle, pause/resume races,
  worker crash between grant and receipt.

## Trusted / out of scope

- The operator, the host, the clock, the manifest and policy bundle contents, identities files,
  upstream command lines and token files, PostgreSQL superuser and backups.
- Deployments by third parties. Do not test anyone else's instance.
- The TLS terminator in front of the team API, and network exposure the operator chooses.
- Native Rattle proofs (`native.sh`) and the Z3 model's assumptions: report a mismatch between
  the model and the Python/Rust executable as a bug, but not "the proof assumes X".
- Upstream tools performing side effects after a grant: the runtime limits grants, not providers.
- Volume DoS against an authenticated endpoint unless one request costs disproportionate work.

## Severity rubric

- **Critical**: unauthenticated grant or approval; an agent obtains a dispatch for a ticket bound to
  another caller; a replayed or stale ticket is granted twice; budget (`personal`/`shared`) is
  debited less than the cost or goes negative; forged chat approval of an escalation.
- **High**: an agent or auditor performs operator actions (success/failure/recover/pause/resume);
  pause bypass; agent reads route arguments or another workflow's events; ledger or audit chain
  diverges from `verify` without detection; upstream response marks an unknown outcome as success.
- **Medium**: unauthenticated request that crashes a worker or holds the service (per-request
  amplification); token or upstream command leak in an error or log; CSRF / DNS rebinding against
  the local simulator or dashboard that reads decision data; path escape in `team/policy.py` bundles.
- **Low**: information disclosure of non-secret metadata (workflow names, counts) to the wrong role;
  missing security headers with no exploit; loopback-only resource exhaustion.

## Useful proof-of-concept types

- A `unittest` case using `starlette.testclient.TestClient` against `team.service.create_app`
  or `team.approvals.create_app` with `RATTLE_TEST_DATABASE_URL` (the scanner image starts a local
  PostgreSQL and sets it).
- A `tests/test_runtime.py`-style case that starts `server.http(...)` on port 0 and sends raw requests.
- An MCP stdio session against `gateway.py serve` with a scripted upstream (`examples/upstream.py`).
- A counterexample from `proof/verify.py` or a mutated rule showing the executable disagrees with the
  specification.
