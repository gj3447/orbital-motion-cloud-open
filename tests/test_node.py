import json, os, random, socket, subprocess, sys, tempfile, threading, time, unittest, urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import omc_open as o
import omc_handoff as handoff
import omc_model
from omc_commons import Commons
import omc_node as n

TASK = dict(title="t", name="goal", context="", statement="theorem goal (a b : Nat) : a + b = b + a", reward=10)
TASKS = {"1": dict(TASK, id="1", digest=o.digest("task", TASK))}


def genesis(validators, founder=None, percent=0, mode="none", cap=1000):
    return dict(network="t", coin="t", supply_cap=cap, nonce="n", validators=validators, founder=dict(address=founder, percent=percent, mode=mode))


def name(i):
    return "omc1" + f"{i:096x}"


def fake_sign(body, key):
    return dict(body=json.loads(json.dumps(body)), public_key=key, signature="")


class Agreement(unittest.TestCase):
    """Random delays, losses, restarts and one lying validator. Signatures are simulated: a node can only sign as itself."""

    def setUp(self):
        for target, attr, value in ((n, "signer", lambda p: p["public_key"]), (o, "sign", fake_sign),
                                    (o, "public_key", lambda k: k), (o, "address", lambda k: k)):
            self.enterContext(mock.patch.object(target, attr, value))
        self.enterContext(mock.patch.object(n.os, "fsync", lambda fd: None))

    def world(self, seed, liar=True, count=4, goal=6):
        rnd, names = random.Random(seed), [name(i) for i in range(count)]
        with tempfile.TemporaryDirectory() as d:
            d, wire, cores, now = Path(d), [], [], 0.0
            honest = count - 1 if liar else count
            first = [None] * count

            def boot(i):
                def send(packet):
                    for j in range(honest):
                        if j != i:
                            wire.append((now + rnd.random() * 3, j, packet))
                return n.Core(n.Chain(d / str(i), TASKS), names[i], send, d / f"record{i}.json", pause=2.0)

            for i in range(honest):
                (d / str(i) / "chain").mkdir(parents=True)
                (d / str(i) / "genesis.json").write_text(json.dumps(genesis(names)))
                cores.append(boot(i))
            chain_id, blocks, spoken = cores[0].chain.id, {}, {}
            calm, loss = rnd.uniform(50, 250), [[0] * honest for _ in range(honest)]
            serial = 0
            while now < 1500 and min(c.chain.height for c in cores) < goal:
                now += .5
                rough = now < calm
                if now % 5 == 0:   # links fail one by one and change every few seconds
                    loss = [[rnd.choice((0, .3, 1)) for _ in range(honest)] for _ in range(honest)]
                if rnd.random() < .3 and len(cores[0].pool) < 4:
                    serial += 1
                    e = fake_sign(dict(kind="seal", chain=chain_id, seal=f"{serial:096x}"), name(99))
                    for i in (range(honest) if not rough else rnd.sample(range(honest), 1)):
                        wire.append((now, i, e))
                if liar:   # backs whatever each validator already believes, so that they split if they can
                    for i, c in enumerate(cores):
                        h, r = c.chain.height + 1, max(0, c.round)
                        base = dict(chain=chain_id, height=h, round=r)
                        lies = []
                        if c.proposer(r) == names[-1]:
                            e = fake_sign(dict(kind="seal", chain=chain_id, seal=f"{h * 100 + r * 10 + i % 2:x}".rjust(96, "f")), name(98))
                            own = dict(kind="block", chain=chain_id, height=h, previous=c.chain.head, entries=[e])
                            lies.append(dict(base, kind="proposal", block=own, valid_round=-1, proof=[]))
                        seen = c.messages.get(("proposal", r, c.proposer(r)))
                        if seen:
                            pick = o.digest("block", seen["body"]["block"])
                            lies += [dict(base, kind="prevote", block=pick)] * (rnd.random() < .5)
                            lies += [dict(base, kind="precommit", block=pick if rnd.random() < .7 else None)] * (rnd.random() < .3)
                        wire += [(now + rnd.random() * .5, i, fake_sign(x, names[-1])) for x in lies]
                if rough and rnd.random() < .03:   # power cut: only what is on disk survives
                    i = rnd.randrange(honest)
                    cores[i] = boot(i)
                if now % 2 == 0:
                    for i, c in enumerate(cores):
                        for m in list(c.messages.values()) + [e for _, e in c.pool.values()]:
                            for j in range(honest):
                                if j != i:
                                    wire.append((now + rnd.random(), j, m))
                due, wire[:] = [w for w in wire if w[0] <= now], [w for w in wire if w[0] > now]
                rnd.shuffle(due)
                for _, i, m in due:
                    sender = m["public_key"]
                    if rough and sender in names[:honest] and sender != names[i] and rnd.random() < loss[names.index(sender)][i]:
                        continue
                    try:
                        cores[i].add(m)
                    except o.Refused:
                        pass
                for i, c in enumerate(cores):
                    if (not rough or rnd.random() < .01):
                        ahead = max(cores, key=lambda x: x.chain.height)
                        if ahead.chain.height > c.chain.height:
                            c.commit(o.load(ahead.chain.path(c.chain.height + 1)))
                    c.tick(now)
                    for m in c.messages.values():   # an honest validator never contradicts itself
                        b = m["body"]
                        if m["public_key"] == names[i]:
                            slot = i, b["height"], b["round"], b["kind"]
                            self.assertEqual(spoken.setdefault(slot, b), b, f"double vote, seed {seed}")
                    for h in range(1, c.chain.height + 1):
                        if (i, h) not in blocks:
                            blocks[i, h] = o.digest("block", o.load(c.chain.path(h))["block"])
                        self.assertEqual(blocks[i, h], blocks.setdefault(h, blocks[i, h]), f"two different blocks, seed {seed}")
            self.assertGreaterEqual(min(c.chain.height for c in cores), goal, f"stuck, seed {seed}")
            return max(b[2] for b in spoken)

    def test_random_worlds(self):
        deepest = max(self.world(seed) for seed in range(int(os.environ.get("OMC_FIRST", 0)), int(os.environ.get("OMC_FIRST", 0)) + int(os.environ.get("OMC_WORLDS", 40))))
        self.assertGreater(deepest, 0, "the test never reached a second round")

    def test_a_refused_entry_does_not_circulate_forever(self):
        with tempfile.TemporaryDirectory() as d:
            cores = []
            for i in range(4):   # followers: nobody puts the entry into a block
                (Path(d) / str(i) / "chain").mkdir(parents=True)
                (Path(d) / str(i) / "genesis.json").write_text(json.dumps(genesis([name(k) for k in range(4)])))
                cores.append(n.Core(n.Chain(Path(d) / str(i), TASKS)))
            cores[0].add(fake_sign(dict(kind="seal", chain=cores[0].chain.id, seal="1" * 96), name(99)))
            for step in range(4 * n.POOL_SECONDS):   # the nodes' clocks are never at the same point
                cores[step % 4].tick(step / 2)
                for c in cores:
                    for _, e in list(c.pool.values()):
                        for other in cores:
                            other.add(e)
                if step == 40:
                    self.assertTrue(all(c.pool for c in cores))
            self.assertFalse(any(c.pool for c in cores))

    def test_seven_validators_and_no_liar(self):
        self.world(1, count=7)
        self.world(2, liar=False)


class Rules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        for k in ("v0", "v1", "v2", "v3", "founder", "ann", "bob"):
            o.openssl("genpkey", "-algorithm", "ML-DSA-65", "-out", cls.keys / k)
        cls.who = {k.name: o.address(o.public_key(k)) for k in cls.keys.iterdir()}
        cls.validators = [cls.who[f"v{i}"] for i in range(4)]

    def chain(self, **founder):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (d / "genesis.json").write_text(json.dumps(genesis(self.validators, **founder)))
        return n.Chain(d, TASKS, lean=True)

    def sign(self, chain, who, **body):
        return o.sign(dict(chain=chain.id, **body), self.keys / who)

    def seal(self, chain, *entries, voters=("v0", "v1", "v2"), rounds=(0, 0, 0)):
        block = dict(kind="block", chain=chain.id, height=chain.height + 1, previous=chain.head, entries=list(entries))
        votes = [self.sign(chain, v, kind="precommit", height=chain.height + 1, round=r, block=o.digest("block", block)) for v, r in zip(voters, rounds)]
        return dict(block=block, commit=votes)

    def solve(self, chain, who="ann", proof="  omega"):
        s = n.seal_of(self.who[who], "1", proof, "salt")
        chain.accept(self.seal(chain, self.sign(chain, who, kind="seal", seal=s)))
        return self.sign(chain, who, kind="proof", task="1", task_digest=TASKS["1"]["digest"], proof=proof, salt="salt")

    def test_founder_share(self):
        for mode, percent, ann, founder in (("none", 0, 10, 0), ("stream", 50, 5, 5), ("stream", 20, 8, 2), ("genesis", 50, 10, 500)):
            with self.subTest(mode=mode, percent=percent):
                c = self.chain(mode=mode, percent=percent, founder=self.who["founder"] if percent else None)
                c.accept(self.seal(c, self.solve(c)))
                self.assertEqual((c.balances[self.who["ann"]], c.balances.get(self.who["founder"], 0)), (ann, founder))
                self.assertEqual(c.supply, sum(c.balances.values()))
                self.assertEqual(n.Chain(c.folder, TASKS, lean=True).balances, c.balances)

    def test_votes_are_required(self):
        c = self.chain()
        e = self.sign(c, "ann", kind="seal", seal="0" * 96)
        for bad in (dict(voters=("v0", "v1")), dict(voters=("v0", "v1", "v1")), dict(voters=("v0", "v1", "founder")), dict(rounds=(0, 0, 1))):
            with self.subTest(bad), self.assertRaises(o.Refused):
                c.accept(self.seal(c, e, **bad))
        forged = self.seal(c, e)
        forged["commit"][2]["public_key"] = o.public_key(self.keys / "v3")
        with self.assertRaises(o.Refused):
            c.accept(forged)
        c.accept(self.seal(c, e))

    def test_a_copied_proof_earns_nothing(self):
        c = self.chain()
        seen = self.solve(c)["body"]
        theft = o.sign(seen, self.keys / "bob")
        s = self.sign(c, "bob", kind="seal", seal=n.seal_of(self.who["bob"], "1", "  omega", "salt"))
        for entries in ((theft,), (s, theft)):
            with self.assertRaises(o.Refused):
                c.accept(self.seal(c, *entries))
        with self.assertRaises(o.Refused):
            c.accept(self.seal(c, self.solve(c, "bob", "  stop")))

    def test_an_earlier_majority_must_be_proven(self):
        c = self.chain()
        core = n.Core(c)
        block = dict(kind="block", chain=c.id, height=1, previous=c.head, entries=[self.sign(c, "ann", kind="seal", seal="0" * 96)])
        vote = lambda v, **k: self.sign(c, v, **dict(dict(kind="prevote", height=1, round=0, block=o.digest("block", block)), **k))
        say = lambda proof: core.add(self.sign(c, "v2", kind="proposal", height=1, round=1, block=block, valid_round=0, proof=proof))
        for bad in ([], [vote("v2")] * 3, [vote("v0"), vote("v1"), vote("v2", kind="precommit")],
                    [vote("v0"), vote("v1"), vote("v2", block=None)], [vote("v0"), vote("v1"), vote("ann")]):
            with self.assertRaises(o.Refused):
                say(bad)
        self.assertTrue(say([vote("v0"), vote("v1"), vote("v2")]))

    def test_a_busy_computer_is_not_a_wrong_proof(self):
        c = self.chain()
        packet = self.seal(c, self.solve(c))
        with mock.patch.object(o, "check_proof", side_effect=o.TooSlow("busy")), self.assertRaises(o.Refused):
            c.accept(packet)
        c.accept(packet)

    def test_transfers(self):
        c = self.chain()
        c.accept(self.seal(c, self.solve(c)))
        pay = lambda amount, nonce: self.seal(c, self.sign(c, "ann", kind="transfer", to=self.who["bob"], amount=amount, nonce=nonce))
        once = pay(4, 1)
        c.accept(once)
        for bad in (once, pay(4, 1), pay(7, 2), pay(-1, 2), pay(True, 2)):
            with self.assertRaises(o.Refused):
                c.accept(bad)
        self.assertEqual((c.balances[self.who["ann"]], c.balances[self.who["bob"]]), (6, 4))


class RealNodes(Rules):
    """Four processes over HTTP; one is killed, the rest continue, and it catches up after a restart."""
    test_founder_share = test_votes_are_required = test_a_copied_proof_earns_nothing = test_transfers = test_an_earlier_majority_must_be_proven = test_a_busy_computer_is_not_a_wrong_proof = None

    def test_kill_and_return(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        socks = [socket.socket() for _ in range(5)]
        for s in socks:
            s.bind(("127.0.0.1", 0))
        ports = [s.getsockname()[1] for s in socks]
        for s in socks:
            s.close()
        g = genesis(self.validators, self.who["founder"], 50, "stream")
        for i in range(6):
            (d / str(i)).mkdir()
            (d / str(i) / "genesis.json").write_text(json.dumps(g))
        running = {}
        self.addCleanup(lambda: [(p.kill(), p.wait()) for p in running.values()])

        def start(i):   # number 4 has no key: it only follows
            who = ["--key", self.keys / f"v{i}", "--record", d / f"record{i}"] if i < 4 else []
            peers = [x for j, p in enumerate(ports) if j != i for x in ("--peer", f"http://127.0.0.1:{p}")]
            running[i] = subprocess.Popen([sys.executable, ROOT / "omc_node.py", "run", d / str(i), "--port", str(ports[i]), *who, *peers],
                                          stdout=subprocess.DEVNULL)

        def node(i):
            try:
                return n.fetch(f"http://127.0.0.1:{ports[i]}/status")
            except OSError:
                return dict(height=-1)

        def wait(ok, seconds=60):
            end = time.time() + seconds
            while not ok():
                self.assertLess(time.time(), end, [node(i) for i in range(5)])
                time.sleep(.2)

        def run(*args):
            return subprocess.run([sys.executable, ROOT / "omc_node.py", *map(str, args)], capture_output=True, text=True, timeout=150)

        for i in range(5):
            start(i)
        wait(lambda: all(node(i)["height"] == 0 for i in range(5)))
        (d / "proof").write_text(o.load(ROOT / "chain/000001.json")["body"]["entries"][0]["body"]["proof"])
        done = run("claim", d / "5", f"http://127.0.0.1:{ports[4]}", "001", d / "proof", self.keys / "ann")
        self.assertIn("balance 5", done.stdout, done.stderr)
        running[2].kill()
        running.pop(2).wait()
        done = run("send", d / "5", f"http://127.0.0.1:{ports[0]}", self.who["bob"], 2, self.keys / "ann")
        self.assertIn("sent in block 3", done.stdout, done.stderr)
        start(2)
        wait(lambda: len({node(i).get("head") for i in range(5)}) == 1 and node(2)["height"] == 3)
        self.assertEqual(node(4)["balances"], {self.who["ann"]: 3, self.who["bob"]: 2, self.who["founder"]: 5})
        self.assertEqual(run("audit", d / "4").returncode, 0)


def open_genesis(validators, bits=8):
    return dict(genesis(validators, cap=1_000_000), unit=1000, work_bits=bits, commons_percent=10)


class OpenRules(unittest.TestCase):
    """Work, model payments and the hand-over of validators."""

    @classmethod
    def setUpClass(cls):
        cls.keys = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        for k in ("v0", "v1", "v2", "v3", "w0", "w1", "w2", "ann", "bob", "other-model", "kim"):
            o.openssl("genpkey", "-algorithm", "ML-DSA-65", "-out", cls.keys / k)
        cls.who = {k.name: o.address(o.public_key(k)) for k in cls.keys.iterdir()}

    def setUp(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (d / "genesis.json").write_text(json.dumps(open_genesis([self.who[f"v{i}"] for i in range(4)])))
        self.c = n.Chain(d, TASKS)

    def put(self, *entries, voters=("v0", "v1", "v2")):
        c = self.c
        block = dict(kind="block", chain=c.id, height=c.height + 1, previous=c.head, entries=list(entries))
        c.accept(dict(block=block, commit=[o.sign(dict(kind="precommit", chain=c.id, height=c.height + 1, round=0, block=o.digest("block", block)),
                                                  self.keys / v) for v in voters]))

    def entry(self, who, **body):
        return n.entry(self.c, self.keys / who, **body)

    def earn(self, who):
        self.put(self.entry(who, kind="seal", seal=n.seal_of(self.who[who], "1", "  omega", "s")))
        self.put(self.entry(who, kind="proof", task="1", task_digest=TASKS["1"]["digest"], proof="  omega", salt="s"))

    def test_work_is_required_and_personal(self):
        good = self.entry("ann", kind="seal", seal="0" * 96)
        body = good["body"]
        seed = n.work_seed(self.who["ann"], body)
        lazy = next(i for i in range(99) if n.work_done(seed, i) < 8)
        for bad in (o.sign(dict(body, work=lazy), self.keys / "ann"), o.sign({k: v for k, v in body.items() if k != "work"}, self.keys / "ann"),
                    o.sign(dict(body, work=-1), self.keys / "ann"), o.sign(dict(body, seal="1" * 96), self.keys / "ann")):
            with self.assertRaises(o.Refused):
                self.put(bad)
        if n.work_done(n.work_seed(self.who["bob"], body), body["work"]) < 8:
            with self.assertRaises(o.Refused):
                self.put(o.sign(body, self.keys / "bob"))
        self.put(good)

    def test_a_crowded_list_prefers_more_work(self):
        core = n.Core(self.c)
        packets = [self.entry("ann", kind="seal", seal=f"{i:096x}") for i in range(12)]
        packets.sort(key=self.c.work)
        with mock.patch.object(n, "MAX_POOL", 3):
            for p in packets[:3]:
                core.add(p)
            self.assertTrue(core.add(packets[-1]))
            self.assertNotIn(packets[0], [e for _, e in core.pool.values()])
            with self.assertRaises(o.Refused):
                core.add(packets[0])
            self.assertEqual(len(core.pool), 3)

    def test_payment_feeds_proof_rewards(self):
        self.earn("ann")
        self.assertEqual(self.c.balances[self.who["ann"]], 10_000)
        self.put(self.entry("ann", kind="payment", to=self.who["bob"], amount=4_000, nonce=1, memo="0" * 96))
        self.assertEqual((self.c.balances[self.who["bob"]], self.c.commons), (3_600, 400))
        self.c.tasks = dict(TASKS, **{"2": TASKS["1"]})
        self.put(self.entry("bob", kind="seal", seal=n.seal_of(self.who["bob"], "2", "  omega", "s")))
        self.put(self.entry("bob", kind="proof", task="2", task_digest=TASKS["1"]["digest"], proof="  omega", salt="s"))
        self.assertEqual((self.c.balances[self.who["bob"]], self.c.commons), (14_000, 0))
        self.assertEqual(sum(self.c.balances.values()) + self.c.commons, self.c.supply)

    def test_commons_in_block_order(self):
        self.earn("ann")
        bob = self.who["bob"]
        proof = "  omega"
        self.c.tasks = dict(TASKS, **{"2": TASKS["1"]})
        self.put(self.entry("bob", kind="seal", seal=n.seal_of(bob, "2", proof, "s")))
        pay = lambda nonce: self.entry("ann", kind="payment", amount=101, nonce=nonce,
                                       to=bob, memo=o.digest("question", ["secret", str(nonce)]))
        first, second = pay(1), pay(2)
        self.put(first, self.entry("bob", kind="proof", task="2", task_digest=TASKS["1"]["digest"],
                                  proof=proof, salt="s"), second)
        with mock.patch.object(o, "tasks", return_value=self.c.tasks):
            folder = self.c.folder
            receipt = folder / "private"
            n.write(receipt, dict(payment=first, question="secret", salt="1"))
            book = Commons(folder, address=bob, receipt=receipt)
            r = book.report()
            self.assertEqual((r["fees"], r["providers"], r["research_added"]), (202, 180, 22))
            self.assertEqual((r["research_paid"], r["research_pending"]), (11, 11))
            self.assertEqual(r["receipt"]["research_added"], 11)
            self.assertEqual(r["participant"]["balance"], 10000 + 11 + 180)
            self.assertEqual(r["participant"]["proofs"], 1)
            self.assertNotIn("secret", json.dumps(r))
            book.export(folder / "archive")
            rows = (folder / "archive").read_text().splitlines()
            self.assertEqual([json.loads(x)["research_bonus"] for x in rows], [0, 11])
            self.assertFalse(any(field in rows[0] for field in ("question", "payment", "memo", "salt")))
            book.page(folder / "index.html")
            page = (folder / "index.html").read_text()
            self.assertEqual(page.count("<details>"), 2)
            self.assertIn("0.011 t", page)
            self.assertNotIn("secret", page)
            with self.assertRaises(FileExistsError):
                book.export(folder / "archive")
            n.write(receipt, dict(payment=first, question="changed", salt="1"))
            with self.assertRaises(o.Refused):
                Commons(folder, receipt=receipt)
            n.write(receipt, dict(payment=pay(3), question="secret", salt="3"))
            self.assertEqual(Commons(folder, receipt=receipt).report()["receipt"]["status"], "not_in_checked_blocks")
            provider = omc_model.Provider(folder, "unused", self.keys / "bob", "0.101", "test", ask=lambda q: "ok")
            with mock.patch.object(n, "fetch", side_effect=urllib.error.HTTPError("url", 404, "", {}, None)):
                self.assertEqual(provider.answer(dict(payment=first, question="secret", salt="1"))["body"]["answer"], "ok")

    def test_signed_offers(self):
        folder = self.c.folder
        def offer(price, chain=self.c.id):
            return o.sign(dict(kind="offer", chain=chain, price=price, model="test"), self.keys / "bob")
        packets = {"a/offer": offer(201), "b/offer": offer(100), "c/offer": offer(1, "elsewhere"),
                   "d/offer": offer(2), "e/offer": offer(0)}
        packets["d/offer"]["body"]["price"] = 1
        with mock.patch.object(n, "fetch", side_effect=packets.__getitem__):
            quotes = omc_model.offers(folder, ["a", "b", "c", "d", "e"])
            self.assertEqual([q["price"] for q in quotes["offers"]], [100, 201])
            self.assertEqual(quotes["offers"][1]["research_share"], 21)
            self.assertEqual(len(quotes["refused"]), 3)
            for pin in (dict(seller=self.who["ann"]), dict(model="other")):
                with self.assertRaises(o.Refused):
                    omc_model.ask(folder, "node", "b", self.keys / "ann", "hi", "1", folder / "new", **pin)
                self.assertFalse((folder / "new").exists())

    def test_empty_report_escapes_ledger_labels(self):
        folder = self.c.folder
        n.write(folder / "genesis.json", dict(self.c.genesis, network="<script>alert(1)</script>"))
        book = Commons(folder)
        book.page(folder / "index.html")
        page = (folder / "index.html").read_text()
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("채택된 증명이 없습니다", page)
        with self.assertRaises(FileExistsError):
            book.page(folder / "index.html")

    def test_council(self):
        new = [self.who[k] for k in ("v0", "w0", "w1", "w2")]
        yes = lambda k, number=1, v=new: o.sign(dict(kind="approve", chain=self.c.id, council=number, validators=v), self.keys / k)
        change = lambda *approvals: self.entry("ann", kind="council", validators=new, approvals=list(approvals))
        for bad in ((yes("v0"), yes("v1")), (yes("v0"), yes("v0"), yes("v0")), (yes("v0"), yes("v1"), yes("w0")),
                    (yes("v0"), yes("v1"), yes("v2", 2)), (yes("v0"), yes("v1"), yes("v2", v=new[:2]))):
            with self.assertRaises(o.Refused):
                self.put(change(*bad))
        done = change(yes("v0"), yes("v1"), yes("v2"))
        self.put(done)
        e = self.entry("ann", kind="seal", seal="0" * 96)
        with self.assertRaises(o.Refused):
            self.put(e)                                   # the old validators no longer decide
        with self.assertRaises(o.Refused):
            self.put(done, voters=("w0", "w1", "w2"))     # and the change cannot be replayed
        self.put(e, voters=("w0", "w1", "w2"))
        self.assertEqual(n.Chain(self.c.folder, TASKS).validators, new)

    def test_waiting_for_lean_is_not_a_no(self):
        core = n.Core(self.c, self.keys / "v0")
        core.tick(0)
        self.c.background = n.queue.Queue(5)
        self.put(self.entry("ann", kind="seal", seal=n.seal_of(self.who["ann"], "1", "  omega", "s")))
        core.fresh()
        self.c.lean = True
        proof = self.entry("ann", kind="proof", task="1", task_digest=TASKS["1"]["digest"], proof="  omega", salt="s")
        block = dict(kind="block", chain=self.c.id, height=2, previous=self.c.head, entries=[proof])
        r = next(r for r in range(4) if core.proposer(r) != core.me)
        leader = next(k for k in self.keys.iterdir() if self.who[k.name] == core.proposer(r))
        core.start(r)
        core.add(o.sign(dict(kind="proposal", chain=self.c.id, height=2, round=r, block=block, valid_round=-1, proof=[]), leader))
        core.tick(1)
        self.assertEqual(core.step, "propose")            # Lean has not answered: neither yes nor no
        key, *_ = self.c.background.get_nowait()
        self.c.checked[key] = ""
        core.tick(1.2)
        self.assertEqual(core.messages["prevote", r, core.me]["body"]["block"], o.digest("block", block))


class Handoff(unittest.TestCase):
    def setUp(self):
        self.d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.keys = [self.d / str(i) for i in range(5)]
        for key in self.keys:
            o.openssl("genpkey", "-algorithm", "ML-DSA-65", "-out", key)
        self.addresses = [o.address(o.public_key(key)) for key in self.keys]
        n.write(self.d / "genesis.json", open_genesis(self.addresses[:4]))
        self.c = n.Chain(self.d, TASKS, lean=True)

    def plan(self, operators="abcd", machines="abcd"):
        plan = handoff.draft(self.c)
        for seat, operator, machine in zip(plan["seats"], operators, machines):
            seat.update(operator=operator, machine=machine)
        return plan

    def test_missing_groups_and_removal(self):
        unknown = handoff.Plan(self.c, handoff.draft(self.c)).check([])
        self.assertEqual(unknown["holds"], ["operator_unknown", "machine_unknown", "missing_readiness"])
        for owners, machines, remaining in [("aaaa", "xxxy", (0, 1)), ("aaaa", "xyzw", (0, 3)),
                                             ("aabc", "xyzw", (2, 3)), ("abcd", "xxyz", (3, 2)),
                                             ("abcd", "xyzw", (3, 3))]:
            plan = handoff.Plan(self.c, self.plan(owners, machines))
            self.assertEqual(tuple(plan.groups[g]["remaining"] for g in ("operator", "machine")), remaining)
            self.assertEqual(bool(list(plan.risks())), min(remaining) < 3)
            self.assertEqual(plan.check([])["status"], "HOLD")
            with self.assertRaises(o.Refused):
                plan.checked_addresses([])
        self.assertEqual(self.c.validators, self.addresses[:4])
        self.assertEqual(self.c.height, 0)

    def test_cannot_mix_plans_or_signers(self):
        data = self.plan()
        plan = handoff.Plan(self.c, data)
        signatures = [o.sign(plan.body, key) for key in self.keys]
        self.assertEqual(plan.checked_addresses(signatures[:4]), self.addresses[:4])
        self.assertFalse(plan.check(signatures[:4])["independent_ownership_verified"])
        for packets in [signatures[:3], signatures[:3] + [signatures[1]], signatures[1:]]:
            with self.assertRaises(o.Refused):
                plan.checked_addresses(packets)
        with self.assertRaises(o.Refused):
            plan.ready(self.keys[-1])
        for field in ("height", "council", "head", "network", "tasks", "lean"):
            changed = self.plan()
            changed["checkpoint"][field] = "different"
            with self.assertRaises(o.Refused):
                handoff.Plan(self.c, changed)
        for change in ("reorder", "operator", "machine"):
            changed = self.plan()
            if change == "reorder":
                changed["seats"].reverse()
            else:
                changed["seats"][0][change] = "another"
            with self.assertRaises(o.Refused):
                handoff.Plan(self.c, changed).check(signatures[:4])
        data["seats"][0]["address"] = data["seats"][1]["address"]
        with self.assertRaises(o.Refused):
            handoff.Plan(self.c, data)
        signatures[0]["body"] = dict(plan.body, plan="invalid")
        with self.assertRaises(o.Refused):
            plan.check(signatures[:4])


class OpenNodes(OpenRules):
    """A real network under a flood, with paid questions and new validators taking over."""
    test_work_is_required_and_personal = test_a_crowded_list_prefers_more_work = test_payment_feeds_proof_rewards = None
    test_council = test_waiting_for_lean_is_not_a_no = None
    test_commons_in_block_order = test_signed_offers = test_empty_report_escapes_ledger_labels = None

    def test_everything_together(self):
        d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        socks = [socket.socket() for _ in range(8)]
        for s in socks:
            s.bind(("127.0.0.1", 0))
        ports = [s.getsockname()[1] for s in socks]
        for s in socks:
            s.close()
        names = ["v0", "v1", "v2", "v3", "w0", "w1", "w2"]
        g = open_genesis([self.who[k] for k in names[:4]], bits=10)
        running = {}
        self.addCleanup(lambda: [(p.kill(), p.wait()) for p in running.values()])
        for i in range(8):
            (d / str(i)).mkdir()
            (d / str(i) / "genesis.json").write_text(json.dumps(g))
        for i, k in enumerate(names):
            peers = [x for j in range(7) if j != i for x in ("--peer", f"http://127.0.0.1:{ports[j]}")]
            running[k] = subprocess.Popen([sys.executable, ROOT / "omc_node.py", "run", d / str(i), "--key", self.keys / k, "--limit", "2000",
                                           "--record", d / f"r{i}", "--port", str(ports[i]), *peers], stdout=subprocess.DEVNULL)
        url = [f"http://127.0.0.1:{p}" for p in ports]

        def run(*args):
            p = subprocess.run([sys.executable, ROOT / "omc_node.py", *map(str, args)], capture_output=True, text=True, timeout=100)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout

        end = time.time() + 30
        while True:
            try:
                n.fetch(url[0] + "/status"), n.fetch(url[6] + "/status")
                break
            except OSError:
                self.assertLess(time.time(), end)
                time.sleep(.2)
        chain, stop, sent = n.Chain(d / "7"), threading.Event(), [0, 0]
        junk = [o.sign(dict(kind="seal", chain=chain.id, seal=f"{i:096x}", work=0), self.keys / "bob") for i in range(20)]

        def flood():   # packets without work, wrong votes and broken text, as fast as possible
            while not stop.is_set():
                for u in url[:7]:
                    try:
                        n.fetch(u + "/gossip", dict(packets=(junk + [None, 3, {"body": []}, {"body": {"chain": chain.id, "kind": "prevote"}}]) * 10), timeout=2)
                        sent[0] += 1
                    except (OSError, o.Refused):
                        sent[1] += 1
        attacker = threading.Thread(target=flood, daemon=True)
        attacker.start()
        try:
            (d / "proof").write_text(o.load(ROOT / "chain/000001.json")["body"]["entries"][0]["body"]["proof"])
            self.assertIn("balance 10", run("claim", d / "7", url[5], "001", d / "proof", self.keys / "ann"))
        finally:
            stop.set()
            attacker.join()
        self.assertGreater(sum(sent), 50)
        self.assertEqual(n.fetch(url[0] + "/status")["waiting"], 0)   # none of the junk was kept

        calls = []
        provider = omc_model.Provider(d / "7", url[1], self.keys / "bob", "0.5", "test",
                                      ask=lambda q: calls.append(q) or "answer to " + q, max_calls=3, minutes=10)
        server = provider.server("127.0.0.1", 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        at = f"http://127.0.0.1:{server.server_address[1]}"
        with self.assertRaises(o.Refused):
            omc_model.ask(d / "7", url[0], at, self.keys / "ann", "hi", "0.4", d / "receipt")   # above my limit
        with self.assertRaises(o.Refused):
            omc_model.ask(d / "7", url[0], at, self.keys / "w0", "hi", "1", d / "poor")         # no coins
        works, provider.ask = provider.ask, mock.Mock(side_effect=OSError("model is down"))
        with self.assertRaises(urllib.error.HTTPError):
            omc_model.ask(d / "7", url[0], at, self.keys / "ann", "hi", "0.5", d / "receipt")
        self.assertEqual(n.fetch(url[0] + "/status")["balances"][self.who["ann"]], 10_000)   # no answer, no charge
        provider.ask = lambda q: " "
        with self.assertRaises(urllib.error.HTTPError):
            omc_model.ask(d / "7", url[0], at, self.keys / "ann", "hi", "0.5", d / "receipt")
        self.assertEqual(n.fetch(url[0] + "/status")["balances"][self.who["ann"]], 10_000)
        provider.ask = works
        for _ in range(2):   # the second time only fetches the answer again
            self.assertEqual(omc_model.ask(d / "7", url[0], at, self.keys / "ann", "hi", "0.5", d / "receipt"), "answer to hi")
        self.assertEqual(calls, ["hi"])
        self.assertEqual(provider.remaining, 0)
        with self.assertRaises(urllib.error.HTTPError):
            omc_model.ask(d / "7", url[0], at, self.keys / "ann", "new", "0.5", d / "next")
        provider.remaining, provider.deadline = 1, 0
        with self.assertRaises(urllib.error.HTTPError):
            omc_model.ask(d / "7", url[0], at, self.keys / "ann", "new", "0.5", d / "next")
        self.assertEqual(provider.remaining, 1)
        cheat = o.load(d / "receipt")
        with self.assertRaises(urllib.error.HTTPError):
            n.fetch(at + "/ask", dict(cheat, question="another question"))
        status = n.fetch(url[0] + "/status")
        self.assertEqual((status["balances"][self.who["ann"]], status["balances"][self.who["bob"]], status["commons"]), (9500, 450, 50))

        # A common checkpoint before handoff, including a pending bonus.
        plan_file = d / "plan.json"
        run("handoff-plan", d / "0", plan_file)
        plan = o.load(plan_file)
        for seat, k in zip(plan["seats"], ("v0", "w0", "w1", "w2")):
            seat.update(address=self.who[k], operator=k, machine="machine-" + k)
        n.write(plan_file, plan)
        for i in (0, 4, 5, 6):
            end = time.time() + 30
            while n.fetch(url[i] + "/status")["head"] != plan["checkpoint"]["head"]:
                self.assertLess(time.time(), end)
                time.sleep(.2)
            run("ready", d / str(i), plan_file, self.keys / names[i], d / f"ready-{i}")
        ready = [arg for i in (0, 4, 5, 6) for arg in ("--ready", d / f"ready-{i}")]
        report = json.loads(run("handoff-check", d / "0", plan_file, *ready))
        self.assertEqual(report["status"], "PREFLIGHT_OK")
        for k in ("v0", "v1", "v2"):
            run("approve", d / "7", url[0], self.keys / k, d / f"yes-{k}", "--plan", plan_file, *ready)
        confirmed = run("council", d / "7", url[0], self.keys / "ann", *(d / f"yes-v{i}" for i in range(3)),
                        "--plan", plan_file, *ready)
        self.assertIn("confirmed proposed validators", confirmed)
        for i in (4, 5, 6):
            end = time.time() + 30
            while n.fetch(url[i] + "/status")["council"] == 0:
                self.assertLess(time.time(), end)
                time.sleep(.2)
        for k in names[:4]:   # even v0, which still has a seat
            running[k].kill()
            running.pop(k).wait()
        server.shutdown()
        book = Commons(d / "7", url[4], self.who["ann"], d / "receipt")
        self.assertEqual(book.chain.balances, status["balances"])
        self.assertEqual(book.report()["receipt"]["status"], "confirmed")
        self.assertEqual(book.report()["research_pending"], 50)
        with self.assertRaises(o.Refused):
            handoff.Plan(book.chain, plan)  # old checkpoint cannot be reused

        # Only the model's output is simulated. No old node or model provider is available.
        replacement = omc_model.Provider(d / "7", url[5], self.keys / "other-model", "0.1", "new",
                                         ask=lambda q: "new answer", max_calls=1)
        other = replacement.server("127.0.0.1", 0)
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        new_url = f"http://127.0.0.1:{other.server_address[1]}"
        self.assertEqual(omc_model.ask(d / "7", url[6], new_url, self.keys / "ann", "second", "0.1",
                                       d / "second", seller=self.who["other-model"], model="new"), "new answer")
        with mock.patch.dict(os.environ, OMC_NOTES=str(d / "notes")), mock.patch.object(o, "ask_model") as model:
            with self.assertRaises(o.Refused):
                book.solve("002", "003", 1)
            model.assert_not_called()
            model.return_value = "induction xs with\n| nil => rfl\n| cons x xs ih => simp [double, total, ih]; omega"
            (d / "next-proof").write_text(book.solve("002", "001", 1))
            self.assertIn("theorem total_reverse", model.call_args.args[0])
            self.assertIn("theorem total_double", model.call_args.args[0])
        self.assertNotIn(self.who["kim"], book.chain.balances)
        self.assertIn("balance 10.06", run("claim", d / "7", url[4], "002", d / "next-proof", self.keys / "kim"))
        after = Commons(d / "7", url[4], self.who["kim"], d / "second")
        self.assertEqual(after.chain.balances[self.who["other-model"]], 90)
        self.assertEqual(after.chain.balances[self.who["bob"]], 450)
        paid = after.report()
        self.assertEqual((paid["research_pending"], paid["research_paid"], paid["verified_proofs"]), (0, 60, 2))
        self.assertEqual(paid["participant"]["research_bonus"], 60)
        self.assertEqual(paid["receipt"]["research_added"], 10)
        self.assertIn("sent", run("send", d / "7", url[4], self.who["bob"], "0.25", self.keys / "ann"))
        run("audit", d / "4")


if __name__ == "__main__":
    unittest.main()
