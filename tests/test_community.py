import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import omc_community as community
import omc_handoff as handoff
import omc_model
import omc_node as n
import omc_open as o
from omc_commons import Commons


class CommunityRules(unittest.TestCase):
    demo_out = None

    @classmethod
    def setUpClass(cls):
        cls.keys = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.validators = ["a", "b", "c", "d"]
        for name in [*cls.validators, "author", "first", "next"]:
            o.openssl("genpkey", "-algorithm", "ML-DSA-65", "-out", cls.keys/name)
        cls.addr = {k.name: o.address(o.public_key(k)) for k in cls.keys.iterdir()}

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.g = dict(network="trial", coin="tMHC", validators=[self.addr[k] for k in self.validators],
                      rules=community.RULES, work_bits=5, commons_percent=10, unit=1000, nonce="local",
                      founder=dict(mode="none", percent=0, address=None), supply_cap=10000)
        n.write(self.folder/"genesis.json", self.g)
        self.c = n.Chain(self.folder, lean=True)

    def action(self, name, kind, **fields):
        return n.entry(self.c, self.keys/name, kind=kind, **fields)

    def put(self, *entries):
        c = self.c
        block = dict(kind="block", chain=c.id, previous=c.head, height=c.height+1, entries=list(entries))
        vote = dict(kind="precommit", chain=c.id, height=c.height+1, round=0, block=o.digest("block", block))
        c.accept(dict(block=block, commit=[o.sign(vote, self.keys/k) for k in self.validators[:3]]))

    def nominate(self, task, reward=10000, author="author"):
        packet = self.action(author, "nominate", task=task, previous=None,
                             task_digest=self.c.tasks[task]["digest"], note="public rationale", reward=reward)
        self.put(packet)
        return self.c.board.calls[task]["id"]

    def vote(self, voter, task, yes=True):
        return self.action(voter, "review", task=task, proposal=self.c.board.calls[task]["id"],
                           approve=yes, note="assessment", council=self.c.council)

    def approve(self, task, reward):
        ref = self.nominate(task, reward)
        self.put(*(self.vote(k, task) for k in self.validators[:3]))
        return ref

    def join(self, who, task, ref, serial=1):
        return self.action(who, "join", task=task, proposal=ref, serial=serial, until=self.c.height+20)

    def test_review_appeal_and_capacity(self):
        ref = self.nominate("001", author="a")
        with self.assertRaises(o.Refused):
            self.put(self.vote("a", "001"))
        with self.assertRaises(o.Refused):
            self.put(self.vote("first", "001"))
        stale = self.vote("b", "001")
        self.put(self.vote("b", "001", False))
        self.assertEqual(self.c.board.calls["001"]["status"], "REJECTED")
        self.put(self.action("a", "appeal", task="001", proposal=ref, note="please re-evaluate"))
        history = self.c.board.calls["001"]["appeal"]
        self.assertEqual(history["previous"], ref)
        self.assertFalse(history["votes"][self.addr["b"]]["approve"])
        with self.assertRaises(o.Refused):
            self.put(stale)
        vote = self.vote("b", "001")
        with self.assertRaises(o.Refused):
            self.put(vote, vote)
        self.assertEqual(self.c.board.calls["001"]["votes"], {})
        self.put(vote, self.vote("c", "001"), self.vote("d", "001"))
        ref = self.c.board.calls["001"]["id"]
        for name in ("a", "b"):
            with self.assertRaises(o.Refused):
                self.put(self.join(name, "001", ref))
        self.approve("002", 1)
        self.assertEqual(self.c.board.calls["002"]["status"], "WAITING_FUNDS")
        self.assertEqual(self.c.board.totals(self.c)["mint_reserved"], self.g["supply_cap"])
        self.assertEqual(self.c.supply, 0)
        self.assertEqual(n.Chain(self.folder).board.calls, self.c.board.calls)

    def test_consent_replay_and_expiry(self):
        ref = self.approve("001", 1000)
        old = self.join("first", "001", ref)
        self.put(old)
        self.put(self.action("first", "leave", serial=1))
        with self.assertRaises(o.Refused):
            self.put(old)
        self.put(self.join("first", "001", ref, 2))
        with self.assertRaises(o.Refused):
            self.put(self.action("first", "leave", serial=1))
        who = self.addr["first"]
        proof = o.load(ROOT/"chain/000001.json")["body"]["entries"][0]["body"]["proof"]
        self.put(self.action("first", "seal", seal=n.seal_of(who, "001", proof, "s")))
        with self.assertRaises(o.Refused):
            self.put(self.action("first", "proof", task="001", task_digest=self.c.tasks["001"]["digest"],
                                 proof=proof, serial=1, salt="s"))
        with self.assertRaises(o.Refused):
            self.c.board.eligible(who, "001", self.c.height+30)
        self.assertEqual(self.c.supply, 0)

    def test_funding_priority_mixed_sources_and_expiry(self):
        # Set a conservation-preserving starting balance to exercise the reservation rules alone.
        self.c.supply = 9500
        self.c.balances[self.addr["first"]] = 9000
        self.c.commons = 500
        self.nominate("001", 1000)
        self.approve("002", 800)
        self.put(*(self.vote(k, "001") for k in self.validators[:3]))
        winner = self.c.board.calls["002"]
        self.assertEqual((winner["mint"], winner["pool"]), (300, 500))
        self.assertEqual(self.c.board.calls["001"]["status"], "WAITING_FUNDS")
        self.assertEqual(self.c.board.totals(self.c)["pool_available"], 0)
        self.c.board.advance(winner["until"]+1)
        self.c.board.fund(self.c)
        self.assertEqual(self.c.board.totals(self.c)["pool_available"], 500)
        self.assertEqual(self.c.board.totals(self.c)["mint_available"], 500)
        self.assertEqual(self.c.supply, 9500)

    def test_legacy_chain_rejects_new_actions_and_still_checks_supply_cap(self):
        old = dict(self.g)
        del old["rules"]
        n.write(self.folder/"genesis.json", old)
        self.c = n.Chain(self.folder, lean=True)
        self.assertIsNone(self.c.board)
        with self.assertRaises(o.Refused):
            self.nominate("001")
        self.c.supply = self.c.genesis["supply_cap"]
        self.c.commons = self.c.supply
        proof = o.load(ROOT/"chain/000001.json")["body"]["entries"][0]["body"]["proof"]
        who = self.addr["first"]
        self.put(self.action("first", "seal", seal=n.seal_of(who, "001", proof, "s")))
        with self.assertRaisesRegex(o.Refused, "supply cap"):
            self.put(self.action("first", "proof", task="001", task_digest=self.c.tasks["001"]["digest"],
                                 proof=proof, salt="s"))
        self.assertEqual(self.c.balances, {})
        self.assertEqual(self.c.commons, self.c.supply)

    def test_only_reviewed_prices_and_problems(self):
        with self.assertRaises(o.Refused):
            self.nominate("001", 10001)
        with self.assertRaises(o.Refused):
            self.nominate("001", True)
        self.nominate("001")
        self.c.tasks["new-name"] = dict(self.c.tasks["001"], id="new-name")
        with self.assertRaises(o.Refused):
            self.nominate("new-name")
        with self.assertRaises(o.Refused):
            self.put(self.action("first", "nominate", task="003", previous=None,
                                 task_digest="wrong", note="other revision", reward=5))

    def test_new_council_needs_every_candidate(self):
        plan = handoff.draft(self.c)
        for seat, name in zip(plan["seats"], ["a", "b", "c", "next"]):
            seat.update(operator=name, machine=name, address=self.addr[name])
        p = handoff.Plan(self.c, plan)
        change = handoff.transition(self.c, p.addresses, p.body["plan"])
        approvals = [o.sign(dict(kind="approve", validators=p.addresses, **change), self.keys/k)
                     for k in ("a", "b", "c")]
        ready = [o.sign(p.body, self.keys/k) for k in ("a", "b", "c", "next")]
        def swap(packets):
            return self.action("a", "council", validators=p.addresses, approvals=approvals,
                               ready=packets, plan=p.body["plan"])
        for partial in [ready[:-1], ready[:-1] + [ready[0]]]:
            with self.assertRaises(o.Refused):
                self.put(swap(partial))
        self.put(swap(ready))
        self.assertEqual(self.c.validators, p.addresses)
        self.assertEqual(n.Chain(self.folder).council, 1)

    def test_mirror_pins_and_excludes_private_files(self):
        self.nominate("001")
        (self.folder/"notes.txt").write_text("private")
        with self.assertRaises(o.Refused):
            n.mirror(self.folder, self.folder/"missing", 2, self.c.head, [])
        out = self.folder/"copy"
        with self.assertRaises(o.Refused):
            n.mirror(self.folder, out, 1, "0"*96, [])
        self.assertFalse(out.exists())
        n.mirror(self.folder, out, 1, self.c.head, [])
        self.assertEqual({f.name for f in out.iterdir()}, {"chain", "genesis.json"})
        self.assertEqual(n.Chain(out).head, self.c.head)
        with self.assertRaises(o.Refused):
            n.mirror(self.folder, out, 1, self.c.head, [])
        root = self.folder/"blank"
        n.write(root/"genesis.json", self.g)
        with mock.patch.object(n, "fetch", side_effect=[OSError("offline"), o.load(self.c.path(1))]):
            n.mirror(root, root/"restored", 1, self.c.head, ["first", "second"])
        self.assertEqual(n.Chain(root/"restored").head, self.c.head)


    def test_newcomer_after_supply_cap(self):
        d = self.folder
        folders = [d / name for name in self.validators]
        socks = [socket.socket() for _ in folders]
        for sock in socks:
            sock.bind(("127.0.0.1", 0))
        urls = [f"http://127.0.0.1:{s.getsockname()[1]}" for s in socks]
        for sock in socks:
            sock.close()
        processes = []
        self.addCleanup(lambda: [(p.kill(), p.wait()) for p in processes if p.poll() is None])
        for name, folder, url in zip(self.validators, folders, urls):
            n.write(folder/"genesis.json", self.g)
            cmd = [sys.executable, ROOT/"omc_node.py", "run", folder, "--port", url.split(":")[-1],
                   "--key", self.keys/name, "--record", d/("record-"+name)]
            for other in urls:
                if url != other:
                    cmd.extend(["--peer", other])
            processes.append(subprocess.Popen(cmd, stdout=subprocess.DEVNULL))
        for url in urls:
            deadline = time.monotonic() + 45
            while True:
                try:
                    n.fetch(url+"/status")
                    break
                except OSError:
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.2)

        def invoke(action, key, *args, fail=False):
            params = [*args, self.keys/key] if action == "claim" else [self.keys/key, *args]
            p = subprocess.run([sys.executable, ROOT/"omc_node.py", action, d, urls[0], *params],
                               text=True, capture_output=True, timeout=160)
            if fail:
                self.assertNotEqual(p.returncode, 0)
                return p.stderr
            self.assertEqual(p.returncode, 0, p.stderr)
            return json.loads(p.stdout) if action != "claim" else p.stdout

        def open_task(task, price):
            note = ("목록 순서를 바꿔도 합이 유지되는지 검증합니다." if task == "001" else
                    "목록 원소를 한 번씩 더 넣으면 합이 두 배가 되는지 검증합니다.")
            draft = invoke("nominate", "author", task, "--reward", price, "--note", note)
            ref = draft["calls"][task]["id"]
            reasons = ("연습 문제의 원문 확인", "공개 검사 조건에 동의", "제안한 보상액에 동의")
            for key, reason in zip(self.validators, reasons):
                status = invoke("review", key, task, "--proposal", ref, "--vote", "yes", "--note", reason)
            return ref, status["calls"][task]["status"]

        first, state = open_task("001", "10")
        self.assertEqual(state, "OPEN")
        fresh = invoke("join", "new-wallet", "001", "--proposal", first, "--blocks", "100", "--new-key")
        self.assertEqual(fresh["participant"]["balance"], 0)
        proof = d/"proof.txt"
        proof.write_text(o.load(ROOT/"chain/000001.json")["body"]["entries"][0]["body"]["proof"])
        self.assertIn("balance 10", invoke("claim", "new-wallet", "001", proof))
        left = invoke("leave", "new-wallet")
        self.assertFalse(left["participant"]["consent"]["active"])
        self.assertEqual(left["participant"]["balance"], 10000)

        second, state = open_task("002", "0.05")
        self.assertEqual(state, "WAITING_FUNDS")
        self.assertIn("not funded", invoke("join", "next", "002", "--proposal", second, "--blocks", "40", fail=True))
        provider = omc_model.Provider(d, urls[0], self.keys/"first", "0.5", "demo", ask=lambda _: "fixed")
        server = provider.server("127.0.0.1", 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{server.server_address[1]}"
        self.assertEqual(omc_model.ask(d, urls[0], address, self.keys/"new-wallet", "demo", "0.5", d/"receipt"), "fixed")
        active = invoke("join", "next", "002", "--proposal", second, "--blocks", "40")
        self.assertEqual(active["pool_reserved"], 50)
        self.assertEqual(active["mint_available"], 0)
        proof.write_text("  induction xs with\n  | nil => rfl\n  | cons x xs ih => simp [total, double, ih]; omega")
        invoke("leave", "next")
        self.assertIn("no active consent", invoke("claim", "next", "002", proof, fail=True))
        invoke("join", "next", "002", "--proposal", second, "--blocks", "40")
        self.assertIn("balance 0.05", invoke("claim", "next", "002", proof))
        last = invoke("leave", "next")
        self.assertEqual(last["supply"], last["cap"])
        self.assertEqual(last["participant"]["balance"], 50)
        self.assertEqual(last["pool_reserved"], 0)
        self.assertEqual(last["commons"], 0)
        mirror = d/"mirror"
        n.mirror(d, mirror, last["height"], last["head"], [urls[0]])
        for p in processes:
            p.kill()
            p.wait()
        verified = Commons(mirror, address=self.addr["next"])
        report = verified.report()
        self.assertEqual((report["proof_base"], report["research_paid"]), (10000, 50))
        self.assertEqual((report["fees"], report["providers"]), (500, 450))
        self.assertEqual(report["participant"]["balance"], 50)
        self.assertEqual(report["verified_proofs"], 2)
        self.assertEqual(report["head"], last["head"])
        page = d/"board.html"
        verified.page(page)
        self.assertIn("지급 완료 · 0.05", page.read_text())
        self.assertIn("신규 발행 0 · 이용료 0.05", page.read_text())
        if self.demo_out:
            # Only the keyless mirror leaves the temporary directory.
            page.rename(mirror/"index.html")
            verified.export(mirror/"proofs.jsonl")
            n.write(mirror/"summary.json", verified.report())
            import shutil
            self.demo_out.mkdir()
            shutil.copytree(mirror, self.demo_out, dirs_exist_ok=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--demo":
        CommunityRules.demo_out = Path(sys.argv[2])
        if CommunityRules.demo_out.exists():
            sys.exit("choose a new output directory")
        sys.argv[1:] = ["CommunityRules.test_newcomer_after_supply_cap"]
    unittest.main()
