# Team console operations

Open the root URL of the [team service](README.md) over HTTPS or loopback. Operators can review and act. Auditors can inspect the status, budget and decision log. Refresh to fetch a new snapshot. The time at the top is the last successful refresh. Each decision applies to the selected workflow and the revision you reviewed.

## Inspect spending

The budget bar shows the share of the initial workflow credits already charged. The amount left combines private and shared balances. When a grant consumes the last private credit, further spending draws on the shared pool subject to the policy ceiling. Charges remain in the ledger after failures and while outcomes are unknown. The totals count internal credits, independent of provider billing.

Select **Needs approval** for unapproved tickets above the last granted ID whose risk meets or exceeds the review threshold. This includes future stages. Check the caller, tool and arguments against the trusted manifest. The estimate shows how a grant would debit the current balances. Approving neither reserves credits nor bypasses the other checks.

## Stop a workflow

1. Choose **Pause workflow**. Verify the name and revision, tick the confirmation and select **Confirm pause**. Verify the **Paused** status after refresh. A stale revision can reject the change. If denials keep changing the revision, [stop ingress](INCIDENT.md) and refresh. If the reply is lost, reconnect and check the status before trying again.
2. A committed pause blocks new grants and approvals for that workflow. Other workflows keep running. Previously granted work may still execute. For a system-wide stop, have the deployment owner block requests and stop all producers and workers.
3. Preserve the ledger and provider evidence. Verify any open receipt independently after stopping the original worker. Record a known outcome while paused. Leave an uncertain operation unresolved.
4. Review earlier approvals, which persist across the pause. The automatic circuit breaker operates independently. Verify upstream health before resetting it. After incident review, select **Resume workflow**, confirm and check the status.

See the [recovery drill](../deploy/README.md#recovery-drill) for deployment steps. The [browser checks](../tests/team-console.cjs) use a mock service at mobile and desktop widths. The [live smoke test](../tests/team_live.py) exercises pause, settlement, resume and approval against PostgreSQL.
