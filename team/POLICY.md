# Review and deploy a batch of workflows

A trusted administrator can install up to 100 new named workflows in one PostgreSQL transaction. The batch cannot replace an existing workflow, reset its balance or clear pending operations. Names have independent budgets and replay histories. Keep the same workflow for outstanding tickets. Before introducing a new version, stop the old producers, reconcile outstanding outcomes and review any additional spending authority.

## Review

Use the [team environment](README.md) with its Python dependencies and an operator-controlled checkout. Planning works offline. Run from the repository root.

```sh
python -m team.policy plan examples/policy-bundle.json
```

The [example](../examples/policy-bundle.json) creates two decision-only workflows. Review every source manifest, tool argument, caller, budget and route, including any [provider receipt binding](RECEIPTS.md). Relative manifest paths must resolve inside the bundle directory. The plan summarizes each workflow and omits tool arguments. Record its full lowercase digest in an independently reviewed change request.

The SHA-256 digest covers format version 1 and the sorted workflow names, parsed manifests and worker bindings. Each parsed manifest also gets its own SHA-256. Whitespace, file names and map order do not affect the digest. List order matters. Token file paths are included, token contents are excluded. The digest does not identify a reviewer or pin a remote server's implementation.

## Deploy and check

Use a private PostgreSQL database and a dedicated deployment role with schema creation and insert privileges. Configure `RATTLE_DATABASE_URL` using a secret manager. Verify the destination independently. Set `REVIEWED_DIGEST` from the approved change record. Computing it automatically at deployment would bypass review.

```sh
python -m team.policy apply examples/policy-bundle.json --digest "$REVIEWED_DIGEST"
python -m team.policy inspect "$REVIEWED_DIGEST"
```

Apply checks the snapshot before connecting, serializes competing batch deployments, inserts each workflow and checks the stored configuration. A name conflict rolls back the entire batch. The same transaction records the summary, database role and timestamp in `rattle_deployment`. Keep that table and immutable workflow columns protected from runtime writes. Restrict access to summaries because they include endpoint URLs and caller IDs.

If the commit reply is lost, inspect the original digest before taking action. Inspect recomputes the digest from the stored configurations in one read-only snapshot. Mutable balances, approvals and runtime events are intentionally outside the digest. A missing record or unavailable database requires investigation. Never create replacement workflows to resolve an uncertain commit.

## Optional worker mode

Replace an entry in the workflows map with a reviewed remote binding like this one.

```json
{
  "manifest": "policy.yaml",
  "mode": "worker",
  "upstream": {
    "url": "https://reports.example.org/mcp",
    "token_file": "/run/secrets/reports-token"
  }
}
```

Only trusted administrators may supply bundles. Review the endpoint and matching credential path together. An incorrect pairing could disclose a credential. The worker host loads its private token file when dispatching. Use an empty string for a public endpoint. Planning, applying and inspecting never start a worker or contact a tool. Batch mode supports remote workers only. The single-workflow CLI also supports local stdio.

These deployment checks are operational safeguards. They sit outside the formal proof of decision logic. Run `python -m unittest -v tests.test_policy` with `RATTLE_TEST_DATABASE_URL` pointing to an isolated disposable database to exercise atomicity and concurrent application.
