# Confirm success against a provider record

For a tool that supports durable status reads, opt in on a **worker-bound team route**. Upgrade all workers, API processes and operator hosts first. Older versions ignore the extra field. The local SQLite gateway rejects this setting. Existing workflows are immutable. Never copy outstanding actions into a new workflow to change their bindings.

Keep the route's existing context and set the following fields. Generate a fresh non-secret operation key for every logical action across the provider's entire namespace.

```json
{
  "tool": "reserve",
  "arguments": {"key": "example-only-unique-operation-id", "quantity": 3},
  "receipt": {"lookup": "lookup", "status": "reserved"}
}
```

The trusted provider must treat the key as idempotent and reject a different payload under that key. The lookup must be read-only and authoritative. It receives only the key. Its complete result must contain one text block with a JSON object exactly matching the original arguments plus the configured positive status. Extra fields, duplicate object keys, mismatched JSON types, missing evidence and errors cannot confirm success. Configure only a terminal positive status. Ensure the provider retains records throughout the recovery window. The validator rejects duplicate protected keys within a workflow. Cross-workflow uniqueness is the deployer's responsibility.

A worker receiving a complete tool response also reads status before recording success. Failure to confirm leaves the grant unresolved. After a lost reply, stop the original worker and review the current revision. On a trusted worker host with the database, identities and provider access configured, an authorized administrator can run the following command for workflow warehouse, ticket 2, revision 3 and operator 11.

```sh
python -m team.receipts warehouse 2 3 --caller 11
```

The command uses the authority of the local database account and checks that the operator is configured. It reads the stored provider binding and performs no new reservation. The ledger checks the revision, active worker lock, matching pending ticket and receipt again at commit. A stale revision requires a new review. Ordinary HTTP and direct administrative success commands cannot supply a provider record. Manual failure remains available for an independently established failure. Never infer failure from silence.

Without this opt-in contract, a complete non-error tool reply still counts as success. Review the provider semantics before selecting either mode. A provider can return inaccurate data. This adapter does not prove external execution, authenticate a receipt independently of the provider, or extend the formal model to network behavior.

[PostgreSQL integration tests](../tests/test_team_receipts.py) cover successful delivery, disconnects before and after commit, a mismatched quantity, an unconfirmed positive response and stale operator input. [Contract tests](../tests/test_receipt_contract.py) check parsing and configuration.
