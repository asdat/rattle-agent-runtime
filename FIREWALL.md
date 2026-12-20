# Rattle Agent Firewall

[Playground](https://asdat.github.io/rattle-agent-runtime/) · [Failure walkthrough](ARTICLE.md) · [Release](https://github.com/asdat/rattle-agent-runtime/releases/tag/v0.5.0)

This local stdio proxy exposes **dispatch_ticket**. Each decimal ID selects an immutable action on one trusted upstream MCP server. The demo server formats report titles. No model key is required. The existing [HTTP and MCP admission clients](INTEGRATION.md) remain available for separate workflows. Their databases cannot be used interchangeably.

## Install

From the unpacked source with Python 3.12, venv and Rust 1.92.0 run `./install.sh`. This creates a virtual environment and a fresh demo database if absent. It prints registration commands without changing existing client settings.

- **Claude Code** — run the printed Claude command or merge the generated `build/clients/.mcp.json` into trusted project settings.
- **Codex** — run the printed Codex command or merge `build/clients/codex.toml` into your MCP configuration.
- **Cursor** — merge `build/clients/cursor.json` into `.cursor/mcp.json` and enable the server.
- **Gemini CLI** — merge the server entry from `build/clients/gemini.json` into the [MCP settings](https://geminicli.com/docs/tools/mcp-server/) in `.gemini/settings.json` in a trusted workspace. Keep approval prompts enabled.
- **Other stdio clients** — use the absolute virtual environment interpreter and arguments from the generated JSON.

All four profiles target the same demo caller and database. Do not overwrite another configuration or assume that switching clients resets ticket history. Run `.venv/bin/python -m unittest tests.test_profiles` after building to exercise discovery, a grant and a denied replay for each parsed launch command with a fresh database. This checks stdio through the Python MCP SDK. It does not automate the four client interfaces. See [live client observations](CRASH_LAB.md).

Use a separate operating system identity or restricted host for real actions. A local agent with shell access to the database, operator tools, credentials or upstream executable can bypass the policy. Do not expose that access.

## Try two stages

Call `dispatch_ticket` with `{"ticket":"2"}` in your MCP client. The demo returns REPORT / STAGE 1. A second call with the same ticket fails. Try ticket 5. It requires a human decision. In a separate trusted terminal inspect the exact action before approving it.

```sh
.venv/bin/python gateway.py inspect 5
.venv/bin/python gateway.py approve 5
```

Retry ticket 5. The client should now receive REPORT / STAGE 2. Inspect or replay the records with `gateway.py audit` or `gateway.py verify` using the same interpreter. CLI approval records a trusted operator assertion. It does not authenticate a human independently.

## Run with Docker

Load the Linux amd64 image from the release using `docker load -i firewall-linux-amd64.tar.gz` or build locally with `docker build -t ghcr.io/asdat/rattle-agent-runtime:v0.5.0 .`. Keep the same persistent volume across sessions.

```sh
image=ghcr.io/asdat/rattle-agent-runtime:v0.5.0
docker run --rm -v rattle-demo:/data "$image" init examples/firewall.json
docker run --rm -i -v rattle-demo:/data "$image" serve 10
```

The second command is the stdio process to launch from a trusted client. Run separate operator commands with the same volume and image. The container runs as UID 10001.

## Bind your own server

Create a trusted JSON file with an argv array such as `["/opt/tools/bin/python", "/opt/tools/report.py"]`. Use the same absolute command at initialization and dispatch. Start a separate workflow with a copy of [the manifest](examples/firewall.json) customized for that server. Do not put credentials in the command, manifest or tool arguments. Use a protected launcher for upstream secrets.

```sh
.venv/bin/python gateway.py --db local/team.db --upstream local/argv.json init local/team.json
.venv/bin/python gateway.py --db local/team.db --upstream local/argv.json serve 10
```

The host binds the authenticated caller ID when starting the process. One upstream stdio session is created per granted call. Only text output is forwarded. Use synchronous tools with explicit completion semantics. Treat returned text as untrusted.

For Streamable HTTP see [HTTP tools](team/README.md#http-tools-and-monitoring).

## Import a profile and review decisions

Use a trusted JSON mcpServers or TOML mcp_servers entry with command and args. Discovery starts the executable and lists the first page of tools. Check the pagination flag before treating it as a complete list. Review the schemas and edit a copy of [policy.yaml](examples/policy.yaml) to bind specific tools and arguments. Only load operator-controlled files. Keep secrets in a protected wrapper.

```sh
proxy() {
  .venv/bin/python gateway.py --db local/profile.db --upstream local/mcp.json --profile reports "$@"
}
proxy discover
proxy init local/policy.yaml
proxy serve 10 --reuse
```

Omit --reuse for fresh processes. Reuse starts the upstream when the session opens and preserves process state across grants. Never share that session across callers. See [measurements and methodology](BENCHMARKS.md).

In another terminal run `.venv/bin/python gateway.py --db local/profile.db dashboard`. Open the private loopback URL printed to the terminal. Anyone with access to that URL on the host can read decisions. The read-only view shows balances, counts and filters on the latest 100 events. Use the CLI to approve tickets. Never publish or forward the link.

## Five new rules

| Module | Contract | Host responsibility |
| --- | --- | --- |
| [Delegation](delegation/src/lib.rt) | Requested right ≤ delegated right ≤ parent right. Current Unix time must precede both deadlines. | Map rights to an ordered hierarchy on the same resource. |
| [Escalation](escalation/src/lib.rt) | Risk at or above the threshold requires an exact approval. | Assign risk and protect the approval CLI. |
| [Multi-Agent](multiagent/src/lib.rt) | Caller, receiver and channel match the authorized directed route. Self-handoffs fail. | Authenticate principals and bind the actual peer. |
| [Transaction](transaction/src/lib.rt) | Only a matching successful receipt advances the stage. | Reconcile crashes and remote side effects. |
| [Audit Log](audit/src/lib.rt) | Each ordinal advances the expected predecessor by one. | Protect the log and maintain an external checkpoint if necessary. |

Twelve admission rules combine the first three with the original nine. Audit and Transaction govern separate transitions. The audit covers bound decisions, approvals, recovery and receipts. Invalid input or an unknown binding can fail before a decision is stored. Replay detects gaps and inconsistent snapshots, with no tamper-proof storage guarantee.

## Uncertain outcomes

Preview ticket 2 for caller 10 with `.venv/bin/python gateway.py dry-run 2 10`. It reads a snapshot and never reserves quota. Admission checks run again when the agent dispatches.

A successful admission spends quota and one attempt before dispatch. A timeout, protocol error or crash can leave a pending ticket. Version 0.4 treats an upstream tool error or incomplete response as uncertain too. Inspect `.venv/bin/python gateway.py status` and the read-only dashboard. Stop dispatch, check the original operation with the provider and wait for a definitive receipt. Only then run `.venv/bin/python gateway.py reconcile 2 success --reference report/1` or substitute failure for a confirmed failure. Use a nonsecret receipt ID. Local operator commands trust the supplied evidence.

Use one canonical database path on a local POSIX filesystem and retain its .receipt.lock sidecar. Manual settlement takes an exclusive advisory lock against active dispatches. A provider can still be working after local cancellation. The [recovery proof](proof/recovery.py) checks matching, conclusive decisions and retained quota. It assumes correct receipt attribution and serialized state. It does not cover locks, provider effects or transport.

 Never resend merely because a reply was lost. After resolving a series of failures use `gateway.py recover` only after a health check. An expired or exhausted workflow needs a new trusted manifest and database.

[Proof queries](proof/proxy.py) cover pure state transitions. Authentication, time, storage, transport, configuration and tool behavior are assumptions. This is a research release.
