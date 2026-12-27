#!/usr/bin/env python3
"""Peer-to-peer node: several validators agree on every block, all signatures are ML-DSA-65.

Agreement follows the Tendermint algorithm (arXiv:1807.04938): with n validators, a block is final
once more than two thirds signed it, and up to (n-1)//3 dishonest or dead validators are tolerated.
Coins never give voting power. Uses the problems, proofs and signatures of omc_open.py.
"""
import argparse, copy, decimal, hashlib, http.client, json, os, queue, random, re, secrets, sys, threading, time, urllib.error, urllib.request
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import omc_open as o
import omc_handoff as handoff
import omc_community as community
from omc_open import Refused, TooSlow, need, exact, digest

ADDRESS = re.compile(r"omc1[0-9a-f]{96}")
MAX_BYTES, MAX_ENTRIES, MAX_POOL, POOL_SECONDS = 4_000_000, 50, 500, 600
SEAL_BLOCKS = 10_000   # an unused seal is forgotten after this many blocks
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


# ---------- a small computing cost for every entry, so that flooding the network is expensive ----------

def work_seed(who, body):
    return bytes.fromhex(digest("work", [who, {k: v for k, v in body.items() if k != "work"}]))


def work_done(seed, number):
    """Leading zero bits reached by this number."""
    return 384 - int.from_bytes(hashlib.sha384(seed + number.to_bytes(8, "big")).digest(), "big").bit_length()


def with_work(who, body, bits):
    if not bits:
        return body
    seed, number = work_seed(who, body), 0
    while work_done(seed, number) < bits:
        number += 1
    return dict(body, work=number)


def seal_of(who, task, proof, salt):
    return digest("seal", [who, task, proof, salt])


class Chain:
    """Ledger whose blocks carry signatures of more than two thirds of the validators."""

    def __init__(self, folder, tasks=None, lean=False, on_block=None):
        self.folder, self.lean = Path(folder), lean
        g = self.genesis = o.load(self.folder / "genesis.json")
        first_rules = isinstance(g, dict) and "work_bits" not in g   # networks a to d
        extended = isinstance(g, dict) and g.get("rules") == community.RULES
        exact(g, "coin founder network nonce supply_cap validators" + ("" if first_rules else " commons_percent unit work_bits")
              + (" rules" if extended else ""), "genesis")
        self.board = community.Community() if extended else None
        self.unit, self.bits, self.commons_percent = (1, 0, 0) if first_rules else (g["unit"], g["work_bits"], g["commons_percent"])
        need(all(type(x) is int for x in (self.unit, self.bits, self.commons_percent)) and self.unit > 0 and 0 <= self.bits <= 64
             and 0 <= self.commons_percent < 100, "bad rules")
        f = g["founder"]
        exact(f, "address mode percent", "founder share")
        need(type(g["supply_cap"]) is int and g["supply_cap"] > 0, "bad supply cap")
        need(type(f["percent"]) is int and 0 <= f["percent"] < 100 and f["mode"] in ("none", "genesis", "stream"), "bad founder share")
        need((f["mode"] == "none") == (f["percent"] == 0) == (f["address"] is None), "bad founder share")
        need(f["address"] is None or ADDRESS.fullmatch(f["address"]), "bad founder address")
        self.council, self.commons, self.background, self.busy = 0, 0, None, {}
        self.appoint(g["validators"])
        if self.board:
            need(self.bits and self.commons_percent and f["mode"] == "none", "community requires work, fee sharing and no founder")
        self.id = digest("genesis", g)
        self.tasks = o.tasks() if tasks is None else tasks
        self.balances, self.nonces, self.solved, self.seals = {}, {}, {}, {}
        self.supply, self.height, self.head = 0, 0, self.id
        self.checked = {}
        if f["mode"] == "genesis":
            self.mint(f["address"], g["supply_cap"] * f["percent"] // 100)
        n = 1
        while (path := self.path(n)).exists():
            sealed = o.load(path)
            self.accept(sealed, save=False)
            if on_block:
                on_block(self, sealed["block"])
            n += 1
        need(len(list(self.folder.glob("chain/[0-9]*.json"))) == self.height, "a block is missing")

    def appoint(self, v):
        need(isinstance(v, list) and 0 < len(v) <= 100 and all(isinstance(a, str) and ADDRESS.fullmatch(a) for a in v) and len(set(v)) == len(v),
             "bad validators")
        need(not self.board or len(v) >= 4, "community requires at least four validators")
        self.validators, self.faults, self.quorum = v, (len(v) - 1) // 3, 2 * len(v) // 3 + 1

    def work(self, packet):
        """Work done for this entry; refuses too little. Needs no signature check, so it is the cheap first test."""
        b = packet["body"]
        if not self.bits:
            return 0
        need(type(b.get("work")) is int and 0 <= b["work"] < 2 ** 64, "entry carries no work")
        done = work_done(work_seed(o.address(packet["public_key"]), b), b["work"])
        need(done >= self.bits, "entry carries too little work")
        return done

    def path(self, height):
        return self.folder / f"chain/{height:06d}.json"

    def mint(self, who, amount):
        need(self.supply + amount <= self.genesis["supply_cap"], "supply cap reached")
        self.supply += amount
        if amount:
            self.balances[who] = self.balances.get(who, 0) + amount

    def check(self, task, proof):
        key = task["digest"], proof
        if key not in self.checked and self.background:   # a node keeps working while Lean runs elsewhere
            if key not in self.busy or self.busy[key] is not None and time.monotonic() > self.busy[key]:
                try:
                    self.background.put_nowait((key, task, proof))
                    self.busy[key] = None
                except queue.Full:
                    pass
            raise TooSlow("Lean is still checking this proof")
        if key not in self.checked:
            try:
                o.check_proof(task, proof)
                self.checked[key] = ""
            except TooSlow:
                raise   # not remembered: a busy moment must not become a permanent no
            except Refused as why:
                self.checked[key] = str(why) or "refused"
        need(not self.checked[key], self.checked[key])

    def research_share(self, amount):
        """Model fees round the public share up to the smallest ledger unit."""
        return -(-amount * self.commons_percent // 100)

    def proof_shares(self, task, pool):
        """New solver credit, founder credit and recycled model fees, in ledger units."""
        if self.board:
            award = self.board.calls[task["id"]]
            return award["mint"], 0, award["pool"]
        f = self.genesis["founder"]
        reward = task["reward"] * self.unit
        share = reward * f["percent"] // 100 if f["mode"] == "stream" else 0
        return reward - share, share, min(pool, reward)

    def apply(self, packet, height, lean):
        who, b = signer(packet), packet["body"]
        need(isinstance(b, dict) and b.get("chain") == self.id, "entry belongs to another network")
        kind, work = b.get("kind"), " work" if self.bits else ""
        self.work(packet)
        if self.board:
            self.board.advance(height)
        if self.board and kind in community.ACTIONS:
            self.board.apply(self, who, b, height)
        elif kind == "seal":
            exact(b, "chain kind seal" + work, "seal entry")
            need(isinstance(b["seal"], str) and re.fullmatch("[0-9a-f]{96}", b["seal"]) and (who, b["seal"]) not in self.seals, "bad or repeated seal")
            self.seals[who, b["seal"]] = height
        elif kind == "proof":
            exact(b, "chain kind proof salt task task_digest" + work + (" serial" if self.board else ""), "proof entry")
            need(isinstance(b["task"], str) and isinstance(b["proof"], str) and isinstance(b["salt"], str), "proof entry must be text")
            t = self.tasks.get(b["task"])
            need(t and t["digest"] == b["task_digest"], "unknown or changed problem")
            need(b["task"] not in self.solved, "this problem is already solved")
            if self.board:
                need(type(b["serial"]) is int and b["serial"] == self.board.eligible(who, b["task"], height),
                     "proof has stale consent")
            sealed = self.seals.get((who, seal_of(who, b["task"], b["proof"], b["salt"])))
            need(sealed is not None and sealed < height <= sealed + SEAL_BLOCKS, "seal this proof in an earlier block first")
            if lean:
                self.check(t, b["proof"])
            base, share, bonus = self.proof_shares(t, self.commons)
            need(self.supply + base + share <= self.genesis["supply_cap"], "supply cap reached")
            self.mint(who, base)
            self.mint(self.genesis["founder"]["address"], share)
            self.commons -= bonus
            self.balances[who] = self.balances.get(who, 0) + bonus
            self.solved[b["task"]] = who
            if self.board:
                self.board.calls[b["task"]]["status"] = "SOLVED"
        elif kind == "council" and self.bits:
            exact(b, "approvals chain kind validators work" + (" plan ready" if self.board else ""), "council entry")
            need(isinstance(b["approvals"], list) and len(b["approvals"]) <= len(self.validators), "bad approvals")
            approval = dict(kind="approve", chain=self.id, council=self.council + 1, validators=b["validators"])
            if self.board:
                self.fork().appoint(b["validators"])
                need(isinstance(b["plan"], str) and re.fullmatch("[0-9a-f]{96}", b["plan"]), "bad plan digest")
                need(isinstance(b["ready"], list) and len(b["ready"]) == len(b["validators"]), "missing readiness")
                transition = handoff.transition(self, b["validators"], b["plan"])
                approval.update(transition)
                ready = dict(kind="handoff-ready", **transition)
                need(all(isinstance(p, dict) and p.get("body") == ready for p in b["ready"]), "stale readiness")
                need({signer(p) for p in b["ready"]} == set(b["validators"]), "missing candidate signature")
            agreed = set()
            for p in b["approvals"]:
                need(isinstance(p, dict) and p.get("body") == approval,
                     "approval is for something else")
                agreed.add(signer(p))
            need(len(agreed & set(self.validators)) >= self.quorum, "not enough validators approved this change")
            self.appoint(b["validators"])   # they decide from the next block on
            self.council += 1
            if self.board:
                self.board.rotate()
        elif kind == "transfer" or kind == "payment" and self.bits:
            exact(b, "amount chain kind nonce to" + (" memo" if kind == "payment" else "") + work, "transfer entry")
            need(kind == "transfer" or isinstance(b["memo"], str) and re.fullmatch("[0-9a-f]{96}", b["memo"]), "bad memo")
            need(isinstance(b["to"], str) and ADDRESS.fullmatch(b["to"]) and b["to"] != who, "bad recipient")
            need(type(b["amount"]) is int and 0 < b["amount"] <= self.balances.get(who, 0), "not enough coins")
            need(type(b["nonce"]) is int and b["nonce"] == self.nonces.get(who, 0) + 1, "wrong nonce")
            self.nonces[who] = b["nonce"]
            self.balances[who] -= b["amount"]
            common = self.research_share(b["amount"]) if kind == "payment" else 0
            self.commons += common
            self.balances[b["to"]] = self.balances.get(b["to"], 0) + b["amount"] - common
        else:
            raise Refused("unknown entry kind")
        if self.board:
            self.board.fund(self)
            need(sum(self.balances.values()) + self.commons == self.supply, "fund conservation failed")

    def fork(self):
        """Isolate mutable ledger state. Task/genesis inputs are read-only; Lean results are shared."""
        new = copy.copy(self)
        new.validators = self.validators.copy()
        if self.board:
            new.board = self.board.fork()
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
                    founder=g["founder"], unit=self.unit, commons=self.commons, council=self.council, validators=len(self.validators), quorum=self.quorum, solved=len(self.solved), balances=self.balances)


class Core:
    """Agreement for one node. No threads, clock or network: packets and the time come in, packets go out."""

    def __init__(self, chain, key=None, send=lambda packet: None, record=None, pause=4.0):
        self.chain, self.key, self.send, self.record, self.pause = chain, key, send, record, pause
        self.me = o.address(o.public_key(key)) if key else None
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

    def votes_now(self):
        return self.me in self.chain.validators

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
                return None   # no answer yet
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
        """Take one packet from anyone. True if it is new and worth passing on. Cheap tests come before signatures and Lean."""
        exact(packet, "body public_key signature", "signed packet")
        b = packet["body"]
        need(isinstance(b, dict) and b.get("chain") == self.chain.id, "packet belongs to another network")
        kind = b.get("kind")
        if kind in ("seal", "proof", "transfer", "payment", "council") or (self.chain.board and kind in community.ACTIONS):
            name = digest("entry", packet)
            if name in self.pool or name in self.slow:
                return False
            work = self.chain.work(packet)
            if len(self.pool) >= MAX_POOL:   # when crowded, more work goes first
                least = min(self.pool, key=lambda k: self.chain.work(self.pool[k][1]))
                need(self.chain.work(self.pool[least][1]) < work, "waiting list is full")
            self.chain.fork().apply(packet, self.chain.height + (1 if self.chain.board else 2), False)
            if len(self.pool) >= MAX_POOL:
                del self.pool[least]
            self.pool[name] = self.now, packet
            return True
        need(kind in ("proposal", "prevote", "precommit") and o.address(packet["public_key"]) in self.chain.validators, "unknown packet")
        who = signer(packet)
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
                if not self.chain.background:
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
                self.chain.fork().apply(e, self.chain.height + (1 if self.chain.board else 2), False)
            except Refused:
                del self.pool[name]

    def tick(self, now):
        self.now = now
        for name, (since, _) in list(self.pool.items()):
            if now - since > POOL_SECONDS:
                del self.pool[name]
                self.slow[name] = now   # others drop it a moment later and must not hand it back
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
        if not self.votes_now():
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
            if p and (late or self.ok(block) is not None):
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
    def __init__(self, folder, key, host, port, peers, record, pause=4.0, limit=200):
        self.inbox, self.peers = queue.Queue(2000), [p.rstrip("/") for p in peers]
        self.outboxes = {p: queue.Queue(500) for p in self.peers}
        self.core = Core(Chain(folder, lean=True), key, self.share, record, pause)
        self.core.chain.background = self.lean_jobs = queue.Queue(MAX_POOL)
        self.status = self.core.chain.summary()
        self.guard, self.open, self.allowance, self.limit = threading.Lock(), {}, OrderedDict(), limit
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
                if not node.allowed(self.client_address[0], 1):
                    return self.reply(429, dict(error="too many requests, wait a little"))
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
                    if not node.allowed(self.client_address[0], 1 + len(packets)):
                        return self.reply(429, dict(error="too many packets, wait a little"))
                    for p in packets:
                        node.inbox.put_nowait(("packet", p))
                except queue.Full:
                    return self.reply(503, dict(error="busy"))
                except (Refused, ValueError, KeyError, TypeError, RecursionError):
                    return self.reply(400, dict(error="bad request"))
                self.reply(202, dict(received=len(packets)))

            def log_message(self, *args):
                pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def process_request(self, request, client):   # few connections per computer and in total
                with node.guard:
                    refuse = node.open.get(client[0], 0) >= 32 or sum(node.open.values()) >= 256
                    if not refuse:
                        node.open[client[0]] = node.open.get(client[0], 0) + 1
                if refuse:
                    return self.shutdown_request(request)
                super().process_request(request, client)

            def process_request_thread(self, request, client):
                timer = threading.Timer(30, lambda: request.shutdown(2) if request.fileno() >= 0 else None)
                timer.daemon = True
                timer.start()   # a visitor who sends one byte at a time is cut off
                try:
                    super().process_request_thread(request, client)
                finally:
                    timer.cancel()
                    with node.guard:
                        node.open[client[0]] -= 1
                        if not node.open[client[0]]:
                            del node.open[client[0]]

            def handle_error(self, request, client):
                pass

        self.server = Server((host, port), Handler)

    def allowed(self, ip, cost):
        """Each computer may send `limit` packets a second on average, and ten seconds' worth at once."""
        with self.guard:
            now = time.monotonic()
            left, since = self.allowance.pop(ip, (self.limit * 10, now))
            left = min(self.limit * 10, left + (now - since) * self.limit)
            ok = left >= cost
            self.allowance[ip] = left - cost * ok, now
            if len(self.allowance) > 10000:
                self.allowance.popitem(last=False)
            return ok

    def lean_worker(self):
        chain = self.core.chain
        while True:
            key, task, proof = self.lean_jobs.get()
            try:
                o.check_proof(task, proof)
                chain.checked[key] = ""
            except TooSlow:
                chain.busy[key] = time.monotonic() + POOL_SECONDS   # try again much later
            except Exception as why:
                chain.checked[key] = str(why) or "refused"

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
        for target, args in [(self.server.serve_forever, ()), (self.sync, ()), (self.lean_worker, ()), *((self.post, (p,)) for p in self.peers)]:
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
                waiting = [e for _, e in self.core.pool.values()]   # a few at a time, so that votes are never crowded out
                current = list(self.core.messages.values()) + random.sample(waiting, min(20, len(waiting)))
                for i in range(0, len(current), 20):
                    self.share(*current[i:i + 20])


def what_changed(status, core):
    return status["height"] != core.chain.height or status.get("waiting") != len(core.pool)


def follow(chain, node, each=lambda block: None):
    """Fetch new blocks from a node and verify each one ourselves."""
    while True:
        try:
            sealed = fetch(f"{node}/block/{chain.height + 1}")
        except urllib.error.HTTPError as e:
            need(e.code == 404, f"node answered {e.code}")
            return
        chain.accept(sealed, save=False)
        each(sealed["block"])


def until(chain, node, done, what):
    for _ in range(240):
        follow(chain, node)
        if done():
            return print(what, "in block", chain.height, flush=True)
        time.sleep(.5)
    raise Refused("no block with this entry within two minutes")


def entry(chain, key, **body):
    """Signed entry with the work this network asks for."""
    return o.sign(with_work(o.address(o.public_key(key)), dict(chain=chain.id, **body), chain.bits), key)


def coins(text, unit):
    try:
        value = decimal.Decimal(text) * unit
    except decimal.InvalidOperation:
        raise Refused("amount must be a number")
    need(value.is_finite() and value > 0 and value == int(value), f"smallest amount is 1/{unit}")
    return int(value)


def mirror(source, out, height, head, peers):
    """Build a clean, independently checked node from a trusted genesis and a pinned head."""
    import tempfile
    out = Path(out)
    need(not os.path.lexists(out), "choose a new node folder")
    need(type(height) is int and 0 <= height <= 999999999 and re.fullmatch("[0-9a-f]{96}", head), "bad checkpoint")
    with tempfile.TemporaryDirectory(dir=out.parent) as stage:
        dest = Path(stage) / "node"
        write(dest / "genesis.json", o.load(Path(source) / "genesis.json"))
        c = Chain(dest, lean=True)
        for number in range(1, height + 1):
            path = Path(source) / "chain" / c.path(number).name
            if path.exists():
                c.accept(o.load(path))
                continue
            for peer in peers:
                try:
                    block = fetch(f"{peer.rstrip('/')}/block/{number}")
                    c.accept(block, save=False)
                except TooSlow:
                    raise
                except (Refused, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
                    continue
                write(c.path(number), block)
                break
            else:
                raise Refused(f"no verified source for block {number}")
        need(c.height == height and c.head == head, "checkpoint does not match")
        need(not os.path.lexists(out), "node folder already exists")
        dest.rename(out)
        return handoff.checkpoint(c)


def publish_action(chain, node, key, body):
    packet = entry(chain, key, **body)
    chain.fork().apply(packet, chain.height + 1, False)
    fetch(node + "/gossip", dict(packets=[packet]))
    found = []
    def notice(block):
        if packet in block["entries"]:
            found.append(block["height"])
    for _ in range(240):
        follow(chain, node, notice)
        if found:
            return found[0]
        time.sleep(.5)
    raise Refused("confirmation unknown; recheck board before retrying")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)

    def command(name, text, *args):
        p = sub.add_parser(name, help=text)
        for x in args:
            p.add_argument(x)
        return p
    p = command("init", "write the genesis of a new network", "folder")
    p.add_argument("--network", required=True); p.add_argument("--coin", default="tMHC"); p.add_argument("--cap", type=int, default=1_000_000)
    p.add_argument("--validator", action="append", required=True); p.add_argument("--work", type=int, default=22, help="leading zero bits per entry")
    p.add_argument("--commons", type=int, default=10, help="percent of model payments added to proof rewards")
    p.add_argument("--community", action="store_true", help="new community-v1 network with reviewed, fully funded tasks")
    community.commands(command)
    p = command("mirror", "copy only verified public blocks to a new node folder", "folder", "out")
    p.add_argument("--height", required=True, type=int)
    p.add_argument("--head", required=True, help="block digest obtained independently")
    p.add_argument("--peer", action="append", default=[], help="additional source for missing blocks; repeatable")
    p = command("run", "run a node; a validator's --key votes, without it the node checks, stores and passes on", "folder")
    p.add_argument("--key"); p.add_argument("--host", default="127.0.0.1"); p.add_argument("--port", type=int, default=9640)
    p.add_argument("--peer", action="append", default=[]); p.add_argument("--record", help="file that prevents double votes after a restart")
    p.add_argument("--limit", type=int, default=200, help="packets a second accepted from one computer")
    command("claim", "seal a proof, wait for the block, then reveal it", "folder", "node", "task", "proof", "key")
    command("send", "send coins", "folder", "node", "to", "amount", "key")
    command("handoff-plan", "recheck local blocks and start a private handoff plan", "folder", "out")
    command("ready", "candidate: check local state and sign readiness, not a vote", "folder", "plan", "key", "out")
    check = command("handoff-check", "check proposed groups and readiness without voting", "folder", "plan")
    approve = command("approve", "validator: sign a new list of validators; writes a file", "folder", "node", "key", "out")
    selection = approve.add_mutually_exclusive_group(required=True)
    selection.add_argument("--validator", action="append", help="legacy direct approval without a handoff plan")
    selection.add_argument("--plan", help="require a checked handoff plan")
    council = command("council", "submit a new list of validators with enough approvals", "folder", "node", "key")
    council.add_argument("approvals", nargs="+")
    council.add_argument("--plan", help="require a checked handoff plan")
    for step in (check, approve, council):
        step.add_argument("--ready", action="append", default=[], help="one candidate's signed readiness file; repeat for all")
    command("audit", "re-check every signature, balance and proof from the first block", "folder")
    a = ap.parse_args(argv)
    try:
        if a.do == "init":
            need(not (Path(a.folder) / "genesis.json").exists(), "that network already exists")
            genesis = dict(network=a.network, coin=a.coin, supply_cap=a.cap * 1000, unit=1000, nonce=secrets.token_hex(32),
                           validators=a.validator, founder=dict(address=None, percent=0, mode="none"), work_bits=a.work, commons_percent=a.commons)
            if a.community:
                need(4 <= len(set(a.validator)) == len(a.validator) <= 100 and all(ADDRESS.fullmatch(v) for v in a.validator)
                     and a.cap > 0 and 0 < a.commons < 100 and 0 < a.work <= 64, "invalid community genesis")
                genesis["rules"] = community.RULES
            write(Path(a.folder) / "genesis.json", genesis)
            return print(Chain(a.folder).id)
        if a.do == "mirror":
            return print(json.dumps(mirror(a.folder, a.out, a.height, a.head, a.peer), indent=2))
        if a.do == "board" or a.do in community.ACTIONS:
            chain = Chain(a.folder, lean=True)
            need(chain.board, "requires a community-v1 network")
            if a.node:
                follow(chain, a.node.rstrip("/"))
            if a.do == "board":
                need(not a.address or ADDRESS.fullmatch(a.address), "bad address")
                address = o.address(o.public_key(a.key)) if a.key else a.address
                return print(json.dumps(community.view(chain, address), indent=2, ensure_ascii=False))
            if getattr(a, "new_key", False):
                call = chain.board.calls.get(a.task)
                need(call and call["id"] == a.proposal and call["status"] == "OPEN", "check the funded proposal first")
                need(3 <= a.blocks <= community.WINDOW and call["until"] >= chain.height + 3, "invalid participation deadline")
                os.umask(0o077)
                with Path(a.key).open("xb") as f:
                    f.write(o.openssl("genpkey", "-algorithm", "ML-DSA-65"))
            who = o.address(o.public_key(a.key))
            action = community.build(chain, a, who, coins)
            height = publish_action(chain, a.node.rstrip("/"), a.key, action)
            return print(json.dumps(dict(confirmed=height, **community.view(chain, who)), indent=2, ensure_ascii=False))
        if a.do == "audit":
            return print(json.dumps(Chain(a.folder, lean=True).summary(), indent=1))
        if a.do in ("handoff-plan", "ready", "handoff-check"):
            chain = Chain(a.folder, lean=True)
            need(chain.bits, "this network has no council")
            if a.do == "handoff-plan":
                handoff.write_new(a.out, handoff.draft(chain))
                return print("wrote", a.out)
            plan = handoff.Plan(chain, o.load(a.plan))
            if a.do == "ready":
                handoff.write_new(a.out, plan.ready(a.key))
                return print("wrote", a.out)
            report = plan.check([o.load(f) for f in a.ready])
            print(json.dumps(report, indent=2))
            if report["holds"]:
                sys.exit(2)
            return
        if a.do == "run":
            if a.key and not a.record:
                g = Chain(a.folder)
                a.record = Path.home() / f".local/state/omc-open/{g.id[:16]}-{o.address(o.public_key(a.key))[4:20]}.json"
            o.self_test()
            return Node(a.folder, a.key, a.host, a.port, a.peer, a.record, limit=a.limit).run()
        planned = bool(getattr(a, "plan", None))
        need(planned or not getattr(a, "ready", None), "--ready requires --plan")
        chain, node, who = Chain(a.folder, lean=planned or a.do == "claim"), a.node.rstrip("/"), o.address(o.public_key(a.key))
        submit = lambda **body: fetch(node + "/gossip", dict(packets=[entry(chain, a.key, **body)]))
        until(chain, node, lambda: True, "synchronised")
        if chain.board and a.do in ("approve", "council"):
            need(planned, "community validators must use --plan and --ready")
        if planned:
            plan = handoff.Plan(chain, o.load(a.plan))
            ready = [o.load(f) for f in a.ready]
            proposed = plan.checked_addresses(ready)
        if a.do == "approve":
            need(who in chain.validators, "only a current validator can approve")
            validators = proposed if planned else a.validator
            chain.fork().appoint(validators)
            approval = dict(kind="approve", chain=chain.id, council=chain.council + 1, validators=validators)
            if chain.board:
                approval.update(handoff.transition(chain, validators, plan.body["plan"]))
            packet = o.sign(approval, a.key)
            handoff.write_new(a.out, packet)
            return print("wrote", a.out)
        if a.do == "council":
            approvals, number = [o.load(x) for x in a.approvals], chain.council + 1
            validators = proposed if planned else approvals[0]["body"]["validators"]
            extra = dict(plan=plan.body["plan"], ready=ready) if chain.board else {}
            packet = entry(chain, a.key, kind="council", validators=validators, approvals=approvals, **extra)
            chain.fork().apply(packet, chain.height + 1, False)
            fetch(node + "/gossip", dict(packets=[packet]))
            until(chain, node, lambda: chain.council >= number, "council decision")
            need(chain.council == number and chain.validators == validators, "current council differs from proposal")
            return print("confirmed proposed validators")
        if a.do == "send":
            nonce = chain.nonces.get(who, 0) + 1
            submit(kind="transfer", to=a.to, amount=coins(a.amount, chain.unit), nonce=nonce)
            return until(chain, node, lambda: chain.nonces.get(who, 0) >= nonce, "sent")
        need(a.task in chain.tasks and a.task not in chain.solved, "unknown or already solved problem")
        consent = {}
        if chain.board:
            consent["serial"] = chain.board.eligible(who, a.task, chain.height + 2)
        t, proof, salt = chain.tasks[a.task], Path(a.proof).read_text(encoding="utf-8").rstrip(), secrets.token_hex(32)
        o.check_proof(t, proof, own=True)
        seal = seal_of(who, a.task, proof, salt)
        submit(kind="seal", seal=seal)
        until(chain, node, lambda: (who, seal) in chain.seals, "sealed")
        if chain.board:
            need(chain.board.eligible(who, a.task, chain.height + 1) == consent["serial"], "consent changed")
        submit(kind="proof", task=a.task, task_digest=t["digest"], proof=proof, salt=salt, **consent)
        until(chain, node, lambda: a.task in chain.solved, "decided")
        need(chain.solved[a.task] == who, "someone else solved it first")
        print("balance", chain.balances[who] / chain.unit)
    except KeyboardInterrupt:
        pass
    except (Refused, OSError, ValueError, KeyError, TypeError) as why:
        sys.exit(f"refused: {why}")


if __name__ == "__main__":
    main()
