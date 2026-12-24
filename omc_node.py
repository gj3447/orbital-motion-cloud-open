#!/usr/bin/env python3
"""Peer-to-peer node: several validators agree on every block, all signatures are ML-DSA-65.

Agreement follows the Tendermint algorithm (arXiv:1807.04938): with n validators, a block is final
once more than two thirds signed it, and up to (n-1)//3 dishonest or dead validators are tolerated.
Coins never give voting power. Uses the problems, proofs and signatures of omc_open.py.
"""
import argparse, copy, hashlib, http.client, json, os, queue, re, secrets, sys, threading, time, urllib.error, urllib.request
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import omc_open as o
from omc_open import Refused, TooSlow, need, exact, digest

ADDRESS = re.compile(r"omc1[0-9a-f]{96}")
MAX_BYTES, MAX_ENTRIES, MAX_POOL, POOL_SECONDS = 4_000_000, 50, 500, 600
_seen = OrderedDict()


def signer(packet):
    """omc_open.signer, remembering packets that already passed."""
    key = hashlib.sha384(o.encode(packet)).digest()
    if key not in _seen:
        _seen[key] = o.signer(packet)
        if len(_seen) > 20000:
            _seen.popitem(last=False)
    return _seen[key]


def write(path, value):
    """Replace a file so that a crash leaves either the old or the new content."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as h:
        h.write(json.dumps(value, indent=1) + "\n")
        h.flush()
        os.fsync(h.fileno())
    os.replace(tmp, path)
    d = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(d)
    finally:
        os.close(d)


def seal_of(who, task, proof, salt):
    return digest("seal", [who, task, proof, salt])


class Chain:
    """Ledger whose blocks carry signatures of more than two thirds of the validators."""

    def __init__(self, folder, tasks=None, lean=False):
        self.folder, self.lean = Path(folder), lean
        g = self.genesis = o.load(self.folder / "genesis.json")
        exact(g, "coin founder network nonce supply_cap validators", "genesis")
        f = g["founder"]
        exact(f, "address mode percent", "founder share")
        need(type(g["supply_cap"]) is int and g["supply_cap"] > 0, "bad supply cap")
        need(type(f["percent"]) is int and 0 <= f["percent"] < 100 and f["mode"] in ("none", "genesis", "stream"), "bad founder share")
        need((f["mode"] == "none") == (f["percent"] == 0) == (f["address"] is None), "bad founder share")
        need(f["address"] is None or ADDRESS.fullmatch(f["address"]), "bad founder address")
        v = self.validators = g["validators"]
        need(isinstance(v, list) and v and len(set(v)) == len(v) and all(isinstance(a, str) and ADDRESS.fullmatch(a) for a in v), "bad validators")
        self.faults = (len(v) - 1) // 3
        self.quorum = 2 * len(v) // 3 + 1
        self.id = digest("genesis", g)
        self.tasks = o.tasks() if tasks is None else tasks
        self.balances, self.nonces, self.solved, self.seals = {}, {}, {}, {}
        self.supply, self.height, self.head = 0, 0, self.id
        self.checked = {}
        if f["mode"] == "genesis":
            self.mint(f["address"], g["supply_cap"] * f["percent"] // 100)
        n = 1
        while (path := self.path(n)).exists():
            self.accept(o.load(path), save=False)
            n += 1
        need(len(list(self.folder.glob("chain/[0-9]*.json"))) == self.height, "a block is missing")

    def path(self, height):
        return self.folder / f"chain/{height:06d}.json"

    def mint(self, who, amount):
        need(self.supply + amount <= self.genesis["supply_cap"], "supply cap reached")
        self.supply += amount
        if amount:
            self.balances[who] = self.balances.get(who, 0) + amount

    def check(self, task, proof):
        key = task["digest"], proof
        if key not in self.checked:
            try:
                o.check_proof(task, proof)
                self.checked[key] = ""
            except TooSlow:
                raise   # not remembered: a busy moment must not become a permanent no
            except Refused as why:
                self.checked[key] = str(why) or "refused"
        need(not self.checked[key], self.checked[key])

    def apply(self, packet, height, lean):
        who, b = signer(packet), packet["body"]
        need(isinstance(b, dict) and b.get("chain") == self.id, "entry belongs to another network")
        kind = b.get("kind")
        if kind == "seal":
            exact(b, "chain kind seal", "seal entry")
            need(isinstance(b["seal"], str) and re.fullmatch("[0-9a-f]{96}", b["seal"]) and (who, b["seal"]) not in self.seals, "bad or repeated seal")
            self.seals[who, b["seal"]] = height
        elif kind == "proof":
            exact(b, "chain kind proof salt task task_digest", "proof entry")
            need(isinstance(b["task"], str) and isinstance(b["proof"], str) and isinstance(b["salt"], str), "proof entry must be text")
            t = self.tasks.get(b["task"])
            need(t and t["digest"] == b["task_digest"], "unknown or changed problem")
            need(b["task"] not in self.solved, "this problem is already solved")
            sealed = self.seals.get((who, seal_of(who, b["task"], b["proof"], b["salt"])))
            need(sealed is not None and sealed < height, "seal this proof in an earlier block first")
            if lean:
                self.check(t, b["proof"])
            f = self.genesis["founder"]
            share = t["reward"] * f["percent"] // 100 if f["mode"] == "stream" else 0
            need(self.supply + t["reward"] <= self.genesis["supply_cap"], "supply cap reached")
            self.mint(who, t["reward"] - share)
            self.mint(f["address"], share)
            self.solved[b["task"]] = who
        elif kind == "transfer":
            exact(b, "amount chain kind nonce to", "transfer entry")
            need(isinstance(b["to"], str) and ADDRESS.fullmatch(b["to"]) and b["to"] != who, "bad recipient")
            need(type(b["amount"]) is int and 0 < b["amount"] <= self.balances.get(who, 0), "not enough coins")
            need(type(b["nonce"]) is int and b["nonce"] == self.nonces.get(who, 0) + 1, "wrong nonce")
            self.nonces[who] = b["nonce"]
            self.balances[who] -= b["amount"]
            self.balances[b["to"]] = self.balances.get(b["to"], 0) + b["amount"]
        else:
            raise Refused("unknown entry kind")

    def fork(self):
        """Copy that can be changed; the Lean results are shared."""
        new = copy.copy(self)
        new.balances, new.nonces, new.solved, new.seals = dict(self.balances), dict(self.nonces), dict(self.solved), dict(self.seals)
        return new

    def after(self, block, lean=True):
        """State after this block, or Refused. Does not change this ledger."""
        exact(block, "chain entries height kind previous", "block")
        need(block["kind"] == "block" and block["chain"] == self.id and block["height"] == self.height + 1 and block["previous"] == self.head,
             "block does not extend this ledger")
        need(isinstance(block["entries"], list) and 0 < len(block["entries"]) <= MAX_ENTRIES, "bad number of entries")
        need(len(o.encode(block)) <= MAX_BYTES // 2, "block is too large")
        new = self.fork()
        for e in block["entries"]:
            new.apply(e, block["height"], lean)
        new.height, new.head = block["height"], digest("block", block)
        return new

    def majority(self, votes, kind, name, r=None):
        """Refuse unless enough validators signed this vote at the next height, all in one round."""
        need(isinstance(votes, list) and len(votes) <= len(self.validators), "bad votes")
        voters, rounds = set(), set() if r is None else {r}
        for p in votes:
            who, b = signer(p), p["body"]
            exact(b, "block chain height kind round", "vote")
            need(who in self.validators and b["kind"] == kind and b["chain"] == self.id and b["block"] == name
                 and b["height"] == self.height + 1, "vote does not match this block")
            voters.add(who)
            rounds.add(b["round"])
        need(len(voters) >= self.quorum and len(rounds) == 1, "not enough validators signed this block")

    def accept(self, sealed, save=True):
        """Append a block that carries enough precommit signatures."""
        exact(sealed, "block commit", "sealed block")
        self.majority(sealed["commit"], "precommit", digest("block", sealed["block"]))
        new = self.after(sealed["block"], self.lean)
        if save:
            write(self.path(new.height), sealed)
        self.__dict__.update(new.__dict__)

    def summary(self):
        g = self.genesis
        return dict(network=g["network"], coin=g["coin"], height=self.height, head=self.head, supply=self.supply, supply_cap=g["supply_cap"],
                    founder=g["founder"], validators=len(self.validators), quorum=self.quorum, solved=len(self.solved), balances=self.balances)


class Core:
    """Agreement for one node. No threads, clock or network: packets and the time come in, packets go out."""

    def __init__(self, chain, key=None, send=lambda packet: None, record=None, pause=4.0):
        self.chain, self.key, self.send, self.record, self.pause = chain, key, send, record, pause
        self.me = o.address(o.public_key(key)) if key else None
        need(self.me is None or self.me in chain.validators, "this key is not a validator of this network")
        self.pool, self.slow, self.now, self.behind = OrderedDict(), {}, 0.0, False
        self.fresh()
        if self.me and record and Path(record).exists():
            w = o.load(record)
            need(w["chain"] == chain.id and w["me"] == self.me, "vote record belongs to another validator")
            need(w["height"] <= chain.height + 1, "blocks are missing: restore the chain folder before voting again")
            if w["height"] == chain.height + 1:
                self.round, self.step, self.locked, self.valid = w["round"], w["step"], w["locked"], w["valid"]
                for p in w["messages"]:
                    b = p["body"]
                    self.messages[b["kind"], b["round"], signer(p)] = p
                self.timer = self.now + self.wait()

    def fresh(self):
        self.round, self.step = -1, "idle"
        self.locked, self.valid = [-1, None], [-1, None, []]   # [round, block] and the prevotes that prove it
        self.messages, self.results = {}, {}
        self.timer = self.last_timer = None

    def wait(self):
        return self.pause * (1 + self.round / 2)

    def proposer(self, r):
        v = self.chain.validators
        return v[(self.chain.height + 1 + r) % len(v)]

    def remember(self):
        if self.record:
            write(self.record, dict(chain=self.chain.id, me=self.me, height=self.chain.height + 1, round=self.round, step=self.step,
                                    locked=self.locked, valid=self.valid, messages=list(self.messages.values())))

    def speak(self, kind, **body):
        """Sign once per kind and round, and store the vote on disk before anyone can see it."""
        slot = kind, self.round, self.me
        if slot in self.messages:
            return
        packet = o.sign(dict(kind=kind, chain=self.chain.id, height=self.chain.height + 1, round=self.round, **body), self.key)
        self.messages[slot] = packet
        self.remember()
        self.send(packet)

    def ok(self, block):
        name = digest("block", block)
        if name not in self.results:
            try:
                self.chain.after(block)
                self.results[name] = True
            except TooSlow:
                return False
            except (Refused, ValueError, KeyError, TypeError, AttributeError):
                self.results[name] = False
        return self.results[name]

    def tally(self, kind, r):
        out = {}
        for (k, n, _), p in self.messages.items():
            if (k, n) == (kind, r):
                out[p["body"]["block"]] = out.get(p["body"]["block"], 0) + 1
        return out

    def votes(self, kind, r, name):
        return [m for (k, n, _), m in self.messages.items() if (k, n) == (kind, r) and m["body"]["block"] == name]

    def add(self, packet):
        """Take one packet from anyone. True if it is new and worth passing on."""
        who, b = signer(packet), packet["body"]
        need(isinstance(b, dict) and b.get("chain") == self.chain.id, "packet belongs to another network")
        kind = b.get("kind")
        if kind in ("seal", "proof", "transfer"):
            name = digest("entry", packet)
            if name in self.pool or name in self.slow:
                return False
            need(len(self.pool) < MAX_POOL, "waiting list is full")
            self.chain.fork().apply(packet, self.chain.height + 2, False)
            self.pool[name] = self.now, packet
            return True
        need(kind in ("proposal", "prevote", "precommit") and who in self.chain.validators, "unknown packet")
        exact(b, "block chain height kind round" + (" valid_round proof" if kind == "proposal" else ""), kind)
        need(type(b["height"]) is int and type(b["round"]) is int, "bad numbers")
        if b["height"] != self.chain.height + 1:
            self.behind |= b["height"] > self.chain.height + 1
            return False
        need(0 <= b["round"] <= max(0, self.round) + 100, "round is too far away")
        if kind == "proposal":
            need(who == self.proposer(b["round"]) and isinstance(b["block"], dict), "not the proposer of this round")
            need(type(b["valid_round"]) is int and -1 <= b["valid_round"] < b["round"], "bad valid round")
            if b["valid_round"] >= 0:   # a liar may show everyone different votes, so the earlier majority travels with the block
                self.chain.majority(b["proof"], "prevote", digest("block", b["block"]), b["valid_round"])
        else:
            need(b["block"] is None or isinstance(b["block"], str), "bad vote")
        slot = kind, b["round"], who
        if slot in self.messages:   # the first one counts; a different second one is a double vote
            return False
        self.messages[slot] = packet
        return True

    def start(self, r):
        self.round, self.step = r, "propose"
        self.timer, self.last_timer = self.now + self.wait(), None
        self.remember()
        if self.me == self.proposer(r):
            block = self.valid[1] or self.build()
            if block:
                self.speak("proposal", block=block, valid_round=self.valid[0], proof=self.valid[2])

    def build(self):
        new, entries = self.chain.fork(), []
        for name, (_, e) in list(self.pool.items()):
            trial = new.fork()
            try:
                trial.apply(e, self.chain.height + 1, True)
            except TooSlow:
                self.slow[name] = self.now
                del self.pool[name]
                continue
            except Refused:
                continue   # may become valid later, otherwise it expires
            block = dict(kind="block", chain=self.chain.id, height=self.chain.height + 1, previous=self.chain.head, entries=entries + [e])
            if len(entries) == MAX_ENTRIES or len(o.encode(block)) > MAX_BYTES // 2:
                break
            new, entries = trial, entries + [e]
        return entries and dict(kind="block", chain=self.chain.id, height=self.chain.height + 1, previous=self.chain.head, entries=entries)

    def commit(self, sealed):
        self.chain.accept(sealed)
        self.fresh()
        self.behind = False
        for name, (_, e) in list(self.pool.items()):
            try:
                self.chain.fork().apply(e, self.chain.height + 2, False)
            except Refused:
                del self.pool[name]

    def tick(self, now):
        self.now = now
        for name, (since, _) in list(self.pool.items()):
            if now - since > POOL_SECONDS:
                del self.pool[name]
        for name, since in list(self.slow.items()):
            if now - since > POOL_SECONDS:
                del self.slow[name]
        while self.advance():
            pass

    def advance(self):
        """Apply the first rule that fires; False when none does."""
        need_votes, r = self.chain.quorum, self.round
        rounds = {n for _, n, _ in self.messages}
        for n in rounds:   # decide
            p = self.messages.get(("proposal", n, self.proposer(n)))
            if p and self.tally("precommit", n).get(digest("block", p["body"]["block"]), 0) >= need_votes and self.ok(p["body"]["block"]):
                name = digest("block", p["body"]["block"])
                self.commit(dict(block=p["body"]["block"], commit=self.votes("precommit", n, name)))
                return True
        if not self.me:
            return False
        for n in sorted(rounds, reverse=True):   # others are already in a later round
            if n > r and len({w for _, m_round, w in self.messages if m_round == n}) > self.chain.faults:
                self.start(n)
                return True
        if r < 0:
            if self.messages or self.build():
                self.start(0)
                return True
            return False
        p = self.messages.get(("proposal", r, self.proposer(r)))
        block = p and p["body"]["block"]
        name = block and digest("block", block)
        pre = self.tally("prevote", r)
        if self.step == "propose":
            late = self.now >= self.timer
            if p:
                vr = p["body"]["valid_round"]
                free = self.locked[0] <= vr if vr >= 0 else self.locked[0] < 0
                good = (free or self.locked[1] == block) and self.ok(block)
                self.step, self.timer = "prevote", None
                self.speak("prevote", block=name if good else None)
                return True
            if late:
                self.step, self.timer = "prevote", None
                self.speak("prevote", block=None)
                return True
        if self.step != "propose" and p and pre.get(name, 0) >= need_votes and self.valid[0] < r and self.ok(block):
            self.valid = [r, block, self.votes("prevote", r, name)]
            if self.step == "prevote":
                self.locked, self.step, self.timer = [r, block], "precommit", None
                self.speak("precommit", block=name)
            else:
                self.remember()
            return True
        if self.step == "prevote":
            if pre.get(None, 0) >= need_votes or self.timer is not None and self.now >= self.timer:
                self.step, self.timer = "precommit", None
                self.speak("precommit", block=None)
                return True
            if self.timer is None and sum(pre.values()) >= need_votes:
                self.timer = self.now + self.wait()
        if sum(self.tally("precommit", r).values()) >= need_votes:
            if self.last_timer is None:
                self.last_timer = self.now + self.wait()
            elif self.now >= self.last_timer:
                self.start(r + 1)
                return True
        return False


# ---------- network ----------

def fetch(url, value=None, timeout=5):
    data = None if value is None else o.encode(value)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, {"Content-Type": "application/json"}), timeout=timeout) as r:
            raw = r.read(MAX_BYTES + 1)
    except http.client.HTTPException as why:
        raise Refused(f"broken answer: {why!r}")
    need(len(raw) <= MAX_BYTES, "answer is too large")
    return json.loads(raw)


class Node:
    def __init__(self, folder, key, host, port, peers, record, pause=4.0):
        self.inbox, self.peers = queue.Queue(2000), [p.rstrip("/") for p in peers]
        self.outboxes = {p: queue.Queue(500) for p in self.peers}
        self.core = Core(Chain(folder), key, self.share, record, pause)
        self.status = self.core.chain.summary()
        node = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 10

            def reply(self, code, value):
                raw = o.encode(value)
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                chain, m = node.core.chain, re.fullmatch(r"/block/([1-9][0-9]{0,8})", self.path)
                if self.path == "/status":
                    return self.reply(200, node.status)
                if m and chain.path(int(m[1])).exists():
                    return self.reply(200, o.load(chain.path(int(m[1]))))
                self.reply(404, dict(error="not found"))

            def do_POST(self):
                size = self.headers.get("Content-Length", "")
                if self.path != "/gossip" or not size.isdigit() or int(size) > MAX_BYTES:
                    return self.reply(400, dict(error="bad request"))
                try:
                    packets = json.loads(self.rfile.read(int(size)))["packets"]
                    need(isinstance(packets, list) and len(packets) <= 500, "bad packets")
                    for p in packets:
                        node.inbox.put_nowait(("packet", p))
                except queue.Full:
                    return self.reply(503, dict(error="busy"))
                except (Refused, ValueError, KeyError, TypeError, RecursionError):
                    return self.reply(400, dict(error="bad request"))
                self.reply(202, dict(received=len(packets)))

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer((host, port), Handler)
        self.server.daemon_threads = True

    def share(self, *packets):
        for box in self.outboxes.values():
            try:
                box.put_nowait(list(packets))
            except queue.Full:
                pass   # everything current is sent again below

    def post(self, peer):
        while True:
            try:
                fetch(peer + "/gossip", dict(packets=self.outboxes[peer].get()))
            except (OSError, ValueError, Refused):
                time.sleep(.5)

    def sync(self):
        """Fetch finished blocks; accept() verifies them, so any peer will do."""
        while True:
            found = False
            for peer in self.peers:
                try:
                    height = self.core.chain.height
                    self.inbox.put(("block", fetch(f"{peer}/block/{height + 1}")))
                    found = True
                    break
                except (OSError, ValueError, Refused):
                    pass
            time.sleep(.2 if found else 1)

    def run(self):
        for target, args in [(self.server.serve_forever, ()), (self.sync, ()), *((self.post, (p,)) for p in self.peers)]:
            threading.Thread(target=target, args=args, daemon=True).start()
        again = 0
        while True:
            try:
                what, value = self.inbox.get(timeout=.2)
                try:
                    if what == "block":
                        if value["block"]["height"] == self.core.chain.height + 1:
                            self.core.commit(value)
                    elif self.core.add(value):
                        self.share(value)
                except (Refused, ValueError, KeyError, TypeError, AttributeError, RecursionError):
                    pass   # wrong packets from strangers change nothing
            except queue.Empty:
                pass
            before = self.core.chain.height
            self.core.tick(time.monotonic())
            if self.core.chain.height != before or what_changed(self.status, self.core):
                self.status = dict(self.core.chain.summary(), waiting=len(self.core.pool))
                if self.core.chain.height != before:
                    print(f"block {self.core.chain.height} {self.core.chain.head[:16]}", flush=True)
            if time.monotonic() > again:   # lost packets are replaced by repetition
                again = time.monotonic() + 2
                current = list(self.core.messages.values()) + [e for _, e in self.core.pool.values()]
                for i in range(0, len(current), 20):
                    self.share(*current[i:i + 20])


def what_changed(status, core):
    return status["height"] != core.chain.height or status.get("waiting") != len(core.pool)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    p = sub.add_parser("init", help="write the genesis of a new network")
    p.add_argument("folder"); p.add_argument("--network", required=True); p.add_argument("--coin", default="tMHC")
    p.add_argument("--cap", type=int, default=1_000_000); p.add_argument("--validator", action="append", required=True)
    p.add_argument("--founder"); p.add_argument("--percent", type=int, default=0); p.add_argument("--mode", choices=["none", "genesis", "stream"], default="none")
    p = sub.add_parser("run", help="run a node; with --key it votes, without it only checks, stores and passes on")
    p.add_argument("folder"); p.add_argument("--key"); p.add_argument("--host", default="127.0.0.1"); p.add_argument("--port", type=int, default=9640)
    p.add_argument("--peer", action="append", default=[]); p.add_argument("--record", help="file that prevents double votes after a restart")
    p = sub.add_parser("claim", help="seal a proof, wait for the block, then reveal it")
    p.add_argument("folder"); p.add_argument("node"); p.add_argument("task"); p.add_argument("proof"); p.add_argument("key")
    p = sub.add_parser("send", help="send coins")
    p.add_argument("folder"); p.add_argument("node"); p.add_argument("to"); p.add_argument("amount", type=int); p.add_argument("key")
    p = sub.add_parser("audit", help="re-check every signature, balance and proof from the first block")
    p.add_argument("folder")
    a = ap.parse_args(argv)
    try:
        if a.do == "init":
            need(not (Path(a.folder) / "genesis.json").exists(), "that network already exists")
            write(Path(a.folder) / "genesis.json", dict(network=a.network, coin=a.coin, supply_cap=a.cap, nonce=secrets.token_hex(32),
                  validators=a.validator, founder=dict(address=a.founder, percent=a.percent, mode=a.mode)))
            return print(Chain(a.folder).id)
        if a.do == "audit":
            return print(json.dumps(Chain(a.folder, lean=True).summary(), indent=1))
        if a.do == "run":
            if a.key and not a.record:
                g = Chain(a.folder)
                a.record = Path.home() / f".local/state/omc-open/{g.id[:16]}-{o.address(o.public_key(a.key))[4:20]}.json"
            return Node(a.folder, a.key, a.host, a.port, a.peer, a.record).run()
        chain, node = Chain(a.folder), a.node.rstrip("/")   # the folder supplies the network identity
        who = o.address(o.public_key(a.key))

        def submit(body):
            fetch(node + "/gossip", dict(packets=[o.sign(dict(chain=chain.id, **body), a.key)]))

        def until(done, what):
            for _ in range(240):
                while True:   # follow the node, verifying each block ourselves
                    try:
                        block = fetch(f"{node}/block/{chain.height + 1}")
                    except urllib.error.HTTPError as e:
                        need(e.code == 404, f"node answered {e.code}")
                        break
                    chain.accept(block, save=False)
                if done():
                    return print(what, "in block", chain.height)
                time.sleep(.5)
            raise Refused("no block with this entry within two minutes")

        until(lambda: True, "synchronised")
        if a.do == "send":
            nonce = chain.nonces.get(who, 0) + 1
            submit(dict(kind="transfer", to=a.to, amount=a.amount, nonce=nonce))
            return until(lambda: chain.nonces.get(who, 0) >= nonce, "sent")
        need(a.task in chain.tasks and a.task not in chain.solved, "unknown or already solved problem")
        t, proof, salt = chain.tasks[a.task], Path(a.proof).read_text(encoding="utf-8").rstrip(), secrets.token_hex(32)
        o.check_proof(t, proof, own=True)
        seal = seal_of(who, a.task, proof, salt)
        submit(dict(kind="seal", seal=seal))
        until(lambda: (who, seal) in chain.seals, "sealed")
        submit(dict(kind="proof", task=a.task, task_digest=t["digest"], proof=proof, salt=salt))
        until(lambda: a.task in chain.solved, "decided")
        need(chain.solved[a.task] == who, "someone else solved it first")
        print("balance", chain.balances[who])
    except KeyboardInterrupt:
        pass
    except (Refused, OSError, ValueError) as why:
        sys.exit(f"refused: {why}")


if __name__ == "__main__":
    main()
