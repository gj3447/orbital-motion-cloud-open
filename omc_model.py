#!/usr/bin/env python3
"""Pay coins for answers from a model that another participant runs, or offer your own model.

Each question is paid by one signed payment that names the question's hash. Part of every payment is added
to the rewards for public proofs. The provider reads your question, and nobody can verify that the answer
came from the promised model, so pay little per question and send nothing secret.
"""
import argparse, json, re, secrets, sys, threading, time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import omc_node as n
import omc_open as o
from omc_open import Refused, need, exact, digest

MAX_QUESTION = 16000


class Provider:
    def __init__(self, folder, node, key, price, model, ask=o.ask_model):
        self.chain, self.node, self.key = n.Chain(folder), node.rstrip("/"), key
        self.me, self.price, self.model, self.ask = o.address(o.public_key(key)), n.coins(price, self.chain.unit), model, ask
        need(self.chain.bits, "this network has no payments")
        self.lock, self.turn, self.paid, self.answers = threading.Lock(), threading.Lock(), {}, OrderedDict()
        self.offer = o.sign(dict(kind="offer", chain=self.chain.id, model=model, price=self.price), key)

    def notice(self, block):
        for e in block["entries"]:
            b = e["body"]
            if b["kind"] == "payment" and b["to"] == self.me:
                self.paid[b["memo"]] = b["amount"]

    def answer(self, request):
        exact(request, "payment question salt", "request")
        q, salt, payment = request["question"], request["salt"], request["payment"]
        need(isinstance(q, str) and 0 < len(q) <= MAX_QUESTION and isinstance(salt, str) and len(salt) <= 200, "bad question")
        memo, b = digest("question", [q, salt]), payment["body"]
        need(b.get("kind") == "payment" and b.get("to") == self.me and b.get("memo") == memo, "payment is for something else")
        need(type(b.get("amount")) is int and b["amount"] >= self.price, "payment is below the price")
        with self.lock:
            n.follow(self.chain, self.node, self.notice)
            if memo not in self.paid:
                self.chain.fork().apply(payment, self.chain.height + 1, False)   # do not wait for a payment that cannot succeed
        with self.turn:   # the answer comes first: a model that fails costs the asker nothing
            if memo not in self.answers:
                self.answers[memo] = o.sign(dict(kind="answer", chain=self.chain.id, memo=memo, model=self.model, answer=self.ask(q)), self.key)
                if len(self.answers) > 1000:
                    self.answers.popitem(last=False)
            answer = self.answers[memo]
        if memo not in self.paid:
            n.fetch(self.node + "/gossip", dict(packets=[payment]))
        for _ in range(120):
            with self.lock:
                n.follow(self.chain, self.node, self.notice)
            if memo in self.paid:
                break
            time.sleep(.5)
        need(self.paid.get(memo, 0) >= self.price, "the payment did not reach a block in time; ask again with the same file")
        return answer

    def server(self, host, port):
        provider, room = self, threading.Semaphore(16)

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
                self.reply(200, provider.offer) if self.path == "/offer" else self.reply(404, dict(error="not found"))

            def do_POST(self):
                size = self.headers.get("Content-Length", "")
                if self.path != "/ask" or not size.isdigit() or int(size) > 200_000:
                    return self.reply(400, dict(error="bad request"))
                if not room.acquire(blocking=False):
                    return self.reply(503, dict(error="busy, ask again with the same file"))
                try:
                    self.reply(200, provider.answer(json.loads(self.rfile.read(int(size)))))
                except Refused as why:
                    self.reply(402, dict(error=str(why)[:300]))
                except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
                    self.reply(502, dict(error="no answer now; ask again with the same file"))
                finally:
                    room.release()

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer((host, port), Handler)
        server.daemon_threads = True
        return server


def ask(folder, node, provider, key, question, most, receipt):
    """Pay for one question. The receipt is written before paying, so a lost answer can be fetched again."""
    chain, receipt, provider = n.Chain(folder), Path(receipt), provider.rstrip("/")
    offer = n.fetch(provider + "/offer")
    who, b = o.signer(offer), offer["body"]
    exact(b, "chain kind model price", "offer")
    need(b["kind"] == "offer" and b["chain"] == chain.id and type(b["price"]) is int, "offer is for another network")
    if receipt.exists():
        request = o.load(receipt)
        need(request["payment"]["body"]["to"] == who, "this receipt belongs to another provider")
    else:
        need(question, "write a question")
        need(b["price"] <= n.coins(most, chain.unit), f"price {b['price'] / chain.unit} is above your limit")
        n.follow(chain, node.rstrip("/"))
        me, salt = o.address(o.public_key(key)), secrets.token_hex(32)
        need(chain.balances.get(me, 0) >= b["price"], "not enough coins")
        payment = n.entry(chain, key, kind="payment", to=who, amount=b["price"], nonce=chain.nonces.get(me, 0) + 1, memo=digest("question", [question, salt]))
        request = dict(question=question, salt=salt, payment=payment)
        n.write(receipt, request)
    reply = n.fetch(provider + "/ask", request, timeout=400)
    a = reply["body"]
    need(o.signer(reply) == who and a["memo"] == request["payment"]["body"]["memo"] and a["chain"] == chain.id, "answer is not from this provider")
    return a["answer"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    p = sub.add_parser("serve", help="offer the model at OMC_MODEL_URL (OMC_MODEL, OMC_MODEL_KEY) for coins")
    p.add_argument("folder"); p.add_argument("node"); p.add_argument("key"); p.add_argument("--price", default="0.1")
    p.add_argument("--host", default="127.0.0.1"); p.add_argument("--port", type=int, default=9650)
    p = sub.add_parser("ask", help="pay for one question; run again with the same receipt if the answer got lost")
    p.add_argument("folder"); p.add_argument("node"); p.add_argument("provider"); p.add_argument("key"); p.add_argument("receipt")
    p.add_argument("question", nargs="?"); p.add_argument("--most", default="0.1", help="highest price you accept")
    a = ap.parse_args(argv)
    try:
        if a.do == "ask":
            return print(ask(a.folder, a.node, a.provider, a.key, a.question, a.most, a.receipt))
        import os
        Provider(a.folder, a.node, a.key, a.price, os.environ.get("OMC_MODEL", "qwen3")).server(a.host, a.port).serve_forever()
    except KeyboardInterrupt:
        pass
    except n.urllib.error.HTTPError as why:
        sys.exit(f"refused: {why.read(500).decode(errors='replace')}")
    except (Refused, OSError, ValueError, KeyError, TypeError) as why:
        sys.exit(f"refused: {why}")


if __name__ == "__main__":
    main()
