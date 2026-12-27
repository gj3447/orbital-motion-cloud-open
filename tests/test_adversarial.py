"""Local failure, accounting and isolation checks. No public peer, wallet or provider."""
from concurrent.futures import ThreadPoolExecutor
import copy
from pathlib import Path
import random
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import omc_community as community
import omc_learn as lm
import omc_model as model
import omc_node as n
import omc_open as o


class IsolationAndAccounting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.names = {}
        for person in ("a", "b", "c", "d", "x", "y", "author"):
            o.openssl("genpkey", "-algorithm", "ML-DSA-65", "-out", cls.keys/person)
            cls.names[person] = o.address(o.public_key(cls.keys/person))

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        n.write(self.folder/"genesis.json", dict(network="local", coin="tMHC", supply_cap=10000,
            unit=1000, nonce="test", founder=dict(mode="none", percent=0, address=None), work_bits=5,
            validators=[self.names[k] for k in "abcd"], commons_percent=10, rules=community.RULES))
        self.chain = n.Chain(self.folder, lean=True)

    def tx(self, person, kind, **fields):
        return n.entry(self.chain, self.keys/person, kind=kind, **fields)

    def block(self, *entries):
        c = self.chain
        return dict(chain=c.id, kind="block", height=c.height+1, previous=c.head, entries=list(entries))

    def commit(self, *entries):
        body = self.block(*entries)
        vote = dict(chain=self.chain.id, block=o.digest("block", body), kind="precommit",
                    height=body["height"], round=0)
        self.chain.accept(dict(block=body, commit=[o.sign(vote, self.keys/k) for k in "abc"]))

    def accept_on_appeal(self):
        t = self.chain.tasks["001"]
        self.commit(self.tx("author", "nominate", task="001", task_digest=t["digest"],
                            note="first", previous=None, reward=10000))
        ref = self.chain.board.calls["001"]["id"]
        self.commit(*(self.tx(k, "review", council=0, task="001", proposal=ref, approve=False,
                              note="revise") for k in "ad"))
        self.commit(self.tx("author", "appeal", task="001", proposal=ref, note="corrected"))
        ref = self.chain.board.calls["001"]["id"]
        self.commit(*(self.tx(k, "review", council=0, task="001", proposal=ref, approve=True,
                              note="approved") for k in "abc"))
        return ref

    def grant(self, person, ref):
        return self.tx(person, "join", task="001", proposal=ref, until=30, serial=1)

    def test_trial_and_siblings_do_not_share_mutable_rows(self):
        c = self.chain
        ref = self.accept_on_appeal()
        with self.assertRaises(o.Refused):
            self.commit(self.grant("d", ref))  # reviewer before the appeal
        self.commit(self.grant("x", ref))
        expected = copy.deepcopy((c.validators, vars(c.board)))
        trial, sibling = c.fork(), c.fork()
        trial.validators.pop()
        row = trial.board.calls["001"]
        row["status"] = "EXPIRED"
        row["votes"][self.names["a"]]["note"] = "trial"
        row["appeal"]["previous"] = "trial"
        row["appeal"]["votes"][self.names["d"]]["approve"] = True
        trial.board.members[self.names["x"]]["left"] = True
        for other in (c, sibling, n.Chain(self.folder, lean=True)):
            self.assertEqual((other.validators, vars(other.board)), expected)

    def test_two_valid_solvers_rollback_and_single_payment(self):
        c = self.chain
        ref = self.accept_on_appeal()
        self.commit(self.grant("x", ref), self.grant("y", ref))
        proof = o.load(ROOT/"chain/000001.json")["body"]["entries"][0]["body"]["proof"]
        self.commit(*(self.tx(k, "seal", seal=n.seal_of(self.names[k], "001", proof, k)) for k in "xy"))
        packets = [self.tx(k, "proof", task="001", task_digest=c.tasks["001"]["digest"],
                           serial=1, proof=proof, salt=k) for k in "xy"]
        before = copy.deepcopy((c.summary(), vars(c.board)))
        for pair in (packets, packets[::-1]):
            with self.assertRaises(o.Refused):
                c.after(self.block(*pair))
            self.assertEqual(before, (c.summary(), vars(c.board)))
        self.commit(packets[0])
        with self.assertRaises(o.Refused):
            self.commit(packets[1])
        replay = n.Chain(self.folder, lean=True)
        self.assertEqual(replay.balances, {self.names["x"]:10000})
        self.assertEqual(replay.summary(), c.summary())
        self.assertEqual(replay.board.totals(replay)["mint_reserved"], 0)

    def test_funding_against_independent_reference(self):
        # Integer oracle in approval order. Include cases that skip a large unaffordable task.
        rng = random.Random(1227)
        for _ in range(200):
            c = self.chain.fork()
            c.commons = rng.randrange(0, 1001)
            c.supply = rng.randrange(9000, 10001)
            asks = [rng.randrange(1, 1501) for _ in range(12)]
            keys = list(range(len(asks)))
            rng.shuffle(keys)
            c.board.calls = {i:dict(status="WAITING_FUNDS", order=i, reward=asks[i]) for i in keys}
            pool, room = c.commons, 10000-c.supply
            expected = {}
            for i, price in enumerate(asks):
                if price <= pool+room:
                    mint = max(0, price-pool)
                    expected[i] = (price-mint, mint)
                    room -= mint
                    pool -= price-mint
            c.board.fund(c)
            c.board.fund(c)
            actual = {i:(row["pool"], row["mint"]) for i,row in c.board.calls.items() if row["status"] == "OPEN"}
            self.assertEqual(actual, expected)
            self.assertEqual(c.board.totals(c), dict(pool_reserved=c.commons-pool, pool_available=pool,
                            mint_reserved=10000-c.supply-room, mint_available=room))

    def test_unreadable_answer_never_reaches_billing(self):
        p = model.Provider(self.folder, "unused", self.keys/"y", "0.1", "local", ask=lambda q: "가"*1000)
        p.chain.balances[self.names["x"]] = p.chain.supply = 1000
        packet = self.tx("x", "payment", to=self.names["y"], amount=100, nonce=1,
                         memo=o.digest("question", ["hello", "salt"]))
        with patch.object(n, "MAX_BYTES", 10000), patch.object(n, "follow"), patch.object(n, "fetch") as submit:
            with self.assertRaisesRegex(o.Refused, "too large"):
                p.answer(dict(payment=packet, question="hello", salt="salt"))
            submit.assert_not_called()
        self.assertFalse(p.answers)
        self.assertEqual(p.chain.balances, {self.names["x"]:1000})

    def test_receipt_created_by_other_client_before_send(self):
        receipt = self.folder/"receipt"
        offer = dict(seller=self.names["y"], price=10, model="local")
        def simultaneous_write(chain, node):
            chain.mint(self.names["x"], 100)
            model.save_receipt(receipt, {"already":"pending"})
        with patch.object(model, "read_offer", return_value=offer), patch.object(n, "follow", simultaneous_write), \
                patch.object(n, "fetch") as send:
            with self.assertRaisesRegex(o.Refused, "receipt already created"):
                model.ask(self.folder, "unused", "unused", self.keys/"x", "different", "1", receipt)
            send.assert_not_called()
        self.assertEqual(o.load(receipt), {"already":"pending"})

    def test_same_round_expiry_and_reassignment(self):
        self.accept_on_appeal()
        c = self.chain
        self.commit(self.tx("author", "nominate", task="002", previous=None, note="second",
                            task_digest=c.tasks["002"]["digest"], reward=10000))
        ref = c.board.calls["002"]["id"]
        self.commit(*(self.tx(k, "review", task="002", proposal=ref, council=0,
                              approve=True, note="approved") for k in "abc"))
        self.assertEqual(c.board.calls["002"]["status"], "WAITING_FUNDS")
        # Boundary fixture: skip empty time, without creating artificial blocks.
        end = c.board.calls["001"]["until"]
        for height, expected in ((end, "WAITING_FUNDS"), (end+1, "OPEN")):
            trial = c.fork()
            trial.board.advance(height)
            trial.board.fund(trial)
            self.assertEqual(trial.board.calls["002"]["status"], expected)
            self.assertEqual(trial.board.totals(trial)["mint_reserved"], 10000)
        self.assertEqual(c.board.calls["001"]["status"], "OPEN")
        self.assertEqual(c.board.calls["002"]["status"], "WAITING_FUNDS")


class DataIntegrity(unittest.TestCase):
    def test_receipt_publish_race_and_restart(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))/"receipt"
        barrier = threading.Barrier(2)
        def save(tag):
            barrier.wait(timeout=10)
            try:
                model.save_receipt(path, {"tag":tag})
            except o.Refused:
                return None
            return tag
        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = [t for t in pool.map(save, ["one", "two"]) if t]
        self.assertEqual(len(winners), 1)
        self.assertEqual(o.load(path), {"tag":winners[0]})
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        with self.assertRaises(o.Refused):
            model.save_receipt(path, {"tag":"later"})
        self.assertEqual(o.load(path), {"tag":winners[0]})

    def test_model_scores_and_source_must_reproduce(self):
        proofs = {k:dict(task=k, task_digest=k, proof=k+" x y z") for k in ("a", "b", "c")}
        book = SimpleNamespace(proofs=proofs, chain=SimpleNamespace(id="local", height=8, head="h"))
        saved = lm.train(book)
        self.assertTrue(lm.verify(book, saved)["verified"])
        for key in ("network", "height", "head", "training", "evaluation", "counts"):
            bad = copy.deepcopy(saved)
            if key == "evaluation":
                bad[key]["two_previous"] += 1
            elif key == "counts":
                bad[key][""]["x"] += 1
            else:
                bad[key] = "different"
            with self.assertRaises(o.Refused):
                lm.verify(book, bad)
