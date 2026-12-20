# Operator incident drill

The team service reads identities at startup. **Each old replica can still accept revoked credentials until it is stopped or isolated.** New credentials alone cannot revoke existing grants.

## Respond to a lost reply or suspected access problem

1. Block ingress to affected API and callback instances and stop producers. Isolate worker hosts. If authorized operator access is still reliable, pause the workflow and confirm the stored status from a separate session. Even denied calls advance the revision. If pause repeatedly returns 409, quiesce the traffic first and refresh.
2. Preserve the affected workflow name, ticket, deployment revision, event sequence and provider reference in private incident storage. Restrict access to the responder and an independent reviewer. Avoid sharing raw database dumps or credentials. Capture the old audit head before a restore.
3. For credential replacement, change the identity file on every API, worker and chat receiver. Remove obsolete sender bindings and rotate any affected upstream, database, callback, notification and tracing credentials at their issuers. Deploy with ingress closed. Verify individually on **every** replica that a retired test credential returns 401, a new credential has the intended role and unauthorized actions return 403. Confirm no old instances are reachable.
4. Check for an active worker and verify the external effect independently against the immutable ticket arguments and provider key. A missing row on a delayed replica is inconclusive. Keep an ambiguous operation locked. Reconcile only a matching conclusive outcome. If the restored ledger predates the grant, keep dispatch disabled until every missing action is accounted for.
5. Confirm the last known event and current balance. Review outstanding approvals and test the alert route with synthetic data. Resume only after the incident owner records the evidence and decision. Reopen traffic gradually and watch pending counts, denial rates and delivery gaps.

## Alerts and retention

The poller reports unknown outcomes, approvals, escalation requests, failures, breaker recovery, pauses and resumes. It commits its cursor after successful delivery. Failed delivery leaves the event eligible for redelivery. A receiver can deduplicate by origin, channel, workflow and sequence. A cursor rewind requires investigation. An alert is never a receipt.

Use opaque workflow names. Alerts include workflow, origin, event number, kind and ticket. They omit tool arguments, tokens and provider output. Restrict chat membership and review external retention. [Optional traces](TELEMETRY.md) have a separate lifecycle. Before a pilot, record the owner, access list, retention window and deletion procedure for the identity file, database, backups, logs, traces and notification history. Do not truncate a live event stream or remove pending evidence. Retire a workflow as a unit after reconciliation and any required record hold. Confirm old backups and exported copies follow the same policy.

## Automated coverage

[The sandbox test](../tests/test_operations.py) uses two ASGI instances, a disposable PostgreSQL database and synthetic identities. It checks the partial rotation window, complete replacement, an alert receiver returning HTTP 503, retry, pause and resume delivery, checkpoint persistence across polls and omission of a marker from auditor status and messages. The HTTP receiver listens only on loopback. The Slack and Telegram adapters have separate [simulated tests](../tests/test_ops.py). Actual workspace delivery and on-call response require a designated sandbox destination and responder.

## Confirm a real sandbox alert

Choose a dedicated non-production destination with its owner. The [drill](alert_drill.py) previews a synthetic alert without contacting a service unless the send flag is set. Use one channel. Never paste credentials into chat, a GitHub issue or command arguments.

```sh
python -m team.alert_drill telegram
```

For Telegram, use a dedicated test bot and a private test chat. Set both `RATTLE_SANDBOX_TELEGRAM_BOT_TOKEN` and `RATTLE_SANDBOX_TELEGRAM_CHAT_ID` in the process environment. The drill never falls back to production credentials. After verifying the destination, run once.

```sh
python -m team.alert_drill telegram --send-to-sandbox
```

For Slack substitute `slack` and set `RATTLE_SANDBOX_SLACK_WEBHOOK_URL`. If staging Telegram settings locally, `.env.telegram.local` at the repository root is ignored by Git. Restrict its permissions to the owner, load the values with your environment manager and clear them after the drill. Python does not load the file automatically.

Each invocation makes at most one send attempt. On timeout, check the destination before any retry. The provider response alone cannot establish that an operator saw the message. Have the designated responder independently return the test reference from the message. Record the revision, channel type, timestamps, reference and responder confirmation privately. Remove the test credentials from the environment after the drill. Do not retain tokens or the message history in CI.
