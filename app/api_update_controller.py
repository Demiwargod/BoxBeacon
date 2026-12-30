"""
The API behind Assist, Update controller.

What it does:
    GET    /api/updates-plan                      everything the screens show
    GET    /api/updates-plan/month?ahead=1        a month of the plan, as weeks
    PUT    /api/updates-plan                      change the groups' times, the waits, the places or the delays
    PUT    /api/updates-plan/machines/{device}    a machine's group, place, and whether it repeats 2 weeks later
    POST   /api/updates-plan/machines/{device}/allow     make the line to paste on it
    DELETE /api/updates-plan/machines/{device}/allow     take it back
    POST   /api/updates-plan/pause                {"paused": true}. Carrying on again needs a sign-in code
    POST   /api/updates-plan/hold                 {"name", "hold": true, "why"}: stop one update everywhere
    POST   /api/updates-plan/early                {"name", "early": true}: send one early, still in order
    POST   /api/updates-plan/clear                after a failure: it's been put right
    POST   /api/updates-plan/accept               after a failure: it's a one-off, {"why"}
    GET    /api/updates-plan/runs/{ident}/log     everything the installer printed
    GET    /api/enrol/updates/{system}            the helper, for a machine with a one-time code
    POST   /api/enrol/updates                     the helper joins, with its code

    Only admins can use any of these but the last two, which need a code
    instead. Pausing never asks for anything: it has to be quick.

What uses it: app/main.py adds these to the web server.
What it needs: app/update_controller.py, app/update_plan.py and app/update_helpers.py.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

from . import update_plan as plans
from .secure_agents import AgentError
from .thresholds import number
from .update_controller import UpdateController
from .update_helpers import UpdateHelpers

LISTED = 40       # the names of the others, at most
NAMED = 25        # security updates listed by name on each machine. The rest are counted
DELAYS, TIMES = (1, 4, 8, 24), (0, 1, 2, 3, 5)


def check_groups(given, old: dict) -> dict:
    """The four groups' times, or a clear refusal."""
    out = {}
    for name in plans.GROUPS:
        one = {**old[name], **{k: v for k, v in (given.get(name) or {}).items() if k in ("week", "day", "from", "until")}} if isinstance(given, dict) and isinstance(given.get(name) or {}, dict) else None
        if not one or one["week"] not in (1, 2, 3, 4) or one["day"] not in range(7) or isinstance(one["week"], bool) or isinstance(one["day"], bool):
            raise ValueError("Choose a week from first to fourth, and a day.")
        start, end = plans.clock(one["from"]), plans.clock(one["until"])
        length = ((end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)) % 1440
        if length < 60:
            raise ValueError(f"Give {plans.NAMES[name]} at least an hour.")
        out[name] = {"week": one["week"], "day": one["day"], "from": f"{start:%H:%M}", "until": f"{end:%H:%M}"}
    return out


def check_places(given) -> dict:
    """The places, with their working hours and time zones, or a clear refusal."""
    if not isinstance(given, dict) or not 1 <= len(given) <= 40:
        raise ValueError("There has to be at least one place, and 40 at most.")
    out, names = {}, set()
    for key, place in given.items():
        name = " ".join(str(place.get("name") if isinstance(place, dict) else "").split())
        if not isinstance(place, dict) or not str(key).isalnum() or len(key) > 20 or not 1 <= len(name) <= 40 or any(ch in "<>" or ord(ch) < 32 for ch in name):
            raise ValueError("Give each place a name of 1 to 40 characters.")
        if name.casefold() in names:
            raise ValueError(f"There are two places called {name}. Give one another name.")
        names.add(name.casefold())
        days = place.get("days")
        if not isinstance(days, list) or any(d not in range(7) or isinstance(d, bool) for d in days):
            raise ValueError("Choose the working days again.")
        opens, shuts = plans.clock(place.get("open")), plans.clock(place.get("shut"))
        if opens == shuts and days:
            raise ValueError(f"{name} opens and closes at the same time. Change one of them.")
        plans.zone(str(place.get("zone")))
        out[str(key)] = {"name": name, "days": sorted(set(days)), "open": f"{opens:%H:%M}", "shut": f"{shuts:%H:%M}", "zone": str(place["zone"])}
    return out


def routes(control: UpdateController, helpers: UpdateHelpers, could, two_step, read_json) -> APIRouter:
    """The routes. `could()` gives every machine that could say yes: (id, name, "linux" or "windows", its system in words, how many updates its agent sees, how many for security)."""
    api, settings = APIRouter(), control.settings

    def choose(**changes) -> None:
        """Keep what somebody chose."""
        settings.values["update_plan"] = {**settings.values["update_plan"], **changes}
        settings.save()

    def refuse(problem: Exception) -> HTTPException:
        """A refusal in words."""
        return HTTPException(problem.status if isinstance(problem, AgentError) else 400, str(problem))

    def sure(request: Request, body: dict) -> str:
        """Who's asking, once they've typed the number from their phone, if they use one."""
        person = request.state.user
        if two_step.on(person["id"]) and not two_step.check(person["id"], str(body.get("code") or "")):
            raise HTTPException(403, "That number isn't right. Type the 6 numbers your phone shows now.")
        return person["name"]

    # ------------------------------------------------------------------ what the screens show
    def window(turn: plans.Window | None) -> dict | None:
        """A turn, in the machine's own time."""
        return {"at": turn.start.timestamp(), "day": f"{plans.DAYS[turn.start.weekday()]} {turn.start.day} {plans.MONTHS[turn.start.month - 1]}", "time": f"{turn.start:%H:%M}", "again": turn.again} if turn else None

    def lines(device: str, now: float) -> list[dict]:
        """What one machine is missing, a line for each security update, and one for the others that go in together."""
        waiting, plan, out, others = control.waiting(device), control.plan, [], {}
        for update, turn in zip(waiting, control.goes_in(device, waiting, now)):
            held = plan["held"].get(update["name"])
            line = {"name": update["name"], "count": 1, "security": update["security"], "days": max(0, int((now - update["seen"]) // 86400)), "goes": window(turn), "held": held, "early": update["name"] in plan["early"],
                    "late": bool(turn and update["security"] and turn.start.timestamp() - update["seen"] > plans.AT_MOST * 86400), "new": update["new"] if control.facts.system(device) != "windows" else ""}   # Windows only has a long code for it
            if (update["security"] and len(out) < NAMED) or held or line["early"]:
                out.append(line)
            else:
                key = (turn.start if turn else None, update["security"])
                if key in others:
                    others[key]["count"] += 1
                    others[key]["names"].append(line["name"])
                    others[key]["days"] = max(others[key]["days"], line["days"])
                else:
                    others[key] = {**line, "others": True, "names": [line["name"]]}
                    out.append(others[key])
        return out

    def report(now: float) -> list[dict]:
        """The patch report: every machine, what it's missing, and when that goes in."""
        said_yes, plan, out = helpers.allowed(), control.plan, []
        for device, name, system, words, seen, security in could():
            allowed, heard = device in said_yes, control.heard.get(device, {})
            mine, missing = control.machine(device), lines(device, now) if allowed else []
            last = next(iter(control.runs("device = ? AND ended IS NOT NULL", (device,), 1)), None)
            failed = bool(control.block and device in {control.block["device"], *(control.run(r)["device"] for r in control.block["also"])})
            accepted = bool(last and last["status"] == "failed" and {u["name"] for u in last["updates"]} & {u["name"] for u in heard.get("waiting", [])})
            state = ("not allowed" if not allowed else "quiet" if not heard or now - heard["at"] > 86400 else "failed" if failed else "accepted" if accepted else "none" if not missing else "late" if any(m["late"] for m in missing)
                     else "planned" if any(m["goes"] for m in missing) else "held")
            first = min((m["goes"] for m in missing if m["goes"]), key=lambda g: g["at"], default=None)
            out.append({"id": device, "name": name, "system": system, "words": words, "allowed": allowed, "state": state, "group": mine["group"], "place": plan["places"][mine["place"]]["name"], "missing": missing,
                        "count": sum(m["count"] for m in missing) if allowed else seen, "security": sum(m["count"] for m in missing if m["security"]) if allowed else security, "days": max((m["days"] for m in missing), default=0), "goes": first, "heard": heard.get("at"),
                        "stage": heard.get("stage", ""), "last": {"id": last["id"], "status": last["status"], "ended": last["ended"], "count": len(last["updates"])} if last else None})
        order = ("failed", "accepted", "not allowed", "quiet", "late", "planned", "held", "none")
        return sorted(out, key=lambda m: (order.index(m["state"]), m["name"].casefold()))

    def come_out(rows: list[dict]) -> list[dict]:
        """The same, a line for each update: how many machines have it, and what's happening to it."""
        out: dict[str, dict] = {}
        for machine in rows:
            for line in machine["missing"]:
                key = "" if line.get("others") else line["name"]
                one = out.setdefault(key or f"others {line['security']}", {"name": line["name"] if key else "", "count": 0, "security": line["security"], "days": 0, "held": line["held"], "early": line["early"], "late": False, "machines": [], "names": set(), "goes": None})
                one["names"] |= set(line.get("names") or [line["name"]])
                one["days"], one["late"] = max(one["days"], line["days"]), one["late"] or line["late"]
                if machine["name"] not in one["machines"]:   # its others can go in on two different days
                    one["machines"].append(machine["name"])
                if line["goes"] and (not one["goes"] or line["goes"]["at"] < one["goes"]["at"]):
                    one["goes"] = {**line["goes"], "group": machine["group"]}
        for one in out.values():
            one.update(count=len(one["names"]), names=sorted(one["names"])[:LISTED])
        return sorted(out.values(), key=lambda u: (not u["name"], not u["security"], -u["days"], u["name"]))

    def view(now: float | None = None) -> dict:
        """Everything the screens show."""
        now, plan, rows = now or time.time(), control.plan, report(now or time.time())
        inside = {name: [m for m in rows if m["allowed"] and m["group"] == name] for name in plans.GROUPS}
        place, groups = next(iter(plan["places"].values())), []
        today = datetime.fromtimestamp(now, plans.zone(place["zone"])).date()
        for name in plans.GROUPS:
            group = plan["groups"][name]
            again = [m["name"] for m in inside[name] if control.machine(m["id"])["again"]]
            days = [day for day, _ in zip((d for d, repeat in plans.turn_days(group, False, today)), range(3))]
            repeats = [day for day, _ in zip((d for d, repeat in plans.turn_days(group, True, today) if repeat), range(3))] if again else []
            groups.append({"id": name, "name": plans.NAMES[name], **group, "dates": [f"{d.day} {plans.MONTHS[d.month - 1]}" for d in days], "again": again, "again_dates": [f"{d.day} {plans.MONTHS[d.month - 1]}" for d in repeats], "says": plans.verdict(plan, name),
                           "machines": [{"id": m["id"], "name": m["name"], "words": m["words"], "place": m["place"], "again": control.machine(m["id"])["again"]} for m in inside[name]]})
        return {"on": plan["on"], "paused": plan["paused"], "wait_days": plan["wait_days"], "security_waits": plan["security_waits"], "groups": groups, "covered": covered(rows, plan), "delay": plan["delay"],
                "places": [{"id": key, **p, "now": f"{datetime.fromtimestamp(now, plans.zone(p['zone'])):%H:%M}", "overlaps": plans.overlaps(plan, p), "machines": [m["name"] for m in rows if m["allowed"] and control.machine(m["id"])["place"] == key]} for key, p in plan["places"].items()],
                "worked_out": "places" not in settings.values["update_plan"], "report": rows, "updates": come_out(rows), "results": [shown(r) for r in control.runs(most=60)], "block": blocked(now), "next": soonest(now), "asking": put_off(plan, now), "delay_choices": {"hours": DELAYS, "times": TIMES}}

    def put_off(plan: dict, now: float) -> list[dict]:
        """The machines somebody has put off, or been asked at: how often, how many are left, and when it asks again."""
        out = []
        for device, kept in control.asking.items():
            if device in helpers.allowed() and (kept["used"] or kept["shown"]):
                out.append({"id": device, "name": control.facts.name(device), "used": kept["used"], "left": max(0, plan["delay"]["times"] - kept["used"]), "again": kept["until"] if kept["until"] > now else None, "since": kept["since"]})
        return sorted(out, key=lambda m: m["name"].casefold())

    def covered(rows: list[dict], plan: dict) -> dict:
        """How old a security update can be before it goes in, on machines whose updates can come out on any day."""
        linux = [m for m in rows if m["allowed"] and m["system"] == "linux"]
        once = [m["name"] for m in linux if not control.machine(m["id"])["again"]]
        return {"once": once, "once_days": plans.oldest(plan["groups"]["bronze"], False, plan["wait_days"], True), "days": plans.oldest(plan["groups"]["bronze"], True, plan["wait_days"], plan["security_waits"]), "any": bool(linux), "limit": plans.AT_MOST}

    def shown(run: dict) -> dict:
        """One machine's turn, without the long log."""
        return {k: v for k, v in run.items() if k not in ("whole", "outside", "looks")} | {"group_name": plans.NAMES[run["group"]], "has_log": bool(run.get("whole"))}

    def blocked(now: float) -> dict | None:
        """What stopped everything, or None."""
        if not control.block:
            return None
        run = control.run(control.block["run"])
        limit = min((u["seen"] for d in control.machines() for u in control.waiting(d) if u["security"]), default=None)
        return {**{k: v for k, v in control.block.items() if k != "reminded"}, "result": shown(run), "one_off": control.one_off(run), "limit": limit + plans.AT_MOST * 86400 if limit else None}

    def soonest(now: float) -> dict | None:
        """Which group goes next, and when."""
        turns = [(turn.start, control.machine(d)["group"], turn) for d in control.machines() if (turn := control.next_turn(d, now))]
        first = min(turns, key=lambda t: (t[0], plans.GROUPS.index(t[1])), default=None)
        return {"group": plans.NAMES[first[1]], **window(first[2])} if first else None

    @api.get("/api/updates-plan")
    async def get_plan():
        """All of it."""
        return view()

    @api.get("/api/updates-plan/month")
    async def month(ahead: int = 0):
        """One month, as weeks of days."""
        plan = control.plan
        today = datetime.fromtimestamp(time.time(), plans.zone(next(iter(plan["places"].values()))["zone"])).date()
        year, number_ = divmod(today.year * 12 + today.month - 1 + max(0, min(ahead, 24)), 12)
        repeating = {control.machine(d)["group"] for d in control.machines() if control.machine(d)["again"]}
        return {"name": f"{plans.MONTHS[number_]} {year}", "month": number_ + 1, "today": today.isoformat(), "weeks": plans.calendar(year, number_ + 1, plan, repeating)}

    # ------------------------------------------------------------------ choosing
    @api.put("/api/updates-plan")
    async def change(request: Request):
        """Change the times, the waits, the places or the delays."""
        body, plan, new = await read_json(request), control.plan, {}
        try:
            if "groups" in body:
                new["groups"] = check_groups(body["groups"], plan["groups"])
            if "places" in body:
                new["places"] = check_places(body["places"])
                lost = {m.get("place") for m in plan["machines"].values()} - set(new["places"]) - {None}
                if lost:
                    raise ValueError("Move the machines out of that place first.")
            if "wait_days" in body:
                days = number(body["wait_days"])
                if days is None or not 0 <= days <= 30:
                    raise ValueError("Wait between 0 and 30 days.")
                new["wait_days"] = int(days)
            if "security_waits" in body:
                new["security_waits"] = body["security_waits"] is True
            if "delay" in body:
                given = body["delay"] if isinstance(body["delay"], dict) else {}
                if given.get("hours") not in DELAYS or given.get("times") not in TIMES or given.get("always_off") not in ("ask", "restart"):
                    raise ValueError("Choose how long it can be put off, and how many times.")
                new["delay"] = {k: given[k] for k in ("hours", "times", "always_off")}
        except ValueError as problem:
            raise refuse(problem)
        choose(**new, since=time.time())
        return view()

    @api.put("/api/updates-plan/machines/{device:path}")
    async def change_machine(device: str, request: Request):
        """Put a machine in a group or a place, or have it repeat."""
        body, plan = await read_json(request), control.plan
        if device not in helpers.allowed():
            raise HTTPException(404, "That machine isn't on the list any more.")
        mine = {**control.machine(device), **{k: body[k] for k in ("group", "place", "again") if k in body}}
        if mine["group"] not in plans.GROUPS or mine["place"] not in plan["places"]:
            raise HTTPException(400, "Choose one of the groups, and one of the places.")
        choose(machines={**plan["machines"], device: {"group": mine["group"], "place": mine["place"], "again": mine["again"] is True}}, since=time.time())
        return view()

    @api.post("/api/updates-plan/machines/{device:path}/allow")
    async def allow(device: str):
        """The line to paste on a machine, so that it says yes itself."""
        machine = next((m for m in could() if m[0] == device), None)
        if not machine:
            raise HTTPException(404, "That machine isn't on the list any more.")
        try:
            return {"name": machine[1], "system": machine[2], "line": helpers.line(helpers.ask(device, machine[1], machine[2]), machine[2])}
        except AgentError as problem:
            raise refuse(problem)

    @api.delete("/api/updates-plan/machines/{device:path}/allow")
    async def take_back(device: str):
        """Box Beacon doesn't update that one any more. It's told when it next asks, and looks after itself again."""
        helpers.take_back(device)
        control.forget(device)
        return view()

    # ------------------------------------------------------------------ stopping, holding and hurrying
    @api.post("/api/updates-plan/pause")
    async def pause(request: Request):
        """Stop everything, or carry on."""
        body = await read_json(request)
        choose(paused={"by": request.state.user["name"], "at": time.time()} if body.get("paused") is True else sure(request, body) and None)
        return view()

    def listed(body: dict, name: str, what: dict) -> dict:
        """One update added to the held ones or the early ones, or taken off."""
        asked = str(body.get("name") or "")
        if not any(asked == u["name"] for h in control.heard.values() for u in h["waiting"]) and asked not in control.plan[name]:
            raise HTTPException(404, "No machine is missing that one any more.")
        kept = {k: v for k, v in control.plan[name].items() if k != asked}
        return {name: {**kept, asked: what} if what else kept}

    @api.post("/api/updates-plan/hold")
    async def hold(request: Request):
        """Stop one update everywhere, or let it go."""
        body = await read_json(request)
        what = {"by": request.state.user["name"], "at": time.time(), "why": " ".join(str(body.get("why") or "").split())[:200]} if body.get("hold") is True else {}
        choose(**listed(body, "held", what))
        return view()

    @api.post("/api/updates-plan/early")
    async def early(request: Request):
        """Send one early: tonight, still in order and still with every check. Or back to the plan."""
        body = await read_json(request)
        choose(**listed(body, "early", {"by": sure(request, body), "at": time.time()} if body.get("early") is True else {}))
        return view()

    # ------------------------------------------------------------------ after a failure
    @api.post("/api/updates-plan/clear")
    async def clear(request: Request):
        """It's been put right."""
        try:
            control.clear(sure(request, await read_json(request)))
        except ValueError as problem:
            raise refuse(problem)
        return view()

    @api.post("/api/updates-plan/accept")
    async def accept(request: Request):
        """It's a one-off."""
        body = await read_json(request)
        try:
            control.accept(sure(request, body), str(body.get("why") or ""))
        except ValueError as problem:
            raise refuse(problem)
        return view()

    @api.get("/api/updates-plan/runs/{ident}/log")
    async def whole_log(ident: str):
        """Everything the installer printed, and the machine's own log entries."""
        run = control.run(ident)
        if not run or not run.get("ended"):
            raise HTTPException(404, "That isn't kept any more.")
        entries = "\n".join(f"{datetime.fromtimestamp(line['at'], timezone.utc):%Y-%m-%d %H:%M:%S} UTC  {line['from']}  {line['text']}" for line in sorted(run.get("log", []), key=lambda e: e["at"]))
        return PlainTextResponse(f"{run['name']}, {run['id']}\n\nLog entries\n{entries}\n\nWhat the installer printed\n{run.get('whole', '')}\n", headers={"Content-Disposition": f'attachment; filename="updates-{ident}.txt"'})

    # ------------------------------------------------------------------ a machine says yes
    @api.get("/api/enrol/updates/{system}")
    async def helper_program(system: str, request: Request):
        """The helper, for a machine holding a one-time code (checked here, used up when it joins)."""
        try:
            if helpers.find_waiting(request.headers.get("x-enrol-code", ""))["system"] != system:
                raise AgentError("That line is for another kind of machine.", 403)
        except AgentError as problem:
            raise refuse(problem)
        return PlainTextResponse(helpers.program(system), media_type="text/plain; charset=utf-8")

    @api.post("/api/enrol/updates")
    async def join(request: Request):
        """The helper swaps its code for a certificate."""
        body = await read_json(request)
        try:
            return helpers.join(str(body.get("code", "")), body.get("csr", ""))
        except AgentError as problem:
            raise refuse(problem)

    return api
