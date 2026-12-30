"""
What an AI assistant can look at: the questions it may ask, and what each one answers.

What it does:
    Each question is a function in Looks, with @question above it saying what
    it's called, what it's for and what can be asked. The assistant reads those
    words to choose, so they're written for it.

    They're made for finding out why, not only what:

      * readings lines up several graphs in the same steps, so things that
        happened together can be seen together;
      * unusual compares the last few hours with the same hours on other days;
      * what_happened tells one event's whole story, with what else went wrong
        at the same moment.

    Every one of them only looks. There is nothing here that changes anything,
    and nothing here sends a question to a device.

    Only what's named here is given out, so a part that's added to Box Beacon
    later stays private until someone adds it here. Never given: passwords,
    keys, the wall screen's address, hardware addresses, the office's address
    on the internet, the names and emails of people who sign in, or the notes
    people have written about a device. Text that came from somewhere else, such as a log, has anything
    like a password or an email taken out of it by tidy().

What uses it: app/assistant_talk.py, which speaks to the assistant.
What it needs: the parts of Box Beacon named in Looks(). They come from app/main.py.
"""

from __future__ import annotations

import asyncio
import json
import re
import statistics
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from types import SimpleNamespace

from .api_outside import STATUS
from .device_types import AREAS
from .wall import short_key

DAY = 86400
MOST_CHARACTERS = 60_000   # in one answer: about as much as an assistant can take in at once
MOST_GRAPHS = 16           # in one answer to `readings`
MOST_STEPS = 300
PATIENCE = 8.0             # seconds that `unusual` may take. A small machine has other things to do
WORDS = {**STATUS, "new": "new"}
# What's worth telling about a device. Its hardware address, serial number and address on the internet aren't in it.
FACTS = ("Make", "Model", "Type", "OS", "Windows", "Firmware", "Version", "Agent", "Processor", "Graphics", "CPU temperature", "Up for", "Uptime", "Connection", "Speed", "Speed test down",
         "Ports", "Clients", "Wi-Fi clients", "Wired clients", "Devices", "Entities", "Load (1m)", "ISP", "Certificate valid to")
TAKEN_OUT = (
    (re.compile(r"\b[0-9a-f]{2}(?:[:-][0-9a-f]{2}){5}\b", re.I), "(hardware address)"),
    (re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+"), "(email address)"),
    (re.compile(r"\b(bearer|basic)\s+[\w+/=.~-]{8,}", re.I), r"\1 (hidden)"),
    (re.compile(r"""\b((?:\w*[_-])?(?:password|passwd|passphrase|pwd|secret|token|api[_-]?key|access[_-]?key|signature|sig))(["']?\s*[=:]\s*["']?)[^\s"'&,;)}\]]+""", re.I), r"\1\2(hidden)"),
    (re.compile(r"(\w+://)[^\s/@:]+:[^\s/@]+@"), r"\1(hidden)@"),
)


class CantAnswer(ValueError):
    """The question doesn't fit. The words say what to ask instead, and the assistant reads them."""


@dataclass(frozen=True)
class Question:
    """One thing that can be asked."""

    name: str
    title: str
    about: str
    takes: dict
    needs: tuple[str, ...]
    ask: Callable = field(repr=False)


QUESTIONS: dict[str, Question] = {}


def question(title: str, about: str, needs: tuple[str, ...] = (), **takes):
    """Put a function on the list of what can be asked. `takes` is each thing it can be given, and `needs` the ones it must be."""
    def add(function):
        """The function itself isn't changed."""
        QUESTIONS[function.__name__] = Question(function.__name__, title, about, takes, needs, function)
        return function
    return add


def words(about: str, most: int = 120) -> dict:
    """Something to give as text."""
    return {"type": "string", "description": about, "maxLength": most}


def number(about: str, least: int, most: int, usual: int) -> dict:
    """Something to give as a whole number."""
    return {"type": "integer", "description": about, "minimum": least, "maximum": most, "default": usual}


def several(about: str, most: int) -> dict:
    """Something to give as a list of names."""
    return {"type": "array", "items": {"type": "string", "maxLength": 120}, "description": about, "maxItems": most}


ONE_DEVICE = "A device's name, or its id from find_devices."
START = words("Start, e.g. 2026-12-30T08:00, by the clock where the office is. In place of `hours`.", 40)
END = words("End, in the same way. Now, if it's left out.", 40)


# ------------------------------------------------------------------ what's asked, checked
def checked(asked: Question, given) -> dict:
    """What was given, if it's what the question takes. CantAnswer says what's wrong with it."""
    if not isinstance(given, dict):
        raise CantAnswer("Send what you're asking with as an object of names and values.")
    if extra := sorted(set(given) - set(asked.takes)):
        raise CantAnswer(f"{asked.name} doesn't take {', '.join(map(repr, extra))[:200]}. It takes: {', '.join(asked.takes) or 'nothing'}.")
    kept = {}
    for name, rule in asked.takes.items():
        value = given.get(name)
        if value is None or value == "" or value == []:
            if name in asked.needs:
                raise CantAnswer(f"{asked.name} needs {name}: {rule['description']}")
            continue
        if rule["type"] == "integer":
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            if isinstance(value, bool) or not isinstance(value, int) or not rule["minimum"] <= value <= rule["maximum"]:
                raise CantAnswer(f"{name} is a whole number from {rule['minimum']} to {rule['maximum']}.")
        elif rule["type"] == "array":
            value = [value] if isinstance(value, str) else value
            if not isinstance(value, list) or len(value) > rule["maxItems"] or any(not isinstance(v, str) or len(v) > 120 for v in value):
                raise CantAnswer(f"{name} is a list of up to {rule['maxItems']} names.")
        elif not isinstance(value, str) or len(value) > rule["maxLength"]:
            raise CantAnswer(f"{name} is text of up to {rule['maxLength']} characters.")
        elif rule.get("enum") and value not in rule["enum"]:
            raise CantAnswer(f"{name} is one of: {', '.join(rule['enum'])}.")
        kept[name] = value
    return kept


# ------------------------------------------------------------------ what's answered, tidied
def clean(text: str) -> str:
    """Text with nothing hidden in it, and without anything that looks like a password, an email or a hardware address.

    Anybody on the network can choose what their laptop is called. Letters that
    can't be seen could hold orders for the assistant that no person would notice.
    """
    text = "".join(c if unicodedata.category(c)[0] != "C" or c == "\n" else " " if c in "\t\r" else "" for c in text)
    for look_for, put in TAKEN_OUT:
        text = look_for.sub(put, text)
    return text if len(text) <= 600 else text[:600] + "…"


def tidy(value):
    """A whole answer, cleaned: every piece of text in it, however deep. Long numbers are cut to two places."""
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        return {str(k): tidy(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [tidy(v) for v in value]
    return round(value, 2) if isinstance(value, float) else value


def written(answer: dict) -> str:
    """An answer as JSON, without spaces nobody needs."""
    return json.dumps(answer, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def fitted(answer: dict) -> str:
    """An answer as JSON that isn't too long to take in. The longest list is cut in half until it fits, and the answer says so."""
    whole = {name: len(value) for name, value in answer.items() if isinstance(value, list)}
    text = written(answer)
    while len(text) > MOST_CHARACTERS:
        lists = {name: len(written({"": answer[name]})) for name in whole if len(answer[name]) > 1}
        if not lists:
            raise CantAnswer("That's more than fits in one answer. Ask for less: one device, fewer readings, or a shorter time.")
        longest = max(lists, key=lists.get)
        answer = {**answer, longest: answer[longest][:len(answer[longest]) // 2]}
        answer["left_out"] = {name: f"{len(answer[name])} of {count} are here. Ask for something narrower to see the rest." for name, count in whole.items() if len(answer[name]) < count}
        text = written(answer)
    return text


def when(ts: float | None) -> str | None:
    """A time by the office's clock, with how far that is from UTC, e.g. "2026-12-30T14:02:00+00:00"."""
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds") if ts else None


def moment(text: str, name: str) -> float:
    """A time somebody gave, as a number."""
    try:
        return datetime.fromisoformat(text.strip().replace(" ", "T")).timestamp()  # without a zone, it's the office's clock
    except (ValueError, OverflowError, OSError):
        raise CantAnswer(f"{name} isn't a time I can read. Write it like 2026-12-30T08:00.") from None


def window(hours: int | None, start: str, end: str, usual: int, now: float) -> tuple[float, float]:
    """The stretch of time that's asked about."""
    until = min(moment(end, "end"), now) if end else now
    since = moment(start, "start") if start else until - (hours or usual) * 3600
    if not until - 400 * DAY <= since < until:
        raise CantAnswer("The start has to be before the end, and no more than 400 days back.")
    return since, until


def middle_line(values: list[float]) -> float:
    """How fast something is changing, a day: the slope of the straight line that fits best. `values` are (day, value)."""
    days, level = [d for d, _ in values], [v for _, v in values]
    return statistics.linear_regression(days, level).slope if len(set(days)) > 1 else 0.0


class Looks:
    """The questions. Each method is one, and gives a dictionary."""

    def __init__(self, known: SimpleNamespace):
        """`known` is where the answers come from: one function or part of Box Beacon for each thing, from app/main.py."""
        self.known = known

    # ------------------------------------------------------------------ things several of them need
    def _devices(self) -> list[dict]:
        """Every device, as the dashboard has it."""
        return self.known.state()["devices"]

    def _one(self, name: str) -> dict:
        """The device with this name or id. If there isn't one, or there are several, CantAnswer says which there are."""
        everything, wanted = self._devices(), " ".join(name.split()).casefold()
        exact = [d for d in everything if wanted in (d["key"], d["name"].casefold())]
        near = exact or [d for d in everything if wanted in d["name"].casefold()]
        if len(near) == 1:
            return near[0]
        if near:
            raise CantAnswer(f"Several are called something like {name!r}. Use one of these ids: " + ", ".join(f"{d['key']} ({clean(d['name'])})" for d in near[:12]))
        raise CantAnswer(f"There's nothing called {name!r}. find_devices lists what there is.")

    def _rooms(self) -> dict[str, str]:
        """Device id -> where it is, e.g. "Ground floor, Reception"."""
        plan = self.known.building.view()
        rooms = {room["id"]: f"{floor['name']}, {room['name']}" for floor in plan["floors"] for room in floor["rooms"]}
        return {thing["device"]: rooms[thing["at"]] for thing in plan["things"] if thing["device"] and thing["at"] in rooms}

    def _place(self, device_id: str, rooms: dict[str, str]) -> str:
        """Where something is: what a person wrote, or the room it's in on the plan."""
        return self.known.written.about(device_id)["place"] or rooms.get(device_id, "")

    def _row(self, d: dict, rooms: dict[str, str]) -> dict:
        """One device in a list."""
        to = self.known.place_of(d["id"])
        return {"id": d["key"], "name": d["name"], "type": d["type_label"], "heading": AREAS[d["area"]][0], "make": d["maker"], "model": d["model"], "address": d["address"],
                "status": WORDS[d["stage"]], "problem": "" if d["stage"] == "ok" else d["summary"], "since": when(d["since"]), "where": self._place(d["id"], rooms),
                "connected_to": to["to_name"], "port": to["port"], "link": to["link"]}

    def _nobody(self, text: str) -> str:
        """Something from an issue's story, without the names of the people who use Box Beacon."""
        for name in sorted(self.known.people(), key=len, reverse=True):
            text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "someone", text, flags=re.I)
        return text

    def _issue(self, i: dict) -> dict:
        """One issue in a list."""
        return {"number": i["id"], "device": i["device_name"], "device_id": short_key(i["device_id"]), "check": i["check_name"], "detail": i["detail"], "level": WORDS[i["level"]], "status": i["status"],
                "opened": when(i["opened"]), "closed": when(i["closed"]), "lasted_minutes": round(((i["closed"] or time.time()) - i["opened"]) / 60), "times_it_came_back": i["returned"],
                "someone_is_on_it": bool(i["owner"]), "muted": bool(i.get("quiet")), **({"comments": i["comments"]} if "comments" in i else {})}

    @staticmethod
    def _event(e: dict) -> dict:
        """One change in a list."""
        return {"event": e["id"], "time": when(e["ts"]), "device": e["device_name"], "device_id": short_key(e["device_id"]), "was": WORDS.get(e["old_status"], e["old_status"]),
                "became": WORDS.get(e["new_status"], e["new_status"]), "said": e["summary"]}

    # ------------------------------------------------------------------ how it is now
    @question("How everything is now", "Start here. How many devices are fine, in trouble or down, what's wrong now (worst first), whether the internet is up, what's waiting to be updated, and how far back the readings go.")
    async def overview(self) -> dict:
        """The Overview, in words."""
        now, state = time.time(), self.known.state()
        menu, line, history = state["menu"], self.known.internet.view(days=7), await asyncio.to_thread(self.known.history.usage)
        counts = {word: 0 for word in dict.fromkeys(STATUS.values())}
        for stage, count in state["stages"].items():
            counts[WORDS[stage]] += count
        order = {"critical": 0, "down": 0, "warning": 1}
        wrong = sorted((self._issue(i) for i in self.known.issues.listing() if i["status"] == "open"), key=lambda i: (order.get(i["level"], 2), i["opened"]))
        return {"office": state["title"], "time": when(now), "devices": len(state["devices"]), "status": counts, "open_issues": wrong[:30], "open_issues_in_all": len(wrong),
                "headings": [{"name": AREAS[key][0], "devices": sum(d["area"] == key for d in state["devices"])} for key in AREAS if any(d["area"] == key for d in state["devices"])],
                "internet": {"up": line["up"], "since": when(line["since"]), "response_ms": line["response"], "dropouts_in_7_days": line["totals"]["count"]},
                "security_updates_waiting": menu["security"], "no_longer_supported": menu["old"], "certificates_to_look_at": menu["certificates"], "new_on_the_network": menu["new_devices"],
                "cloud_connected": menu["cloud_on"], "readings_go_back_to": when(history["since"]), "box_beacon_version": self.known.version}

    @question("Find devices", "Lists devices, or finds some by any part of their name, make, model, address, type or place. Says how each one is, and what it's plugged into. Smart plugs and lights are in smart_things.",
              search=words("Any part of a name, make, model, address, type or place. Everything, if it's left out."),
              status={"type": "string", "enum": ["ok", "warning", "critical", "down", "offline", "unknown", "in trouble"], "maxLength": 20, "description": "Only the ones like this. 'in trouble' is warning, critical and down together."},
              skip=number("How many to leave out from the start, to see the next lot.", 0, 5000, 0))
    async def find_devices(self, search: str = "", status: str = "", skip: int = 0) -> dict:
        """The lists of devices."""
        rooms = self._rooms()
        rows, wanted = [self._row(d, rooms) for d in self._devices()], search.casefold().split()
        rows = [r for r in rows if (not status or r["status"] == status or (status == "in trouble" and r["status"] in ("warning", "critical", "down")))
                and all(any(part in str(r[k]).casefold() for k in ("name", "make", "model", "address", "type", "heading", "where", "connected_to")) for part in wanted)]
        return {"found": len(rows), "devices": rows[skip:skip + 100], **({"more": f"Ask again with skip={skip + 100}."} if len(rows) > skip + 100 else {})}

    @question("Everything about one device", "One device in full: its checks and readings now, facts such as its model and firmware, what it's plugged into and what's plugged into it, its containers, its last 24 hours, open issues, "
              "updates that are waiting, and recent lines from its log if it has one.", needs=("device",), device=words(ONE_DEVICE))
    async def device(self, device: str) -> dict:
        """A device's page."""
        d, rooms = self._one(device), self._rooms()
        real = self.known.store.devices.get(d["id"])
        here = [other for other in self._devices() if self.known.place_of(other["id"])["to"] == d["id"]]
        hosts = {h["id"]: h for h in self.known.hosts()}
        waiting = [u for u in self.known.patches()["rows"] if u["device"] == d["id"]]
        old = [o for o in self.known.too_old() if any(one["id"] == d["id"] for one in o["devices"]) and o["state"] in ("ended", "soon")]
        half_hours = [WORDS.get(stage, "unknown") for stage in d["history"] if stage]
        return {**self._row(d, rooms), "last_heard_from": when(d["last_seen"]), "facts": {k: d["info"][k] for k in FACTS if d["info"].get(k)},
                "checks": [{"name": c["name"], "status": WORDS[c["status"]], "detail": c["detail"]} for c in d["checks"]],
                "readings_now": [{"name": g["label"], "value": g["value"], "unit": g["unit"].strip(), "amber_and_red_from": g["limits"]} for g in d["gauges"]],
                "graphs": [one["label"] for one in self.known.history.labels(d["id"])],
                "last_24_hours_in_half_hours": {word: half_hours.count(word) for word in dict.fromkeys(half_hours)},
                "days_until_full": d["full_in"] or {}, "started": when(real.booted) if real else None,
                "plugged_into_it": [{"id": o["key"], "name": o["name"], "port": self.known.place_of(o["id"])["port"], "status": WORDS[o["stage"]]} for o in here][:60],
                "containers": [self._container(c) for c in hosts[d["id"]]["containers"]] if d["id"] in hosts else [],
                "open_issues": [self._issue(i) for i in self.known.issues.listing() if i["device_id"] == d["id"] and i["status"] == "open"],
                "updates_waiting": [self._update(u) for u in waiting], "support_ending": [{"what": o["what"] or o["name"], "ends": o["ends"], "why": o["why"]} for o in old],
                "log": list(real.notes)[:20] if real else []}

    # ------------------------------------------------------------------ how it has been
    @question("Readings over time", "Graphs, as numbers: CPU, memory, disks, temperature, traffic and so on, for up to 6 devices at once, all in the same time steps so they can be compared side by side. Each has its average, lowest and "
              "highest for the whole time, how far it has moved from start to end, and a value for each step. Highest is given for each step too, because an average hides short peaks. null means nothing was recorded then.",
              needs=("devices",), devices=several("Up to 6 devices, by name or id.", 6),
              readings=several("Which graphs, by any part of their name, e.g. ['CPU', 'Disk']. All of them, if it's left out. A device's `graphs` lists them.", 12),
              hours=number("How far back to go.", 1, 8784, 24), start=START, end=END, steps=number("How many steps to cut the time into.", 2, MOST_STEPS, 48))
    async def readings(self, devices: list[str], readings: list[str] = (), hours: int | None = None, start: str = "", end: str = "", steps: int = 48) -> dict:
        """The graphs on device pages."""
        since, until = window(hours, start, end, 24, time.time())
        step, found = max(60, int((until - since) / steps)), {}
        for d in map(self._one, devices):
            limits, kept = {g["label"]: g["limits"] for g in d["gauges"]}, self.known.history.labels(d["id"])
            chosen = [one for one in kept if not readings or any(part.casefold() in one["label"].casefold() for part in readings)]
            if not kept:
                raise CantAnswer(f"{clean(d['name'])} has no graphs, because it doesn't send readings. `events` shows how it has been.")
            if not chosen:
                raise CantAnswer(f"{clean(d['name'])} has no graph like that. It has: {', '.join(one['label'] for one in kept[:60])}.")
            found |= {(d["key"], one["label"]): (d, one, limits.get(one["label"])) for one in chosen}
        if len(found) > MOST_GRAPHS:
            raise CantAnswer(f"That's {len(found)} graphs, and {MOST_GRAPHS} fit in one answer. Name fewer in `readings`: " + ", ".join(sorted({label for _, label in found})[:60]))
        count = max(1, -(-int(until - since) // step))
        graphs = await asyncio.to_thread(lambda: [self._graph(*one, since, until, step, count) for one in found.values()])
        return {"from": when(since), "to": when(until), "step_minutes": round(step / 60, 1), "note": "The first value is for the step that starts at `from`.", "graphs": graphs}

    def _graph(self, d: dict, one: dict, limits, since: float, until: float, step: int, count: int) -> dict:
        """One graph in equal steps. This reads from the disk, so it runs in a helper thread."""
        slots = self.known.history.stretch(d["id"], one["label"], since, until, step)
        about = {"device": d["name"], "device_id": d["key"], "reading": one["label"], "unit": one["unit"], "amber_and_red_from": limits}
        if not slots:
            return {**about, "nothing_recorded": True}
        average, lowest, highest = zip(*slots.values())
        rate = middle_line([(slot * step / DAY, value) for slot, (value, _, _) in slots.items()])
        return {**about, "average": statistics.fmean(average), "lowest": min(lowest), "highest": max(highest), "change_over_this_time": rate * (until - since) / DAY, "steps_with_nothing": count - len(slots),
                "average_by_step": [slots[i][0] if i in slots else None for i in range(count)], "highest_by_step": [slots[i][2] if i in slots else None for i in range(count)]}

    @question("What's unusual", "Compares the last few hours of every reading with the same hours on each of the 7 days before, and lists what's most out of the ordinary, whether or not it's a problem yet. Also says which devices have changed "
              "status more than they normally do. Good for 'why is it slow today?'.", hours=number("How many hours to look at.", 1, 24, 6), device=words(ONE_DEVICE + " Every device, if it's left out."))
    async def unusual(self, hours: int = 6, device: str = "") -> dict:
        """Not on any page: made for assistants."""
        now, devices = time.time(), [self._one(device)] if device else [d for d in self._devices() if d["stage"] not in ("offline", "unknown")]
        since = now - hours * 3600
        odd, looked_at, all_of_them = await asyncio.to_thread(self._odd_readings, devices, since, now)
        busy, wanted = [], {d["id"]: d for d in devices}
        lately, before = self.known.store.events_between(since, now), self.known.store.events_between(since - 7 * DAY, since)
        for one, d in wanted.items():
            count, usual = sum(e["device_id"] == one for e in lately), sum(e["device_id"] == one for e in before) * hours / (7 * 24)
            if count >= 3 and count > 3 * usual:
                busy.append({"device": d["name"], "device_id": d["key"], "changes": count, "usual_in_that_time": usual})
        return {"from": when(since), "to": when(now), "unusual_readings": odd[:40], "changing_more_than_usual": sorted(busy, key=lambda b: -b["changes"])[:20], "graphs_compared": looked_at,
                **({} if all_of_them else {"note": "There wasn't time to compare everything. Name a device to be sure about it."}),
                "how": "times_the_usual_wobble is how far the average is from the middle of the 7 days before, measured in how much those days differ from each other. 3 or more is listed."}

    def _odd_readings(self, devices: list[dict], since: float, now: float) -> tuple[list[dict], int, bool]:
        """Every reading that isn't like the same hours on other days, oddest first, how many were looked at, and whether that was all. Runs in a helper thread."""
        odd, looked_at, stop = [], 0, time.monotonic() + PATIENCE
        for d in devices:
            for one in self.known.history.labels(d["id"]):
                if time.monotonic() > stop:
                    return sorted(odd, key=lambda o: -o["times_the_usual_wobble"]), looked_at, False
                value, before = self.known.history.same_hours(d["id"], one["label"], since, now)
                looked_at += 1
                if value is None or len(before) < 3:
                    continue
                usual = statistics.median(before)
                least = 3.0 if one["unit"] == "%" else 2.0 if "°" in one["unit"] else max(abs(usual) * .1, .5)  # smaller differences than this mean nothing
                wobble = max(statistics.median(abs(b - usual) for b in before) * 1.4826, least)
                if (times := abs(value - usual) / wobble) >= 3:
                    odd.append({"device": d["name"], "device_id": d["key"], "reading": one["label"], "unit": one["unit"], "average_now": value, "usual": usual, "lowest_and_highest_day": [min(before), max(before)],
                                "days_compared": len(before), "times_the_usual_wobble": times})
        return sorted(odd, key=lambda o: -o["times_the_usual_wobble"]), looked_at, True

    @question("What changed, and when", "The log of every change of status, in order: what went wrong, what came back, and what each one said. For everything, or one device. Look here for things that happened together.",
              device=words(ONE_DEVICE + " Everything, if it's left out."), hours=number("How far back to go.", 1, 8784, 24), start=START, end=END)
    async def events(self, device: str = "", hours: int | None = None, start: str = "", end: str = "") -> dict:
        """Recent changes."""
        since, until = window(hours, start, end, 24, time.time())
        if device:
            one = self._one(device)
            rows = sorted((e for e in self.known.store.events(5000, one["id"]) if since <= e["ts"] <= until), key=lambda e: (e["ts"], e["id"]))
        else:
            rows = self.known.store.events_between(since, until)
        most = rows[:300]
        return {"from": when(since), "to": when(until), "events": [self._event(e) for e in most], **({"more": f"There are more. Ask again with start={when(most[-1]['ts'])}."} if len(rows) > len(most) else {})}

    @question("Log lines", "The latest lines from the logs of every machine that sends them, such as errors from Windows, a NAS or Home Assistant, or only one machine's, or only the lines with certain words in. These are the machines' own words. "
              "`events` is Box Beacon's log of what changed.",
              device=words(ONE_DEVICE + " Every machine, if it's left out."), search=words("Only lines with all of these words in."))
    async def logs(self, device: str = "", search: str = "") -> dict:
        """What's under Log on each device's page, all together."""
        only, wanted, found, quiet = self._one(device) if device else None, search.casefold().split(), [], 0
        for d in [only] if only else self._devices():
            real = self.known.store.devices.get(d["id"])
            lines = [line for line in map(clean, real.notes if real else []) if all(part in line.casefold() for part in wanted)]  # cleaned first, so searching can't be used to guess at what was hidden
            if lines:
                found.append({"device": d["name"], "device_id": d["key"], "status": WORDS[d["stage"]], "last_heard_from": when(d["last_seen"]), "lines": lines})
            else:
                quiet += 1
        return {"machines": found, "without_any": quiet, "note": "Each machine sends its latest few, and one that sends none may have nothing to report or no way to send them."}

    @question("The story of one event", "One event from start to finish: what it means in plain words, what to do, how long it lasted, how often it has happened lately, and what else went wrong within three minutes of it, with what that suggests.",
              needs=("event",), event=number("The event's number, from `events`.", 1, 2**53, 1))
    async def what_happened(self, event: int) -> dict:
        """The box that opens when an event is pressed."""
        story = self.known.story(event)
        if not story:
            raise CantAnswer("There's no event with that number. It may be too old. `events` lists the ones there are.")
        return {"device": story["name"], "device_id": short_key(story["device_id"]), "worst": WORDS.get(story["stage"], story["stage"]), "check": story["check"], "detail": story["detail"], "means": story["means"], "what_to_do": story["do"],
                "started": when(story["started"]), "ended": when(story["ended"]), "lasted": story["lasted"], "steps": [{"time": when(s["ts"]), "became": WORDS.get(s["stage"], s["stage"]), "said": s["summary"]} for s in story["steps"]],
                "times_in_7_days": story["week"], "times_in_30_days": story["month"], "connected_to": story["where"]["to_name"], "port": story["where"]["port"], "suggests": story["suggests"], "issue_number": story["issue"],
                "at_the_same_time": [{"device": o["name"], "device_id": short_key(o["id"]), "became": WORDS.get(o["stage"], o["stage"]), "said": o["summary"], "time": when(o["ts"]), "this_is_connected_through_it": o["through"]} for o in story["others"]]}

    @question("Issues", "Problems that needed someone: the open ones, or the last month's too. Give a `number` for one issue's whole story, with what it means, what to do, the comments people left, and when the same thing happened before.",
              number=number("One issue's number.", 1, 2**53, 1), device=words("Only this device's: " + ONE_DEVICE),
              status={"type": "string", "enum": ["open", "all"], "maxLength": 4, "description": "open, or all for the ones resolved in the last 30 days as well. Open, if it's left out."})
    async def issues(self, number: int | None = None, device: str = "", status: str = "open") -> dict:
        """The Issues page, and one issue's."""
        if number:
            try:
                i = self.known.issues.one(number)
            except KeyError:
                raise CantAnswer("There's no issue with that number. Leave it out to see the list.") from None
            means = self.known.meaning(i)
            return {**self._issue(i), "means": means["means"], "what_to_do": means["do"],
                    "story": [{"time": when(s["ts"]), "kind": "comment" if s["kind"] == "comment" else "note", "text": self._nobody(s["text"])} for s in i["story"]],
                    "same_thing_before": [{"number": e["id"], "opened": when(e["opened"]), "closed": when(e["closed"])} for e in i["earlier"]]}
        only = self._one(device)["id"] if device else ""
        rows = [self._issue(i) for i in self.known.issues.listing() if (status == "all" or i["status"] == "open") and only in ("", i["device_id"])]
        return {"found": len(rows), "issues": rows}

    # ------------------------------------------------------------------ the network
    @question("Switches and their ports", "Every switch, with how many ports are in use and which have errors. Name a switch for each of its ports: what's in it, its speed, and damaged data in the last 24 hours, which nearly always means a bad cable.",
              switch=words("One switch, by any part of its name."))
    async def switches(self, switch: str = "") -> dict:
        """The Switches pages."""
        everything = self.known.switches()
        if not switch:
            return {"switches": [{"name": s["name"], "model": s["model"], "address": s["address"], "status": WORDS.get(s["stage"], "unknown"), "problem": "" if s["stage"] == "ok" else s["summary"], "connected_to": s["where"]["to_name"],
                                  "port_there": s["where"]["port"], "devices_behind_it": s["behind"], "ports": len(s.get("ports") or []), "ports_in_use": sum(bool(p["up"]) for p in s.get("ports") or []),
                                  "ports_with_errors": [{"port": p["number"], "errors_24h": p["errors"]} for p in s.get("ports") or [] if p.get("errors")]} for s in everything]}
        near = [s for s in everything if switch.casefold() == s["name"].casefold()] or [s for s in everything if switch.casefold() in s["name"].casefold()]
        if len(near) != 1:
            raise CantAnswer(("Several switches are" if near else "No switch is") + f" called that. There are: {', '.join(clean(s['name']) for s in (near or everything)[:40]) or 'none'}.")
        s, ports = near[0], []
        for p in s.get("ports") or []:
            on = s["on"].get(p["number"], {})
            ports.append({"port": p["number"], "label": p.get("called", ""), "in_use": bool(p["up"]), "speed_mbps": p.get("speed") or None, "device": on.get("name", ""), "address": on.get("address", ""), "vlan": p.get("vlan") or None,
                          "errors_24h": p.get("errors") or 0, **({"port_is_a_guess": True} if on.get("filled") else {})})
        return {"name": s["name"], "model": s["model"], "status": WORDS.get(s["stage"], "unknown"), "firmware": s.get("version", ""), "readings_now": s.get("gauges") or {}, "ports": ports}

    @question("The internet, and power cuts", "Whether the internet is up, how quickly it answers, every dropout with whether the office's own router was still there, speed tests against what the provider promised, and power cuts.", days=number("How many days back.", 1, 365, 30))
    async def internet(self, days: int = 30) -> dict:
        """The Internet page, with the power cuts."""
        line, tests = self.known.internet.view(days=days), lambda rows: [{"time": when(t["ts"]), "down_mbps": t["down"], "up_mbps": t["up"], "problem": t["problem"]} for t in rows]
        return {"up": line["up"], "since": when(line["since"]), "response_ms": line["response"], "provider": line["provider"] or line["provider_found"], "promised_down_mbps": line["promised_down"], "promised_up_mbps": line["promised_up"],
                "watched_since": when(line["watched_since"]), "dropouts_in_all": line["totals"]["count"], "minutes_down_in_all": line["totals"]["seconds"] / 60,
                "dropouts": [{"start": when(d["start"]), "end": when(d["end"]), "seconds": round(d["seconds"]), "own_router": {"fine": "was still there", "gone": "was gone too"}.get(d["router"], "not known")} for d in line["dropouts"]],
                "speed_tests": tests(line["tests"]), "power_cuts": [{"went": when(p["went"]), "back": when(p["back"]), "seconds": round(p["seconds"]), "stayed_on": [d["name"] for d in p["stayed"]], "never_came_back": [d["name"] for d in p["gone"]]}
                                                                  for p in self.known.power_cuts(time.time() - days * DAY)]}

    # ------------------------------------------------------------------ looking after it
    @staticmethod
    def _update(u: dict) -> dict:
        """One line of the Updates page."""
        return {"device": u["name"], "what": u["title"], "kind": u["kind"], "why": u["why"], "now": u["now"], "new": u["new"], "waiting_since": when(u["since"]), "names": [str(n.get("name", n)) if isinstance(n, dict) else str(n) for n in u["names"]][:12],
                "someone_chose_to_skip_it": bool(u["skipped"])}

    @question("Updates, support and certificates", "What needs looking after: updates that are waiting on each device with the security ones first, systems and equipment whose maker has stopped fixing them or soon will, and website certificates with when each runs out.")
    async def upkeep(self) -> dict:
        """The Updates, Too old and Certificates pages."""
        order = ("security", "restart", "update")
        updates = sorted((u for u in self.known.patches()["rows"] if u["why"] in order), key=lambda u: order.index(u["why"]))
        return {"updates": [self._update(u) for u in updates],
                "support": [{"what": o["what"] or o["name"], "devices": [d["name"] for d in o["devices"]][:20], "state": o["state"], "ends": o["ends"], "why": o["why"]} for o in self.known.too_old() if o["state"] != "ok"],
                "certificates": [{"site": c["name"], "address": c["where"], "expires": when(c["expires"]), "status": WORDS.get(c["level"], c["level"]), "says": c["words"], "issuer": c["issuer"]} for c in self.known.certificates()]}

    @staticmethod
    def _container(c: dict) -> dict:
        """One container."""
        return {"name": c["name"], "image": c["image"], "status": WORDS[c["stage"]], "says": c["words"], "since": when(c["since"]), "restarts": c["restarts"], "group": c["group"], "ports": c["ports"]}

    @question("Containers", "Every machine running Docker, and each of its containers: whether it's running, since when, how many times it has restarted, and its image.")
    async def containers(self) -> dict:
        """The Containers page."""
        return {"machines": [{"name": h["name"], "device_id": short_key(h["id"]), "status": WORDS[h["stage"]], "system": h["os"], "containers": [self._container(c) for c in h["containers"]]} for h in self.known.hosts()]}

    @question("Smart things and rooms", "Smart plugs, lights, heating and the like: which room each is in, whether it's on and since when, and what it's using. Only looks: nothing can be switched from here.", room=words("Only this room or floor, by any part of its name."))
    async def smart_things(self, room: str = "") -> dict:
        """The Building and IoT pages."""
        plan = self.known.building.view()
        rooms = {r["id"]: (floor["name"], r["name"]) for floor in plan["floors"] for r in floor["rooms"]}
        rows = []
        for t in plan["things"]:
            place = rooms.get(t["at"], ("", ""))
            if t["group"] == "smart" and room.casefold() in " ".join(place).casefold():
                rows.append({"name": t["name"], "type": t["kind"], "make": t["maker"], "floor": place[0], "room": place[1], "on": t["on"], "status": WORDS[t["stage"]], "since": when(t["since"]), "watts_now": t.get("watts"), "watt_hours_today": t.get("today_wh"),
                             "on_longer_than_usual": bool(t.get("left_on"))})
        return {"found": len(rows), "things": rows, "rooms": [" / ".join(names) for names in rooms.values()], "not_placed_yet": len(plan["loose"])}

    @question("Cloud storage and costs", "Azure and AWS: how big each storage account or bucket is and how much it has grown in a month, and what the cloud costs by service and by day, with where this month is heading.",
              month=words("A month, e.g. 2026-11. This one, if it's left out.", 7))
    async def cloud(self, month: str = "") -> dict:
        """The Cloud pages."""
        store, costs = self.known.cloud.storage_view(), self.known.cloud.costs_view(month=month)
        if not store["connected"] and not costs["connected"]:
            return {"connected": False, "note": "No cloud is connected to this Box Beacon."}
        return {"connected": True, "storage": [{"name": r["name"], "cloud": r["kind"], "region": r["where"], "gigabytes": r["bytes"] / 1e9, "grew_gigabytes": r["grew"] / 1e9 if r["grew"] is not None else None, "since": when(r["since"]), "files": r["files"]} for r in store["rows"]],
                "costs": {"currency": costs["currency"], "month": costs["month"], "so_far": costs["total"], "heading_for": costs["heading"], "budget": costs["budget"], "by_service": [{"service": s, "cost": c} for s, c in costs["services"]],
                          "by_day": [{"day": d, "cost": c} for d, c in costs["days"]], "other_months": costs["months"]} if costs["connected"] else None}

    # ------------------------------------------------------------------ asking
    async def ask(self, name: str, given) -> str:
        """The answer to one question, as JSON. CantAnswer when it can't be, with what to ask instead."""
        asked = QUESTIONS.get(name)
        if not asked:
            raise CantAnswer(f"There's no question called {str(name)[:60]!r}. There are: {', '.join(QUESTIONS)}.")
        return fitted(tidy(await asked.ask(self, **checked(asked, given))))
