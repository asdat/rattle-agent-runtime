# PostgreSQL crash recovery with an outstanding tool call

[Team integration](../.github/workflows/team.yml) runs a [disposable drill](../tests/host_recovery.py) and publishes the counts in the `host-recovery` artifact. The test starts its own PostgreSQL cluster in a private temporary directory with only a Unix socket. It ignores existing PostgreSQL and Rattle connection settings. Both immediate shutdowns target the temporary data directory.

## Reproduce

From the repository root as an unprivileged user, build the runtime and install the team dependencies and MCP SDK as in the [team setup](README.md). Put PostgreSQL 16 server tools including `initdb` and `pg_ctl` on PATH. No database URL, account credentials or model subscription are required.

```sh
python -m tests.host_recovery
```

1. The worker commits one grant for 25 credits. A synthetic MCP formatter appends and syncs one line on every call, without deduplication. The test holds the worker just before writing its success receipt.
2. The harness stops PostgreSQL with `pg_ctl -m immediate`, releases the worker and requires its receipt write and a fresh dispatch to fail. The server restarts on the same storage. Its complete operator-visible workflow snapshot must match the pending snapshot.
3. Four fresh worker processes race 500 replays of the same ticket. Some encounter a busy advisory lock. Others acquire the lock and receive a ledger denial. Only ledger decisions create events.
4. After the original worker has exited, the harness checks the independent formatter record. Acting as operator, it submits a matching success receipt at the current revision. A second immediate shutdown, offline dispatch attempt and restart must preserve this settlement.
5. Four fresh processes race another 500 replays. The drill checks all event sequence numbers, event kinds and balances. It requires one grant, one saved report, one success receipt, one completed stage and 25 spent credits.

## Local observation and limits

A local PostgreSQL 16.2 run produced 25 ledger denials and 475 lock conflicts before settlement, then 23 denials and 477 conflicts after settlement. The split varies with scheduling. Both groups must reject every replay. The recorded cycle times include the outage probes, restart and snapshot comparison.

This test exercises PostgreSQL crash recovery with synchronous commits, fsync and full-page writes enabled. The formatter and ledger run on one host. It does not simulate loss of disks, whole-host power failure, network partitions, replica promotion or a stale backup. The operator action uses a local test fixture. A real operator must establish the provider outcome independently before settling an outstanding grant.
