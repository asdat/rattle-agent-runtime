# AI review of Rattle Agent Firewall 1.0.0-rc.2

**Recommendation at [ada7e1d](https://github.com/asdat/rattle-agent-runtime/tree/ada7e1d609f35a1dddc04ec825a0822aaa589811) — continue controlled pilots.** This AI review covers the published candidate and its archived evidence. Independent human review remains open. Later changes require their own evidence.

## Results

I verified the three archive checksums, compared the archived results with the tagged verification manifest and replayed all 80 named SMT queries using Z3 4.15.4. Every query returned UNSAT. The manifest also records 16 detected mutations. I reran the four launch configurations through the Python MCP SDK on macOS ARM64 with Python 3.12.12 and MCP 2.4.0. Discovery, dispatch and replay denial passed for each.

| Archived observation | Limit on interpretation |
| --- | --- |
| 100 callers, 32 database slots, 20 workflows, 10,000 admissions, 20 grants, 500 credits charged, p95 561.55 ms | The first grant stayed pending in each workflow. This measures a denial-heavy ledger workload. |
| One saved report and two blocked replays after worker exit | The database stayed online during this drill. |
| 16 scripted crash pairs, 12 effects and 16 denied replays. Another 30 status checks produced 30 effects and 30 denied replays. | These are synthetic fixtures. Live model observations appear separately in the [crash report](CRASH_LAB.md). |

The [team model](proof/TEAM.md) assumes serialized durable commits for a single workflow. The solver checks the encoded claims. The transaction, pause and cursor guards are abstractions. In [the implementation](team/ledger.py), even a denial advances the cursor, so a busy workflow can reject a pause as stale. If conflicts persist, stop new traffic at ingress, refresh, submit the pause and verify its recorded state. Existing grants may still execute.

## Evidence still needed at this revision

- An [independent review](https://github.com/asdat/rattle-agent-runtime/issues/1) of the release commit, dependencies, proof assumptions, identity and callback handling, and worker isolation.
- A representative pilot with cancellation, host or replica loss, network interruption, restored state and independent provider reconciliation. Record recovery time, queueing, storage and resource use against targets for the deployment.
- Sandbox evidence of alert delivery and access revocation, with retention, redaction and incident procedures reviewed. The [chat tests](tests/test_approvals.py) simulate requests.
- For end-to-end client claims, record an actual Cursor editor dispatch and a Gemini model call. The [profile test](tests/test_profiles.py) exercises the server commands.

## Reproduce the review

Use the tagged checkout after building its runtime. Place all four [release assets](https://github.com/asdat/rattle-agent-runtime/releases/tag/v1.0.0-rc.2) in an empty directory identified by ASSETS. Activate the project environment.

```sh
set -eu
(cd "$ASSETS" && shasum -a 256 -c SHA256SUMS)
evidence=$(mktemp -d)
tar -xzf "$ASSETS/rattle-agent-runtime-v1.0.0-rc.2-evidence.tar.gz" -C "$evidence"
cmp VERIFICATION.txt "$evidence/results.txt"
test "$(grep -c ' UNSAT$' VERIFICATION.txt)" = 80
while read -r name result; do
  [ "$result" = UNSAT ] || continue
  test "$(z3 -T:30 "$evidence/build/$name.smt2")" = unsat
done < VERIFICATION.txt
cat "$evidence/team-load.json" "$evidence/build/crash-drill.txt" "$evidence/build/provider-check.txt"
python -m unittest -v tests.test_profiles
```
