"""Universal refinement and composition obligations. Fail on sat or unknown."""

from pathlib import Path

import z3 as z

from engine import FIELDS, MAX, POLICY, REQUEST, STATE, admit, finish
from proof.mir import interpret
from proof.source import evaluate

COUNTS = dict(
    audit=6,
    delegation=11,
    escalation=7,
    transaction=8,
    recovery=8,
    multiagent=12,
    retry=5,
    breaker=6,
    dedup=5,
    secret=8,
    sandbox=9,
    workflow=6,
    quorum=13,
    firewall=10,
    decision=13,
    quota=10,
)


def same(a, b):
    return z.And(*[x == y for x, y in zip(a, b, strict=True)])


def bounds(values):
    return z.And(*[z.And(x >= 0, x <= MAX) for x in values])


def check(name, domain, claim):
    s = z.Solver()
    s.set(timeout=30000)
    s.add(domain, z.Not(claim))
    Path("build", name + ".smt2").write_text(s.to_smt2())
    result = s.check()
    if result != z.unsat:
        raise AssertionError(
            (name, s.model() if result == z.sat else s.reason_unknown())
        )
    print(name, "UNSAT")


def specification(name, a):
    x, y, *rest = a
    if name == "quota":
        last, ticket, cost, cap = rest
        take = z.If(x < cost, x, cost)
        draw = cost - take
        return (
            z.And(ticket > last, cost > 0, draw <= cap, draw <= y),
            (x - take, y - draw, ticket, take, draw, 1),
            (x, y, last, 0, 0, 0),
        )
    if name == "audit":
        ok, yes, no = z.And(y == x, rest[0] == y + 1), x + 1, x
    elif name == "delegation":
        right, expiry, child, now = rest
        ok, yes, no = (
            z.And(right > 0, right <= y, y <= x, now < child, child <= expiry),
            right,
            0,
        )
    elif name == "escalation":
        ticket, approval = rest
        ok, yes, no = (
            z.And(ticket != 0, z.Implies(x >= y, approval == ticket)),
            ticket,
            0,
        )
    elif name == "transaction":
        receipt, success = rest
        ok, yes, no = (
            z.And(receipt != 0, receipt == y, success == 1, x + 1 <= MAX),
            x + 1,
            x,
        )
    elif name == "recovery":
        ok, yes, no = z.And(x > 0, x == y, z.Or(rest[0] == 1, rest[0] == 2)), 0, x
    elif name == "multiagent":
        actor, target, channel, route = rest
        ok, yes, no = (
            z.And(
                z.Distinct(0, actor, target),
                x == actor,
                y == target,
                route != 0,
                channel == route,
            ),
            target,
            0,
        )
    elif name == "retry":
        ok, yes, no = x + 1 <= y, x + 1, x
    elif name == "breaker":
        ok, yes, no = z.And(x + 1 <= y, rest[0] == 0), 1, rest[0]
    elif name == "dedup":
        ok, yes, no = y >= x + 1, y, x
    elif name == "secret":
        level, grant = rest
        ok, yes, no = z.And(y != 0, x == y, grant >= level, grant < 4), y, 0
    elif name == "sandbox":
        start, size, end = rest
        ok, yes, no = (
            z.And(y != 0, x == y, size >= 1, start + size <= end),
            start + size,
            0,
        )
    elif name == "workflow":
        ok, yes, no = z.And(y == x + 1, y <= rest[0]), x + 1, x
    elif name == "quorum":
        ok, yes, no = (
            z.And(x != 0, z.Sum([z.If(v == x, 1, 0) for v in a[1:]]) >= 2),
            x,
            0,
        )
    elif name == "firewall":
        region, permit = rest
        ok = z.And(
            permit > 0,
            region == permit,
            z.Or(z.And(y == 0, x <= 2), z.And(y == 1, x == 0)),
        )
        yes, no = permit, 0
    else:
        assert name == "decision"
        ok, yes, no = z.And(*[v == 1 for v in a]), 1, 0
    return ok, (yes, 1), (no, 0)


def source(name, args, text=None):
    fields = z.Ints(" ".join(FIELDS[name]))
    out, risk = evaluate(
        text or Path(name, "src/lib.rt").read_text(),
        fields,
        6 if name == "quota" else 2,
        COUNTS[name],
    )
    pairs = list(zip(fields, args, strict=True))
    return tuple(z.substitute(x, *pairs) for x in out), z.substitute(risk, *pairs)


def symbolic(batch):
    return {name: source(name, args)[0] for name, args in batch.items()}


def refine(name):
    args = z.Ints(" ".join(FIELDS[name]))
    domain = bounds(args)
    out, risk = source(name, args)
    paths, unsafe = interpret(name, args, len(out))
    ok, yes, no = specification(name, args)
    check(name + "_contracts", domain, z.And(z.Not(risk), bounds(out)))
    check(
        name + "_mir",
        domain,
        z.And(z.Not(unsafe), *[z.Implies(p, same(row, out)) for p, row in paths]),
    )
    check(name + "_exact", domain, z.If(ok, same(out, yes), same(out, no)))


def compose():
    def symbols(keys):
        return {k: z.Int(k) for k in keys}

    state, policy, req = symbols(STATE), symbols(POLICY), symbols(REQUEST)
    env = {**state, **policy, **req}
    domain = bounds(env.values())
    ok, after, _ = admit(state, policy, req, symbolic, z.If)
    # Independent joint rule. Never derive the expected wiring from the driver.
    expected = z.And(
        *[
            specification(n, [env[k] for k in fields.split()])[0]
            for n, fields in {
                "retry": "attempts maximum",
                "breaker": "failures threshold pending",
                "dedup": "last ticket",
                "secret": "recipient destination category clearance",
                "sandbox": "resource target offset length capacity",
                "workflow": "completed stage stages",
                "quorum": "ticket voter_a voter_b voter_c",
                "firewall": "label remote region permitted",
                "quota": "personal shared last ticket cost ceiling",
            }.items()
        ]
    )
    prior = z.Int("prior")
    check(
        "replay_induction",
        z.And(domain, prior >= 0, prior <= state["last"]),
        z.And(after["last"] >= prior, z.Implies(req["ticket"] <= prior, ok == 0)),
    )
    check("stage_bound", z.And(domain, state["completed"] >= policy["stages"]), ok == 0)
    check("joint_admission", domain, (ok == 1) == expected)
    check(
        "atomic_denial",
        domain,
        z.Implies(ok == 0, same(after.values(), state.values())),
    )
    charge = req["cost"]
    draw = z.If(charge > state["personal"], charge - state["personal"], 0)
    check(
        "atomic_commit",
        z.And(domain, ok == 1),
        z.And(
            bounds(after.values()),
            after["attempts"] == state["attempts"] + 1,
            after["attempts"] <= policy["maximum"],
            after["pending"] == 1,
            after["last"] == req["ticket"],
            after["last"] > state["last"],
            after["completed"] == state["completed"],
            after["failures"] == state["failures"],
            after["personal"] == state["personal"] - charge + draw,
            after["shared"] == state["shared"] - draw,
            draw <= policy["ceiling"],
        ),
    )
    receipt = z.Int("receipt")
    success = z.Bool("success")
    active, settled = finish(after, receipt, success, z.If)
    granted = z.And(domain, ok == 1, receipt == req["ticket"])
    check(
        "receipt_binding",
        z.And(domain, ok == 1, receipt != req["ticket"]),
        z.And(z.Not(active), same(settled.values(), after.values())),
    )
    check(
        "settlement",
        granted,
        z.And(
            active,
            bounds(settled.values()),
            settled["pending"] == 0,
            settled["completed"] == z.If(success, req["stage"], state["completed"]),
            settled["failures"] == z.If(success, 0, state["failures"] + 1),
            settled["attempts"] == z.If(success, 0, state["attempts"] + 1),
            *[settled[k] == after[k] for k in ("personal", "shared", "last")],
        ),
    )
    again, _, _ = admit(settled, policy, req, symbolic, z.If)
    check("no_replay", granted, again == 0)
    next_req = {k: z.Int("next_" + k) for k in REQUEST}
    pending, _, _ = admit(after, policy, next_req, symbolic, z.If)
    retry, _, _ = admit(settled, policy, next_req, symbolic, z.If)
    future = z.And(granted, bounds(next_req.values()))
    check("single_flight", future, pending == 0)
    check(
        "failure_cutoff",
        z.And(
            future,
            z.Not(success),
            z.Or(
                state["failures"] + 1 >= policy["threshold"],
                state["attempts"] + 1 >= policy["maximum"],
            ),
        ),
        retry == 0,
    )
    check(
        "next_stage",
        z.And(future, retry == 1),
        next_req["stage"] == req["stage"] + z.If(success, 1, 0),
    )


if __name__ == "__main__":
    for name in FIELDS:
        refine(name)
    compose()
