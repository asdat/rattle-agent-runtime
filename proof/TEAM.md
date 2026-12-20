# Shared workflow safety under serialized commits

[Ten Z3 checks](team.py) model two competing requests against **one** PostgreSQL workflow. Either request can arrive first. Both use the same policy and read the row locked for their transaction. The actors, costs, approvals, timestamps and routes may differ. The solver uses the runtime's [gate](../gateway.py) and [finish](../engine.py) with the symbolic Rattle source evaluator. The audit step also uses the Rattle source.

## Accounting argument

At creation the personal and shared balances equal their initial values, no ticket is pending and cumulative spend is zero. For every later state the accounting invariant is

```text
personal + shared + sum(cost of each committed grant) = initial personal + initial shared
```

The sum uses mathematical integers. Each stored balance and rule input fits an unsigned 64-bit word. A single shared draw is capped by the policy ceiling. The ceiling applies to each grant separately.

| Query suffix | Claim |
| --- | --- |
| budget_step | A grant debits exactly its cost, never increases either balance and moves to a strictly newer pending ticket. A denial leaves the gate state unchanged. |
| pending_exclusion | Every competing admission is denied while a committed grant remains unresolved. |
| receipt_step | Settlement preserves both balances and the latest ticket. An inactive receipt leaves the gate state unchanged. |
| post_crash_replay | After settlement, retrying the same or an older ticket cannot obtain another grant. |
| two_debits_success, two_debits_failure | Even if the first grant fails, the sum of two granted costs fits the starting balances. Each case must admit a feasible pair drawing shared funds. |
| cursor_fence | Each committed event advances a consistent cursor by one, beyond every previously observed cursor. |
| abort_atomicity | Rollback, predecessor mismatch and signed bigint exhaustion leave the modeled grant and cursor unpublished. |
| stale_operator | Two operator writes using the same observed cursor cannot both pass the version check across an intervening commit. |
| paused_budget | Pausing blocks approval and admission even for an otherwise admissible request. |

A process crash before commit leaves the old row. After commit, losing an acknowledgement or marking a pending grant unknown preserves its debit and pending bit. No time-based retry unlocks it. A matching receipt can release the ticket while retaining the charge. The [recovery checks](recovery.py) cover receipt classification separately. Approval, pause, resume, phase changes and breaker reset preserve the accounting projection. Together with the one-step checks this gives an inductive accounting argument over arbitrary serialized histories.

## Trust assumptions and reproduction

[Ledger](../team/ledger.py) row locking, atomic event and state writes, durable commits and fresh reads from a single authoritative database are assumptions. The transaction switch and pause and cursor guards are hand-modeled. Eligibility only captures necessary conditions. It omits additional role, phase, route and advisory lock checks. The model assumes a fixed workflow identity and no rollback to an older snapshot, out-of-band budget edits or other writers bypassing the ledger. It cannot establish database isolation, multi-primary consistency, coordination across workflow names, external exactly-once effects or eventual recovery.

Run `python -m proof.team` in the installed environment after `python build.py`. Each premise must first be satisfiable. The proof then requires the negated property under that premise to be unsatisfiable. A timeout or unknown result fails the run. The composition workflow runs these checks through `./check.sh` and archives `build/team_*.smt2` alongside the existing evidence.
