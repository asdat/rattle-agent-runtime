import os
import unittest
from itertools import product

from engine import concrete

if os.environ.get("RATTLE_TEST_DATABASE_URL"):
    from team.ledger import decision_bits


@unittest.skipUnless(os.environ.get("RATTLE_TEST_DATABASE_URL"), "team dependencies")
class Batch(unittest.TestCase):
    def test_vote_table(self):
        for votes in product((0, 1), repeat=9):
            expected = concrete({"decision": votes})["decision"]
            self.assertEqual(expected, (int(all(votes)),) * 2)
            self.assertEqual(decision_bits(votes), expected)
            self.assertEqual(decision_bits(votes), expected)
