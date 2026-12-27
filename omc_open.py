#!/usr/bin/env python3
"""Solve Lean problems, earn coins, and re-check the whole public ledger yourself.

Needs Python 3.10+, OpenSSL 3.5+ (ML-DSA-65 signatures) and Lean 4.34.1.
"""
import argparse, base64, copy, hashlib, json, os, re, shutil, subprocess, sys, tempfile, textwrap, urllib.request
from pathlib import Path

import omc_rules as rules

ROOT = Path(__file__).resolve().parent
LEAN_VERSION = "4.34.1"
AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
# A proof body may not start a new command, reach the outside world or skip the goal.
FORBIDDEN = re.compile(
    r"#|\b(?:sorry|sorryAx|admit|stop|native_decide|axiom|unsafe|partial|run_tac|run_cmd|by_elab|elab\w*|macro\w*|syntax|notation|"
    r"infix\w*|prefix|postfix|set_option|open|namespace|section|end|theorem|lemma|def|abbrev|example|instance|inductive|structure|class|"
    r"attribute|local|scoped|export|import|mutual|initialize|builtin_initialize|deriving|implemented_by|extern|universe|variable|IO)\b")
PROOF_LIMIT = 20000


class Refused(Exception):
    pass


class TooSlow(Refused):
    """Says nothing about the proof: this computer may just be busy."""


def need(ok, why):
    if not ok:
        raise Refused(why)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def digest(kind, value):
    return hashlib.sha384(f"omc-open/{kind}/1\0".encode() + encode(value)).hexdigest()


def exact(value, fields, what):
    need(isinstance(value, dict) and set(value) == set(fields.split()), f"wrong fields in {what}")


def load(path):
    def unique(pairs):
        need(len({k for k, _ in pairs}) == len(pairs), f"repeated key in {path}")
        return dict(pairs)
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)


# ---------- ML-DSA-65 keys and signatures (FIPS 204), through OpenSSL ----------

def openssl(*args, data=None):
    p = subprocess.run([os.environ.get("OMC_OPENSSL", "openssl"), *map(str, args)], input=data, capture_output=True)
    need(p.returncode == 0, "OpenSSL refused: " + p.stderr.decode(errors="replace").strip()[:200])
    return p.stdout


def public_key(key):
    return base64.b64encode(openssl("pkey", "-in", key, "-pubout", "-outform", "DER")).decode()


def address(public):
    need(isinstance(public, str), "public key must be text")
    raw = base64.b64decode(public, validate=True)
    need(len(raw) == 1974, "not an ML-DSA-65 public key")
    return "omc1" + hashlib.sha384(b"omc-open/address/1\0" + raw).hexdigest()


def sign(body, key):
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "m").write_bytes(encode(body))
        s = openssl("pkeyutl", "-sign", "-inkey", key, "-rawin", "-in", Path(d) / "m")
    return dict(body=body, public_key=public_key(key), signature=base64.b64encode(s).decode())


def signer(packet):
    """Address that really signed this packet."""
    exact(packet, "body public_key signature", "signed packet")
    who = address(packet["public_key"])
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "m").write_bytes(encode(packet["body"]))
        (d / "s").write_bytes(base64.b64decode(packet["signature"], validate=True))
        (d / "k").write_bytes(base64.b64decode(packet["public_key"], validate=True))
        openssl("pkeyutl", "-verify", "-pubin", "-inkey", d / "k", "-keyform", "DER", "-rawin", "-in", d / "m", "-sigfile", d / "s")
    return who


# ---------- problems and proofs ----------

def tasks(root=ROOT):
    out = {}
    for path in sorted((root / "tasks").glob("*.json")):
        t = load(path)
        exact(t, "context name reward statement title", path.name)
        need(type(t["reward"]) is int and t["reward"] > 0, f"bad reward in {path.name}")
        need(re.fullmatch(r"[a-z][a-z0-9_]*", t["name"]) and t["statement"].startswith("theorem " + t["name"] + " "), f"bad name in {path.name}")
        out[path.stem] = dict(t, id=path.stem, digest=digest("task", t))
    return out


def lean_command():
    lean = os.environ.get("OMC_LEAN") or shutil.which("lean")
    need(lean, "Lean is missing. Install elan, then: elan toolchain install leanprover/lean4:v" + LEAN_VERSION)
    lean = str(Path(lean).absolute())
    version = subprocess.run([lean, "--version"], capture_output=True, text=True, cwd=ROOT).stdout
    need(f"version {LEAN_VERSION}," in version, f"need Lean {LEAN_VERSION}, found: {version.strip()[:80]}")
    return lean


def sandbox(command, own=False):
    """Run Lean without network, secrets or write access. OMC_SANDBOX=docker suits Ubuntu 24.04, which blocks bwrap."""
    limit = ["timeout", "-s", "KILL", "60"]
    toolchain = subprocess.run([command[0], "--print-prefix"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    if os.environ.get("OMC_SANDBOX") == "docker":
        need(toolchain, "cannot find the Lean toolchain folder")
        return ["docker", "run", "--rm", "-i", "--init", "--pull=never", "--network=none", "--read-only", "--cap-drop=ALL",
                "--security-opt=no-new-privileges", "--user=65534:65534", "--memory=3g", "--memory-swap=3g", "--pids-limit=128", "--cpus=2",
                "--tmpfs=/tmp:size=64m", "--workdir=/tmp", f"--volume={toolchain}:/lean:ro",
                os.environ.get("OMC_SANDBOX_IMAGE", "debian:trixie-slim"), *limit, "/lean/bin/lean", *command[1:]]
    box = shutil.which("bwrap")
    if not box:
        need(own, "checking other people's proofs needs a sandbox: bwrap, or OMC_SANDBOX=docker (Linux)")
        return command
    home = Path.home()
    keep = [Path(toolchain or command[0]).resolve(), home / ".elan"]
    binds = [x for p in keep if p.exists() and home in p.parents for x in ("--ro-bind", str(p), str(p))]
    return [box, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", str(home), *binds,
            "--unshare-net", "--unshare-pid", "--die-with-parent", "--chdir", "/tmp", *limit, *command]


def self_test():
    """A validator whose Lean or sandbox is broken must not start: it would only slow the others down."""
    check_proof(dict(context="", name="ready", statement="theorem ready : True"), "  trivial")


def check_proof(task, proof, own=False):
    """Raise Refused unless Lean accepts the proof of the original statement."""
    need(isinstance(proof, str) and 0 < len(proof) <= PROOF_LIMIT, "proof is empty or too long")
    need(all(not line.strip() or line.startswith("  ") for line in proof.split("\n")), "indent every proof line by two spaces")
    hit = FORBIDDEN.search(proof)
    need(not hit, f"proof may not contain: {hit and hit[0]}")
    source = f"{task['context']}\n{task['statement']} := by\n{proof}\n\n#print axioms _root_.{task['name']}\n"
    try:
        p = subprocess.run(sandbox([lean_command(), "-j1", "-M2048", "--json", "--stdin"], own), input=source, text=True, capture_output=True, timeout=75)
    except subprocess.TimeoutExpired:
        raise TooSlow("Lean took longer than 60 seconds")
    if p.returncode in (124, 137):
        raise TooSlow("Lean was stopped: too slow or too much memory")
    if p.stderr.startswith(("bwrap:", "docker:")) or p.returncode == 125:
        raise TooSlow("the sandbox does not start: " + p.stderr.strip()[:300])   # our fault, not the proof's
    notes = []
    for line in p.stdout.splitlines():
        try:
            notes.append(json.loads(line))
        except ValueError:
            raise Refused("unexpected Lean output")
    bad = [n["data"] for n in notes if n["severity"] == "error" or "sorry" in n["data"]]
    need(not bad and p.returncode == 0, "Lean: " + (bad[0][:900] if bad else p.stderr[:300]))
    last = notes[-1]["data"] if notes else ""
    need(f"'{task['name']}'" in last and ("does not depend on any axioms" in last or "depends on axioms: [" in last), "no axiom report")
    used = set(re.findall(r"[\w.]+", last.split("[", 1)[1])) if "[" in last else set()
    need(used <= AXIOMS, "disallowed axioms: " + ", ".join(sorted(used - AXIOMS)))


# ---------- ledger: every rule is applied again from the first block ----------

class Ledger:
    def __init__(self, root=ROOT, lean=False):
        self.root, self.lean = root, lean
        self.genesis = load(root / "chain/genesis.json")
        exact(self.genesis, "checker coin network nonce supply_cap", "genesis")
        need(type(self.genesis["supply_cap"]) is int and 0 < self.genesis["supply_cap"] < 2**64, "bad supply cap")
        self.chain = digest("genesis", self.genesis)
        self.tasks, self.balances, self.nonces, self.solved = tasks(root), {}, {}, {}
        self.supply, self.height, self.head = 0, 0, self.chain
        for path in sorted((root / "chain").glob("[0-9]*.json")):
            need(path.name == f"{self.height + 1:06d}.json", f"missing or misnamed block before {path.name}")
            self.block(load(path))

    def block(self, packet):
        need(signer(packet) == self.genesis["checker"], "block is not signed by the checker")
        b = packet["body"]
        exact(b, "chain entries height kind previous", "block")
        need(b["kind"] == "block" and b["chain"] == self.chain and b["height"] == self.height + 1 and b["previous"] == self.head,
             "block does not extend this ledger")
        need(isinstance(b["entries"], list) and b["entries"], "empty block")
        # A late failure must not leave earlier transfers or rewards applied.
        candidate = copy.copy(self)
        candidate.balances, candidate.nonces, candidate.solved = self.balances.copy(), self.nonces.copy(), self.solved.copy()
        for entry in b["entries"]:
            candidate.apply(entry)
        candidate.height, candidate.head = b["height"], digest("block", b)
        self.__dict__.update(candidate.__dict__)

    def apply(self, packet):
        who, b = signer(packet), packet["body"]
        need(isinstance(b, dict) and b.get("chain") == self.chain, "entry belongs to another ledger")
        if b.get("kind") == "proof":
            exact(b, "chain kind proof task task_digest", "proof entry")
            t = self.tasks.get(b["task"])
            need(t and t["digest"] == b["task_digest"], "unknown or changed problem")
            need(b["task"] not in self.solved, "this problem is already solved")
            grant = rules.run("mint", self.supply, self.genesis["supply_cap"], t["reward"], self.balances.get(who, 0))
            need(grant[0] == 1, "supply cap reached")
            if self.lean:
                check_proof(t, b["proof"])
            self.solved[b["task"]] = who
            self.supply, self.balances[who] = grant[1:]
        elif b.get("kind") == "transfer":
            exact(b, "amount chain kind nonce to", "transfer entry")
            need(isinstance(b["to"], str) and re.fullmatch(r"omc1[0-9a-f]{96}", b["to"]) and b["to"] != who, "bad recipient")
            to = b["to"]
            self.balances[who], self.balances[to], _ = rules.payment(
                self.balances.get(who, 0), self.balances.get(to, 0), 0, b["amount"],
                self.nonces.get(who, 0), b["nonce"], 0, need)
            self.nonces[who] = b["nonce"]
        else:
            raise Refused("unknown entry kind")

    def seal(self, entries, key):
        """Checker only: re-check entries with Lean and append one signed block."""
        need(address(public_key(key)) == self.genesis["checker"], "this is not the checker key")
        body = dict(kind="block", chain=self.chain, height=self.height + 1, previous=self.head, entries=entries)
        packet = sign(body, key)
        self.lean = True
        self.block(packet)
        path = self.root / f"chain/{self.height:06d}.json"
        with path.open("x", encoding="utf-8") as h:
            h.write(json.dumps(packet, indent=1) + "\n")
        return path


# ---------- solving with any OpenAI-compatible model ----------

def ask_model(prompt):
    url = os.environ.get("OMC_MODEL_URL", "http://127.0.0.1:11434/v1").rstrip("/") + "/chat/completions"
    head = {"Content-Type": "application/json"}
    if os.environ.get("OMC_MODEL_KEY"):
        head["Authorization"] = "Bearer " + os.environ["OMC_MODEL_KEY"]
    body = dict(model=os.environ.get("OMC_MODEL", "qwen3"), max_tokens=int(os.environ.get("OMC_MAX_TOKENS", "8192")), temperature=.6, messages=[dict(role="user", content=prompt)])
    with urllib.request.urlopen(urllib.request.Request(url, encode(body), head), timeout=300) as r:
        return json.load(r)["choices"][0]["message"]["content"] or ""


def proof_text(answer):
    blocks = re.findall(r"```(?:lean4?)?\s*\n(.*?)(?:```|\Z)", answer, re.S)
    s = blocks[-1] if blocks else answer
    if re.search(r"^\s*(?:theorem|lemma)\b", s, re.M) and ":= by" in s:
        s = s.split(":= by", 1)[1]
    s = re.sub(r"^\s*by\b[ \t]*\n?", "", s.strip("\n"))
    return textwrap.indent(textwrap.dedent(s).strip("\n"), "  ")


# ---------- attempts: every check is kept, failures are shared so that nobody pays for the same dead end twice ----------

ERROR_LIMIT, SHARE_LIMIT = 600, 50


def notes_file():
    return Path(os.environ.get("OMC_NOTES") or ROOT / ".omc/attempts.jsonl")


def note(task, proof, error):
    """Keep one check on this computer. Nothing leaves it until `share`."""
    path = notes_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as h:
        h.write(json.dumps(dict(task=task["id"], task_digest=task["digest"], proof=proof[:PROOF_LIMIT], error=error and error[:ERROR_LIMIT])) + "\n")


def share(task, key, root=ROOT):
    """Sign this computer's failed attempts at one problem into attempts/<task>/. Accepted proofs stay private until `claim`."""
    path, seen, mine = notes_file(), {p["proof"] for _, p in tried(task, root)}, {}
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        n = json.loads(line)
        if n["task_digest"] == task["digest"] and n["error"] and n["proof"] not in seen:
            mine[n["proof"]] = dict(proof=n["proof"], error=n["error"])
    need(mine, "no new failed attempt at this problem on this computer")
    body = dict(kind="attempts", task=task["id"], task_digest=task["digest"], lean=LEAN_VERSION, attempts=list(mine.values())[-SHARE_LIMIT:])
    packet = sign(body, key)
    out = root / "attempts" / task["id"] / (digest("attempts", body)[:16] + ".json")
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "x", encoding="utf-8") as h:
        h.write(json.dumps(packet, indent=1, ensure_ascii=False) + "\n")
    return out, len(body["attempts"])


def tried(task, root=ROOT):
    """Signed failed attempts others shared for this problem: (signer, attempt). A broken file is skipped, not trusted."""
    out = []
    for path in sorted((root / "attempts" / task["id"]).glob("*.json")):
        try:
            packet = load(path)
            who, b = signer(packet), packet["body"]
            exact(b, "attempts kind lean task task_digest", path.name)
            need(b["kind"] == "attempts" and b["task"] == task["id"] and b["task_digest"] == task["digest"], "attempts for another problem")
            need(isinstance(b["attempts"], list) and 0 < len(b["attempts"]) <= SHARE_LIMIT, "bad attempt list")
            for a in b["attempts"]:
                exact(a, "error proof", "attempt")
                need(isinstance(a["proof"], str) and len(a["proof"]) <= PROOF_LIMIT and isinstance(a["error"], str) and 0 < len(a["error"]) <= ERROR_LIMIT, "bad attempt")
            out += [(who, a) for a in b["attempts"]]
        except (Refused, ValueError, KeyError, TypeError) as why:
            print(f"skipped {path}: {why}", file=sys.stderr)
    return out


def checked(task, proof):
    """check_proof that also keeps the result. A busy computer says nothing about the proof, so it is not kept."""
    try:
        check_proof(task, proof, own=True)
    except TooSlow:
        raise
    except Refused as why:
        note(task, proof, str(why))
        raise
    note(task, proof, None)


def solve(task, attempts, example=""):
    last = "".join(f"Someone else tried this and it failed, do not repeat it:\n```lean\n{a['proof'][:600]}\n```\n{a['error'][:300]}\n"
                   for _, a in tried(task)[-3:])
    for n in range(1, attempts + 1):
        proof = proof_text(ask_model(
            f"Prove this in core Lean {LEAN_VERSION}, without Mathlib.\n{example}```lean\n{task['context']}\n{task['statement']} := by\n```\n{last}"
            "Return only the tactic block, in one lean code block."))
        try:
            checked(task, proof)
            return proof
        except Refused as why:
            print(f"attempt {n}: {str(why).splitlines()[0][:120]}", file=sys.stderr)
            last = f"This attempt failed:\n```lean\n{proof[:1500]}\n```\n{why}\n"
    raise Refused(f"no proof after {attempts} attempts")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    def command(name, text, *args):
        p = sub.add_parser(name, help=text)
        for a in args:
            p.add_argument(a, type=int if a in ("amount", "--attempts") else str, **({"default": 5} if a == "--attempts" else {}))
    command("key", "create your secret ML-DSA-65 key file and show your address", "file")
    command("tasks", "list problems and rewards")
    command("show", "print one problem", "task")
    command("check", "check your proof file with Lean", "task", "proof")
    command("tried", "show failed attempts others shared for one problem", "task")
    command("share", "sign your failed attempts at one problem into attempts/ for a pull request", "task", "key")
    command("solve", "let a model write the proof (OMC_MODEL_URL, OMC_MODEL, OMC_MODEL_KEY)", "task", "proof", "--attempts")
    command("claim", "sign a checked proof; writes a claim file to submit", "task", "proof", "key", "out")
    command("send", "sign a coin transfer; writes a file to submit", "to", "amount", "key", "out")
    command("audit", "re-check every signature, balance and proof from the first block")
    command("balances", "show balances after checking signatures (audit also re-runs proofs)")
    p = sub.add_parser("seal", help="checker only: re-check submitted files and append a block")
    p.add_argument("key")
    p.add_argument("entries", nargs="+")
    a = ap.parse_args(argv)
    try:
        if a.do == "key":
            need(not Path(a.file).exists(), "that file already exists")
            os.umask(0o077)
            openssl("genpkey", "-algorithm", "ML-DSA-65", "-out", a.file)
            return print(address(public_key(a.file)))
        if a.do in ("tasks", "show", "check", "solve", "tried", "share"):
            every = tasks()
            if a.do == "tasks":
                done = Ledger().solved
                for t in every.values():
                    print(f"{t['id']}  {t['reward']:>4}  {'solved' if t['id'] in done else 'open  '}  {t['title']}")
                return
            need(a.task in every, "unknown problem")
            t = every[a.task]
            if a.do == "show":
                print(f"{t['context']}\n{t['statement']} := by")
                if n := len(tried(t)):
                    print(f"-- {n} failed attempts shared so far: python3 omc_open.py tried {t['id']}")
            elif a.do == "tried":
                for who, x in tried(t):
                    print(f"== {who[:16]}… failed (Lean's verdict as reported by the signer)\n{x['proof']}\n-- {x['error'].splitlines()[0][:300]}\n")
            elif a.do == "share":
                out, count = share(t, a.key)
                print(f"wrote {out} ({count} failed attempts). Send it as a pull request; it is public from then on.")
            elif a.do == "check":
                checked(t, Path(a.proof).read_text(encoding="utf-8").rstrip())
                print("accepted")
            else:
                need(not Path(a.proof).exists(), "that file already exists")
                Path(a.proof).write_text(solve(t, a.attempts) + "\n", encoding="utf-8")
                print("accepted")
            return
        if a.do == "seal":
            return print(Ledger().seal([load(e) for e in a.entries], a.key))
        ledger = Ledger(lean=a.do == "audit")
        if a.do == "claim":
            need(a.task in ledger.tasks, "unknown problem")
            t, proof = ledger.tasks[a.task], Path(a.proof).read_text(encoding="utf-8").rstrip()
            check_proof(t, proof, own=True)
            body = dict(kind="proof", chain=ledger.chain, task=a.task, task_digest=t["digest"], proof=proof)
        elif a.do == "send":
            who = address(public_key(a.key))
            body = dict(kind="transfer", chain=ledger.chain, to=a.to, amount=a.amount, nonce=ledger.nonces.get(who, 0) + 1)
        else:
            return print(json.dumps(dict(network=ledger.genesis["network"], coin=ledger.genesis["coin"], height=ledger.height, supply=ledger.supply,
                                         supply_cap=ledger.genesis["supply_cap"], solved=len(ledger.solved), proofs_rechecked=ledger.lean,
                                         balances=ledger.balances), indent=1))
        packet = sign(body, a.key)
        ledger.apply(packet)
        with open(a.out, "x", encoding="utf-8") as h:
            h.write(json.dumps(packet, indent=1) + "\n")
        print("wrote", a.out)
    except (Refused, OSError, ValueError) as why:
        sys.exit(f"refused: {why}")


if __name__ == "__main__":
    main()
