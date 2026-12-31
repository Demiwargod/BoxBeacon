"""
Decides whose turn it is to be updated, keeps what happened, and stops everything when one fails.

What it does:
    Each machine that has said yes (app/update_helpers.py) asks once a minute
    whether it's its turn. The answer is only ever "not yet", or "yes, for
    these updates", chosen from the ones the machine itself said it had found.

    When a machine has had its turn, it sends back three checks: did each
    update go in, did the machine come back, and is it still well? Box Beacon
    adds a fourth that a machine can't do for itself: does everything on it
    still answer from across the network? It looks again after an hour, and
    the next working morning.

    If one of those is "no", all updating stops, on every machine, and the
    admins are told why. It starts again when an admin clears the block, or
    accepts the risk because it's a one-off. A machine that's off, or was put
    off, hasn't failed.

    When things happen is worked out in app/update_plan.py.

What uses it: app/main.py (the agent port, and every half minute), and app/api_update_controller.py.
What it needs: the database, the choices in Settings, and app/update_reasons.py.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import islice
from typing import Callable

from . import update_asking as asking
from . import update_plan as plans
from .thresholds import number
from .update_reasons import why

SILENT_AFTER = {"windows": 90 * 60, "linux": 45 * 60}   # half way through a turn, and nothing heard for this long. Windows can sit on "Working on updates" for an hour
OUTSIDE_AFTER = 10 * 60         # how long things on it are given to answer again
LOOK_AFTER = 3600
STUCK = 28 * 86400              # an update that keeps changing has never waited long enough: after this it goes in anyway
KEEP_RUNS = 400 * 86400
MOST = 400                      # updates taken from one machine
START = {"on": True, "since": 0, "paused": None, "wait_days": 7, "security_waits": False, "groups": plans.START_GROUPS, "places": {"main": plans.START_PLACE},
         "delay": {"hours": 8, "times": 3, "always_off": "ask"}, "machines": {}, "held": {}, "early": {}}


@dataclass
class Facts:
    """What the controller asks the rest of Box Beacon."""
    name: Callable[[str], str]               # what a machine is called
    system: Callable[[str], str]             # "linux" or "windows"
    first_seen: Callable[[str, str], float | None]   # when an update was first seen waiting on a machine
    not_answering: Callable[[str], set]      # what's wrong with a machine, seen from across the network
    hosts_us: Callable[[str], bool]          # is Box Beacon itself on it?
    server: Callable[[str], bool]            # does other people's work depend on it?


class UpdateController:
    """Whose turn it is, and how it went."""

    def __init__(self, db: sqlite3.Connection, settings, helpers, facts: Facts, tell):
        """`settings` holds the plan, `helpers` who has said yes. `tell(subject, detail, link, level)` reaches every admin."""
        self.db, self.settings, self.helpers, self.facts, self.tell = db, settings, helpers, facts, tell
        db.execute("CREATE TABLE IF NOT EXISTS update_runs (id TEXT PRIMARY KEY, device TEXT, name TEXT, team TEXT, window REAL, started REAL, ended REAL, status TEXT, story TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS update_seen (name TEXT, version TEXT, at REAL, PRIMARY KEY (name, version))")
        db.execute("CREATE TABLE IF NOT EXISTS update_state (key TEXT PRIMARY KEY, value TEXT)")
        db.commit()
        self.heard: dict[str, dict] = self._get("heard", {})      # device -> its last message, and when
        self.block: dict | None = self._get("block", None)
        self.asking: dict[str, dict] = self._get("asking", {})    # device -> what the person at it has been asked, and how often it was put off
        self.done: dict[str, float] = self._get("done", {})       # device -> the start of the last window it's finished with

    # ------------------------------------------------------------------ remembering
    def _get(self, key: str, otherwise):
        """Something kept in the database."""
        row = self.db.execute("SELECT value FROM update_state WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else otherwise

    def _keep(self, key: str, value) -> None:
        """Keep it."""
        self.db.execute("INSERT OR REPLACE INTO update_state VALUES (?,?)", (key, json.dumps(value)))
        self.db.commit()

    @property
    def plan(self) -> dict:
        """The choices made on the screens, on top of what it starts with."""
        chosen = self.settings.values["update_plan"]
        if "places" in chosen:
            return {**START, **chosen}
        # Nobody has said where the machines are, so go by their own clocks.
        zones = [h["zone"] for h in self.heard.values() if h.get("zone")]
        zone = max(set(zones), key=zones.count) if zones else plans.START_PLACE["zone"]
        return {**START, **chosen, "places": {"main": {**plans.START_PLACE, "zone": zone}}}

    def machine(self, device: str) -> dict:
        """What's been chosen for one machine: its group, its place, and whether it repeats. What nobody has chosen is guessed."""
        plan = self.plan
        chosen = plan["machines"].get(device, {})
        place = chosen.get("place") if chosen.get("place") in plan["places"] else next(iter(plan["places"]))
        return {"group": chosen.get("group") or self.guess(device), "place": place, "again": chosen.get("again", self.facts.system(device) != "windows")}

    def guess(self, device: str) -> str:
        """A group for a machine nobody has put in one: what people can least do without goes last."""
        if self.facts.hosts_us(device):
            return "platinum"
        return "gold" if self.facts.server(device) else "silver"

    def machines(self) -> list[str]:
        """Every machine that has said yes, in the order they go."""
        return sorted(self.helpers.allowed(), key=lambda d: (plans.GROUPS.index(self.machine(d)["group"]), self.facts.hosts_us(d), self.facts.name(d).casefold()))

    # ------------------------------------------------------------------ runs
    def run(self, run_id: str) -> dict | None:
        """One turn, with everything that's known about it."""
        row = self.db.execute("SELECT id, device, name, team, window, started, ended, status, story FROM update_runs WHERE id = ?", (run_id,)).fetchone()
        return self._run(row) if row else None

    @staticmethod
    def _run(row) -> dict:
        """A row as a dictionary."""
        ident, device, name, group, window, started, ended, status, story = row
        return {"id": ident, "device": device, "name": name, "group": group, "window": window, "started": started, "ended": ended, "status": status, **json.loads(story)}

    def runs(self, where: str = "1", values: tuple = (), most: int = 200) -> list[dict]:
        """Turns, newest first."""
        return [self._run(row) for row in self.db.execute(f"SELECT id, device, name, team, window, started, ended, status, story FROM update_runs WHERE {where} ORDER BY started DESC LIMIT {int(most)}", values)]

    def _save_run(self, run: dict) -> None:
        """Write one down."""
        story = {k: v for k, v in run.items() if k not in ("id", "device", "name", "group", "window", "started", "ended", "status")}
        self.db.execute("INSERT OR REPLACE INTO update_runs VALUES (?,?,?,?,?,?,?,?,?)", (run["id"], run["device"], run["name"], run["group"], run["window"], run["started"], run["ended"], run["status"], json.dumps(story)))
        self.db.commit()

    def going(self, device: str = "") -> list[dict]:
        """The turns that have started and not finished."""
        return [r for r in self.runs("status = 'going'") if not device or r["device"] == device]

    # ------------------------------------------------------------------ which updates
    def waiting(self, device: str) -> list[dict]:
        """What a machine last said it was missing, with when each was first seen anywhere."""
        out = []
        for update in self.heard.get(device, {}).get("waiting", []):
            row = self.db.execute("SELECT at FROM update_seen WHERE name = ? AND version = ?", (update["name"], update["new"])).fetchone()
            earlier = self.facts.first_seen(device, update["name"])
            seen = min(filter(None, (row[0] if row else None, earlier)), default=time.time())
            out.append({**update, "seen": seen, "version_seen": row[0] if row else seen})
        return out

    def ready(self, device: str, start: float, waiting: list[dict] | None = None) -> list[dict]:
        """The updates a machine may have at a turn that starts then: not held, and waited long enough."""
        plan, repeats = self.plan, self.machine(device)["again"]
        out = []
        for update in self.waiting(device) if waiting is None else waiting:
            if update["name"] in plan["held"]:
                continue
            wait = 0 if update["security"] and repeats and not plan["security_waits"] else plan["wait_days"] * 86400
            if update["name"] in plan["early"] or start - update["version_seen"] >= wait - 43200 or start - update["seen"] >= STUCK:   # half a day either way: a wait of 7 days ends in time for that evening
                out.append(update)
        return out

    # ------------------------------------------------------------------ when
    def _windows(self, device: str, now: float):
        """A machine's own turns, from `now` on."""
        plan, mine = self.plan, self.machine(device)
        return plans.windows(plan["groups"][mine["group"]], plan["places"][mine["place"]], mine["again"], datetime.fromtimestamp(now, timezone.utc))

    def last_window(self, device: str, now: float) -> plans.Window | None:
        """The last turn that's over, or so nearly over that nothing new may start in it."""
        over = None
        for window in self._windows(device, now - 45 * 86400):
            if (window.end - plans.LAST_START).timestamp() > now:
                break
            over = window
        return over

    def missed(self, device: str, now: float) -> bool:
        """Whether a machine's last turn went by without it, because everything was stopped, or it was off."""
        if self._get("first", None) == device:
            return True    # it failed, and it's been put right
        over, helper = self.last_window(device, now), self.helpers.of(device)
        # A turn from before the machine joined, or before somebody changed the times, was never missed.
        return bool(over and helper and over.end.timestamp() > max(helper["joined"] or now, self.plan["since"]) and self.done.get(device, 0) < over.start.timestamp())

    def next_turn(self, device: str, now: float, early: bool = False) -> plans.Window | None:
        """A machine's next turn, on now or to come. One that missed its last goes the next night."""
        plan, mine, when = self.plan, self.machine(device), datetime.fromtimestamp(now, timezone.utc)
        regular = next((w for w in self._windows(device, now) if (w.end - plans.LAST_START).timestamp() > now and w.start.timestamp() > self.done.get(device, 0)), None)
        if early or self.missed(device, now):
            tonight = plans.next_night(plan["groups"][mine["group"]], plan["places"][mine["place"]], when)
            if tonight and (not regular or tonight.start < regular.start):
                return tonight
        return regular

    def goes_in(self, device: str, updates: list[dict], now: float) -> list[plans.Window | None]:
        """The turn each update goes in at, or None for one that's held or never has a turn."""
        plan, out = self.plan, []
        first, tonight = self.next_turn(device, now), self.next_turn(device, now, True) if plan["early"] else None
        coming = [*filter(None, [first]), *(w for w in islice(self._windows(device, now), 12) if w.start.timestamp() > now and (not first or w.start > first.start))]
        for update in updates:
            turns = [tonight, *coming] if tonight and update["name"] in plan["early"] else coming
            out.append(None if update["name"] in plan["held"] else next((w for w in turns if self.ready(device, w.start.timestamp(), [update])), None))
        return out

    # ------------------------------------------------------------------ a machine asks
    def asked(self, helper: dict, message: dict, now: float | None = None) -> dict:
        """The answer to a machine's helper. Called for every message, on the agent port."""
        now, device = now or time.time(), helper["device"]
        if message.get("hello") is True:
            return {"ask_again": 60}
        self._listen(device, message, now)
        answer: dict = {"ask_again": 60}
        result = message.get("result")
        if isinstance(result, dict):
            answer["got"] = self._take(device, result, now)
        elif str(message.get("stage") or "idle") == "idle":
            if turn := self._turn(device, now, message.get("person")):
                answer.update(turn if "ask" in turn else {"turn": turn})
            elif look := self._look_due(device, now):
                answer["look"] = look
        return answer

    def _listen(self, device: str, message: dict, now: float) -> None:
        """Keep what a machine says about itself, tidied. It could have been written by anybody."""
        updates = []
        for one in (message.get("waiting") if isinstance(message.get("waiting"), list) else [])[:MOST]:
            if isinstance(one, dict) and one.get("name") and one.get("new"):
                updates.append({"name": str(one["name"])[:120], "new": str(one["new"])[:80], "now": str(one.get("now") or "")[:80], "security": one.get("security") is True, "restart": one.get("restart") is True})
        before = self.heard.get(device, {})
        looked = number(message.get("looked")) or 0
        if not looked:  # it has only just started, and hasn't asked its own system yet
            updates, looked = before.get("waiting", []), before.get("looked", 0)
        self.db.executemany("INSERT OR IGNORE INTO update_seen VALUES (?,?,?)", [(u["name"], u["new"], now) for u in updates])
        self.heard[device] = {"at": now, "looked": min(now, looked), "stage": str(message.get("stage") or "idle")[:20], "waiting": updates, "restart_wanted": message.get("restart_wanted") is True,
                              "helper": str(message.get("helper") or "")[:40], "kernel": str(message.get("kernel") or "")[:80], "own_updates": message.get("own_updates") is True, "zone": self._zone(message.get("zone")), "problem": self._problem(message.get("update_problem")), "written": before.get("written", 0)}
        about = {k: v for k, v in self.heard[device].items() if k not in ("at", "looked", "written")}
        if about != {k: v for k, v in before.items() if k not in ("at", "looked", "written")} or now - before.get("written", 0) > 600:   # writing wears an SD card out
            self.heard[device]["written"] = now
            self._keep("heard", self.heard)

    @staticmethod
    def _problem(said) -> dict | None:
        """What went wrong when the helper tried a newer version of itself, if anything did."""
        return {k: str(said.get(k) or "")[:300] for k in ("version", "step", "why")} if isinstance(said, dict) and said.get("version") else None

    @staticmethod
    def _zone(name) -> str:
        """The time zone a machine says it's in, or "" if there's no such place."""
        try:
            return str(plans.zone(name)) if isinstance(name, str) else ""
        except ValueError:
            return ""

    def _turn(self, device: str, now: float, person=None) -> dict | None:
        """This machine's turn, if it's now, or {"ask": …} if the person at it has to be asked first."""
        plan, mine = self.plan, self.machine(device)
        if not plan["on"] or plan["paused"] or self.block or self.going(device):
            return None
        first = self._get("first", None)       # after a block is cleared, the machine that failed goes before anybody else
        if first and first != device and first in self.helpers.allowed():
            return None
        early = any(u["name"] in plan["early"] for u in self.waiting(device))
        window = self.next_turn(device, now, early)
        asks = isinstance(person, dict)        # only a helper that can put a question on the screen says who's there
        if not window or window.start.timestamp() > now and not (asks and self.missed(device, now)):
            return None
        ahead = [r for r in self.going() if plans.GROUPS.index(r["group"]) < plans.GROUPS.index(mine["group"]) or mine["group"] == r["group"] == "platinum"]
        if ahead or self._early_ahead(device, plan, now):
            return None
        pressed = False
        if asks and (self.ready(device, now) or self.heard[device]["restart_wanted"]):
            verdict = self._ask_first(device, now, person, window)
            if not verdict.get("go"):
                return verdict or None
            pressed = verdict.get("pressed", False)
            if pressed or window.start.timestamp() > now:     # not in its window: somebody pressed Start now, or it has been put off as often as it may be
                start = datetime.fromtimestamp(now, timezone.utc)
                window = plans.Window(start, start + timedelta(hours=4), window.again)
        elif window.start.timestamp() > now:
            return None
        updates = self.ready(device, window.start.timestamp())
        if early and not self.missed(device, now) and window.again and not any(w.start == window.start for w in self._windows(device, now)):
            updates = [u for u in updates if u["name"] in plan["early"]]    # an extra night, only for what was sent early
        if not updates and not self.heard[device]["restart_wanted"]:
            if self.heard[device]["looked"] >= window.start.timestamp() - 3600:
                self._finish(device, window.start.timestamp())
            return None
        run = {"id": f"{datetime.fromtimestamp(now, timezone.utc):%Y%m%d-%H%M}-{secrets.token_hex(3)}", "device": device, "name": self.facts.name(device), "group": mine["group"], "window": window.start.timestamp(), "started": now, "ended": None,
               "status": "going", "updates": updates, "heard": now, "outside": sorted(self.facts.not_answering(device)), "looks": [], "again": window.again}
        self._save_run(run)
        self._asked_no_more(device)
        shuts = next((opens for opens, _ in plans.working(plan["places"][mine["place"]], window.end, window.end + timedelta(days=4))), window.end + timedelta(hours=6))
        return {"id": run["id"], "updates": [{"name": u["name"], "new": u["new"]} for u in updates], "until": window.end.timestamp(), "restart_by": (window.end + timedelta(hours=2)).timestamp() if pressed else min(shuts, window.end + timedelta(hours=2)).timestamp()}

    def _ask_first(self, device: str, now: float, person: dict, window: plans.Window) -> dict:
        """What app/update_asking.py makes of it, with the numbers the machine needs for its question."""
        plan, mine = self.plan, self.machine(device)
        when = datetime.fromtimestamp(now, timezone.utc)
        shuts = next((end.timestamp() for opens, end in plans.working(plan["places"][mine["place"]], when, when + timedelta(minutes=1)) if opens <= when < end), None)
        said = person.get("said") if isinstance(person.get("said"), dict) else None
        verdict, kept = asking.decide(self.asking.get(device), said, asking.Moment(now, person.get("there") is True, window.start.timestamp() <= now, window.start.timestamp(), shuts), plan["delay"])
        if asking.keeps_missing(kept, now):
            kept["told"] = True
            name = self.facts.name(device)
            self.tell(f"{name} keeps missing its updates", f"It's been put off, or switched off, every time for {round((now - kept['since']) / 86400)} days. Ask whoever uses it to leave it on one evening, or let it restart in working hours: that's under Working hours.", "assist/hours", "warn")
        before, self.asking[device] = self.asking.get(device, {}), kept
        if {**before, "seen": 0} != {**kept, "seen": 0}:     # it's asked every minute, and writing wears an SD card out
            self._keep("asking", self.asking)
        if "ask" in verdict:
            updates = self.ready(device, now)
            verdict["ask"].update(count=len(updates), restart=self.heard[device]["restart_wanted"] or any(u["restart"] for u in updates))
        return verdict

    def _asked_no_more(self, device: str) -> None:
        """Its turn has started, or it isn't updated here any more."""
        if self.asking.pop(device, None):
            self._keep("asking", self.asking)

    def _early_ahead(self, device: str, plan: dict, now: float) -> bool:
        """Whether an update that was sent early is still waiting on a machine in a group that goes first."""
        mine = plans.GROUPS.index(self.machine(device)["group"])
        wanted = {u["name"] for u in self.heard[device]["waiting"]} & set(plan["early"])
        return bool(wanted) and any(wanted & {u["name"] for u in self.heard.get(other, {}).get("waiting", [])} and not self.asking.get(other, {}).get("used") for other in self.helpers.allowed()
                                    if plans.GROUPS.index(self.machine(other)["group"]) < mine and now - self.heard.get(other, {}).get("at", 0) < 86400)

    def _finish(self, device: str, window: float) -> None:
        """A machine has finished with a window."""
        self.done[device] = max(window, self.done.get(device, 0))
        self._keep("done", self.done)

    # ------------------------------------------------------------------ how it went
    def _take(self, device: str, result: dict, now: float) -> str:
        """A machine says how its turn went. Returns which one, so it knows it was heard."""
        said = str(result.get("turn") or "")
        run = self.run(said.removesuffix("+"))
        if not run or run["device"] != device:
            return said    # one we know nothing about: nothing to keep, and no reason for it to go on asking
        checks = result.get("checks") if isinstance(result.get("checks"), dict) else {}
        if said.endswith("+"):   # the same machine, looked at again later
            run["checks"]["well"] = self._check(checks.get("well"))
            run["looked_again"] = now
        elif run["status"] == "going" or run.get("silent"):
            run.update(checks={name: self._check(checks.get(name)) for name in ("in", "back", "well")}, ended=min(now, number(result.get("ended")) or now), code=result.get("code") if isinstance(result.get("code"), (int, str)) else None,
                       log=self._log(result.get("log")), whole=str(result.get("whole") or "")[-60_000:], restart_left=result.get("restart_left") is True, silent=False,
                       looks=[now + OUTSIDE_AFTER, now + LOOK_AFTER, self._next_morning(device, now)])
        else:
            return said
        self._judge(run, now)
        return said

    @staticmethod
    def _check(given) -> dict:
        """One of the checks, tidied. One that didn't come is a "no"."""
        given = given if isinstance(given, dict) else {"ok": False, "why": "It didn't say"}
        given_rows = next((given[k] for k in ("items", "compare") if isinstance(given.get(k), list) and given[k]), [])
        items = [{k: (v if isinstance(v, bool) else str(v if v is not None else "")[:160]) for k, v in item.items() if k in ("name", "before", "wanted", "after", "what", "ok")} for item in given_rows[:MOST] if isinstance(item, dict)]
        return {"ok": given.get("ok") is True, "why": str(given.get("why") or "")[:400], "rows": items, **{k: number(given.get(k)) for k in ("restarted_at", "back_at") if given.get(k)}}

    @staticmethod
    def _log(given) -> list[dict]:
        """The log entries, tidied."""
        return [{"at": number(one.get("at")) or 0, "from": str(one.get("from") or "")[:60], "text": str(one.get("text") or "")[:300], "bad": one.get("bad") is True} for one in (given if isinstance(given, list) else [])[:120] if isinstance(one, dict)]

    def _judge(self, run: dict, now: float) -> None:
        """Passed, or not. If not, everything stops."""
        if all(check["ok"] for check in run["checks"].values()):
            run["status"] = "passed"
            self._save_run(run)
            if not run.get("restart_left"):
                self._finish(run["device"], run["window"])
            if self._get("first", None) == run["device"]:
                self._keep("first", None)
            if self.block and self.block["run"] == run["id"] and run.get("was_silent"):   # it had gone quiet, and it's back and well
                self._open_up(f"{run['name']} is back, and passed its checks.", now)
            return
        run.update(status="failed", reason=why(self.facts.system(run["device"]), run))
        self._save_run(run)
        self._stop(run, now)

    def _stop(self, run: dict, now: float) -> None:
        """All updating stops, and the admins are told why."""
        if self.block and self.block["run"] == run["id"]:
            return
        if self.block:
            self.block.setdefault("also", []).append(run["id"])
            self._keep("block", self.block)
            return
        self.block = {"run": run["id"], "device": run["device"], "name": run["name"], "group": run["group"], "at": now, "told": now, "reminded": [], "also": []}
        self._keep("block", self.block)
        bad = [line["text"] for line in run.get("log", []) if line["bad"]][:3]
        alike = self.one_off(run)
        self.tell(f"All updates are paused: {run['name']} didn't pass",
                  f"{run['name']} is in {plans.NAMES[run['group']]}. It didn't pass its checks: {run['reason']['problem']}. Nothing else will be updated, on any machine, until an admin decides. {alike['text']}"
                  + (f" Its own reason: {run['reason']['code']}." if run["reason"]["code"] else "") + (" From its log: " + " | ".join(bad) if bad else ""), "assist/blocked", "crit")

    def one_off(self, run: dict) -> dict:
        """What Box Beacon can see that helps somebody say whether it's a one-off: who else had the same, and how this machine has done before."""
        names = {u["name"] for u in run["updates"]}
        same = [r for r in self.runs("status = 'passed' AND started > ?", (run["started"] - 40 * 86400,)) if names & {u["name"] for u in r["updates"]} and r["device"] != run["device"]]
        before = self.runs("device = ? AND started < ?", (run["device"], run["started"]), 6)
        waiting = [d for d in self.machines() if d != run["device"] and names & {u["name"] for u in self.heard.get(d, {}).get("waiting", [])}]
        passed = sorted({r["name"] for r in same})
        text = f"{plans_and(passed[:4])} had some of the same updates, and passed." if passed else "No other machine has had these updates yet, so it might not be a one-off."
        return {"text": text, "passed": passed, "waiting": [self.facts.name(d) for d in waiting], "before": len(before), "before_failed": sum(r["status"] == "failed" for r in before)}

    # ------------------------------------------------------------------ an admin decides
    def clear(self, who: str, now: float | None = None) -> None:
        """It's been put right. The machine that failed tries again first, and the rest wait until it has passed."""
        now = now or time.time()
        if not self.block:
            raise ValueError("Nothing is stopping the updates.")
        run = self.run(self.block["run"])
        self._keep("first", run["device"])
        self._decided(run, {"by": who, "at": now, "how": "cleared", "why": ""})

    def accept(self, who: str, reason: str, now: float | None = None) -> None:
        """It's a one-off. The rest carry on, and this machine stays "not updated" until its next turn."""
        now, reason = now or time.time(), " ".join(str(reason or "").split())[:300]
        if not self.block:
            raise ValueError("Nothing is stopping the updates.")
        if len(reason) < 3:
            raise ValueError("Say why it's safe to carry on. It's kept with your name.")
        for ident in [self.block["run"], *self.block["also"]]:
            run = self.run(ident)
            self._finish(run["device"], run["window"])
            self._decided(run, {"by": who, "at": now, "how": "accepted", "why": reason})

    def _decided(self, run: dict, decision: dict) -> None:
        """Write down who said so, and start again."""
        run["decision"] = decision
        self._save_run(run)
        self.block = None
        self._keep("block", None)

    def _open_up(self, text: str, now: float) -> None:
        """The reason for the block has gone by itself."""
        self.block = None
        self._keep("block", None)
        self.tell("Updates carry on", text, "assist/results", "back")

    # ------------------------------------------------------------------ every half minute
    def tick(self, now: float | None = None) -> None:
        """What has to happen without being asked: noticing silence, looking from outside, and reminding people."""
        now = now or time.time()
        for run in self.going():
            heard = self.heard.get(run["device"], {}).get("at", 0)
            if now - max(heard, run["started"]) > SILENT_AFTER[self.facts.system(run["device"])]:
                run.update(silent=True, was_silent=True, checks={"in": self._check({"ok": True, "why": "It hasn't said yet"}), "back": self._check({"ok": False, "why": "It hasn't been heard from since it started"}), "well": self._check({"ok": True, "why": "It hasn't said yet"})}, log=[], ended=now)
                self._judge(run, now)
        for run in self.runs("status = 'passed' AND ended > ?", (now - 5 * 86400,)):
            if run.get("looks") and not run.get("seen_outside") and now >= run["looks"][0]:
                gone = sorted(self.facts.not_answering(run["device"]) - set(run["outside"]))
                run["seen_outside"] = now
                run["checks"]["seen"] = self._check({"ok": not gone, "why": f"From across the network, this isn't answering: {', '.join(gone[:5])}" if gone else "Everything on it still answers from across the network"})
                self._judge(run, now)
        if self.block:
            self._remind(now)

    def _look_due(self, device: str, now: float) -> str | None:
        """Whether a machine should look at itself again, and at which turn's picture."""
        run = next(iter(self.runs("device = ? AND ended IS NOT NULL", (device,), 1)), None)
        if not run or run["status"] != "passed" or len(run.get("looks", [])) < 3:
            return None
        again = run.get("looked_again") or run["ended"]
        return run["id"] if any(again < due <= now for due in run["looks"][1:]) else None

    def _next_morning(self, device: str, now: float) -> float:
        """An hour after its place next opens, when people are using it."""
        place = self.plan["places"][self.machine(device)["place"]]
        when = datetime.fromtimestamp(now, timezone.utc)
        return next((opens.timestamp() + 3600 for opens, _ in plans.working(place, when, when + timedelta(days=8)) if opens > when), now + 86400)

    def _remind(self, now: float) -> None:
        """While everything is stopped: every morning, and an hour before a group would have gone."""
        plan, due = self.plan, []
        place = next(iter(plan["places"].values()))
        here = datetime.fromtimestamp(now, plans.zone(place["zone"]))
        if here.hour >= 8 and here.date() > datetime.fromtimestamp(self.block["at"], here.tzinfo).date():
            due.append((f"day {here.date()}", "Updates are still paused", f"{self.block['name']} didn't pass on {plans.DAYS[datetime.fromtimestamp(self.block['at'], here.tzinfo).weekday()]}. Nothing is being updated until an admin decides."))
        for group in {self.machine(d)["group"]: d for d in self.machines()}.items():
            window = next(iter(self._windows(group[1], now)), None)
            if window and 0 < window.start.timestamp() - now <= 3600:
                due.append((f"{group[0]} {window.start.timestamp():.0f}", f"{plans.NAMES[group[0]]} should go in an hour", f"Updates are still paused because of {self.block['name']}. If nobody has decided by then, {plans.NAMES[group[0]]} waits for another night."))
        for mark, subject, text in due:
            if mark not in self.block["reminded"]:
                self.block["reminded"].append(mark)
                self._keep("block", self.block)
                self.tell(subject, text, "assist/blocked", "warn")

    # ------------------------------------------------------------------ tidying
    def forget(self, device: str) -> None:
        """A machine isn't updated by Box Beacon any more. What happened to it is kept."""
        self.heard.pop(device, None)
        self.done.pop(device, None)
        self._asked_no_more(device)
        self._keep("heard", self.heard)
        self._keep("done", self.done)
        for run in self.going(device):
            run.update(status="stopped", ended=time.time())
            self._save_run(run)
        if self.block and self.block["device"] == device:
            self.block = None
            self._keep("block", None)
        if self._get("first", None) == device:
            self._keep("first", None)

    def prune(self, now: float | None = None) -> None:
        """Results are kept for a little over a year."""
        now = now or time.time()
        self.db.execute("DELETE FROM update_runs WHERE started < ?", (now - KEEP_RUNS,))
        self.db.execute("DELETE FROM update_seen WHERE at < ?", (now - KEEP_RUNS,))
        self.db.commit()


def plans_and(names: list[str]) -> str:
    """"Accounts PC, Design PC and Sign Pi"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}" if names else ""
