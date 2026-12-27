#!/usr/bin/env python3
"""Train a small Lean next-token model from proofs rechecked by this machine.

No model service, external dataset, or payment is required. Scores are for
single-token suggestions on later proofs, not whole-problem success.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

from omc_commons import Commons
from omc_open import Refused, encode, load, need

VERSION = "lean-ngrams-1"


def tokens(text):
    return re.findall(r"\w+|[^\w\s]", text)


def context(prefix, order):
    return " ".join(prefix[-order:]) if order else ""


def fit(proofs):
    counts = defaultdict(Counter)
    for row in proofs:
        words = tokens(row["proof"])
        for i, word in enumerate(words):
            for order in range(min(2, i) + 1):
                counts[context(words[max(0, i-2):i], order)][word] += 1
    need(counts, "no training tokens")
    return {key: dict(sorted(hist.items(), key=lambda x: (-x[1], x[0]))) for key, hist in counts.items()}


def choose(counts, prefix, order):
    for n in range(min(order, len(prefix)), -1, -1):
        hist = counts.get(context(prefix, n))
        if hist:
            return min(hist, key=lambda word: (-hist[word], word))
    raise Refused("no model counts")


def evaluate(counts, rows):
    hits, total, scores = [0, 0, 0], 0, []
    for row in rows:
        words = tokens(row["proof"])
        points = [sum(choose(counts, words[max(0, i-2):i], k) == token
                      for i, token in enumerate(words)) for k in range(3)]
        scores.append(dict(task=row["task"], tokens=len(words), hits=points))
        hits = [a+b for a, b in zip(hits, points)]
        total += len(words)
    need(total > 0, "no evaluation tokens")
    return dict(tokens=total, most_common=hits[0], one_previous=hits[1], two_previous=hits[2],
                by_task=scores, decision="RECOMMEND" if hits[2] > max(hits[:2]) else "HOLD")


def train(book):
    # Dict order is ledger order, including the order within each block.
    rows = list(book.proofs.values())
    need(len(rows) >= 3, "need at least three verified proofs")
    split = 2 * len(rows) // 3
    training, held = rows[:split], rows[split:]
    counts = fit(training)
    summary = evaluate(counts, held)
    model = dict(version=VERSION, network=book.chain.id, head=book.chain.head, height=book.chain.height,
                 training=[(r["task"], r["task_digest"]) for r in training], evaluation=summary,
                 counts=counts)
    return model


def verify(book, model):
    """Rebuild from a separately checked checkpoint. A file's own recommendation is not evidence."""
    need(isinstance(model, dict) and model.get("version") == VERSION, "different model version")
    need((model.get("network"), model.get("height"), model.get("head")) ==
         (book.chain.id, book.chain.height, book.chain.head), "different ledger checkpoint")
    expected = train(book)
    need(encode(model) == encode(expected), "model counts, training provenance or holdout result differ")
    return dict(verified=True, height=expected["height"], head=expected["head"],
                decision=expected["evaluation"]["decision"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    t = sub.add_parser("train", help="recheck the full ledger, train on the first two thirds and score the rest")
    t.add_argument("folder")
    t.add_argument("out", help="new private model file")
    t.add_argument("--node", help="also read newer blocks from a peer")
    v = sub.add_parser("verify", help="recompute a saved model and holdout from an exact local ledger checkpoint")
    v.add_argument("folder")
    v.add_argument("model")
    s = sub.add_parser("suggest", help="suggest a token for a Lean prefix on stdin, without executing it")
    s.add_argument("model")
    args = p.parse_args()
    try:
        if args.action == "train":
            model = train(Commons(args.folder, node=args.node))
            with Path(args.out).open("x", encoding="utf-8") as f:
                json.dump(model, f, ensure_ascii=False)
            print(json.dumps({k:v for k,v in model.items() if k != "counts"}, indent=2))
        elif args.action == "verify":
            print(json.dumps(verify(Commons(args.folder), load(args.model))))
        else:
            model = load(args.model)
            need(model["version"] == VERSION, "different tokenizer")
            need(model["evaluation"]["decision"] == "RECOMMEND", "holdout did not beat both baselines")
            prefix = sys.stdin.read(20001)
            need(len(prefix) <= 20000, "prefix too long")
            print(json.dumps(dict(suggestion=choose(model["counts"], tokens(prefix), 2),
                                  source_head=model["head"]), ensure_ascii=False))
    except (Refused, OSError, ValueError, KeyError, TypeError) as why:
        sys.exit(f"refused: {why}")


if __name__ == "__main__":
    main()
