import json, os, random, socket, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import omc_open as o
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


if __name__ == "__main__":
    unittest.main()
