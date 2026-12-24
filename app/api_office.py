"""
The API behind the pages an office keeps, prints or hands to someone.

What it does:
    GET    /api/too-old                what its maker has stopped fixing
    PUT    /api/too-old/{key}          {"says": "ok", "old" or "", "until": "2029-06"}: what a person found out
    GET    /api/reports/cyber          how ready this looks for Cyber Essentials
    PUT    /api/notes/{device}         {"place", "note"}: where a device is, and what to know about it
    GET    /api/reports/away           what to do when it breaks and nobody who knows is here
    PUT    /api/away                   {"people", "provider_phone", "first", "wall"}
    GET    /api/reports/handover       everything the next person needs
    PUT    /api/handover               {"passwords", "handover"}
    GET    /api/reports/stickers       a code to stick on each device, ?type=printer
    GET    /api/reported/{device}      what someone sees when they scan one
    POST   /api/reported               {"device", "what"}: something's wrong with it

    Everyone signed in can look, and say something is broken. Admins and power
    users can answer, and write things down. The two pages of notes are for
    admins. app/users.py decides, before a request gets here.

What uses it: app/main.py adds these to the web server.
What it needs: app/too_old.py, app/cyber.py, app/written_down.py, app/qr.py
and the functions named in routes().
"""

from __future__ import annotations

import time
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request

from .issues import REPORTED, Issues
from .qr import qr_code
from .settings import Settings
from .too_old import CHECKED_ON, TooOld
from .written_down import WrittenDown, words

MOST_STICKERS = 210          # ten sheets
MOST_REPORTS = 10            # from one person in an hour


def routes(settings: Settings, issues: Issues, too_old: TooOld, written: WrittenDown, facts, read_json) -> APIRouter:
    """The routes. `facts` is an object from app/main.py with a function for everything these pages need to know."""
    api = APIRouter()
    reported: dict[str, list[float]] = {}  # who has reported something -> when, in the last hour

    def old_view() -> dict:
        """The Too old page."""
        rows = facts.too_old()
        return {"rows": rows, "checked_on": CHECKED_ON, "count": too_old.count(rows)}

    def device_or_404(device_id: str):
        """A device Box Beacon watches."""
        if device := facts.device(device_id):
            return device
        raise HTTPException(404, "That device isn't here any more.")

    @api.get("/api/too-old")
    async def get_too_old():
        """The list."""
        return old_view()

    @api.put("/api/too-old/{key:path}")
    async def answer(key: str, request: Request):
        """What a person found out about one line of it."""
        body = await read_json(request)
        row = next((r for r in facts.too_old() if r["key"] == key), None)
        if not row:
            raise HTTPException(404, "That isn't on the list any more.")
        request.state.named = row["name"]
        try:
            too_old.answer(key, str(body.get("says") or ""), str(body.get("until") or ""), request.state.user["name"])
        except ValueError as why:
            raise HTTPException(400, str(why))
        return old_view()

    @api.get("/api/reports/cyber")
    async def get_cyber():
        """Cyber Essentials."""
        return facts.cyber()

    # ------------------------------------------------------------ written down
    @api.put("/api/notes/{device_id:path}")
    async def set_note(device_id: str, request: Request):
        """Where a device is, and what to know about it."""
        body = await read_json(request)
        device_or_404(device_id)
        try:
            return written.set_about(device_id, body.get("place"), body.get("note"))
        except ValueError as why:
            raise HTTPException(400, str(why))

    def away_view() -> dict:
        """The page for when nobody who knows is here."""
        devices, provider = facts.devices(), settings.values["internet"]["provider"]
        said = written.all
        call = lambda person: qr_code(f"tel:{''.join(c for c in person['phone'] if c.isdigit() or c == '+')}", f"Call {person['name']}")  # noqa: E731
        wall = facts.wall_link() if said["wall"] else ""
        return {"office": facts.title(), "steps": written.steps(devices, facts.main_switch(), provider), "careful": written.careful(devices), "first": said["first"], "wall": said["wall"],
                "people": [{**person, "code": call(person)} for person in said["people"]], "provider": provider, "provider_phone": said["provider_phone"],
                "wall_code": qr_code(wall, "Open the wall screen") if wall else "", "wall_on": bool(facts.wall_link())}

    @api.get("/api/reports/away")
    async def get_away():
        """What to try, and who to call."""
        return away_view()

    @api.put("/api/away")
    async def set_away(request: Request):
        """Who to call, and what to read first."""
        try:
            written.set_away(await read_json(request))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return away_view()

    def handover_view() -> dict:
        """The handover pack."""
        return {**facts.handover(), "passwords": written.all["passwords"], "handover": written.all["handover"], "people": written.all["people"], "made": time.time()}

    @api.get("/api/reports/handover")
    async def get_handover():
        """Everything the next person needs, but never a password."""
        return handover_view()

    @api.put("/api/handover")
    async def set_handover(request: Request):
        """What the next person should know, and where the passwords are."""
        try:
            written.set_handover(await read_json(request))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return handover_view()

    # ------------------------------------------------------------ scan to report
    @api.get("/api/reports/stickers")
    async def get_stickers(type: str = "", device: str = ""):
        """A code for each device of a type, or for one. Scanning it opens a page to say what's wrong."""
        link = settings.link()
        rows = [(one, name, kind) for one, name, kind in facts.devices() if (one == device if device else kind == type)]
        return {"link": link, "stickers": [{"id": one, "name": name, "place": written.about(one)["place"], "code": qr_code(f"{link}/#report/{quote(one, safe='')}", f"Report a problem with {name}") if link else ""}
                                           for one, name, _ in rows[:MOST_STICKERS]], "more": max(0, len(rows) - MOST_STICKERS)}

    @api.get("/api/reported/{device_id:path}")
    async def scanned(device_id: str):
        """What someone sees when they scan one: how it is now, and what's already known."""
        device = device_or_404(device_id)
        known = [issue for issue in issues.listing() if issue["device_id"] == device_id and issue["status"] == "open"]
        return {**device, **written.about(device_id), "known": [{"id": i["id"], "what": i["detail"] if i["check_name"] == REPORTED else f"{i['check_name']}: {i['detail']}", "since": i["opened"], "owner": i["owner"]} for i in known]}

    @api.post("/api/reported")
    async def report(request: Request):
        """Something's wrong with it. It becomes an issue, and whoever gets alerts is told."""
        body, who, now = await read_json(request), request.state.user["name"], time.time()
        device = device_or_404(str(body.get("device") or ""))
        try:
            what = words(body.get("what"), 500, "What's wrong", lines=True)
        except ValueError as why:
            raise HTTPException(400, str(why))
        if len(what) < 3:
            raise HTTPException(400, "Say what's wrong with it, in a few words.")
        lately = [at for at in reported.get(who, []) if now - at < 3600]
        if len(lately) >= MOST_REPORTS:
            raise HTTPException(429, "That's a lot of reports in an hour. Tell someone in person if it's urgent.")
        reported[who] = [*lately, now]
        return {"issue": issues.raise_by_hand(device["id"], device["name"], device["area"], REPORTED, what, who), "told": facts.somebody_is_told()}

    return api
