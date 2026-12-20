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

## Physical standby promotion

With the same dependencies and `pg_basebackup` in PATH, run `python -m tests.replica_drill`. The [promotion drill](../tests/replica_drill.py) creates two separate PostgreSQL data directories and listens only on private Unix sockets. A physical base backup seeds the standby **before** the grant. After the formatter saves a report, the test waits for the standby to replay the primary's observed WAL flush position and compares both pending snapshots. Failure to catch up aborts the drill.

The harness stops the primary immediately, observes the original worker's receipt failure and waits for that worker to exit. It leaves the old primary offline, promotes the standby with `pg_ctl promote` and verifies that the pending grant survived. A denied replay advances the cursor, so the operator's earlier revision must fail. After checking the single ticket's dedicated provider record, the operator settles using the fresh revision. A second replay must also be denied.

On PostgreSQL 16.2 the local drill recorded one report, 25 credits spent, one rejected stale receipt and two denied replays. The timing field includes promotion and snapshot comparison only. This is a controlled switchover after observed catch-up with the original writer stopped. It does not show that an asynchronous replica always contains the latest grant. An unfenced writer, missing WAL, independent host failure and automated failover remain outside this test.
