"""One locked workflow, projected onto balances, ticket ownership and audit order."""

import z3 as z

from engine import POLICY, REQUEST, STATE, finish
from gateway import CONTEXT, gate
from proof.verify import bounds, check, same, symbolic


def fields(prefix, names):
    return {key: z.Int(prefix + key) for key in names}


def prove(name, premise, claim):
    # Reject vacuous checks, including controls that require two actual grants.
    s = z.Solver()
    s.set(timeout=30000)
    s.add(premise)
    if s.check() != z.sat:
        raise AssertionError("Missing feasible case: " + name)
    check("team_" + name, premise, claim)


state = fields("s_", STATE)
policy = fields("p_", POLICY)
initial_personal, initial_shared, spent = z.Ints(
    "initial_personal initial_shared spent"
)


def invariant(row, total):
    return z.And(
        bounds(row.values()),
        row["personal"] <= initial_personal,
        row["shared"] <= initial_shared,
        total >= 0,
        row["personal"] + row["shared"] + total == initial_personal + initial_shared,
        row["pending"] <= 1,
        z.Implies(row["pending"] == 1, row["last"] > 0),
    )


def request(prefix):
    req = fields(prefix, REQUEST)
    ctx = fields(prefix, CONTEXT)
    actor, approval, tick = z.Ints(
        prefix + "actor " + prefix + "approval " + prefix + "tick"
    )
    return req, ctx, actor, approval, tick


def inputs(args):
    req, ctx, *ids = args
    return bounds([*req.values(), *ctx.values(), *ids])


a, b = request("a_"), request("b_")
ticket, cost = a[0]["ticket"], a[0]["cost"]
other, price = b[0]["ticket"], b[0]["cost"]
domain = z.And(
    bounds([initial_personal, initial_shared, *policy.values()]),
    invariant(state, spent),
    inputs(a),
    inputs(b),
)
grant, first, _ = gate(state, policy, *a, symbolic, z.If)
prove(
    "budget_step",
    domain,
    z.And(
        invariant(first, spent + z.If(grant, cost, 0)),
        z.If(
            grant,
            z.And(
                first["personal"] <= state["personal"],
                first["shared"] <= state["shared"],
                state["shared"] - first["shared"] <= policy["ceiling"],
                first["last"] == ticket,
                ticket > state["last"],
                first["pending"] == 1,
                cost > 0,
            ),
            same(first.values(), state.values()),
        ),
    ),
)

# A committed grant survives process death, even when the phase becomes unknown.
rival, locked, _ = gate(first, policy, *b, symbolic, z.If)
prove(
    "pending_exclusion",
    z.And(domain, grant),
    z.And(z.Not(rival), same(locked.values(), first.values())),
)

receipt = z.Int("receipt")
success = z.Bool("success")
active, resolved = finish(state, receipt, success, z.If)
prove(
    "receipt_step",
    z.And(domain, bounds([receipt])),
    z.And(
        invariant(resolved, spent),
        resolved["personal"] == state["personal"],
        resolved["shared"] == state["shared"],
        resolved["last"] == state["last"],
        z.Implies(active, z.And(resolved["pending"] == 0, receipt == state["last"])),
        z.Implies(z.Not(active), same(resolved.values(), state.values())),
    ),
)

# Either serial order is covered by arbitrary assignment of requests A and B.
matched, recovered = finish(first, ticket, success, z.If)
second, final, _ = gate(recovered, policy, *b, symbolic, z.If)
prove(
    "post_crash_replay",
    z.And(domain, grant, matched, other <= ticket),
    z.And(z.Not(second), same(final.values(), recovered.values())),
)
for outcome, flag in (("success", success), ("failure", z.Not(success))):
    prove(
        "two_debits_" + outcome,
        z.And(domain, grant, matched, flag, second, final["shared"] < state["shared"]),
        z.And(
            invariant(final, spent + cost + price),
            final["last"] == other,
            other > ticket,
            cost + price <= state["personal"] + state["shared"],
            state["shared"] - final["shared"] <= 2 * policy["ceiling"],
        ),
    )

# PostgreSQL bigint is signed. A failed write rolls back the entire transaction.
limit = 2**63 - 1
cursor, prior, observed = z.Ints("cursor prior observed")
seq, valid = symbolic({"audit": [cursor, prior, cursor + 1]})["audit"]
commit = z.Bool("commit")
persist = z.And(commit, valid == 1, seq <= limit)
current = z.If(persist, seq, cursor)
stored = {k: z.If(persist, first[k], state[k]) for k in STATE}
audit_domain = z.And(
    domain,
    bounds([cursor, prior, observed]),
    cursor <= limit,
    prior <= limit,
    observed <= cursor,
)
prove(
    "cursor_fence",
    z.And(audit_domain, persist),
    z.And(current == cursor + 1, current > observed, prior == cursor, current <= limit),
)
prove(
    "abort_atomicity",
    z.And(audit_domain, grant, z.Or(z.Not(commit), prior != cursor, cursor == limit)),
    z.And(current == cursor, same(stored.values(), state.values())),
)

# These control guards abstract the operator and pause branches in team.ledger.
paused = z.Bool("paused")
admitted = z.And(grant, z.Not(paused))
controlled = {k: z.If(admitted, first[k], state[k]) for k in STATE}
approve, pause, resume, settle, recover = range(5)
action = z.Int("operator_action")


def eligible(version):
    return z.And(
        observed == version,
        z.Or(
            z.And(action == approve, z.Not(paused)),
            action == pause,
            action == resume,
            action == settle,
            action == recover,
        ),
    )


prove(
    "stale_operator",
    z.And(audit_domain, persist, eligible(cursor)),
    z.Not(eligible(current)),
)
prove(
    "paused_budget",
    z.And(audit_domain, paused, grant),
    z.And(
        z.Not(admitted),
        same(controlled.values(), state.values()),
        z.Implies(action == approve, z.Not(eligible(cursor))),
    ),
)
