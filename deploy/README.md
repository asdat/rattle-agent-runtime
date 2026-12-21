# Pilot deployment

Use synthetic workflows in a private environment. This release candidate is for evaluation. An independent audit, target-specific access review, load tests and a provider reconciliation drill remain release gates.

## Upgrade to rc.5

Keep admission closed until every API, worker, approval receiver and operator host uses the same reviewed revision. Stop older processes and remove any stale PILOT_IMAGE override. rc.2 workers can ignore receipt requirements. Keep outstanding grants on their original workflows and reconcile them before replacing routes. For rc.1 databases, first follow the [schema upgrade](../team/README.md#upgrade-from-rc1).

The image starts the SQLite gateway by default. The Compose and Helm examples start the team API instead. Neither automatically launches a tool worker or provisions an external provider. Use the same image with an explicit Python entrypoint for the worker and the [operator lookup](../team/RECEIPTS.md). Verify the release digest and revision on each host before opening ingress.

```sh
docker image inspect "$IMAGE" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'
docker run --rm --entrypoint python "$IMAGE" -m team.worker --help
docker run --rm --entrypoint python "$IMAGE" -m team.receipts --help
```

Set IMAGE to the pulled digest reference in the release notes. The [CI image check](verify-image.sh) uses a disposable database and synthetic warehouse. It requires the running API image ID to match the build and checks five worker and receipt cases. Deployment-specific controls and provider trust still need local validation.

## Compare runtime versions before enabling traffic

For images built with a full source revision and a release manifest, use an independently reviewed revision and the expected inventory of instances. Include every API replica, worker, approval receiver and operator host. For example, a small pilot could use the following roster.json.

```json
{"api1":"api","api2":"api","jobs":"worker","chat":"approvals","ops":"operator"}
```

On each instance run the reporting command with its own role and instance ID. Collect fresh output over trusted administration channels into one JSON Lines file. Compare it on a trusted host using the same checkout.

```sh
python -m team.version "$REVISION" report api api1
python -m team.version "$REVISION" compare roster.json reports.jsonl
```

A missing, repeated, extra or mismatched instance fails the comparison. Each report checks application files, compiled rules, shipped HTML and examples, team dependency lists and installed package names and versions against the image build manifest. It does not hash installed wheel contents. Use a full 40-character Git revision as the REVISION build argument for release builds. The default local build cannot pass the release check. This checks consistency only. An incomplete roster, a stale report, a compromised host or a process still running old code can escape this check. Verify the pinned image and actual running processes separately. Restart all old instances before enabling admission.

## Local Docker Compose

Start in a clean checkout on a non-root account. Use Linux amd64 containers and Docker Compose v2. The generator creates private keys under the ignored local/pilot directory and refuses to replace them. The administrator container is separate. The long-running API uses a database role limited to reads, event inserts and changes to mutable workflow state.

```sh
python3 deploy/init.py
pilot() { docker compose --env-file local/pilot/compose.env -f deploy/compose.yaml "$@"; }
pilot up -d --wait
pilot run --rm admin
```

Review the [two sample workflows](../examples/policy-bundle.json) and each referenced manifest. Copy the reviewed digest from the plan into REVIEWED_DIGEST. These are isolated decision-only examples without real purchases.

```sh
pilot run --rm admin apply examples/policy-bundle.json --digest "$REVIEWED_DIGEST"
pilot run --rm admin inspect "$REVIEWED_DIGEST"
```

Open [the console](http://127.0.0.1:8793) on the same host and enter the operator token from local/pilot/identities.json. The auditor can inspect decisions without changing them. Do not send secrets to a public demo or share the whole file. For a trusted MCP worker use the [team setup](../team/README.md). For reviewed remote bindings see [policy deployment](../team/POLICY.md).

Stop with `pilot down`. Retain the database volume and matching local credentials. A fresh set of keys will not update an existing database. The example uses environment variables visible to Docker administrators. Restrict host access. Use separate deployments for unrelated tenants.

## Private Kubernetes deployment

The [Helm chart](chart) renders a ClusterIP service and two API replicas for an existing private cluster. No public ingress, database creation or cloud subscription is included. Supply an external PostgreSQL 16 database with verified TLS, initialize it using a dedicated administrator and provision restricted runtime grants as in [db-init.sh](db-init.sh). Prepare the namespace secret rattle-team through the cluster secret manager with keys dsn (libpq connection string) and identities.json (team credentials). Use a trusted TLS proxy or encrypted service mesh, network policies limiting ingress and egress, and a private namespace before connecting clients. Never expose the plain HTTP port publicly.

```sh
helm lint deploy/chart
helm template pilot deploy/chart
```

After reviewing the rendered resources, use your deployment controller to install them with a digest-pinned image. The chart targets amd64 nodes. Verify readiness, expected replica count and shared decisions before allowing any worker. Rotate credentials across all replicas together. Mixed credentials during a rollout can keep old credentials active.

### Disposable cluster test

The [kind workflow](../.github/workflows/kind.yml) runs a single-node cluster on a disposable GitHub runner. It starts PostgreSQL, uses the chart with two API pods and reads their local API responses before and after replacing the first pod. It checks a single debit for a duplicate request. This does not test production traffic routing, storage failover, multiple physical hosts or control plane failure.

## Recovery drill

1. Stop producers and workers. Retain the original event sequence, policy digest, provider identifiers and an independently protected backup.
2. Restore into an isolated database. Check the deployment digest and compare the latest cursor and every pending ID with the external record. A restored snapshot can predate an already executed action.
3. Reconcile each uncertain action with the provider before resuming. Never recreate the batch to clear a pending operation. If evidence is incomplete, keep dispatch paused.
4. For rollback, retain the database and use the previously tested compatible image. Avoid downgrading across an incompatible state format. Repeat role, stale-cursor, duplicate and receipt tests in isolation.

### Compare a restored ledger with a trusted checkpoint

Use the source checkout containing [restore_check.py](../team/restore_check.py) and the team dependencies. The rc.5 image also includes this command. Stop writers and keep dispatch closed throughout capture, backup and comparison. Set RATTLE_DATABASE_URL privately for each step. On the authoritative source, create a **new** file in protected storage independent of the database and backup.

```sh
python -m team.restore_check capture /private/checkpoints/pilot-001.sha256
```

Record the checkpoint identity and time separately. After restoring to an isolated database, point RATTLE_DATABASE_URL at that database. Compare with the independently retained checkpoint, never one generated from the restored data.

```sh
python -m team.restore_check compare /private/checkpoints/pilot-001.sha256
```

The check reads all workflows and ordered events in one read-only snapshot, verifies sequence continuity and compares a SHA-256 fingerprint. It does not cover deployment metadata, roles, provider state or writes after capture. Verify the policy separately. A matching old backup and old checkpoint can both be stale. Require a trusted current checkpoint and independent provider reconciliation. Treat a missing checkpoint, nonzero exit, or uncertain freshness as grounds to keep ingress and workers stopped. The command cannot fence a writer or reopen dispatch.

[Optional tracing](../team/TELEMETRY.md) · [Threat model and review checklist](../SECURITY.md)
