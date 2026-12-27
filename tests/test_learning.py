import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import omc_learn as lm
from omc_open import Refused


class Learning(unittest.TestCase):
    def train(self, examples):
        # Deliberately non-lexical IDs. Block order, not filenames, sets the split.
        rows = {name:dict(task=name, task_digest=name, proof=text)
                for name, text in zip(("z", "q", "a"), examples)}
        return lm.train(SimpleNamespace(proofs=rows, chain=SimpleNamespace(id="n", head="h", height=4)))

    def test_no_holdout_leak(self):
        data = ["a b c a b c", "d b e d b e"]
        model = self.train(data + ["a b c d b e"])
        unseen = self.train(data + ["unseen word here"])
        self.assertEqual(model["counts"], unseen["counts"])
        self.assertNotIn("unseen", unseen["counts"][""])
        self.assertEqual(model["evaluation"]["by_task"][0]["task"], "a")
        self.assertEqual(unseen["evaluation"]["decision"], "HOLD")
        self.assertEqual(model["evaluation"]["decision"], "RECOMMEND")
        loaded = json.loads(json.dumps(model, sort_keys=True))
        self.assertEqual(lm.choose(loaded["counts"], ["a", "b"], 2), "c")
        self.assertEqual(lm.choose(loaded["counts"], ["d", "b"], 2), "e")
        self.assertEqual(lm.choose(loaded["counts"], ["unknown"], 2), "b")

    def test_no_use_when_tied(self):
        with self.assertRaises(Refused):
            self.train(["first", "second"])
        score = self.train(["x", "x", "x"])["evaluation"]
        self.assertEqual(score["decision"], "HOLD")
        self.assertEqual(score["most_common"], score["two_previous"])
        self.assertEqual(lm.tokens("  simp [ih] <;> rfl"), ["simp", "[", "ih", "]", "<", ";", ">", "rfl"])
