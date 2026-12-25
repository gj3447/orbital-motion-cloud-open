import json, os, shutil, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import omc_open as o

TASK = dict(title="t", name="goal", context="def two : Nat := 2\n", statement="theorem goal (a b : Nat) : a + b = b + a", reward=10)


class Proofs(unittest.TestCase):
    def test_honest(self):
        o.check_proof(TASK, "  omega")
        o.check_proof(TASK, "  have h : a + b = b + a := by\n    exact Nat.add_comm a b\n  exact h")

    def test_cheats(self):
        for bad in ("  sorry", "  stop", "  exact sorryAx _", "  rfl", "", "omega",
                    "  stop\n  namespace X theorem goal : True := trivial",
                    "  omega\n  theorem x : True := trivial", "  omega\n  #eval 1", "  run_tac pure ()",
                    "  set_option warn.sorry false in stop", "  exact (by native_decide)", "  omega\n  /- open"):
            with self.subTest(bad), self.assertRaises(o.Refused):
                o.check_proof(TASK, bad)

    def test_every_published_block_is_valid(self):
        o.Ledger(lean=True)


class Chain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        for k in ("checker", "ann", "bob"):
            o.openssl("genpkey", "-algorithm", "ML-DSA-65", "-out", cls.keys / k)
        cls.who = {k: o.address(o.public_key(cls.keys / k)) for k in ("checker", "ann", "bob")}

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / "tasks").mkdir()
        (self.root / "chain").mkdir()
        (self.root / "tasks/1.json").write_text(json.dumps(TASK))
        (self.root / "chain/genesis.json").write_text(json.dumps(dict(network="t", coin="t", supply_cap=15, nonce="n", checker=self.who["checker"])))

    def ledger(self):
        return o.Ledger(self.root)

    def claim(self, who, proof="  omega", task="1"):
        l = self.ledger()
        return o.sign(dict(kind="proof", chain=l.chain, task=task, task_digest=l.tasks[task]["digest"], proof=proof), self.keys / who)

    def send(self, who, to, amount, nonce=1):
        return o.sign(dict(kind="transfer", chain=self.ledger().chain, to=self.who[to], amount=amount, nonce=nonce), self.keys / who)

    def seal(self, *entries, key="checker"):
        return self.ledger().seal(list(entries), self.keys / key)

    def refused(self, *entries, **kw):
        with self.assertRaises(o.Refused):
            self.seal(*entries, **kw)
        self.assertEqual(len(list((self.root / "chain").glob("0*.json"))), self.ledger().height)

    def test_earn_and_send(self):
        self.seal(self.claim("ann"))
        self.seal(self.send("ann", "bob", 4))
        l = self.ledger()
        self.assertEqual((l.balances[self.who["ann"]], l.balances[self.who["bob"]], l.supply), (6, 4, 10))
        self.refused(self.send("ann", "bob", 4))            # replay
        self.refused(self.send("ann", "bob", 7, nonce=2))   # overspend
        self.refused(self.send("ann", "bob", -1, nonce=2))
        self.refused(self.claim("bob"))                     # already solved

    def test_bad_entries(self):
        self.refused(self.claim("ann", "  stop"))
        self.refused(self.claim("ann"), key="ann")          # not the checker
        stolen = self.claim("ann")
        stolen["public_key"] = o.public_key(self.keys / "bob")
        self.refused(stolen)
        (self.root / "tasks/2.json").write_text(json.dumps(TASK))
        self.refused(self.claim("ann"), self.claim("ann", task="2"))  # over the cap

    def test_changed_history(self):
        path = self.seal(self.claim("ann"))
        old = path.read_text()
        packet = json.loads(old)
        packet["body"]["entries"][0]["body"]["proof"] = "  rfl"
        path.write_text(json.dumps(packet))
        with self.assertRaises(o.Refused):
            self.ledger()
        path.write_text(old)
        (self.root / "tasks/1.json").write_text(json.dumps(dict(TASK, reward=11)))
        with self.assertRaises(o.Refused):
            self.ledger()


class Sandbox(unittest.TestCase):
    def test_broken_sandbox_is_not_a_wrong_proof(self):
        real = o.sandbox
        o.sandbox = lambda command, own=False: ["sh", "-c", "cat > /dev/null; echo 'bwrap: not permitted' >&2; exit 1"]
        try:
            with self.assertRaises(o.TooSlow):
                o.self_test()
        finally:
            o.sandbox = real


if __name__ == "__main__":
    unittest.main()
