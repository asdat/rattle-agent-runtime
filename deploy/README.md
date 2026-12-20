# Pilot deployment

Use synthetic workflows in a private environment. This release candidate is for evaluation. An independent audit, target-specific access review, load tests and a provider reconciliation drill remain release gates.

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

## Recovery drill

1. Stop producers and workers. Retain the original event sequence, policy digest, provider identifiers and an independently protected backup.
2. Restore into an isolated database. Check the deployment digest and compare the latest cursor and every pending ID with the external record. A restored snapshot can predate an already executed action.
3. Reconcile each uncertain action with the provider before resuming. Never recreate the batch to clear a pending operation. If evidence is incomplete, keep dispatch paused.
4. For rollback, retain the database and use the previously tested compatible image. Avoid downgrading across an incompatible state format. Repeat role, stale-cursor, duplicate and receipt tests in isolation.

[Optional tracing](../team/TELEMETRY.md) · [Threat model and review checklist](../SECURITY.md)
