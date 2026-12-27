#!/usr/bin/env python3
"""Pay coins for answers from a model that another participant runs, or offer your own model.

Each question is paid by one signed payment that names the question's hash. Part of every payment is added
to the rewards for public proofs. The provider reads your question, and nobody can verify that the answer
came from the promised model, so pay little per question and send nothing secret.
"""
import argparse, json, re, secrets, sys, threading, time
import os
import tempfile
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import omc_node as n
import omc_open as o
from omc_open import Refused, need, exact, digest

MAX_QUESTION = 16000
MAX_REQUEST_BYTES = 200_000


def save_receipt(path, request):
    """Publish the complete request once, before any bill can be submitted."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        saved = Path(folder) / "request"
        with saved.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(o.encode(request) + b"\n")
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(saved, path)
        except FileExistsError:
            raise Refused("receipt already created; check it before retrying") from None
        parent = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)


class Provider:
    def __init__(self, folder, node, key, price, model, ask=o.ask_model, *, max_calls=None, minutes=None):
        self.me, self.paid = o.address(o.public_key(key)), {}
        self.chain = n.Chain(folder, on_block=lambda _, block: self.notice(block))
        self.node, self.key = node.rstrip("/"), key
        self.price, self.model, self.ask = n.coins(price, self.chain.unit), model, ask
        need(self.chain.bits, "this network has no payments")
        need(max_calls is None or max_calls > 0, "choose a positive call budget")
        need(minutes is None or minutes > 0, "choose a positive time window")
        self.remaining = max_calls
        self.deadline = None if minutes is None else time.monotonic() + 60 * minutes
        self.lock, self.turn, self.answers = threading.Lock(), threading.Lock(), OrderedDict()
        self.offer = o.sign(dict(kind="offer", chain=self.chain.id, model=model, price=self.price), key)

    def notice(self, block):
        for e in block["entries"]:
            b = e["body"]
            if b["kind"] == "payment" and b["to"] == self.me:
                self.paid[digest("payment", e)] = b["amount"]

    def answer(self, request):
        exact(request, "payment question salt", "request")
        q, salt, payment = request["question"], request["salt"], request["payment"]
        need(isinstance(q, str) and 0 < len(q) <= MAX_QUESTION and isinstance(salt, str) and len(salt) <= 200, "bad question")
        memo, b = digest("question", [q, salt]), payment["body"]
        need(b.get("kind") == "payment" and b.get("to") == self.me and b.get("memo") == memo, "payment is for something else")
        need(type(b.get("amount")) is int and b["amount"] >= self.price, "payment is below the price")
        bill = digest("payment", payment)
        with self.lock:
            n.follow(self.chain, self.node, self.notice)
            if bill not in self.paid:
                self.chain.fork().apply(payment, self.chain.height + 1, False)   # do not wait for a payment that cannot succeed
        with self.turn:   # the answer comes first: a model that fails costs the asker nothing
            if memo not in self.answers:
                need(self.deadline is None or time.monotonic() < self.deadline, "provider window ended")
                if self.remaining is not None:
                    need(self.remaining > 0, "provider call budget exhausted")
                    self.remaining -= 1
                answer = self.ask(q)
                need(isinstance(answer, str) and answer.strip(), "model returned no answer")
                reply = o.sign(dict(kind="answer", chain=self.chain.id, memo=memo, model=self.model, answer=answer), self.key)
                need(len(o.encode(reply)) <= n.MAX_BYTES, "signed answer too large to deliver")
                self.answers[memo] = reply
                if len(self.answers) > 1000:
                    self.answers.popitem(last=False)
            answer = self.answers[memo]
        if bill not in self.paid:
            n.fetch(self.node + "/gossip", dict(packets=[payment]))
        for _ in range(120):
            with self.lock:
                n.follow(self.chain, self.node, self.notice)
            if bill in self.paid:
                break
            time.sleep(.5)
        need(self.paid.get(bill, 0) >= self.price, "the payment did not reach a block in time; ask again with the same file")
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
                if self.path != "/ask" or not size.isdigit() or int(size) > MAX_REQUEST_BYTES:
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


def read_offer(chain, provider):
    """Check a provider's signed terms, without sending a question or using a private key."""
    need(chain.bits, "this network has no payments")
    offer = n.fetch(provider.rstrip("/") + "/offer")
    who, b = o.signer(offer), offer["body"]
    exact(b, "chain kind model price", "offer")
    need(b["kind"] == "offer" and b["chain"] == chain.id, "offer is for another network")
    need(type(b["price"]) is int and 0 < b["price"] <= chain.genesis["supply_cap"], "bad price")
    need(isinstance(b["model"], str) and b["model"].strip(), "missing model name")
    share = chain.research_share(b["price"])
    return dict(url=provider, seller=who, model=b["model"], price=b["price"],
                research_share=share, provider_share=b["price"] - share)


def offers(folder, providers):
    chain = n.Chain(folder)
    valid, refused = [], []
    for url in dict.fromkeys(providers):
        try:
            valid.append(read_offer(chain, url))
        except (Refused, OSError, ValueError, KeyError, TypeError) as why:
            refused.append(dict(url=url, reason=str(why)[:300]))
    return dict(network_id=chain.id, unit=chain.unit, coin=chain.genesis["coin"],
                offers=sorted(valid, key=lambda row: row["price"]), refused=refused)


def ask(folder, node, provider, key, question, most, receipt, *, seller=None, model=None):
    """Pay for one question. The receipt is written before paying, so a lost answer can be fetched again."""
    chain, receipt, provider = n.Chain(folder), Path(receipt), provider.rstrip("/")
    b = read_offer(chain, provider)
    who = b["seller"]
    need(seller is None or seller == who, "different provider key")
    need(model is None or model == b["model"], "different offered model")
    if receipt.exists():
        request = o.load(receipt)
        exact(request, "payment question salt", "receipt")
        prior = request["payment"]["body"]
        need(o.signer(request["payment"]) == o.address(o.public_key(key)), "this is not your receipt")
        need(prior["kind"] == "payment" and prior["memo"] == digest("question", [request["question"], request["salt"]]),
             "receipt does not match the question")
        need(prior["to"] == who and prior["chain"] == chain.id, "receipt is for another provider or network")
        need(question is None or question == request["question"], "use a new receipt for a different question")
        need(prior["amount"] <= n.coins(most, chain.unit), "receipt is above your limit")
    else:
        need(question and len(question) <= MAX_QUESTION, "write a question within the size limit")
        need(b["price"] <= n.coins(most, chain.unit), f"price {b['price'] / chain.unit} is above your limit")
        n.follow(chain, node.rstrip("/"))
        me, salt = o.address(o.public_key(key)), secrets.token_hex(32)
        need(chain.balances.get(me, 0) >= b["price"], "not enough coins")
        payment = n.entry(chain, key, kind="payment", to=who, amount=b["price"], nonce=chain.nonces.get(me, 0) + 1, memo=digest("question", [question, salt]))
        request = dict(question=question, salt=salt, payment=payment)
        need(len(o.encode(request)) <= MAX_REQUEST_BYTES, "encoded question too large")
        save_receipt(receipt, request)
    reply = n.fetch(provider + "/ask", request, timeout=400)
    a = reply["body"]
    exact(a, "answer chain kind memo model", "answer")
    need(o.signer(reply) == who and a["memo"] == request["payment"]["body"]["memo"] and a["chain"] == chain.id, "answer is not from this provider")
    need(a["kind"] == "answer" and a["model"] == b["model"], "signed model label differs from offer")
    need(isinstance(a["answer"], str) and a["answer"].strip(), "empty response")
    return a["answer"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    p = sub.add_parser("serve", help="offer the model at OMC_MODEL_URL (OMC_MODEL, OMC_MODEL_KEY) for coins")
    p.add_argument("folder"); p.add_argument("node"); p.add_argument("key"); p.add_argument("--price", default="0.1")
    p.add_argument("--host", default="127.0.0.1"); p.add_argument("--port", type=int, default=9650)
    p.add_argument("--max-calls", type=int, help="limit fresh inference calls this session, including failed calls")
    p.add_argument("--minutes", type=int, help="stop starting new inferences after this many minutes")
    p = sub.add_parser("offers", help="compare signed offers at known URLs without paying")
    p.add_argument("folder"); p.add_argument("providers", nargs="+")
    p = sub.add_parser("ask", help="pay for one question; run again with the same receipt if the answer got lost")
    p.add_argument("folder"); p.add_argument("node"); p.add_argument("provider"); p.add_argument("key"); p.add_argument("receipt")
    p.add_argument("question", nargs="?"); p.add_argument("--most", default="0.1", help="highest price you accept")
    p.add_argument("--seller", help="require this signing address before sending the question")
    p.add_argument("--model", help="require this advertised model name (not proof of execution)")
    a = ap.parse_args(argv)
    try:
        if a.do == "offers":
            result = offers(a.folder, a.providers)
            print(json.dumps(result, indent=2))
            if not result["offers"]:
                sys.exit(1)
            return
        if a.do == "ask":
            return print(ask(a.folder, a.node, a.provider, a.key, a.question, a.most, a.receipt,
                             seller=a.seller, model=a.model))
        provider = Provider(a.folder, a.node, a.key, a.price, os.environ.get("OMC_MODEL", "qwen3"),
                            max_calls=a.max_calls, minutes=a.minutes)
        provider.server(a.host, a.port).serve_forever()
    except KeyboardInterrupt:
        pass
    except n.urllib.error.HTTPError as why:
        sys.exit(f"refused: {why.read(500).decode(errors='replace')}")
    except (Refused, OSError, ValueError, KeyError, TypeError) as why:
        sys.exit(f"refused: {why}")


if __name__ == "__main__":
    main()
