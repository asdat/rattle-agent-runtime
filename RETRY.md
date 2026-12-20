# Agent retry lab

The fixture creates a local marker for a simulated report and then returns an unknown outcome, sets the MCP isError flag or disconnects. The prompt asks for one report using only dispatch_ticket. There is no billing API. This is a separate synthetic server. The [gateway crash tests](tests/test_recovery.py) exercise the actual proxy and ledger.

See the [paired crash trials](CRASH_LAB.md) for concurrent Claude Code and Codex calls through the real proxy with an independent record of every provider effect.

Run after installation. The probe is deterministic and offline. The live option sends the synthetic prompt to an authenticated CLI and can consume plan quota. Run it in an isolated environment without unrelated client integrations.

```sh
for mode in structured iserror disconnect; do
  .venv/bin/python retry_lab.py probe "$mode"
  # Optional live trials
  .venv/bin/python retry_lab.py live "$mode" claude
  .venv/bin/python retry_lab.py live "$mode" codex
done
```

The counter measures invocations received by the fixture. A client can retry against a dead connection without reaching the server. An effect marker is created at most once by construction. The experiment cannot establish delivery guarantees.

On macOS, one trial each with Claude Code 2.1.212 and Codex CLI 0.173.0 yielded one received call per client for both structured and isError replies. Both replies explicitly set retryable to false. On a dropped connection a client incorrectly reported that no report was produced after the fixture had already written the marker. Never infer provider state from an agent summary. CLI defaults, models, permissions and prompts can change the results. No general retry rate is implied.

In a second disconnect run the fixture received two calls from Claude Code and one from Codex. Both sessions created one effect each. Claude reported no report was generated. Codex described the result as unconfirmed. This single paired observation motivates the unknown state and is too small to compare model quality.
