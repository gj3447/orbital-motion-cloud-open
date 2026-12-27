"""Compare the actual rules executable with small independent oracles."""
from collections import Counter
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import omc_learn as lm
import omc_rules as rules


class Rules(unittest.TestCase):
    def test_model_counts_and_unseen_prefixes(self):
        rng = random.Random(2402)
        words = ("α", "foo", "β", "z", "0", "▷")
        rows = [dict(task=str(i), proof=" ".join(rng.choices(words, k=40))) for i in range(8)]
        counts = lm.fit(rows)
        oracle = {}
        for row in rows:
            tokens = row["proof"].split()
            for i, token in enumerate(tokens):
                for size in range(min(i, 2)+1):
                    key = " ".join(tokens[i-size:i])
                    oracle.setdefault(key, Counter())[token] += 1
        self.assertEqual(counts, oracle)
        for prefix in ([], ["foo"], ["α", "z"], ["?", "β"], ["?", "?"]):
            for k in (0, 1, 2):
                key = next(key for j in range(min(len(prefix), k), -1, -1)
                           if (key := " ".join(prefix[len(prefix)-j:])) in oracle)
                expected = min(oracle[key], key=lambda w: (-oracle[key][w], w))
                self.assertEqual(lm.choose(counts, prefix, k), expected)

    def test_money_beyond_float_range_and_overflow(self):
        limit = (1 << 64) - 1
        for amount in (1, 99, 100, 101, 2**53 + 17, limit):
            for rate in (0, 1, 10, 50, 99):
                fee = (amount * rate + 99) // 100
                self.assertEqual(rules.run("pay", amount, 0, 0, amount, 0, 1, rate),
                                 (1, 0, amount-fee, fee))
                self.assertEqual(rules.run("genesis", amount, rate), (amount * rate // 100,))
        with self.assertRaises(ValueError):
            rules.run("mint", limit, limit, 1, 0)
        self.assertEqual(rules.run("pay", 50, 0, 0, 1, 2, 2, 0), (2,))
        self.assertEqual(rules.run("proof", 10, 30, 9, 9, 1, 6, 4, 1, 1), (1,20,20,13,0))
        self.assertEqual(rules.run("proof", 10, 19, 9, 9, 1, 6, 4, 1, 1), (0,))

    def test_roster_threshold_and_duplicate_voters(self):
        for n in range(1, 101):
            faults, q = rules.run("quorum", n)
            self.assertEqual((faults, q), ((n-1)//3, 2*n//3+1))
            self.assertEqual(rules.run("majority", n, *range(q)), (1,))
            self.assertEqual(rules.run("majority", n, *range(q-1), n), (0,))
            if q > 1:
                self.assertEqual(rules.run("majority", n, *range(q-1), 0), (0,))
        # A proposal with a still-pending proof cannot overturn a lock.
        facts = [4,0,1,2,0,4,2,0,0,1,0,0,0,0,0]
        self.assertEqual(rules.run("advance", *facts), (2,))
        facts[7] = 1
        self.assertEqual(rules.run("advance", *facts), (1,))
        facts[3] = 0
        self.assertEqual(rules.run("advance", *facts), (0,))
        facts[4] = 1
        self.assertEqual(rules.run("advance", *facts), (2,))

    def test_atomic_invalid_input(self):
        for value in (True, 0.0, -1, 2**64):
            with self.assertRaises(ValueError):
                rules.run("fee", value, 10)
        with self.assertRaises(ValueError):
            rules.run("reserve", 3, 4, 10, 0)
        self.assertEqual(rules.run("reserve", 3, 0, 10, 10, 4, 3), (3,0,0,0,0,3))
