"""Narrow stdio bridge to the local Rattle rules. Only unsigned integer facts enter."""
import atexit
import functools
import os
from pathlib import Path
import select
import subprocess
import threading

BINARY = Path(__file__).resolve().parent / ".omc/bin/omc-rules"
_process = None
_lock = threading.Lock()


def _close():
    global _process
    p, _process = _process, None
    if p is not None:
        p.stdin.close()
        p.stdout.close()
        try:
            p.wait(timeout=1)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


atexit.register(_close)


def _exchange(payload):
    global _process
    # Large, infrequent model jobs use communicate with a deadline on both streams.
    if len(payload) > 4096 or payload.startswith((b"fit ", b"score ")):
        return subprocess.run([BINARY], input=payload, capture_output=True, timeout=30, check=True).stdout
    with _lock:
        if _process is None:
            _process = subprocess.Popen([BINARY], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        try:
            if _process.stdin.write(payload) != len(payload) or not select.select([_process.stdout], [], [], 10)[0]:
                raise OSError("incomplete rules request")
            out = _process.stdout.readline(65536)
            if not out.endswith(b"\n"):
                raise OSError("incomplete rules response")
            return out
        except OSError:
            _close()
            raise


def run(name, *args):
    if any(type(n) is not int or not 0 <= n < 2**64 for n in args):
        raise ValueError("invalid unsigned rule argument")
    payload = (" ".join([name, *map(str, args)]) + "\n").encode("ascii")
    try:
        out = _exchange(payload)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("rules unavailable: run bash native/build.sh before starting a node") from exc
    if out == b"invalid\n":
        raise ValueError("invalid or overflowing " + name + " transition")
    return tuple(map(int, out.split()))


@functools.lru_cache(maxsize=2048, typed=True)
def vote(name, *args):
    """Only public, bounded, deterministic consensus inputs are cached."""
    return run(name, *args)


def payment(sender, recipient, pool, amount, previous, nonce, rate, need):
    need(type(amount) is int and 0 < amount <= sender, "not enough coins")
    need(type(nonce) is int and 0 <= nonce < 2**64, "wrong nonce")
    result = run("pay", sender, recipient, pool, amount, previous, nonce, rate)
    need(result[0] != 0, "not enough coins")
    need(result[0] == 1, "wrong nonce")
    return result[1:]
