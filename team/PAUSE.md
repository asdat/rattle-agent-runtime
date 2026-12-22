# Pause under contention

The [team integration workflow](../.github/workflows/team.yml) runs
[the drill](../tests/pause_drill.py) against PostgreSQL 16. For a local run,
build the rules with `python build.py`, install `team/requirements.txt` and set
`RATTLE_TEST_DATABASE_URL` to a **disposable** PostgreSQL database. Run
`python -m tests.pause_drill` from the repository root. Each run creates a
unique workflow with synthetic data and leaves it in the test database.
No MCP tool is called.

The drill uses four waves of 16 simultaneous clients on one workflow.
Each admission opens a separate database connection.

1. An initial policy denial advances the cursor. An operator using the previous cursor must fail to pause during another wave of denials.
2. Race a refreshed pause against another wave. If a denial commits first, the operator must refresh again after the callers drain. The JSON artifact records which outcome occurred in `pause_race`.
3. With the pause confirmed, send 16 otherwise eligible requests. Race 16 more against a resume using the now stale cursor. All 32 must fail solely because of the pause.
4. Check every committed event against the pause sequence and the initial state, including both budgets. Resume at the latest cursor and require a grant for the same eligible ticket.

A successful run checks the safety boundary at the committed pause. It
provides no upper bound on the time needed to acquire a fresh cursor. In an
incident, stop incoming requests if conflicts persist, refresh, submit the
pause and verify its recorded state. Previously granted work may still run.
See the [incident procedure](INCIDENT.md) for recovery.
