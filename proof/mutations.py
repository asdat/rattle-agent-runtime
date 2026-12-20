"""Require witnesses for sixteen independent policy regressions."""

from pathlib import Path
import z3 as z
from engine import FIELDS
from proof.verify import bounds, same, source, specification

mutants = {
    "audit": ("ordinal - cursor == 1", "ordinal - cursor >= 1"),
    "delegation": ("delegated <= owner && ", ""),
    "escalation": ("risk < threshold", "risk <= threshold"),
    "transaction": ("receipt == pending && ", ""),
    "recovery": ("status > 0 && ", ""),
    "multiagent": ("sender != receiver && ", ""),
    "retry": ("attempts < maximum", "attempts <= maximum"),
    "breaker": (" && pending == 0", ""),
    "dedup": ("last < ticket", "last <= ticket"),
    "secret": ("recipient == destination && ", ""),
    "sandbox": ("length <= capacity - offset", "length <= capacity"),
    "workflow": ("stage - completed == 1", "stage - completed >= 1"),
    "quorum": ("voter_a == ticket && voter_b == ticket", "voter_a == ticket"),
    "firewall": ("remote == 0 || label == 0", "remote == 1 || label == 0"),
    "quota": (" && cost - personal <= ceiling", ""),
    "decision": (" && quota_ok == 1", ""),
}
for name, (old, new) in mutants.items():
    text = Path(name, "src/lib.rt").read_text()
    if text.split("\n{\n")[1].count(old) != 1:
        raise ValueError(name)
    args = z.Ints(" ".join(FIELDS[name]))
    out, _ = source(name, args, new.join(text.rsplit(old, 1)))
    ok, yes, no = specification(name, args)
    solver = z.Solver()
    solver.add(
        bounds(args), bounds(out), z.Not(z.If(ok, same(out, yes), same(out, no)))
    )
    if solver.check() != z.sat:
        raise AssertionError(name)
    Path("build", name + ".witness").write_text(str(solver.model()))
    print(name, "mutant detected")
