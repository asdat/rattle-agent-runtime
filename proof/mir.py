"""Small symbolic interpreter for straight-line, checked rustc 1.92 MIR with branches."""

import operator
import re
from pathlib import Path

import z3 as z

MAX = 2**64 - 1
OPS = dict(
    Eq=operator.eq,
    Ne=operator.ne,
    Lt=operator.lt,
    Le=operator.le,
    Gt=operator.gt,
    Ge=operator.ge,
    AddWithOverflow=operator.add,
    SubWithOverflow=operator.sub,
    MulWithOverflow=operator.mul,
)


def value(expr, env):
    if expr == "const core::num::<impl u64>::MAX":
        return z.IntVal(MAX)
    if m := re.fullmatch(r"const (\d+)_u64", expr):
        return z.IntVal(m[1])
    if m := re.fullmatch(r"(?:copy|move) (_\d+)", expr):
        return env[m[1]]
    if m := re.fullmatch(r"(?:move|copy) \((_\d+)\.([01]): (?:bool|u64)\)", expr):
        return env[m[1]][int(m[2])]
    if m := re.fullmatch(r"(\w+)\((.+), (.+)\)", expr):
        x = OPS[m[1]](value(m[2], env), value(m[3], env))
        # The flag is proved false before using the mathematical result.
        if m[1].endswith("WithOverflow"):
            return x, z.Or(x < 0, x > MAX)
        return x
    if expr.startswith("(") and expr.endswith(")"):
        return tuple(value(item, env) for item in expr[1:-1].split(", "))
    raise ValueError(expr)


def interpret(name, args, size):
    text = Path("build", name + ".mir").read_text()
    params = ", ".join(f"_{i + 1}: u64" for i in range(len(args)))
    header = "fn step(" + params + ") -> (" + ", ".join(["u64"] * size) + ") {"
    if text.count("fn ") != 1 or header not in text.splitlines():
        raise ValueError("unexpected MIR signature")
    blocks = dict(
        re.findall(r"^    (bb\d+): \{\n(.*?)^    \}", text, re.MULTILINE | re.DOTALL)
    )
    if len(blocks) != text.count(": {\n"):
        raise ValueError("unsupported MIR blocks")
    outputs, risks = [], []
    pending = [
        ("bb0", {f"_{i + 1}": a for i, a in enumerate(args)}, z.BoolVal(True), set())
    ]
    while pending:
        label, env, path, seen = pending.pop()
        if label in seen:
            raise ValueError("loop")

        def branch(target, cond):
            pending.append((target, env.copy(), z.And(path, cond), seen | {label}))

        *body, end = blocks[label].strip().splitlines()
        for line in body:
            m = re.fullmatch(r"(_\d+) = (.+);", line.strip())
            if not m:
                raise ValueError(line)
            env[m[1]] = value(m[2], env)
        end = end.strip()
        if end == "return;":
            outputs.append((path, env["_0"]))
        elif m := re.fullmatch(r"goto -> (bb\d+);", end):
            branch(m[1], True)
        elif m := re.fullmatch(
            r"switchInt\((.+)\) -> \[(\d+): (bb\d+), otherwise: (bb\d+)\];", end
        ):
            x = value(m[1], env)
            cond = z.If(x, 1, 0) == int(m[2]) if z.is_bool(x) else x == int(m[2])
            branch(m[3], cond)
            branch(m[4], z.Not(cond))
        elif m := re.fullmatch(
            r'assert\(!((?:move|copy) \(_\d+\.1: bool\)), ".+overflow".*\) -> \[success: (bb\d+), unwind continue\];',
            end,
        ):
            overflow = value(m[1], env)
            risks.append(z.And(path, overflow))
            branch(m[2], z.Not(overflow))
        else:
            raise ValueError(end)
    # A missing return is a violation too, never a proof by omission.
    risks.append(z.Not(z.Or(*[p for p, _ in outputs])))
    return outputs, z.Or(*risks)
