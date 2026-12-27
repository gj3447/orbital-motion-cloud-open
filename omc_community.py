"""Opt-in rules for new community-v1 test networks. No changes to open-1.

Only the locally reviewed task catalogue supplies Lean source. A proposal binds
the exact task, public rationale, price, deadline and review round by digest.
"""
import omc_open as o
import omc_rules as rules
from omc_open import need, exact, digest

RULES = "community-v1"
ACTIONS = ("nominate", "review", "appeal", "join", "leave")
WINDOW = 10_000


def check_note(text):
    need(isinstance(text, str) and 0 < len(text.strip()) <= len(text) <= 400
         and text.isprintable(), "a short public reason is required")


def problem(task):
    # Detect exact copies under a new catalogue ID, title, theorem name or price.
    return digest("problem", [task["context"], task["statement"].removeprefix("theorem " + task["name"])])


class Community:
    def __init__(self):
        self.calls = {}
        self.members = {}
        self.approved = 0

    def fork(self):
        """Private mutable rows for a trial block. Leaves are strings, integers and flags."""
        def ballot(record):
            return dict(record, votes={key: vote.copy() for key, vote in record["votes"].items()})

        trial = Community()
        trial.approved = self.approved
        trial.members = {key: member.copy() for key, member in self.members.items()}
        for task, proposal in self.calls.items():
            row = ballot(proposal)
            if proposal["appeal"]:
                row["appeal"] = ballot(proposal["appeal"])
            trial.calls[task] = row
        return trial

    def totals(self, c):
        active = [p for p in self.calls.values() if p["status"] == "OPEN"]
        held = sum(p["pool"] for p in active)
        issued = sum(p["mint"] for p in active)
        need(held <= c.commons and c.supply + issued <= c.genesis["supply_cap"], "reward budget overcommitted")
        free, room = rules.run("reserve", c.commons, held, c.genesis["supply_cap"], c.supply + issued)
        return dict(pool_reserved=held, pool_available=free, mint_reserved=issued, mint_available=room)

    def advance(self, height):
        for p in self.calls.values():
            if p["status"] not in ("SOLVED", "EXPIRED") and height > p["until"]:
                p["status"] = "EXPIRED"

    def rotate(self):
        # Ballots from different councils must not be combined.
        for p in self.calls.values():
            if p["status"] == "REVIEW":
                p["status"] = "REJECTED"

    def fund(self, c):
        """Older approved calls have priority, but never block smaller affordable ones."""
        limits = self.totals(c)
        waiting = sorted((p for p in self.calls.values() if p["status"] == "WAITING_FUNDS"),
                         key=lambda p: p["order"])
        if not waiting:
            return
        awards = rules.run("reserve", limits["pool_available"], 0, limits["mint_available"], 0,
                           *(p["reward"] for p in waiting))
        for call, issued, pool in zip(waiting, awards[2::2], awards[3::2], strict=True):
            if issued or pool:
                call.update(status="OPEN", mint=issued, pool=pool)

    def current(self, who, height):
        m = self.members.get(who)
        if not m:
            return None
        p = self.calls[m["task"]]
        active, = rules.vote("consent", int(m["left"]), height, m["until"], p["until"],
                             int(m["proposal"] == p["id"]), int(p["status"] == "OPEN"))
        return dict(m, active=bool(active))

    def eligible(self, who, task, height):
        m = self.current(who, height)
        need(m and m["active"] and m["task"] == task, "no active consent for this task")
        return m["serial"]

    def apply(self, c, who, b, height):
        kind = b["kind"]
        if kind == "leave":
            exact(b, "chain kind serial work", "leave")
            m = self.members.get(who)
            need(m and not m["left"] and type(b["serial"]) is int and b["serial"] == m["serial"],
                 "no matching participation")
            m["left"] = True
            return
        name = b.get("task")
        need(isinstance(name, str) and name in c.tasks and name not in c.solved, "unknown or solved task")
        t = c.tasks[name]
        p = self.calls.get(name)
        if kind == "nominate":
            exact(b, "chain kind task task_digest previous reward note work", "nomination")
            check_note(b["note"])
            need(b["task_digest"] == t["digest"], "changed task")
            need(type(b["reward"]) is int and 0 < b["reward"] <= min(c.genesis["supply_cap"], t["reward"] * c.unit),
                 "reward must fit the task and supply limits")
            need(not p or p["status"] in ("EXPIRED", "REJECTED"), "task already nominated")
            need(b["previous"] == (p["id"] if p else None), "stale nomination")
            identity = problem(t)
            need(not any(x["problem"] == identity and x["status"] not in ("EXPIRED", "REJECTED")
                         for x in self.calls.values()), "duplicate problem")
            self.calls[name] = dict(id=digest("nomination", [who, b]), author=who, problem=identity,
                                    task_digest=t["digest"], reward=b["reward"], note=b["note"],
                                    until=height+WINDOW, status="REVIEW", votes={}, appeal=None)
            return
        need(p and b.get("proposal") == p["id"], "missing or changed proposal")
        if kind == "appeal":
            exact(b, "chain kind task proposal note work", "appeal")
            check_note(b["note"])
            need(p["status"] == "REJECTED" and not p["appeal"] and who == p["author"],
                 "only the proposer can appeal a rejection once")
            p.update(id=digest("appeal", [who, b]), status="REVIEW", votes={},
                     appeal=dict(note=b["note"], previous=p["id"], votes=p["votes"]))
        elif kind == "review":
            exact(b, "chain kind task proposal council approve note work", "review")
            check_note(b["note"])
            need(type(b["approve"]) is bool and type(b["council"]) is int and b["council"] == c.council,
                 "wrong council or vote")
            need(p["status"] == "REVIEW" and who in c.validators and who != p["author"]
                 and who not in p["votes"], "ineligible or repeated review")
            p["votes"][who] = dict(approve=b["approve"], note=b["note"])
            yes = sum(v["approve"] for v in p["votes"].values())
            eligible = len(set(c.validators) - {p["author"]})
            outcome, = rules.vote("review", yes, eligible, len(p["votes"]), c.quorum)
            if outcome == 1:
                self.approved += 1
                p.update(status="WAITING_FUNDS", order=self.approved)
            elif outcome == 2:
                p["status"] = "REJECTED"
        elif kind == "join":
            exact(b, "chain kind task proposal serial until work", "join")
            old = self.current(who, height)
            need(not old or not old["active"], "leave current task first")
            need(type(b["serial"]) is int and b["serial"] == (old["serial"]+1 if old else 1), "stale consent")
            need(type(b["until"]) is int and height < b["until"] <= p["until"], "invalid participation deadline")
            reviewed = who in p["votes"] or (p["appeal"] and who in p["appeal"]["votes"])
            need(p["status"] == "OPEN" and who != p["author"] and not reviewed,
                 "not funded or conflict of interest")
            self.members[who] = dict(task=name, serial=b["serial"], proposal=p["id"], until=b["until"], left=False)
        else:
            raise o.Refused("unknown action")


def commands(command):
    board = command("board", "list proposed problems, reviews and available funds", "folder")
    board.add_argument("--node")
    owner = board.add_mutually_exclusive_group()
    owner.add_argument("--address")
    owner.add_argument("--key", help="look up your address locally, never sent to a peer")
    for action, help_text in (
        ("nominate", "propose an installed task and a price"),
        ("review", "validator: vote on a specific proposal"),
        ("appeal", "proposer: request one new review after rejection"),
        ("join", "consent to one funded task for a bounded block window"),
        ("leave", "withdraw your current task consent; keeps earlier awards"),
    ):
        p = command(action, help_text, "folder", "node", "key")
        if action != "leave":
            p.add_argument("task")
        if action in ("nominate", "review", "appeal"):
            p.add_argument("--note", required=True, help="reason made public in the ledger")
        if action in ("review", "appeal", "join"):
            p.add_argument("--proposal", required=True, help="ID checked with board")
        if action == "nominate":
            p.add_argument("--reward", required=True, help="total coins requested, not smallest units")
        if action == "review":
            p.add_argument("--vote", choices=("yes", "no"), required=True)
        if action == "join":
            p.add_argument("--blocks", type=int, required=True)
            p.add_argument("--new-key", action="store_true", help="create key; never overwrite it")


def build(c, a, who, coins):
    b = dict(kind=a.do)
    member = c.board.members.get(who)
    if a.do == "leave":
        need(member, "no participation")
        return dict(b, serial=member["serial"])
    need(a.task in c.tasks, "unknown task")
    b["task"] = a.task
    p = c.board.calls.get(a.task)
    if a.do == "nominate":
        return dict(b, reward=coins(a.reward, c.unit), note=a.note, task_digest=c.tasks[a.task]["digest"],
                    previous=p["id"] if p else None)
    need(p and p["id"] == a.proposal, "check the current proposal ID")
    b["proposal"] = a.proposal
    if a.do == "join":
        need(3 <= a.blocks <= WINDOW, "choose 3 to 10000 blocks")
        return dict(b, serial=member["serial"]+1 if member else 1, until=min(c.height+a.blocks, p["until"]))
    if a.do == "review":
        return dict(b, note=a.note, approve=a.vote == "yes", council=c.council)
    return dict(b, note=a.note)


def view(c, address=None):
    result = dict(network=c.genesis["network"], rules=RULES, height=c.height, head=c.head, unit=c.unit,
                  supply=c.supply, cap=c.genesis["supply_cap"], commons=c.commons, quorum=c.quorum,
                  calls=c.board.calls, **c.board.totals(c))
    if address:
        result["participant"] = dict(address=address, balance=c.balances.get(address, 0),
                                     consent=c.board.current(address, c.height))
    return result
