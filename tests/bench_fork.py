"""Compare the old whole-board copy to the current fork on a verified community ledger.

    python3 tests/bench_fork.py .omc/demo

Warm fork timings exclude Lean, disk and signature checks. Cold audit uses
a separate process for each pass. This benchmark does not alter a ledger.
"""
import copy
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import omc_node as n


def reference(c):
    # Same mutable inputs as Chain.fork. Also isolate the validator list.
    trial = copy.copy(c)
    trial.validators = c.validators.copy()
    trial.board = copy.deepcopy(c.board)
    trial.balances, trial.nonces = dict(c.balances), dict(c.nonces)
    trial.solved, trial.seals = dict(c.solved), dict(c.seals)
    return trial


def measure(c, fn, repetitions):
    trial = fn(c)
    if (vars(trial.board), trial.summary()) != (vars(c.board), c.summary()):
        raise ValueError("fork state mismatch")
    start = time.process_time_ns()
    for _ in range(repetitions):
        fn(c)
    return (time.process_time_ns() - start) / 1000 / repetitions


def cold(folder, method):
    start = time.monotonic()
    result = subprocess.check_output([sys.executable, "-B", __file__, folder, method], timeout=45)
    return time.monotonic() - start, json.loads(result)


def main(folder):
    c = n.Chain(folder, lean=True)
    if not c.board or not c.board.calls or not c.board.members:
        raise ValueError("need a populated community-v1 ledger")
    samples = {k: dict(fork_us=[], audit_seconds=[]) for k in ("reference", "current")}
    methods = dict(reference=reference, current=n.Chain.fork)
    for i in range(5):
        for name in (list(samples) if i % 2 == 0 else list(reversed(samples))):
            timing = measure(c, methods[name], 1000)
            seconds, actual = cold(folder, name)
            if actual != dict(summary=c.summary(), board=vars(c.board)):
                raise ValueError("replay state mismatch")
            samples[name]["fork_us"].append(timing)
            samples[name]["audit_seconds"].append(seconds)
    medians = {k: {label: statistics.median(v) for label, v in obj.items()} for k, obj in samples.items()}
    print(json.dumps(dict(height=c.height, head=c.head, samples=samples, medians=medians), indent=2))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        main(sys.argv[1])
    elif len(sys.argv) == 3 and sys.argv[2] in ("reference", "current"):
        if sys.argv[2] == "reference":
            n.Chain.fork = reference
        chain = n.Chain(sys.argv[1], lean=True)
        print(json.dumps(dict(summary=chain.summary(), board=vars(chain.board))))
    else:
        sys.exit("usage: python3 tests/bench_fork.py FOLDER")
