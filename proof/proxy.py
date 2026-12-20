"""Universal properties of the firewall's extra checks and their composition."""

import z3 as z
from engine import POLICY, REQUEST, STATE, MAX, admit, finish
from gateway import CONTEXT, gate
from proof.verify import check, symbolic, bounds, same


def symbols(prefix, keys):
    return {k: z.Int(prefix + k) for k in keys}


state = symbols("s_", STATE)
policy = symbols("p_", POLICY)
req = symbols("r_", REQUEST)
ctx = symbols("c_", CONTEXT)
caller, approval, now = z.Ints("actor approved now")
domain = z.And(
    *[bounds(x.values()) for x in (state, policy, req, ctx)],
    bounds([caller, approval, now]),
)
base, candidate, _ = admit(state, policy, req, symbolic, z.If)
ok, after, _ = gate(state, policy, req, ctx, caller, approval, now, symbolic, z.If)
ticket = req["ticket"]
expected = z.And(
    base == 1,
    ctx["requested"] > 0,
    ctx["requested"] <= ctx["delegated"],
    ctx["delegated"] <= ctx["owner"],
    now < ctx["until"],
    ctx["until"] <= ctx["expires"],
    z.Implies(ctx["risk"] >= ctx["threshold"], approval == ticket),
    caller == ctx["sender"],
    ctx["receiver"] == ctx["peer"],
    z.Distinct(0, caller, ctx["peer"]),
    ctx["route"] == ctx["channel"],
    ctx["route"] != 0,
)
check("proxy_exact", domain, ok == expected)
check(
    "proxy_atomic",
    domain,
    z.If(
        ok,
        same(after.values(), candidate.values()),
        same(after.values(), state.values()),
    ),
)
check(
    "proxy_human",
    z.And(domain, ok, ctx["risk"] >= ctx["threshold"]),
    z.And(approval == ticket, approval > 0),
)
check(
    "proxy_no_escalation",
    z.And(domain, ok),
    z.And(ctx["requested"] <= ctx["owner"], now < ctx["expires"]),
)
check(
    "proxy_route",
    z.And(domain, ok),
    z.And(caller != ctx["peer"], ctx["route"] == ctx["channel"]),
)
success = z.Bool("success")
active, settled = finish(after, ticket, success, z.If)
stage, advanced = symbolic(
    {"transaction": [after["completed"], after["last"], ticket, z.If(success, 1, 0)]}
)["transaction"]
check(
    "proxy_receipt",
    z.And(domain, ok),
    z.And(active, stage == settled["completed"], (advanced == 1) == success),
)
prior, count, seq = z.Ints("prior count seq")
ordinal, valid = symbolic({"audit": [count, prior, seq]})["audit"]
check(
    "audit_induction",
    z.And(bounds([prior, count, seq]), valid == 1),
    z.And(ordinal == count + 1, prior == count, ordinal <= MAX),
)
check("audit_exhaustion", z.And(bounds([prior, count, seq]), count == MAX), valid == 0)
