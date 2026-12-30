# SPDX-License-Identifier: Apache-2.0
"""Run the Rattle theorem and typing checkers on the actual Connect policy."""
import argparse
from hashlib import sha256
import re
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
CONTRACTS = {
    "startup": """cond (eqb records 1 && eqb session 1)
        (cond (eqb client 1 && (eqb clean 1 || leb 10000 elapsed_ms)) 1 0) 2""",
    "ready": "cond (eqb matches 1 && eqb executable 1 && eqb probed 1 && eqb cancelled 0) 1 0",
    "automatic": "cond (eqb enabled 1 && eqb installed 1 && eqb checking 0) 1 0",
    "cache": "cond (eqb matches 0) 1 (cond (eqb executable 0) 2 3)",
    "recover": """cond (eqb primary 0 && eqb backup 0) 0
        (cond (ltb primary backup || (eqb primary backup && ltb primary_seq backup_seq)) 2 1)""",
    "retain": """cond (ltb 0 confirmed && not (eqb confirmed failed) && ltb confirmed incoming) 1
        (cond (ltb 0 previous && not (eqb previous failed) && ltb previous incoming) 2 0)""",
    "outcome": """cond (eqb which 0 || ltb 4 which) 0
        (cond (eqb success 0) (cond (eqb which 1) 2 3) (cond (eqb healthy 1) 0 1))""",
    "offer": """cond (ltb offered running || ltb offered high || (eqb offered high && eqb same_bytes 0)) 0
        (cond (eqb offered running) 1 (cond (eqb offered failed) 4 (cond (ltb bucket rollout) 3 2)))""",
    "mirror": """cond (eqb a 0 && eqb b 0) 0
        (cond (eqb a b && eqb seq_a seq_b && eqb equal 0)
            (cond (ltb score_b score_a) 1 (cond (ltb score_a score_b) 2 3))
            (cond (ltb a b || (eqb a b && ltb seq_a seq_b)) 2 1))""",
}


def priority():
    # The first eligible occurrence of a version wins. Even a skipped earlier
    # occurrence prevents a second attempt under another slot name.
    slots = ["current", "healthy", "previous", "spare"]
    result = "0"
    for i, slot in reversed(list(enumerate(slots))):
        criteria = [f"ltb base {slot}"]
        for excluded in [*slots[:i], "failed", "other"]:
            criteria.append(f"not (eqb {slot} {excluded})")
        criteria.append(f"eqb (bit_and tried {1 << i}) 0")
        result = f"cond ({' && '.join(criteria)}) {i+1} ({result})"
    return result


CONTRACTS["launcher"] = priority()


def annotated(source):
    for name, expression in CONTRACTS.items():
        token = f"pub fn {name}("
        if source.count(token) != 1:
            raise ValueError("missing unique function " + name)
        start = source.index(token)
        brace = source.index("{", start)
        source = (source[:start] + "#[total]\n" + source[start:brace] +
                  "\n    ensures { result ≡ " + " ".join(expression.split()) + " }\n" + source[brace:])
    return source


def pin(path, digest):
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("source mismatch: " + path.name)


def logic(tc, work):
    """Resolve the 0.2.0 Linux logic sources without Bazel or external build scripts."""
    base = tc / "rattle"
    lock = base / "logic/linux/table/model.lock"
    pin(lock, "8355007da3391f25fcb1304b4375c86995ac0b845b177b56534f51c041fee431")
    # Reproduce the toolchain's logic/linux/table/call_table.bzl namespace.
    table = work / "table"
    modules = {}
    for line in lock.read_text().splitlines():
        expected, relative = line.split()
        raw = (tc / "x86-model" / relative).read_bytes()
        if raw.startswith(b"-- Copyright "):
            raw = re.sub(rb"^(?:--[^\n]*\n)*?-- (?:SPDX-License-Identifier: |Modified by )[^\n]*\n", b"", raw)
        if sha256(raw).hexdigest() != expected:
            raise ValueError("model changed: " + relative)
        path = table.joinpath(*Path(relative).parts[3:])
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(re.sub(rb"\bX86(?:User)?\.(?=[A-Z])", b"RattleCallTable.", raw))
        folder = table
        for child in path.relative_to(table).with_suffix("").parts:
            modules.setdefault(folder, {})[child] = f"pub mod {child}\n"
            folder /= child
    for folder, children in modules.items():
        if not folder.with_suffix(".antt").is_file():
            (folder / "Lib.antt").write_text("".join(children.values()))

    # Read the declared order. Pin the complete hash manifest including all
    # module names, so a partial parse cannot silently remove a dependency.
    config = (base / "bazel/BUILD.bazel").read_text().partition('name = "linux_logic"')[0]
    aliases = {"std": "lib", "reals": "lib/reals", "native": "lib/native", "text": "lib/native-text",
               "collections": "port/collections", "seplogic": "port/seplogic"}
    manifest = work / "hashes"
    options = ["--logic-hashes", str(manifest)]
    with manifest.open("x") as listing:
        for label, name in re.findall(r'"//(antt:\w+|logic/[a-z_/]+)": "(\w+)"', config):
            if name == "RattleCallTable":
                root = table
            elif label.startswith("antt:"):
                root = base / "antt" / aliases[label[5:]] / "src"
            else:
                root = base / label / "src"
            paths = sorted(p.relative_to(root).as_posix() for p in root.rglob("*.antt"))
            data = b"".join((root / p).read_bytes() + b"\0" for p in paths)
            digest = sha256(len(data).to_bytes(8, "little") + data).hexdigest()
            print(name, digest, *paths, file=listing)
            options.extend(["--logic", f"{name}={root}"])
    pin(manifest, "594b7a278027d0b69d339ed250c1ccbd0c09dc88aaf6ab6019e3d89fc8e5963f")
    return options


# Each independent mutation includes a concrete input and the two different
# answers we expect from the original and the mutant, respectively.
CONTROLS = {
    "ready": ("probed == 1", "probed == 0", "1,1,1,0", 1, 0),
    "cache": ("executable == 0", "executable == 1", "1,0", 2, 3),
    "automatic": ("checking == 0", "checking == 1", "1,1,0", 1, 0),
    "offer": ("offered < high", "offered <= high", "1,2,2,1,0,0,100", 3, 0),
    "retain": ("confirmed != failed", "confirmed == failed", "2,1,3,4", 1, 2),
    "recover": ("backup_seq > primary_seq", "backup_seq >= primary_seq", "2,5,2,5", 1, 2),
    "launcher": ("tried & 8", "tried & 4", "1,0,0,0,2,0,0,8", 0, 4),
    "startup": ("elapsed_ms >= 10000", "elapsed_ms > 10000", "1,1,1,10000,0", 1, 0),
    "mirror": ("score_a > score_b", "score_a >= score_b", "1,2,3,1,2,3,0", 3, 1),
    "outcome": ("which > 4", "which > 3", "4,1,0", 1, 0),
}


def mutants(source, contracts):
    # These functions still call the unchanged originals, e.g. bad_mirror
    # calls recover. A changed contract would defeat the negative control.
    prefix = "#[total]\n" if contracts else ""
    test = source
    for name, (old, new, _, _, _) in CONTROLS.items():
        start = source.index(prefix + "pub fn " + name + "(")
        end = source.index("\n}", start) + 2
        function = source[start:end]
        if function.count(old) != 1:
            raise ValueError("missing mutation site " + name)
        changed = function.replace(old, new).replace("pub fn " + name, "pub fn bad_" + name)
        test += "\n" + changed + "\n"
    return test


def witnesses(compiler, work, source):
    # This is an ordinary execution check, separate from the kernel run.
    if CONTROLS.keys() != CONTRACTS.keys():
        raise ValueError("missing negative control")
    cases = mutants(source, False) + "\nfn main() {\n"
    expected = []
    for name, (_, _, args, good, bad) in CONTROLS.items():
        if good == bad:
            raise ValueError("non-distinguishing input")
        cases += f'    println!("{{}} {{}}", {name}({args}), bad_{name}({args}));\n'
        expected.append(f"{good} {bad}")
    (work / "cases.rt").write_text(cases + "}\n")
    (work / "library").symlink_to(compiler.parents[1] / "library", target_is_directory=True)
    cmd = [compiler, "build", "--unproved", "-O3", "--threads", "1", "--crate-name", "program",
           "--output", "cases", "--library-crates", "core,os,access,heap,global,alloc,std",
           "core=library/core/src/lib.rt", "os=library/os/src/lib.rt,core",
           "access=library/access/src/lib.rt,core,os", "heap=library/heap/src/lib.rt,core,access,os",
           "global=library/global/src/lib.rt,core", "alloc=library/alloc/src/lib.rt,core,global",
           "std=library/std/src/lib.rt,core,access,alloc,global,heap,os", "program=cases.rt,core,std"]
    subprocess.run(cmd, cwd=work, check=True, timeout=300)
    actual = subprocess.check_output([work / "cases"], cwd=work, timeout=10, text=True).splitlines()
    if actual != expected:
        raise ValueError("execution witnesses differ: " + repr(actual))
    print("original / changed", dict(zip(CONTROLS, actual)), flush=True)


def rejected(diagnostics):
    errors = re.split(r"^error: ", diagnostics, flags=re.MULTILINE)[1:]
    if len(errors) != len(CONTROLS):
        raise RuntimeError("wrong number of proof failures")
    for name in CONTROLS:
        title = f"`bad_{name}` has goals that its tactic doesn't prove"
        # The fallback goal alone is inconclusive: only the original has
        # a manual fallback lemma. Require the changed fourth return itself.
        marker = "goal returns-then-tried-eq0-4," if name == "launcher" else "goal does not follow"
        if not any(err.startswith(title) and marker in err for err in errors):
            raise RuntimeError("missing negative control: " + name)


def check(tc, work):
    compiler = tc / "rattle/build/rattle"
    pin(compiler, "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0")
    options = logic(tc, work)
    source = (HERE.parent / "policy.rt").read_bytes()
    print("policy", sha256(source).hexdigest(), flush=True)
    (work / "policy.rt").write_text(annotated(source.decode()))

    def run(step, out, *args, reject=None):
        print(step, out, flush=True)
        cmd = [compiler, step, "--crate-name", "connect_policy", "--threads", "4",
               *options, "--output", out, *args]
        result = subprocess.run(cmd, cwd=work, timeout=600, text=True, capture_output=bool(reject))
        if reject:
            if result.returncode <= 0 or (work / out).exists():
                raise RuntimeError("mutants accepted or checker failed: " + result.stderr[-600:])
            rejected(result.stderr)
            return
        if result.returncode or not (work / out).exists():
            raise RuntimeError(step + " failed")

    witnesses(compiler, work, source.decode())
    run("logic", "checked")
    options.extend(["--checked-logic", "checked"])
    proof = ["--untracked", "--antt", "Lib.antt=" + str(HERE / "Lib.antt")]
    run("theorem", "policy.theorem", *proof, "policy.rt")
    run("typing", "policy.typing", "policy.theorem")
    (work / "bad.rt").write_text(mutants(annotated(source.decode()), True))
    run("theorem", "bad.theorem", *proof, "bad.rt", reject=True)
    print("PASS: theorem + typing + negative controls")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("toolchain", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        check(args.toolchain.resolve(), Path(folder))
