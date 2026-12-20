# Optional chat approvals

The default installation has no inbound chat endpoint. Use alerts with private console review whenever possible. A separate service can accept explicit approvals from named operators. Enabling this delegates approval authority to the configured chat identities. Use dedicated private rooms, a separate app per environment and a restricted database role. Do not enable chat approvals for money movement.

## Operator workflow

An escalation alert includes the workflow, event number, ticket and a console link. Open the private console, verify the host and inspect the exact ticket, arguments, price and recipient. Opening a link never approves anything. To approve ticket 5 in workflow reports when its escalation denial is event 3, use one of the following commands in the designated room.

- Slack `/rattle-approve reports 5 3`
- Telegram `/rattle_approve reports 5 3`

The receiver checks the source, mapped operator, event, ticket and current cursor. Only a matching escalation at the latest revision can be approved. A second delivery or intervening event invalidates that revision. The action records approval only. Dispatch still requires fresh admission. If a response is missing, inspect the audit before any further action. Never forward a command or infer authority from a display name.

## Setup

Prepare a protected RATTLE_CHAT_BINDINGS JSON file. Replace these examples with exact platform IDs as strings. Each operator must exist in the same RATTLE_IDENTITIES_FILE used by the team service. Configure only the channels in use.

```json
[
  {"channel":"slack","workspace":"T123","room":"C456","user":"U789","operator":"11"},
  {"channel":"telegram","workspace":"","room":"-100123456","user":"123456789","operator":"11"}
]
```

Set RATTLE_DATABASE_URL, RATTLE_IDENTITIES_FILE and RATTLE_CHAT_BINDINGS on a trusted host. Supply secrets through the secret manager. Run `uvicorn team.approvals:from_env --factory --host 127.0.0.1 --port 8794 --no-access-log`. Publish only the configured POST path through a rate-limited HTTPS reverse proxy. Preserve the raw body and a single copy of each verification header. Limit request bodies to 16 KiB, use accurate time and exclude request data from logs.

- Slack requires SLACK_SIGNING_SECRET and a [slash command](https://docs.slack.dev/interactivity/implementing-slash-commands/) pointing to /approvals/slack. The receiver follows [Slack request verification](https://docs.slack.dev/authentication/verifying-requests-from-slack/).
- Telegram requires a dedicated bot with a random URL-safe TELEGRAM_WEBHOOK_SECRET of at least 32 characters. Pass the same secret_token to [setWebhook](https://core.telegram.org/bots/api#setwebhook) for /approvals/telegram with message updates only. Use direct messages with the bot. Rejecting invalid messages can cause redelivery. Monitor webhook errors and keep a separate console access path.

The receiver checks that requests are within five minutes. It depends on trusted provider delivery, stable identifiers and uncompromised platform accounts. Reusing the same credentials across deployments may authorize the wrong environment. Test in isolation before enabling. The automated test uses simulated provider requests and real PostgreSQL. No live messaging account is required.
