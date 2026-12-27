#!/usr/bin/env python3
"""Train a small Lean next-token model from proofs rechecked by this machine.

No model service, external dataset, or payment is required. Scores are for
single-token suggestions on later proofs, not whole-problem success.
"""
import argparse
import omc_rules as rules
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
    # Integer rank is Unicode lexical order. Zero separates proofs and never names a token.
    runs = [tokens(row["proof"]) for row in proofs]
    vocab = [""] + sorted({word for words in runs for word in words})
    need(len(vocab) > 1, "no training tokens")
    ids = {word:i for i, word in enumerate(vocab)}
    packed = rules.run("fit", *(ids[word] for run in runs for word in [*run, ""]))
    counts = {}
    for i in range(0, len(packed), 4):
        a, b, token, freq = packed[i:i+4]
        key = " ".join(vocab[n] for n in (a,b) if n)
        counts.setdefault(key, {})[vocab[token]] = freq
    return {key:dict(sorted(hist.items(), key=lambda pair: (-pair[1], pair[0])))
            for key, hist in counts.items()}


def pack(counts, extra):
    vocab = [""] + sorted(set(extra) | {token for key, hist in counts.items()
                                        for token in [*key.split(), *hist]})
    ids = {word:i for i, word in enumerate(vocab)}
    encoded = []
    for key, hist in counts.items():
        a, b = ([0, 0] + [ids[v] for v in key.split()])[-2:]
        for token, freq in hist.items():
            encoded.extend((a, b, ids[token], freq))
    return vocab, ids, [len(encoded)//4, *encoded]


def choose(counts, prefix, order):
    need("" in counts and counts[""], "no model counts")
    tail = prefix[-min(2, order):] if order else []
    vocab, ids, model = pack(counts, tail)
    a, b = ([0, 0] + [ids[v] for v in tail])[-2:]
    token, = rules.run("pick", *model, a, b)
    return vocab[token]


def evaluate(counts, rows):
    rows = list(rows)
    runs = [tokens(row["proof"]) for row in rows]
    total = sum(map(len, runs))
    need(total > 0, "no evaluation tokens")
    _, ids, model = pack(counts, (word for row in runs for word in row))
    result = rules.run("score", *model, *(ids[v] for run in runs for v in [*run, ""]))
    need(len(result) == 3 * len(rows) + 4, "incomplete rule evaluation")
    scores = [dict(task=row["task"], tokens=len(runs[i]), hits=list(result[i*3:i*3+3]))
              for i,row in enumerate(rows)]
    first, one, two, recommend = result[-4:]
    return dict(tokens=total, most_common=first, one_previous=one, two_previous=two,
                by_task=scores, decision="RECOMMEND" if recommend else "HOLD")


def train(book):
    # Dict order is ledger order, including the order within each block.
    rows = list(book.proofs.values())
    need(len(rows) >= 3, "need at least three verified proofs")
    split, = rules.run("split", len(rows))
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
