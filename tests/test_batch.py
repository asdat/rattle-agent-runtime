"""Batched independent gates must agree with the separate policy evaluations."""

import unittest

from config_io import load
from engine import GATES, STATE, admit, concrete
from gateway import gate, policy_vote


class Batch(unittest.TestCase):
    def test_decision_equivalence(self):
        manifest = load("examples/firewall.json")
        policy = manifest["policy"]
        initial = dict.fromkeys(STATE, 0)
        initial.update(personal=manifest["personal"], shared=manifest["shared"])
        for request in manifest["requests"]:
            ticket = request["ticket"]
            ctx = manifest["routes"][str(ticket)]["context"]
            for failures, caller, approval in [
                (0, 10, 0),
                (0, 11, ticket),
                (policy["threshold"], 10, ticket),
            ]:
                state = dict(initial, failures=failures)
                ok, after, base = admit(state, policy, request)
                extra = policy_vote(ctx, ticket, caller, approval, 1)
                expected = bool(ok) and all(v[-1] for v in extra.values())
                batches = []

                def evaluate(batch):
                    batches.append(batch)
                    return concrete(batch)

                result, updated, votes = gate(
                    state, policy, request, ctx, caller, approval, 1, call=evaluate
                )
                self.assertEqual(bool(result), expected)
                self.assertEqual(updated, after if expected else state)
                self.assertEqual(votes, base | extra)
                self.assertEqual(
                    [set(b) for b in batches], [set(GATES) | set(extra), {"decision"}]
                )
                self.assertEqual(batches[0]["breaker"][1], policy["threshold"])
                self.assertEqual(batches[0]["escalation"][1], ctx["threshold"])
