# Security policy

## Supported versions

| Version | Supported |
|---|---|
| `main` and the latest `1.0.0-rc` tag | Yes |
| Earlier release candidates and 0.x releases | No, upgrade first |

## Reporting a vulnerability

Report privately through GitHub: [open a security advisory](https://github.com/asdat/rattle-agent-runtime/security/advisories/new). Do not open a public issue for a suspected vulnerability. Never include a live token, receipt, customer argument or database dump.

Include the revision, the transport (REST, team API, MCP stdio or HTTP, chat receiver, simulator), the configuration you used and a minimal reproducer. The [threat model](.oss-scanner/threat_model.md) lists what is in scope.

What to expect: an acknowledgement within 7 days, an assessment within 14 days, and a fix or a documented decision for confirmed issues. Fixes land on `main` with a regression test and are credited in the advisory unless you prefer otherwise.

## Security and release readiness

This release candidate supports controlled pilots with synthetic tools. No independent audit or production certification has been completed. Do not put bank credentials, production customer data or irrevocable external actions behind the sample configuration.

### What must be trusted

- The operator controls the clock, identities, policy, classification, arguments, upstream executable, network and host. Bind each agent to its own allowed tickets. Prevent direct upstream access. Treat upstream text as untrusted.
- Keep PostgreSQL private, require verified transport, separate administration from runtime, restrict credentials and protect backups. A privileged database owner can rewrite history. Keep a separate checkpoint if the threat model includes administrator compromise.
- Denial preserves quota in the modeled decision. A committed grant consumes quota even if execution never starts. The lock and ticket order limit dispatch in a single workflow. They cannot establish provider success, prevent independent direct requests or stop an action already accepted remotely.
- The dashboard and API are separate trust boundaries. Restrict access to identified operators. Never use a shared token for unrelated people. Use encrypted transport, a trusted origin, request limits and rotation across all replicas. Keep chat receivers and telemetry disabled until reviewed.
- Agent prompts and output are not evidence of provider state. A lost reply requires operator reconciliation. A restored or copied database may have stale ticket history.

### Review before a stable release

1. Independently review the model assumptions, proof drivers, input parsing, roles, secret lifecycle, callback binding and worker isolation. Include the release commit and dependency versions in the review record.
2. Run a private pilot with representative tools. Exercise timeouts, cancellation, concurrent workers, replica failure, network partitions, backup restore, upstream idempotency and stale approvals.
3. Set workload-specific latency and concurrency targets. Measure queueing, storage growth, recovery time and resource limits under sustained traffic. The formatter benchmark covers only a local serial workload.
4. Verify alert delivery and access revocation with sandbox accounts. Check retention, redaction and incident response. Review any hosted environment separately before enabling external access.

Report sensitive issues privately as described above. Never include a live token, receipt, customer argument or database dump in public issues.

### Candidate 2 evidence and open review

Grok and Claude assessed the public crash report and release checklist at 4db76c9. This was an AI review of documentation. Neither reviewer ran the candidate or performed an independent code audit. Grok recommended a provider-owned status read. The [30-pair follow-up](CRASH_LAB.md#follow-up-with-a-provider-status-lookup) exercises that mechanism locally. Claude recommended multi-host failure tests and a representative pilot. Those remain open.

For public review please include the exact revision, environment, assumptions tested and sanitized reproducer for benign discrepancies. Priorities include matching the [team model](proof/TEAM.md) to database behavior, reconciling receipts across host failures, verifying operator identity and validating deployment and restore procedures. Send sensitive findings privately. Do not test third-party deployments.

The [client matrix](CLIENTS.md) records later testing in the graphical editor and with Gemini via Antigravity. Gemini CLI in CI uses a local scripted endpoint.

### Follow-up evidence

See the [AI review of rc.2](REVIEW.md), [client matrix](CLIENTS.md), [database drill](team/HOST_RECOVERY.md), [VM loss and network isolation](team/NODE_LOSS.md), [reservation pilot](team/PILOT.md) and [incident procedures](team/INCIDENT.md). The drills use synthetic data. An external assessment of the proposed release commit, deployment-specific validation and notification delivery to a designated sandbox remain open.
