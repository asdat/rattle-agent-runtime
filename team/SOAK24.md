# One-day PostgreSQL endurance test

Use an isolated, awake host running a **disposable local PostgreSQL 16 cluster**.
The PostgreSQL data directory must be visible to the test process. Use a single
volume for tables and WAL. Run on a clean revision, record the commit, OS,
CPU, memory, PostgreSQL version and storage configuration alongside the report.
The test writes many millions of events and never clears them. Do not point it
at a service database or a shared development cluster.

## Start with one batch

Use Python 3.12 in a fresh virtual environment, Rust 1.92.0 and local peer
authentication. The test role needs DDL access and permission to read the
PostgreSQL data_directory setting. From the repository root, set PGDATA to the
actual cluster directory and configure the local socket via PGHOST if necessary.

```sh
python -m pip install -r team/requirements.txt mcp==2.4.0
python build.py
python -m unittest tests.test_soak24
createdb rattle_soak
export RATTLE_TEST_DATABASE_URL='dbname=rattle_soak'
python -m tests.soak24 --smoke --pgdata "$PGDATA" --output build/smoke.jsonl
tail -1 build/smoke.jsonl
```

Check for **smoke_complete**. Estimate storage from the two growth_bytes maps
in the batch record multiplied by 86400 divided by elapsed seconds. Allow
additional room for WAL, worker fixtures, indexes, logs and safety margin.
Monitor free space externally throughout the run.

## Run on the dedicated host

```sh
python -m tests.soak24 --day --pgdata "$PGDATA" --output build/day.jsonl
tail -1 build/day.jsonl
```

One process continuously repeats the [load profiles](LOAD.md) with fresh
workflow names in the same database. Each batch exercises 10,000 contested
admissions, mixed settlements and a worker restart. The 24-hour clock includes
fixture setup, checks and report writes. Traffic varies between phases.

Each JSON line is flushed and synced. A reference target miss, assertion,
database error, changed PostgreSQL start time, or less than 2 GiB free at a
probe fails the run. The harness checks the ten-minute batch limit **after**
each batch. Have a supervisor stop the job if progress stalls for ten minutes.
Ctrl-C interrupts the run. Preserve partial logs for diagnosis. Output files
are exclusive and cannot be resumed. Do not combine reports across hosts.

Require exit status zero and a final **passed** event with elapsed at least
86400, cumulative admissions and mixed grants, and worst measurements across
all batches. A smoke run or a missing final record cannot satisfy this check.
This measures a synthetic local workload. Independent deployment testing and
review remain separate.
