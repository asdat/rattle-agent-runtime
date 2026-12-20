"""Pure wiring shared by the runtime and composition proof."""

import subprocess
from pathlib import Path

FIELDS = {
    "audit": "cursor prior ordinal".split(),
    "delegation": "owner delegated requested expires until tick".split(),
    "escalation": "risk threshold ticket approval".split(),
    "transaction": "completed pending receipt success".split(),
    "recovery": "pending receipt status".split(),
    "multiagent": "sender receiver caller peer channel route".split(),
    "retry": ["attempts", "maximum"],
    "breaker": ["failures", "threshold", "pending"],
    "dedup": ["last", "ticket"],
    "secret": ["recipient", "destination", "category", "clearance"],
    "sandbox": ["resource", "target", "offset", "length", "capacity"],
    "workflow": ["completed", "stage", "stages"],
    "quorum": ["ticket", "voter_a", "voter_b", "voter_c"],
    "firewall": ["label", "remote", "region", "permitted"],
    "decision": [
        "retry_ok",
        "breaker_ok",
        "fresh",
        "secret_ok",
        "range_ok",
        "stage_ok",
        "votes_ok",
        "data_ok",
        "quota_ok",
    ],
    "quota": ["personal", "shared", "last", "id", "cost", "ceiling"],
}
GATES = (
    "retry",
    "breaker",
    "dedup",
    "secret",
    "sandbox",
    "workflow",
    "quorum",
    "firewall",
    "quota",
)
STATE = ["attempts", "failures", "pending", "last", "completed", "personal", "shared"]
POLICY = [
    "maximum",
    "threshold",
    "recipient",
    "clearance",
    "resource",
    "capacity",
    "stages",
    "permitted",
    "ceiling",
]
REQUEST = [
    "ticket",
    "destination",
    "category",
    "target",
    "offset",
    "length",
    "stage",
    "voter_a",
    "voter_b",
    "voter_c",
    "label",
    "remote",
    "region",
    "cost",
]
MAX = 2**64 - 1


def concrete(batch):
    rows = "".join(
        name + " " + " ".join(map(str, args)) + "\n" for name, args in batch.items()
    )
    exe = Path(__file__).resolve().parent / "build/rules"
    lines = subprocess.check_output(
        [exe], input=rows, text=True, timeout=5
    ).splitlines()
    return {
        name: tuple(map(int, row.strip("()").split(", ")))
        for name, row in zip(batch, lines, strict=True)
    }


def choose(test, yes, no):
    return yes if test else no


def admission_inputs(state, policy, request):
    env = {**state, **policy, **request, "id": request["ticket"]}
    return {name: [env[k] for k in FIELDS[name]] for name in GATES}


def admit(state, policy, request, call=concrete, select=choose):
    return decide(state, call(admission_inputs(state, policy, request)), call, select)


def decide(state, results, call, select):
    """Combine the nine core votes even when a caller batches additional checks."""
    votes = [results[name][-1] for name in GATES]
    allowed = call({"decision": votes})["decision"][1]
    proposal = dict(
        state,
        attempts=results["retry"][0],
        pending=results["breaker"][0],
        last=results["dedup"][0],
        personal=results["quota"][0],
        shared=results["quota"][1],
    )
    return (
        allowed,
        {k: select(allowed == 1, proposal[k], state[k]) for k in STATE},
        results,
    )


def finish(state, ticket, success, select=choose):
    """Trusted receipt. A failed operation still costs one attempt and its quota."""
    active = (state["pending"] == 1) & (state["last"] == ticket) & (ticket > 0)
    active = active & (state["completed"] < MAX) & (state["failures"] < MAX)
    proposal = dict(
        state,
        pending=0,
        failures=select(success, 0, state["failures"] + 1),
        attempts=select(success, 0, state["attempts"]),
        completed=select(success, state["completed"] + 1, state["completed"]),
    )
    return active, {k: select(active, proposal[k], state[k]) for k in STATE}
