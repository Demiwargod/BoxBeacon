"""
The API behind Settings → Licence.

What it does:
    GET    /api/licence            the trial or licence, what it covers, and which devices are watched
    PUT    /api/licence            {"key": "..."}: start using a key
    DELETE /api/licence            stop using it here, so another Box Beacon can
    POST   /api/licence/check      ask the licence service again now
    PUT    /api/licence/devices    {"watch": ["agent:pi5", ...]}: choose which are watched, when there are too many

    All of it is for admins: app/users.py decides, before a request gets here.

What uses it: app/main.py adds these to the web server.
What it needs: app/licence.py, app/allowance.py and app/editions.py.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .allowance import Allowance
from .editions import FEATURES, FREE_DAYS, FREE_DEVICES
from .licence import AWAY_DAYS, Licence, LicenceProblem


def routes(licence: Licence, allowance: Allowance, counted, stops, changed, read_json) -> APIRouter:
    """The routes. The rest are functions from app/main.py: `counted(limit)` lists the devices that count towards the licence, `stops()`
    says what the free edition would switch off here, and `changed()` makes a change count at once."""
    api = APIRouter()

    def limit() -> int | None:
        """How many devices to choose from the list: what's covered now or, during the trial, what will be after it, so that can be got ready."""
        plan = licence.plan()
        return FREE_DEVICES if plan.kind == "trial" else plan.devices

    def view() -> dict:
        """What the page shows."""
        rows = counted(limit())
        return {**licence.view(), "features": [{"key": key, "name": name, "about": about} for key, (name, about) in FEATURES.items()], "stops": stops(), "count": len(rows), "rows": rows, "limit": limit(),
                "free_devices": FREE_DEVICES, "free_days": FREE_DAYS, "away_days": AWAY_DAYS}

    @api.get("/api/licence")
    async def get_licence():
        """How things stand."""
        return view()

    @api.put("/api/licence")
    async def use_key(request: Request):
        """Start using a key."""
        try:
            await licence.use((await read_json(request)).get("key"))
        except LicenceProblem as why:
            raise HTTPException(400, str(why))
        changed()
        return view()

    @api.delete("/api/licence")
    async def let_go():
        """Stop using the key here."""
        if not licence.kept["key"]:
            raise HTTPException(404, "There's no key here to stop using.")
        try:
            await licence.let_go()
        except LicenceProblem as why:
            raise HTTPException(400, str(why))
        changed()
        return view()

    @api.post("/api/licence/check")
    async def check_now():
        """Ask again now, for someone who has just put their licence right."""
        licence.next_look = 0.0
        await licence.look()
        changed()
        return view()

    @api.put("/api/licence/devices")
    async def choose_devices(request: Request):
        """Which devices are watched, when the licence doesn't cover them all."""
        most, wanted = limit(), (await read_json(request)).get("watch")
        if most is None:
            raise HTTPException(400, "Everything is being watched, so there's nothing to choose.")
        if not isinstance(wanted, list):
            raise HTTPException(400, "Choose which devices to watch.")
        try:
            allowance.choose([str(one) for one in wanted], most)
        except ValueError as why:
            raise HTTPException(400, str(why))
        changed()
        return view()

    return api
