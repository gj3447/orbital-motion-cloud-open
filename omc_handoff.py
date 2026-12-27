"""Local preflight for a validator handoff. Does not vote or change consensus.

Operator and machine groups are declarations made by participants. Signatures
bind readiness to a specific plan. They do not establish independent ownership.
"""
import json
import re
from collections import Counter
from pathlib import Path

import omc_open as o
from omc_open import need


def checkpoint(chain):
    return dict(network=chain.id, height=chain.height, head=chain.head, council=chain.council + 1,
                lean=o.LEAN_VERSION, tasks=o.digest("task-set", {i: t["digest"] for i, t in chain.tasks.items()}))


def draft(chain):
    return dict(checkpoint=checkpoint(chain),
                seats=[dict(address=a, operator=None, machine=None) for a in chain.validators])


def write_new(path, body):
    with Path(path).open("x", encoding="utf-8") as stream:
        print(json.dumps(body, indent=2), file=stream)


def dependency(seats, field, quorum):
    groups = Counter(seat[field] for seat in seats)
    if None in groups:
        return dict(known=False, unassigned=groups[None])
    largest = max(groups.values())
    remaining = len(seats) - largest
    return dict(known=True, groups=len(groups), largest=largest, remaining=remaining,
                can_finalize_alone=largest >= quorum, can_halt_alone=remaining < quorum)


def transition(chain, validators, plan_id):
    """No private group labels in the on-chain statement."""
    return dict(chain=chain.id, council=chain.council + 1, plan=plan_id,
                previous=chain.head, roster=o.digest("roster", validators))


class Plan:
    """The device and operator labels stay off the public ledger."""

    def __init__(self, chain, plan):
        need(chain.lean and chain.bits, "use a fully rechecked P2P ledger")
        o.exact(plan, "checkpoint seats", "handoff plan")
        need(o.encode(plan["checkpoint"]) == o.encode(checkpoint(chain)),
             "different ledger, checkpoint, council, Lean or tasks: refresh the plan")
        seats = plan["seats"]
        need(isinstance(seats, list) and 0 < len(seats) <= 100, "bad seat list")
        for seat in seats:
            o.exact(seat, "address operator machine", "seat")
            for group in ("operator", "machine"):
                label = seat[group]
                need(label is None or (isinstance(label, str) and re.fullmatch("[a-z][a-z0-9-]{0,31}", label)),
                     "use short anonymous lowercase labels, or null if unknown")
        self.addresses = [s["address"] for s in seats]
        proposal = chain.fork()
        proposal.appoint(self.addresses)  # reuses the ledger's uniqueness, size and quorum rules
        self.quorum = proposal.quorum
        self.groups = {field: dependency(seats, field, self.quorum) for field in ("operator", "machine")}
        self.body = dict(kind="handoff-ready", chain=chain.id, plan=o.digest("handoff-plan", plan))
        if chain.board:
            self.body.update(transition(chain, self.addresses, self.body["plan"]))
        self.checkpoint = plan["checkpoint"]

    def risks(self):
        for field, group in self.groups.items():
            if not group["known"]:
                yield field + "_unknown"
            elif group["can_finalize_alone"] or group["can_halt_alone"]:
                yield field + "_concentration"

    def ready(self, key):
        need(not list(self.risks()), "resolve unknown or concentrated groups first")
        need(o.address(o.public_key(key)) in self.addresses, "not a proposed validator")
        o.self_test()   # even a checkpoint without proofs must be usable locally
        return o.sign(self.body, key)

    def check(self, packets):
        signed = set()
        for packet in packets:
            who = o.signer(packet)
            need(who in self.addresses and packet["body"] == self.body, "readiness does not match proposed seats and plan")
            need(who not in signed, "duplicate readiness signature")
            signed.add(who)
        missing = [address for address in self.addresses if address not in signed]
        holds = list(self.risks())
        if missing:
            holds.append("missing_readiness")
        return dict(checkpoint=self.checkpoint, plan=self.body["plan"], seats=len(self.addresses),
                    quorum=self.quorum, declared_groups=self.groups, independent_ownership_verified=False,
                    missing=missing, holds=holds, status="HOLD" if holds else "PREFLIGHT_OK")

    def checked_addresses(self, packets):
        report = self.check(packets)
        need(not report["holds"], "handoff on hold: " + ", ".join(report["holds"]))
        return self.addresses
