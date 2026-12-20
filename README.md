# Rattle Agent Runtime

Eight decision libraries and a joint admission rule for AI agents, with [Quota Pool](https://github.com/asdat/rattle-quota-pool) at a131455. Apache 2.0.

- [Retry Guard](retry/src/lib.rt) — Issue one attempt within a stage budget, including the first call.
- [Circuit Breaker](breaker/src/lib.rt) — Block parallel calls and stop admission at the failure threshold until operator recovery.
- [Idempotency](dedup/src/lib.rt) — Accept strictly increasing tickets in one durable stream.
- [Secret Guard](secret/src/lib.rt) — Bind a secret to one recipient and enforce its ordered clearance.
- [Sandbox](sandbox/src/lib.rt) — Authorize a nonempty half-open byte range on one resource.
- [Workflow](workflow/src/lib.rt) — Propose exactly the next stage and stop at the final stage.
- [Consensus](quorum/src/lib.rt) — Require two of three fixed independent voter slots to endorse the same positive ticket.
- [Data Firewall](firewall/src/lib.rt) — Only public data may reach an external model, within the permitted region.
- [Agent Runtime](decision/src/lib.rt) — Commit only on nine explicit approvals.
