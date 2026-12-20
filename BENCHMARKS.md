# Local MCP benchmarks

The same [driver](benchmark.py) ran on macOS ARM64 and a [GitHub-hosted Linux x86-64 runner](https://github.com/asdat/rattle-agent-runtime/actions/runs/50623524728) at 91679ba. All calls are serial. Each measurement verifies the result. No LLM, external API or provider latency is involved.

| Platform | Workload | Samples | Median ms | p95 ms | Calls/s |
|---|---|---:|---:|---:|---:|
| macOS | Admission rules | 200 | 7.224 | 7.640 | 138.85 |
| macOS | Deny and log | 200 | 10.482 | 11.165 | 95.42 |
| macOS | MCP with a fresh process | 30 | 328.982 | 357.603 | 2.99 |
| macOS | MCP with session reuse | 30 | 18.977 | 20.277 | 52.84 |
| Linux | Admission rules | 200 | 1.830 | 2.051 | 537.97 |
| Linux | Deny and log | 200 | 4.299 | 4.974 | 213.92 |
| Linux | MCP with a fresh process | 30 | 688.579 | 1181.393 | 1.37 |
| Linux | MCP with session reuse | 30 | 9.945 | 16.413 | 92.77 |

## Method

The first two workloads discard five warmups each. The rules run through the checked Rust driver. The denial path includes the SQLite transaction, a mismatched caller and an audit record. The two MCP workloads use a persistent downstream client and a fresh ledger each. Each granted ticket invokes the same local report formatter and commits a receipt. The first call is a warmup. Fresh mode starts a separate Python MCP server on each call. Reuse starts it once before timed calls. Reported rates are sequential operation counts divided by total measured seconds. p95 uses nearest rank.

Peak resident memory across the run, measured by getrusage in MiB, was 74.5 for the driver and 78.2 for the largest child on macOS. On Linux the corresponding values were 76.8 and 80.6. These separate high-water marks do not measure simultaneous total memory or per-mode cost.

This small sample illustrates the cost of starting the fixture process. Results vary with host load and upstream work. The sample does not predict production throughput. Reusing an upstream process also preserves its state. Keep each session within one trusted caller and one workflow.

[macOS JSON](examples/benchmark-macos.json) · [Linux JSON](examples/benchmark-linux.json)

## Reproduce

After `./install.sh`, run `.venv/bin/python benchmark.py --samples 200 --calls 30`. The verification workflow also uploads build/benchmark.json for each successful run.

## Team contention and restore drill

On a local macOS ARM64 host with PostgreSQL 16.2, 12 threads submitted 120 admission requests for the same ticket in one workflow. The direct ledger calls used new database connections. One grant, 119 denials and a single 25-credit debit were recorded. Median time was 152.26 ms, p95 was 154.42 ms and throughput was 77.94 calls/s. This deliberately contended sample does not measure HTTP or upstream latency.

The drill marks the granted ticket unknown, creates a PostgreSQL dump and restores it into a second database. It checks the policy digest, snapshots and recent events, refuses another dispatch, records a synthetic success and checks that a subsequent retry is still refused. A stale backup from before an external effect needs independent provider reconciliation.

Run as a non-root user on a disposable test machine after building the rules and installing team dependencies. Put the PostgreSQL 16 server tools including pg_config on PATH and run `python -m tests.restore_drill`. The test starts its own socket-only cluster under a private temporary directory. Never use live credentials or a production database for this exercise.
