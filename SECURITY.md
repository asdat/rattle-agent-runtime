# Security and release readiness

This release candidate supports controlled pilots with synthetic tools. No independent audit or production certification has been completed. Do not put bank credentials, production customer data or irrevocable external actions behind the sample configuration.

## What must be trusted

- The operator controls the clock, identities, policy, classification, arguments, upstream executable, network and host. Bind each agent to its own allowed tickets. Prevent direct upstream access. Treat upstream text as untrusted.
- Keep PostgreSQL private, require verified transport, separate administration from runtime, restrict credentials and protect backups. A privileged database owner can rewrite history. Keep a separate checkpoint if the threat model includes administrator compromise.
- Denial preserves quota in the modeled decision. A committed grant consumes quota even if execution never starts. The lock and ticket order limit dispatch in a single workflow. They cannot establish provider success, prevent independent direct requests or stop an action already accepted remotely.
- The dashboard and API are separate trust boundaries. Restrict access to identified operators. Never use a shared token for unrelated people. Use encrypted transport, a trusted origin, request limits and rotation across all replicas. Keep chat receivers and telemetry disabled until reviewed.
- Agent prompts and output are not evidence of provider state. A lost reply requires operator reconciliation. A restored or copied database may have stale ticket history.

## Review before a stable release

1. Independently review the model assumptions, proof drivers, input parsing, roles, secret lifecycle, callback binding and worker isolation. Include the release commit and dependency versions in the review record.
2. Run a private pilot with representative tools. Exercise timeouts, cancellation, concurrent workers, replica failure, network partitions, backup restore, upstream idempotency and stale approvals.
3. Set workload-specific latency and concurrency targets. Measure queueing, storage growth, recovery time and resource limits under sustained traffic. The formatter benchmark covers only a local serial workload.
4. Verify alert delivery and access revocation with sandbox accounts. Check retention, redaction and incident response. Review any hosted environment separately before enabling external access.

Report sensitive issues privately to the maintainer. Never include a live token, receipt, customer argument or database dump in public issues.
