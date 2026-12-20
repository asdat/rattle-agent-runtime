# What happens when an MCP tool runs but its reply never arrives?

Imagine a report costs 25 credits. The tool finishes, then its connection drops. If an agent retries the same request, does it pay twice?

I built Rattle Agent Firewall to explore this problem. The key design choice was to record permission **before** forwarding an MCP call. That choice trades automatic recovery for a useful guarantee. A retry cannot get a second grant for the same ticket in the same workflow.

## Start with the decision

[Open the browser lab](https://asdat.github.io/rattle-agent-runtime/). Leave the ticket at #2 and raise risk to 5. Eleven checks pass. Escalation refuses the request, so the private balance stays at 100 and the shared balance at 50.

Give the operator approval for ticket #1. The request still fails. Switch the approval to #2 and the private balance falls to 75. Each simulation starts from the same state.

The critical expression in [the Rattle source](https://github.com/asdat/rattle-agent-runtime/blob/v0.2.0/escalation/src/lib.rt) is small.

```rust
if ticket > 0 && (risk < threshold || approval == ticket) {
    return (ticket, 1);
}
```

Changing the strict comparison to a non-strict one would let a call at exactly the threshold slip through. The mutation test asks Z3 to find inputs that expose that change.

## Keep the tool arguments out of the agent's hands

The proxy exposes one MCP tool, dispatch_ticket. The caller supplies a decimal ticket ID. The operator binds that ID to a tool name, arguments, price, destination and delegated rights in advance.

For a new request the host opens a SQLite write transaction, loads the ticket and evaluates twelve rules. A veto adds a denial to the audit history without spending credits or an attempt. A grant records the charge, marks the ticket as spent and leaves one call pending. Only after that commit does the proxy open the upstream MCP connection.

## Break the connection

The [integration test](https://github.com/asdat/rattle-agent-runtime/blob/v0.2.0/tests/test_gateway.py) launches a subprocess that exits without replying. You can run it on a fresh checkout with Python 3.12 and Rust 1.92.0.

```sh
./install.sh
.venv/bin/python -m unittest tests.test_gateway.Firewall.test_unknown_outcome
```

The proxy reports an uncertain outcome. A new ticket is blocked while the original is pending. The operator must check the provider and record the actual outcome. Recording a failure keeps the charge and the attempt, and a later retry needs a fresh ticket. This is a conservative accounting policy for the example.

A crash just before the upstream call can also leave a charge pending. If the provider supports idempotency keys, bind one to the logical operation and retain the provider's receipt. No local transaction can establish whether a remote side effect occurred after the connection failed.

## What we verified

AnTT checks the individual Rattle contracts. Z3 checks the source, checked Rust MIR and the modeled combination of rules. One property asks whether any denial can change an admission balance, attempt count or ticket position. Another checks that a successful receipt advances the matching stage.

The audit verifier replays events and compares them with stored snapshots. A gap or a contradictory decision fails verification. Someone who controls the entire database can rewrite history consistently. Keep an independent record if that is part of your threat model.

These proofs assume trusted caller identities, labels, clock and policy. They do not verify SQLite, the MCP transport or a remote service. Keep the upstream server and operator commands outside the agent's direct reach.

[Source, evidence and clients](https://github.com/asdat/rattle-agent-runtime/releases/tag/v0.2.0) · Apache 2.0

Disclosure — I maintain this project. AI assisted with the implementation and writing. The examples and checks were run against the release code.
