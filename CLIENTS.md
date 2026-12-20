# Client compatibility evidence

Use [the installer](FIREWALL.md#install) to generate absolute commands. For independent trials use a fresh database and a dedicated trusted project for each host. The generated profiles use the same demo identity and ticket history by default. Keep the upstream and database outside the authority of untrusted agents.

## Live observations

- [Claude Code 2.1.212 and Codex CLI 0.173.0](CRASH_LAB.md) took part in the 16 paired fault trials. The observed response to a lost connection can disagree with the tool's effects.
- **Gemini via Antigravity CLI 1.6.1** used model gemini-4-neon-low. The project used the generated Gemini server entry in [the workspace MCP configuration](https://antigravity.google/docs/mcp/?tab=cli) at `.agents/mcp_config.json`. A session-only permission allowed the specific demo tool. A first run without that permission stopped before any gateway event.
- **Cursor project configuration via Grok Build 1.0.92** used only the generated project entry in `.cursor/mcp.json` for this tool. [Grok Build supports this format](https://docs.grok.com/build/features/mcp-servers). Its MCP doctor discovered one tool after explicit trust of the isolated fixture. The client reported correcting an unqualified tool name before the call reached the gateway. This exercises the configuration in a compatible CLI. The graphical editor was tested separately.
- **Cursor.app graphical editor**, displayed as Grok Build, first reported the local tool unavailable. Under Customize → MCPs the project server was disabled. Enabling only that entry exposed one tool. In a new editor chat the first call returned REPORT / STAGE 1 and the second returned a denial. The original disabled setting was restored.

Each of the last three hosts used a fresh synthetic workflow. A first request for ticket 2 returned REPORT / STAGE 1. An intentional replay was denied with dedup, workflow and quota. For each host, gateway verification showed three events, one completed stage, no pending operation and balances of 75 personal and 50 shared credits. The models are not used in CI.

## Offline inference fixture

The original Gemini CLI 0.72.0 connected but rejected live inference for the available individual account. The [automated test](tests/gemini_cli.py) runs the actual CLI with a temporary home, a dummy credential, a loopback [model endpoint](https://geminicli.com/docs/reference/configuration/) and the generated server configuration. It scripts the model's function call, checks the result returned through the CLI and verifies a denied replay against the ledger. Only the isolated demo server receives automatic trust. Do not copy its trust settings to a user profile.

Run after building the policy with the Gemini CLI version above on PATH.

```sh
python -m unittest tests.test_profiles
python -m tests.gemini_cli
```

The profile test exercises all four generated commands via the Python MCP SDK. Neither test establishes model reliability or end-user deployment isolation.
