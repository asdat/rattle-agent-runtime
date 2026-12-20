"""Independent semantics for the exact loop-free Rattle subset used by Agent Runtime."""

import ast
import operator
import re

import z3 as z

from proof.mir import MAX

COMPARE = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
ARITH = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}


def expr(text, env, path, risks):
    # Shared precedence for this subset. Reject chained comparisons and other ASTs.
    def walk(node, guard):
        if isinstance(node, ast.Name):
            return env[node.id]
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return z.IntVal(node.value)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            return COMPARE[type(node.ops[0])](
                walk(node.left, guard), walk(node.comparators[0], guard)
            )
        if isinstance(node, ast.BoolOp):
            conjunction = isinstance(node.op, ast.And)
            result = z.BoolVal(conjunction)
            for item in node.values:
                enabled = result if conjunction else z.Not(result)
                x = walk(item, z.And(guard, enabled))
                result = z.And(result, x) if conjunction else z.Or(result, x)
            return result
        if isinstance(node, ast.BinOp):
            x = ARITH[type(node.op)](walk(node.left, guard), walk(node.right, guard))
            if risks is not None:
                risks.append(z.And(guard, z.Or(x < 0, x > MAX)))
            return x
        if isinstance(node, ast.Tuple):
            return tuple(walk(n, guard) for n in node.elts)
        raise ValueError(ast.dump(node))

    text = (
        text.replace("u64::MAX", str(MAX)).replace("&&", " and ").replace("||", " or ")
    )
    return walk(ast.parse(text, mode="eval").body, path)


def contract(text, env):
    # Only implications of conjunctions of arithmetic comparisons occur here.
    if " → " in text:
        a, b = text.split(" → ", 1)
        return z.Implies(contract(a, env), contract(b, env))
    if " × " in text:
        return z.And(*[contract(x, env) for x in text.split(" × ")])
    text = text.replace("≡", "==").replace("≤", "<=").replace("result.", "out_")
    return expr(text, env, True, None)


def evaluate(source, args, size, count):
    code = re.sub(r"//[^\n]*", "", source).strip()
    header, body = code.split("\n{\n")
    sig, *clauses = header.split("\n    ensures ")
    expected = (
        "#[total]pubfnstep("
        + "".join(f"{x}:u64," for x in args)
        + ")->("
        + ",".join(["u64"] * size)
        + ")"
    )
    if "".join(sig.split()) != expected or len(clauses) != count:
        raise ValueError("unsupported signature or missing contracts")
    env = {str(x): x for x in args}
    risks, exits, guards = [], [], []
    path = z.BoolVal(True)
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    if lines[-2:] != ["reject", "}"]:
        raise ValueError("expected final reject")
    for line in lines[:-2]:
        if m := re.fullmatch(r"let reject = (.+);", line):
            if guards or exits or "reject" in env:
                raise ValueError(line)
            env["reject"] = expr(m[1], env, path, risks)
        elif m := re.fullmatch(r"if (.+) \{", line):
            test = expr(m[1], env, path, risks)
            guards.append(z.And(path, z.Not(test)))
            path = z.And(path, test)
        elif line == "}":
            path = z.Or(path, guards.pop())
        elif m := re.fullmatch(r"return (.+);", line):
            exits.append((path, expr(m[1], env, path, risks)))
            path = z.BoolVal(False)
        else:
            raise ValueError(line)
    if guards:
        raise ValueError("unclosed branch")
    result = env["reject"]
    for test, values in reversed(exits):
        result = tuple(z.If(test, a, b) for a, b in zip(values, result, strict=True))
    env.update({f"out_{i}": x for i, x in enumerate(result)})
    for clause in clauses:
        m = re.fullmatch(r"(?:\w+ )?\{ (.+) \}", clause)
        if not m:
            raise ValueError(clause)
        risks.append(z.Not(contract(m[1], env)))
    return result, z.Or(*risks)
