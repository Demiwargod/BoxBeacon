"""
The API behind the Building and IoT pages.

What it does:
    GET    /api/building          the floors and rooms, everything in them, and what isn't on the plan
    PUT    /api/building/places   {"places": [{"id", "room", "x", "y"}]}: where things are. Without a room it's left off the plan, and
                                  {"id", "auto": true} gives it back to Box Beacon
    PUT    /api/building/names    {"id", "name"}: call something by another name, or by its own again when that's empty
    PUT    /api/building/floors   {"floors": [...]}: the plan, as somebody drew it
    DELETE /api/building/floors   forget what was drawn, and go back to the plan made from names
    POST   /api/building/rooms    {"name", "floor"}: one more room, where there's space for it
    POST   /api/building/shape    {"shape": "l", "names": [...]}: those rooms in a ready shape, to look at. Nothing is saved

    GET    /api/makes             how each make of smart thing is getting on
    PUT    /api/makes             {"on": false}: leave smart things alone altogether
    POST   /api/makes/look        ask all of them again now
    POST   /api/makes/meross      {"email", "password", "code"}: fetch the names and the key. The password isn't kept
    POST   /api/makes/tplink      {"email", "password"}: kept only as a mixture that nobody could sign in with
    POST   /api/makes/hue         after the button on a Hue Bridge has been pressed
    DELETE /api/makes/{key}       forget what's kept for a make, and what was read with it

    Everyone signed in can look at the building. Admins and power users can say
    where things are and what they're called. Everything else is for admins.
    app/users.py decides, before a request gets here.

What uses it: app/main.py adds these to the web server.
What it needs: app/building.py, app/smart_things.py and the functions named in routes().
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .building import Building
from .readers import hue, meross, tplink
from .readers.base import NeedsPerson
from .settings import Settings
from .smart_things import SmartThings

MOST_TYPED = 200  # letters in an email address or a password


def routes(settings: Settings, building: Building, smart: SmartThings, read_now, read_json) -> APIRouter:
    """The routes. `read_now()` asks every smart thing again, and `read_json(request)` reads what was sent."""
    api = APIRouter()

    # ------------------------------------------------------------ the building
    @api.get("/api/building")
    async def get_building():
        """All of it."""
        return building.view()

    @api.put("/api/building/places")
    async def put_places(request: Request):
        """Where things are."""
        places = (await read_json(request)).get("places")
        try:
            moved = building.put(places if isinstance(places, list) else [])
        except ValueError as why:
            raise HTTPException(400, str(why))
        request.state.named = ", ".join(moved)  # for the change log
        return building.view()

    @api.put("/api/building/names")
    async def put_name(request: Request):
        """What something is called."""
        body = await read_json(request)
        try:
            building.rename(str(body.get("id") or ""), str(body.get("name") or ""))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return building.view()

    @api.put("/api/building/floors")
    async def put_floors(request: Request):
        """The plan, as somebody drew it."""
        try:
            building.draw((await read_json(request)).get("floors"))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return building.view()

    @api.delete("/api/building/floors")
    async def start_again():
        """Back to the plan that's made from names."""
        building.start_again()
        return building.view()

    @api.post("/api/building/rooms")
    async def post_room(request: Request):
        """One more room."""
        body = await read_json(request)
        try:
            building.add_room(str(body.get("name") or ""), str(body.get("floor") or ""))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return building.view()

    @api.post("/api/building/shape")
    async def post_shape(request: Request):
        """These rooms, laid out in one of the ready shapes."""
        body = await read_json(request)
        names = body.get("names")
        try:
            return {"rooms": building.shape(str(body.get("shape") or ""), names if isinstance(names, list) else [])}
        except ValueError as why:
            raise HTTPException(400, str(why))

    # ------------------------------------------------------------ the makes
    def makes_view() -> dict:
        """The Makes page. What's saved for a make never leaves here: only that there is something."""
        saved, rows, things = settings.values["smart"], [], smart.view()
        at_home = smart.readers[0]
        for reader in smart.readers[1:]:
            own = [thing for thing in things if thing["through"] == reader.name]
            there = [thing for thing in things if thing["through"] == at_home.name and thing["maker"] in reader.makers]
            called = {one.address: one.name for one in reader.found}
            rows.append({**reader.view(), "read": len(own), "through_home": len(there), "connected": bool(saved.get(reader.key)), "locked": [{"name": called.get(address, address), "address": address, "why": why} for address, why in reader.locked.items()],
                         "names": [{"name": thing["name"], "icon": thing["icon"], "stage": thing["stage"], "on": thing["on"], "watts": thing["watts"]} for thing in own][:200]})
            if reader.key == "tplink":
                rows[-1]["older"] = reader.older
            if reader.key == "hue":
                rows[-1]["bridges"] = [{"name": one.name, "address": one.address, "connected": (one.mac or one.address) in saved["hue"].get("bridges", {})} for one in reader.found]
        return {"on": saved["on"], "home": {"connected": bool(at_home.saved().get("url")), "read": sum(thing["through"] == at_home.name for thing in things), "problem": at_home.problem}, "makes": rows}

    def typed(body: dict, name: str, what: str) -> str:
        """Something that has to be typed."""
        text = str(body.get(name) or "")
        if not text.strip() or len(text) > MOST_TYPED:
            raise HTTPException(400, f"Type the {what} first.")
        return text if name == "password" else text.strip()

    @api.get("/api/makes")
    async def get_makes():
        """How each make is getting on."""
        return makes_view()

    @api.put("/api/makes")
    async def switch_makes(request: Request):
        """Read smart things, or leave them alone."""
        on = (await read_json(request)).get("on")
        if not isinstance(on, bool):
            raise HTTPException(400, 'Send {"on": true} or {"on": false}.')
        settings.set_smart(on)
        await read_now()
        return makes_view()

    @api.post("/api/makes/look")
    async def look_again():
        """Ask all of them now, rather than in half a minute."""
        await read_now()
        return makes_view()

    @api.post("/api/makes/meross")
    async def meross_names(request: Request):
        """Fetch the names and the key from the owner's Meross account."""
        body = await read_json(request)
        email, password = typed(body, "email", "email address"), typed(body, "password", "password")
        try:
            found = await meross.sign_in(email, password, str(body.get("code") or "").strip()[:12], transport=smart.reader("meross").to_makers)
        except NeedsPerson as why:
            raise HTTPException(400, str(why))
        if not found["things"]:
            raise HTTPException(400, "That sign-in worked, but there's nothing in the account. Add your plugs in the Meross app first.")
        settings.save_make("meross", found)
        await read_now()
        return makes_view()

    @api.post("/api/makes/tplink")
    async def tplink_sign_in(request: Request):
        """Keep a mixture of the owner's TP-Link sign-in, if any of the plugs takes it."""
        body = await read_json(request)
        before, reader = settings.values["smart"]["tplink"], smart.reader("tplink")
        settings.save_make("tplink", tplink.mix(typed(body, "email", "email address"), typed(body, "password", "password")))
        await read_now()
        if reader.locked and all(why == tplink.WRONG for why in reader.locked.values()) and len(reader.locked) == len(reader.found) - reader.older:
            settings.save_make("tplink", before)
            raise HTTPException(400, "None of them took that sign-in. Type it just as it is in the Tapo or Kasa app: capital letters count, in the email address as well.")
        return makes_view()

    @api.post("/api/makes/hue")
    async def hue_button():
        """Ask each Hue Bridge that isn't connected for a key. It only gives one just after its button has been pressed."""
        reader = smart.reader("hue")
        keys = dict(settings.values["smart"]["hue"].get("bridges", {}))
        waiting = [one for one in reader.found if (one.mac or one.address) not in keys or one.address in reader.locked]
        if not waiting:
            raise HTTPException(400, "There's no Hue Bridge here that needs connecting. A new one is found within the hour, or press Scan now on New devices.")
        why = ""
        for one in waiting:
            try:
                keys[one.mac or one.address] = await hue.pair(reader.client, one.address)
            except NeedsPerson as problem:
                why = str(problem)
        if keys == settings.values["smart"]["hue"].get("bridges", {}):
            raise HTTPException(400, why)
        settings.save_make("hue", {"bridges": keys})
        await read_now()
        return makes_view()

    @api.delete("/api/makes/{key}")
    async def forget_make(key: str, request: Request):
        """Forget what's kept for a make."""
        if key not in ("meross", "hue", "tplink"):
            raise HTTPException(404, "There's nothing kept for that.")
        request.state.named = smart.reader(key).name
        settings.save_make(key, {})
        smart.forget_all_of(key)
        await read_now()
        return makes_view()

    return api
