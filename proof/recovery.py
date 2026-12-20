"""Composition of receipt classification, stage progress and replay protection."""

import z3 as z

from engine import MAX, STATE, finish
from proof.verify import bounds, check, same, symbolic

state = {k: z.Int("s_" + k) for k in STATE}
receipt, status = z.Ints("receipt_id receipt_status")
domain = z.And(
    bounds(state.values()),
    bounds([receipt, status]),
    state["pending"] == 1,
    state["last"] > 0,
    state["completed"] < MAX,
    state["failures"] < MAX,
)
held, accepted = symbolic({"recovery": [state["last"], receipt, status]})["recovery"]
active, candidate = finish(state, receipt, status == 1, z.If)
after = {k: z.If(accepted == 1, candidate[k], state[k]) for k in STATE}
check(
    "recovery_unresolved",
    z.And(domain, z.Or(receipt != state["last"], status == 0, status > 2)),
    z.And(held == state["last"], accepted == 0, same(after.values(), state.values())),
)
check(
    "recovery_settle_once",
    z.And(domain, accepted == 1),
    z.And(
        active,
        held == 0,
        after["pending"] == 0,
        after["completed"] == state["completed"] + z.If(status == 1, 1, 0),
        after["personal"] == state["personal"],
        after["shared"] == state["shared"],
        symbolic({"recovery": [held, receipt, status]})["recovery"][1] == 0,
    ),
)
check(
    "recovery_no_redispatch",
    domain,
    symbolic({"dedup": [after["last"], state["last"]]})["dedup"][1] == 0,
)
