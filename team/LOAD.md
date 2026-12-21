# PostgreSQL contention and worker recovery

The [team workflow](../.github/workflows/team.yml) runs [this drill](../tests/load_drill.py) on PostgreSQL 16. Download the `team-load` artifact for that runner's measurements. For local reproduction, follow the [team setup](README.md) through the build step and point `RATTLE_TEST_DATABASE_URL` at a **disposable** database using an account that can create tables. Run from the repository root.

```sh
python -m tests.load_drill
```

The drill creates 25 uniquely named workflows and leaves them in the test database for inspection. Discard the database after use.

## Admissions under contention

100 threads with distinct synthetic caller IDs start together. Five agents compete for each of 20 independent workflows. Each agent submits its own eligible first-stage ticket 100 times. A dedicated pool of 32 database workers serves queued requests. Each caller waits for its result before submitting again. Each request opens a fresh connection, locks its workflow and executes the compiled policy through the team ledger.

The first grant leaves its workflow pending throughout the burst. The drill checks all 10,000 audit snapshots, caller and ticket bindings, consecutive cursors, and agreement between responses and stored grants. It requires exactly 20 grants and 9,980 denials. Each workflow must spend 25 personal credits once and keep its 50 shared credits untouched.

Timing includes queueing for a slot and connection setup. It excludes fixture setup, audit inspection and the restart check. The median and nearest-rank p95 describe this denial-heavy workload. HTTP, authentication, model calls, successful tool throughput and replication are outside the measurement.

## Sustained grant and settlement sequence

Four additional workflows run concurrently. Each completes 50 stages without a scheduled pause. Every fifth stage first records a failure, then succeeds on a fresh ticket. In total the drill checks 240 grants, 200 successes and 40 failures. Each grant costs 25 credits. Each workflow starts with 30 private credits and 1,470 shared credits, so its second grant draws from both balances. The drill checks every event, including charges on failure, and requires all four workflows to finish idle with both balances exhausted. The synthetic receipts measure the ledger path only. This short run cannot establish long-term capacity.

## CI reference targets

The JSON report records each observed value, maximum and `met` flag in `reference_targets`. Inspect misses and repeat on comparable hardware. Performance varies across shared runners, so a missed target leaves the measurements available. Accounting, cursor and replay checks remain hard assertions.

| Measurement | Reference maximum |
| --- | ---: |
| Contention admission p95 including queue and connection | 1,000 ms |
| Waiting for a database slot p95 | 750 ms |
| Longest wait for a database slot | 5,000 ms |
| Opening a PostgreSQL connection p95 | 250 ms |
| Mixed grant and receipt pair p95 | 500 ms |
| Python harness peak resident memory | 512 MiB |
| Combined PostgreSQL table growth during both workloads | 64 MiB |

Slot wait ends when a database worker starts the request. Connection time wraps the ledger's connect call. The report also includes the longest slot wait because p95 can hide rare stalls. In the [earlier semaphore run](https://github.com/asdat/rattle-agent-runtime/actions/runs/50675171169), p95 slot wait rounded to zero while one caller waited 56.3 seconds. A thread could immediately reacquire a slot ahead of its peers. That queue existed in the measurement harness only. Compare the scheduling methods separately. The percentiles describe separate distributions and cannot be summed. Mixed pairs each include two connections. Peak RSS covers the parent process lifetime on Linux and macOS and excludes PostgreSQL and subprocesses. Table growth uses the change in `pg_total_relation_size` for the event and workflow tables, including indexes and TOAST, from just after each fixture setup through audit inspection. Existing free space can absorb writes. Use an isolated database to avoid unrelated change. WAL and backups are excluded. Set separate targets for the deployment workload.

## Separate post-effect crash

A trusted worker invokes a synthetic MCP formatter that appends and syncs one line per call without deduplication. The test process exits abruptly after a successful tool response, immediately before saving its receipt. A fresh worker retries the same ticket while pending. After confirming the single durable effect, the harness submits a success receipt as an operator and starts another fresh worker with the same ticket.

Both retries must be denied. The audit must read grant, denial, success, denial with one effect, one 25-credit charge, one completed stage and no pending dispatch. The PostgreSQL server stays online throughout this check. See the [restore drill](../tests/restore_drill.py) for snapshot recovery.

## Batched policy evaluation

The gateway builds inputs for the nine core gates and three contextual rules separately, then evaluates them in one rules process. The decision still uses only the nine core votes. Contextual checks retain their own thresholds and vetoes. [The equivalence test](../tests/test_batch.py) compares decisions, resulting state and all votes with separate evaluations.

In two local macOS ARM64 runs of the queued workload, the previous version (9fad576) took 87.86 seconds with 1,128.92 ms p95 latency and 752.84 ms p95 slot wait. The batched version took 61.24 seconds with 691.85 ms p95 latency and 459.80 ms p95 slot wait. Both had 20 grants, 9,980 denials and the expected 500 credits charged. These single observations do not establish a general speedup.

## Sustained run

The [manual workflow](../.github/workflows/soak.yml) repeats the full burst, mixed workload and worker restart in a single Python process against the same disposable database for at least ten minutes and at least three batches. Each batch creates fresh workflow names. The database accumulates rows between batches. The report retains individual measurements and lists missed reference targets separately from failed correctness assertions. After uploading the report the workflow fails if any target was missed. This is a sequence of bursts with setup and inspection gaps. It cannot establish a capacity rating for steady production traffic.

## Admission cost and release history

The [rc.4 tag run](https://github.com/asdat/rattle-agent-runtime/actions/runs/50698417199) missed the one-second admission p95 target in seven of eight batches. The worst p95 was 1,197.78 ms. All accounting assertions passed. The tag was withheld from GitHub Releases.

In rc.5 each admission still locks its workflow and reads the database clock, exact approval and event head after that lock. These three reads share one SQL statement. The audit rule runs in the same driver invocation as the fresh policy rules. Only the pure decision function over nine vote bits is memoized within a process. It never caches a caller, authorization, ticket, policy, balance or receipt. The [truth-table test](../tests/test_batched.py) checks all 512 patterns against the compiled decision. Restart every process when replacing rule binaries. This optimization assumes immutable binaries for the process lifetime. The SQL and driver batching are covered by integration tests outside the symbolic proof.
