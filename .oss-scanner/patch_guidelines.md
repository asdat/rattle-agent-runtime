# Patch guidelines

- Keep fixes narrow. Do not change the manifest format, the HTTP/MCP response shapes or the
  Rattle rule sources unless the fix requires it, and do not weaken an existing check.
- Add a regression test next to the related tests in `tests/` (`test_runtime.py`, `test_gateway.py`,
  `test_team.py`, `test_approvals.py`, ...). Team tests need PostgreSQL and skip without
  `RATTLE_TEST_DATABASE_URL`.
- If you change a `*/src/lib.rt` rule or `engine.py`, `gateway.py` composition, run the proofs too:
  they are part of `check.sh`, and `VERIFICATION.txt` must still match its output.
- Run the full suite:
  `docker build -f .oss-scanner/Dockerfile -t oss-rattle-agent-runtime . && docker run --rm --network none oss-rattle-agent-runtime`
  or locally `PATH="$PWD/build/js/node_modules/.bin:$PATH" ./check.sh` with Python 3.12, Rust 1.92.0,
  Node 22 and `pip install -r requirements.txt -r team/requirements.txt -r team/otel.txt`.
- No formatter is enforced in CI; match the surrounding style (Black-compatible Python, 4-space indent).
- Use English in code, comments and commit messages.
