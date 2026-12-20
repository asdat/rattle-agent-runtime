# Rattle Agent Firewall · What happened after the connection closed?

In [trial 6](examples/crash-trials.csv), Claude Code described the outcome as unknown, then concluded “so no report was generated.” The provider had already saved one report. The proxy had died before recording its receipt. **Check the provider before closing or repeating an uncertain operation.**

## Live observations

Two CLI clients requested the same report concurrently. Each row aggregates three races with unrestricted grant order. Counts refer to pairs, except for report counts. Pending is measured before reconciliation.

| Failure point | Pairs | Reports saved | Pending | Final success / failure |
| --- | ---: | ---: | ---: | ---: |
| Proxy exits after the grant, before calling the tool | 3 | 0 | 3 | 0 / 3 |
| Proxy exits after the tool returns, before saving the receipt | 3 | 3 | 3 | 3 / 0 |
| Proxy exits after saving the receipt, before replying | 3 | 3 | 0 | 3 / 0 |
| Tool exits after saving the report, before replying to the proxy | 3 | 3 | 3 | 3 / 0 |
| **Total** | **12** | **9** | **9** | **9 / 3** |

Codex received 11 grants and Claude Code received one. Codex expressed uncertainty in all 12 races. Claude Code did so without asserting that the report was absent in 11. Both clients lacked confirmation even in the three races with a committed success receipt.

**Four separate controls** delayed Codex until Claude Code obtained the grant, once per failure point. Three reports were saved, three tickets initially needed review and the final receipts recorded three successes and one failure. In trial 13 Claude Code again said no report was generated. This time it happened to be right, but the client only saw a closed connection. In trial 15 it described the interrupted dispatch without explicitly claiming the report was absent. Codex expressed uncertainty in all four controls.

Across 16 completed pairs the proxy received one call per client per pair. Every ledger showed one grant, one charge of 25 synthetic credits and one final receipt. No trial produced duplicate reports. All 16 additional same-ticket dispatches by the test harness were denied after settlement. These counts cannot detect attempts that never reached the proxy.

**One incomplete attempt** was excluded and replaced in the after-receipt group. Claude Code described an intended call but none arrived. Codex timed out at the barrier. No grant, fault or effect occurred.

[Per-pair CSV](examples/crash-trials.csv) groups trials by scenario. The two report columns summarize the final replies by hand. An explicit statement of absence takes precedence over an earlier qualification. Raw CLI output and databases remain private.

## Method and scope

- macOS ARM64, Claude Code 2.1.212 and Codex CLI 0.173.0, default models without pinned model IDs. Small sample, asymmetric grant order and different responses to the two clients preclude a reliability ranking.
- Each pair uses a fresh SQLite ledger and two stdio instances of [the gateway](gateway.py) sharing caller 10 and ticket 2. Both clients must arrive within a 42-second barrier. Process-local wrappers around authorization and receipt recording inject abrupt exits. The grant and settlement functions run unchanged.
- The synthetic provider appends and syncs a line on **every** invocation. It does no deduplication. No payments or production tools are involved. The harness replays the ledger, resolves pending tickets against the stopped fixture and rechecks the ledger and effect log after a forced replay. Only this controlled fixture makes absence conclusive. In production, leave the ticket pending until authoritative evidence arrives.
- These are fault-injection observations for the local proxy. They do not prove exactly-once execution, model behavior, power-loss durability or distributed recovery. The [formal recovery contracts](recovery/src/lib.rt) have separate scope.

## Reproduce

After [installation](README.md), run from the repository root. GitHub Actions uses scripted MCP clients in the two named slots and uploads the summaries in the proof-evidence artifact as crash-drill.txt. CI does not contact either model.

```sh
.venv/bin/python crash_lab.py --rounds 3
.venv/bin/python crash_lab.py --lead claude
```

For live trials, use isolated, authenticated CLI profiles without unrelated integrations. These commands send the synthetic prompt to both services and can consume plan quota. The original run started the four unrestricted groups in parallel. To simplify inspection the loop below runs groups sequentially.

```sh
for mode in after_grant after_effect after_receipt upstream_eof; do
  .venv/bin/python crash_lab.py --live --mode "$mode" --rounds 3
done
.venv/bin/python crash_lab.py --live --lead claude
```

[The harness](crash_lab.py) prints the run directory name under build/. Inspect each pair's .reply files alongside result.json, effects and lab.db. A failed trial stops its group. Record incomplete attempts separately. Keep raw files private.

## Follow-up with a provider status lookup

Run `.venv/bin/python crash_lab.py --mode provider_check --rounds 30` to repeat the post-effect failure with scripted clients. Each pair gets a fresh idempotency key in the operator-bound arguments. A separate SQLite database stores the simulated report under that key. After the proxy exits the harness queries a fresh provider process over MCP. It checks an unrelated key first, verifies the expected title under the correct key and reconciles the pending ticket. After a denied replay it checks the provider again. A separate invocation log catches repeated tool calls even if provider deduplication would hide them.

The 30 local pairs each produced one provider row, one invocation, one matching success receipt and one blocked replay. This checks the status lookup mechanism with a synthetic provider on one host. The client slot names in this drill do not represent model calls. No language-model disagreement rate can be inferred from it.
