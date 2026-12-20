# Shared workflows with PostgreSQL

Use this service for a small trusted team. Multiple API processes share one PostgreSQL database. Each workflow has one immutable manifest, one balance and one ordered event stream. The HTTP API never accepts arbitrary tool parameters or caller IDs. The trusted worker can execute an operator-bound MCP tool.

[Credential rotation, incident response and alert delivery](INCIDENT.md) · [Provider recovery pilot](PILOT.md) · [PostgreSQL crash tests](HOST_RECOVERY.md)

## Upgrade from rc.1

Back up the database, stop ingress and all API, approval and worker instances, and check for outstanding grants. With a trusted PostgreSQL service profile targeting that database, run `psql -X -v ON_ERROR_STOP=1 -f team/upgrade-pause.sql` once. For the existing Compose role, run `GRANT UPDATE(paused) ON rattle_workflow TO rattle_api;` as the owner. For custom roles grant that column to the existing state writer only. Deploy the new code on **all** instances before allowing requests. Old binaries ignore pauses. Check the workflow status and history before reopening traffic. New databases already include this change. Do not apply the upgrade to a fresh schema.

## Run locally

Use Python 3.12, Rust 1.92.0 and an empty, private PostgreSQL 16 database. Run these commands from the repository root in an activated virtual environment. Set `RATTLE_DATABASE_URL` using a secret manager or a PostgreSQL service file. The example uses a local Unix socket with an existing database named `rattle_team`.

```sh
export RATTLE_DATABASE_URL='dbname=rattle_team'
export RATTLE_IDENTITIES_FILE="$PWD/local/team.json"
python -m pip install -r requirements.txt -r team/requirements.txt
python build.py
umask 077
mkdir -p local
python - <<'PY'
import json, os, secrets, sys
from pathlib import Path
with open(os.environ["RATTLE_IDENTITIES_FILE"], "x") as f:
    json.dump([{"role": role, "caller": str(i), "token": secrets.token_urlsafe(32)}
               for i, role in enumerate(["agent","operator","auditor"], 10)], f)
with open("local/formatter.json", "x") as f:
    json.dump([sys.executable, str(Path("examples/upstream.py").resolve())], f)
PY
python -m team.service init demo examples/firewall.json
python -m team.service init reports examples/firewall.json --upstream local/formatter.json
uvicorn team.service:from_env --factory --workers 2 --host 127.0.0.1 --port 8793 --no-access-log
```

Open [the console](http://127.0.0.1:8793/) with the operator token from the local file. Give each user only their own token. Use the same identity file on every API and worker host. Restart every instance to rotate keys. The service requires unique decimal caller IDs and unique URL-safe tokens (32–128 characters). Agent IDs must match the ticket sender.

## Try a worker-bound ticket

In another trusted terminal, activate the same environment and set both variables from above. The following example reads only the demo agent token into a one-command environment. The worker host itself must have privileged access to the identity file, database and trusted upstream. Never run the worker in an untrusted agent environment.

```sh
agent_token() {
  python -c 'import json,os; print(json.load(open(os.environ["RATTLE_IDENTITIES_FILE"]))[0]["token"])'
}
RATTLE_AGENT_TOKEN="$(agent_token)" python -m team.worker reports 2
RATTLE_AGENT_TOKEN="$(agent_token)" python -m team.worker reports 2
```

The first invocation formats the report and records success. The second exits nonzero with a denial. Ticket 5 requires approval. Review the exact tool and arguments in the console, approve it and run the worker with ticket 5. For provider-owned confirmation, configure [a required status lookup](RECEIPTS.md) before deployment. By default the worker records a grant before invoking the bound MCP tool. It records success only after a complete, non-error result. A timeout, protocol exception or tool error produces an unknown outcome. Text from a tool remains untrusted.

A crash or lost database connection can leave the phase pending indefinitely. A missing reply, process error or unavailable database never authorizes another dispatch. Stop the original worker, verify the external effect independently and use the operator console to resolve the ticket only when certain. For example, to confirm success for ticket 2 at observed cursor 3 as operator 11, run:

```sh
python -m team.service resolve reports 2 3 success --caller 11
```

This administrative CLI uses the authority of the local database owner. Do not expose it as an agent tool. A failure receipt still consumes quota and an attempt. A worker holds a PostgreSQL session advisory lock to reject concurrent workers and manual receipts during a live dispatch. Use a direct connection or session pooling. After a network partition, a DB lock cannot establish what happened externally. Use a stable upstream idempotency key and reconciliation where available.

## HTTP contract

Send `Authorization: Bearer <token>` and JSON for POST. All tickets are canonical decimal strings. Example requests use the decision-only workflow named demo.

| Request | Identity | Result |
| --- | --- | --- |
| GET /healthz | Public | Database connectivity |
| GET /v1/status | All | Current role and caller. Operators and auditors also see workflows, balances, totals and 100 newest events. Only operators see ticket arguments. |
| GET /metrics | Operator, auditor | Prometheus metrics |
| GET /v1/demo/events?after=0 | Operator, auditor | Up to 100 events after a sequence number in ascending order |
| POST /v1/demo/dry-run | Agent | Send `{"ticket":"2"}`. Inspect would_allow. No authorization or audit append. |
| POST /v1/demo/admit | Agent | Send `{"ticket":"2"}`. Only a freshly committed grant with allowed=true permits a trusted host to call the returned tool with the returned arguments once. |
| POST /v1/demo/unknown | Agent | Report an uncertain result for the pending ticket, e.g. `{"ticket":"2"}`. |
| POST /v1/demo/approve | Operator | Send `{"ticket":"5","cursor":0}` using the current workflow cursor. |
| POST /v1/demo/success or /v1/demo/failure | Operator | Confirm an independently verified receipt for a matching pending ticket with the current cursor. |
| POST /v1/demo/pause or /v1/demo/resume | Operator | Send `{"ticket":"0","cursor":3}` with the current cursor. [Read the operational limits](CONSOLE.md). |
| POST /v1/demo/recover | Operator | Send `{"ticket":"0","cursor":3}` with the current cursor after checking upstream health. |

Operator actions require a fresh numeric cursor. A 409 means refresh and review again. Requests without authorization return 401, and a wrong role returns 403. The agent cannot manually admit or mark unknown on a worker-bound workflow. An admission response lost in transit is ambiguous. Check the original operation before taking any action. History is scoped to one workflow. Never reinitialize a workflow under another name to bypass a pending operation.

## Deployment and verification boundary

Keep the database and service private. Terminate TLS at a trusted proxy, restrict hosts, bound request size and rate, and exclude authorization headers and tool payloads from logs. Use separate deployments for unrelated tenants. Do not put credentials in manifests, commands or arguments. Pin trusted upstream executables and their dependencies on each worker. The initialization role needs schema creation rights. Runtime roles need SELECT on both tables, INSERT on rattle_event and UPDATE only on state, phase, paused and cursor of rattle_workflow. Restrict changes to manifests and event history, protect backups and reconcile before resuming after a restore.

The same gate, receipt and audit transition functions used by the local runtime check the decision inputs. PostgreSQL transactions, lock behavior, API authentication, configuration, client behavior and delivery guarantees are outside the formal proofs. Row locking serializes decisions per workflow. Audit ordinals check append continuity at the tail. They do not authenticate history. External exactly-once execution is outside the service guarantee.

Run integration tests with a separate disposable database. They create named test workflows, including a deliberately inconsistent cursor, and retain them for inspection.

```sh
RATTLE_TEST_DATABASE_URL='dbname=rattle_team_test' python -m unittest -v tests.test_team tests.test_team_worker
```

## HTTP tools and monitoring

A trusted named server can also use Streamable HTTP. Use a protected operator file with an entry such as the following.

```json
{"mcpServers":{"reports":{"type":"http","url":"https://reports.example.org/mcp","token_file":"/run/secrets/reports"}}}
```

Pass `--upstream local/mcp.json --profile reports` to team initialization or the local gateway. Keep the bearer secret in a private file readable only by the worker account. Only the path and endpoint are stored in the binding. Use an operator-controlled HTTPS endpoint without embedded credentials or query. Plain HTTP is limited to loopback IPs without a token. HTTP redirects and environment proxies are disabled. Keep outbound networking restricted at deployment.

Scrape /metrics with an auditor token for Prometheus counts by workflow and event kind, spend in credits, pending and unknown states. Large u64 values may lose precision in Prometheus. Refer to the ledger for exact values.

For optional alerts, run one instance of `python team_ops.py slack --db local/slack.db` or `python team_ops.py telegram --db local/telegram.db` periodically with RATTLE_ORIGIN (HTTPS origin, no trailing slash) and RATTLE_AUDITOR_TOKEN. Supply SLACK_WEBHOOK_URL or TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID through private secret storage. Each new cursor starts at event zero. A crash after delivery may duplicate an alert. Never place secrets in workflow names. Messages contain the configured origin, workflow, ticket, sequence and event type. Review escalations and confirm decisions in the authenticated console. The 1.0 candidate adds a [separate opt-in receiver](APPROVALS.md). See also [policy batches](POLICY.md) and [optional tracing](TELEMETRY.md).
