# Rattle Agent Runtime

[![Native Rattle](https://github.com/asdat/rattle-agent-runtime/actions/workflows/native.yml/badge.svg)](https://github.com/asdat/rattle-agent-runtime/actions/workflows/native.yml) [![Composition and adapters](https://github.com/asdat/rattle-agent-runtime/actions/workflows/check.yml/badge.svg)](https://github.com/asdat/rattle-agent-runtime/actions/workflows/check.yml) [Apache 2.0](LICENSE)

An AI agent asks to spend 25 credits on a tool call. Two reviewers approved it. The budget covers it. But the payload is restricted and the destination is external. **The entire request fails.** Both balances, the attempt counter and the ticket sequence stay unchanged.

This local reference runtime combines eight Rattle libraries with [Quota Pool](quota/src/lib.rt). A trusted operator defines a finite workflow in a manifest. The agent can submit only a ticket number. The runtime decides whether to authorize one dispatch. Your host performs the operation and records the outcome.

## Try Rattle Agent Firewall

[Interactive firewall](https://asdat.github.io/rattle-agent-runtime/firewall.html) · [Full rules lab](https://asdat.github.io/rattle-agent-runtime/) · [Observe local tickets](SHADOW.md)

The interactive demo runs three compiled Rattle rules in your browser. Try a public payload with the wrong approval, then replay an approved ticket. No call leaves the simulator.

On the main branch, [shadow mode](SHADOW.md) lets a trusted host mirror ticket attempts against a local SQLite gateway. It cannot authorize execution. The [pause drill](team/PAUSE.md) and [24-hour test harness](team/SOAK24.md) target disposable PostgreSQL installations. These additions are available from source after rc.5.

## Pilot release · 1.0.0-rc.5

[Compare component versions](deploy/README.md#compare-runtime-versions-before-enabling-traffic) · [Check a restored ledger](deploy/README.md#compare-a-restored-ledger-with-a-trusted-checkpoint) · [Sustained load](team/LOAD.md#sustained-run) · [Kubernetes pilot](.github/workflows/kind.yml)

[Operator controls](team/CONSOLE.md) · [100-client drill](team/LOAD.md) · [Shared budget proofs](proof/TEAM.md) · [Client profiles](FIREWALL.md#install) · [Upgrade PostgreSQL](team/README.md#upgrade-from-rc1)

**Upgrade every API, worker, approval receiver and operator host before using [provider receipts](team/RECEIPTS.md).** Earlier releases ignore the binding. The SQLite gateway does not support it. Pause prevents future grants on one workflow. A previously authorized tool can still run.

[Team console tour](https://asdat.github.io/rattle-agent-runtime/team-guide.html) · [Compose and Helm](deploy/README.md) · [Review a policy batch](team/POLICY.md) · [Chat approvals](team/APPROVALS.md) · [Tracing](team/TELEMETRY.md) · [Review checklist](SECURITY.md)

Run a private pilot with synthetic tools. External audits and site-specific validation remain open. The release candidate includes separate approval webhooks, optional OTLP traces and atomic deployment of reviewed policy bundles.

[Cross-runner restore](team/CROSS_RUNNER.md) · [Loss of a database VM](team/NODE_LOSS.md) · [Database crash recovery](team/HOST_RECOVERY.md) · [Provider receipts](team/RECEIPTS.md) · [Inventory reservation pilot](team/PILOT.md) · [Incident response](team/INCIDENT.md) · [Candidate review](REVIEW.md)

## Team service 0.5

Share workflow decisions across PostgreSQL-backed instances. The team console separates operators, agents and auditors. Workers can call bound stdio and Streamable HTTP tools. [Set up a team](team/README.md) · [Integration checks](https://github.com/asdat/rattle-agent-runtime/actions/workflows/team.yml)

## Recovery and preview

Preview the cost before dispatch, keep uncertain outcomes locked and reconcile a matching receipt. [Recovery guide](FIREWALL.md#uncertain-outcomes) · [Retry lab](RETRY.md) · [Verified recovery kernel](recovery/src/lib.rt)

[Claude Code and Codex crash trials](CRASH_LAB.md) · In 16 paired runs the provider saved 12 reports. One client said a saved report had never been generated.

Import a trusted MCP stdio profile, list tools, bind tickets in YAML and review decisions in the local dashboard. Use a fresh process for isolation or opt into session reuse for one trusted caller.

[Operator guide](https://asdat.github.io/rattle-agent-runtime/guide.html) · [Benchmarks](BENCHMARKS.md) · [Download 0.5.0](https://github.com/asdat/rattle-agent-runtime/releases/tag/v0.5.0)

![Local decision dashboard with sample tickets](examples/dashboard.png)

[**Open the browser Playground**](https://asdat.github.io/rattle-agent-runtime/) · [Install the proxy](FIREWALL.md) · [Read the failure walkthrough](ARTICLE.md) · [Download 0.2 REST clients](https://github.com/asdat/rattle-agent-runtime/releases/tag/v0.2.0)

The optional MCP proxy takes responsibility for dispatch. It binds a ticket to an operator-defined upstream tool and arguments. Run `./install.sh` with Python 3.12 and Rust 1.92.0 to prepare the demo and generate settings for Claude Code, Codex, Cursor and Gemini CLI. [Client evidence and limits](CLIENTS.md)

[Delegation](delegation/src/lib.rt), [Escalation](escalation/src/lib.rt) and [Multi-Agent](multiagent/src/lib.rt) bring the proxy to twelve admission checks. [Audit Log](audit/src/lib.rt) checks the sequence of events. [Transaction](transaction/src/lib.rt) checks stage advancement. The proxy uses its own database. The nine-rule service below remains available separately.

## Try it locally

Use Python 3.12 and Rust 1.92.0 on Linux or macOS. Run these commands from the repository root. The CLI, HTTP service and simulator need only the Python standard library and rustc.

```sh
python3.12 build.py
python3.12 server.py demo
```

Open [the local simulator](http://127.0.0.1:8788). Select **Restricted data** to see a single veto. Reset and change the cost to 120 to draw 20 units from the shared balance. The simulator uses the compiled rules on fresh examples and never opens a workflow database.

![The Data Firewall veto leaves private and shared funds unchanged](examples/simulation.png)

## Run a persistent workflow

```sh
python3.12 server.py init examples/demo.json
python3.12 server.py admit 1          # restricted data, denied
python3.12 server.py admit 2          # granted, 75 private units remain
python3.12 server.py finish 2 failure # operator records failure
python3.12 server.py admit 2          # replay, denied
python3.12 server.py admit 3          # fresh attempt at stage one
python3.12 server.py finish 3 success
python3.12 server.py admit 5          # stage two
python3.12 server.py finish 5 success
python3.12 server.py status
```

Each workflow has its own SQLite file. Use `--db path/to/file.db` before the subcommand. Initialization refuses to overwrite an existing workflow. Start a new example with a fresh file. The default is `local/workflow.db`.

## Nine gates and one decision

| Library | Admission rule |
|---|---|
| [Retry Guard](retry/src/lib.rt) | Issue one attempt within a stage budget, including the first call. |
| [Circuit Breaker](breaker/src/lib.rt) | Block parallel calls and stop admission at the failure threshold until operator recovery. |
| [Idempotency](dedup/src/lib.rt) | Accept strictly increasing tickets in one durable stream. |
| [Secret Guard](secret/src/lib.rt) | Bind a secret to one recipient and enforce its ordered clearance. |
| [Sandbox](sandbox/src/lib.rt) | Authorize a nonempty half-open byte range on one resource. |
| [Workflow](workflow/src/lib.rt) | Propose exactly the next stage and stop at the final stage. |
| [Consensus](quorum/src/lib.rt) | Require two of three fixed independent voter slots to endorse the same positive ticket. |
| [Data Firewall](firewall/src/lib.rt) | Only public data may reach an external model, within the permitted region. |
| [Quota Pool](quota/src/lib.rt) | Consume private funds first and cover the shortfall within the per-call draw limit. |

Each directory is a separate Bazel library. [Decision](decision/src/lib.rt) requires all nine flags to equal one. [Engine](engine.py) applies the proposals together. The quota source comes from [asdat/rattle-quota-pool at a131455](https://github.com/asdat/rattle-quota-pool/tree/a1314555818234982e78b5ef5595299e4fd1d669) under Apache 2.0.

## Connect an agent

See [the integration guide](INTEGRATION.md) for REST, MCP over stdio, Python, TypeScript, OpenAI Agents SDK and LangChain. The two transports can share a workflow file. Only a trusted operator may finish a ticket or recover the breaker.

## What the proofs cover

- [Native Rattle](.github/workflows/native.yml) builds sixteen original libraries with AnTT. Their total functions specify acceptance, rejection and returned values. The workflow runs when native sources or build rules change.
- [Z3](proof/verify.py) checks all unsigned 64-bit inputs against independent specifications. It checks contracts and overflow, compares restricted source semantics with checked Rust MIR, then drives the same pure composition and receipt functions used by the host with symbolic inputs. The 80 queries, including [serialized team decisions](proof/TEAM.md), [recovery](proof/recovery.py) and [proxy composition](proof/proxy.py), include atomic denial, exact debit, increasing tickets, single flight, receipt binding, exhaustion and stage order.
- [Sixteen deliberately broken rules](proof/mutations.py) must each produce a counterexample. [Integration tests](tests/test_runtime.py) exercise real adapters, twelve simultaneous requests against one ticket and a process restart. The [expected transcript](VERIFICATION.txt) and downloadable CI evidence make the checks reproducible.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
npm install --prefix build/js --ignore-scripts typescript@5.9.3
PATH="$PWD/build/js/node_modules/.bin:$PATH" ./check.sh
```

Use Node 22. For the optional browser test install Playwright with Chromium, then run `node tests/demo.cjs`. For native proofs use the [pinned setup action](.github/workflows/native.yml) on Linux and run `./native.sh` with RATTLE_HOME set.

## Trust boundary

This is a research release for trusted local hosts. The executable uses the contract-erased Rust subset. The proof assumes the compiler, solver, small interpreters and accurate host inputs. It does not certify machine code, serialization, SQLite, authentication, UI, model behavior or external side effects. An authorization can be consumed before a crash. Reconcile uncertain outcomes with the provider before recording a result. The host must enforce the decision at the point of dispatch.

[All Rattle projects](https://github.com/asdat/awesome-rattle) · [Release history](https://github.com/asdat/rattle-agent-runtime/releases)
