"""
The API behind the Switches page, Find switches, the Map, and what's connected to a device or running on it.

What it does:
    GET    /api/network/switches        every switch: its ports, and what's on each one
    GET    /api/network/map             the map, ready to draw. ?narrow=1 is the version for a phone
    GET    /api/network/port            ?switch=...&port=23: what would go under a switch added there
    GET    /api/network/connected/{id}  what's connected to one device, and what runs on it
    GET    /api/containers              every machine with Docker, and the containers on it
    GET    /api/switch-finder           Find switches: your read-only name, and the three lists
    POST   /api/switch-finder/look      look for switches now
    POST   /api/switch-finder/try       {"host": "192.168.1.2"}: ask one address
    PUT    /api/switch-finder/names     {"name", "also"}: use your own read-only names
    POST   /api/switch-finder/ignore    {"host"}: that one isn't a switch
    POST   /api/switches                add a switch that can't be asked
    PUT    /api/switches/{id}           change what was said about it, or what you call any switch
    DELETE /api/switches/{id}           stop watching a switch
    POST   /api/switches/{id}/ports     {"name", "port"}: say what's plugged into it. "port" can be empty
    PUT    /api/switches/{id}/ports     {"thing", "port"}: which port something on it is in
    DELETE /api/switches/{id}/ports/{name id}   take away a name someone put on a port
    PUT    /api/joins/{id}              {"to", "port"}: what something is plugged into. An empty "to" works it out again
    POST   /api/joins/fine              {"switch", "port"}: there's no hidden switch on this port

    Everyone signed in can look at the first five. The rest are for admins,
    because the read-only name is a kind of password.

What uses it: app/main.py adds these to the web server.
What it needs: app/network.py, app/switch_finder.py and app/settings.py.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from .network import Network, told_id
from .settings import PORT_SPEEDS, Settings
from .switch_finder import EVERYONES, MODELS, SwitchFinder


def routes(settings: Settings, network: Network, finder: SwitchFinder, watch_changed, forget_device, unifi_addresses, hosts, read_json) -> APIRouter:
    """The routes. The last few are functions from app/main.py, named after what they do."""
    api = APIRouter()

    async def body_of(request: Request) -> dict:
        """What was sent, as a dictionary."""
        return await read_json(request)

    # ------------------------------------------------------------ looking
    @api.get("/api/network/switches")
    async def get_switches():
        """Every switch and its ports."""
        return network.switches_view()

    @api.get("/api/network/map")
    async def get_map(narrow: int = 0):
        """The map."""
        return network.map_view(bool(narrow))

    @api.get("/api/network/port")
    async def on_port(switch: str, port: str):
        """What's on one port now, by name."""
        return {"names": network.hidden_behind(switch, port)}

    @api.get("/api/network/connected/{device_id:path}")
    async def connected_to(device_id: str):
        """What's connected to one device."""
        return network.connected_view(device_id)

    @api.get("/api/containers")
    async def get_containers():
        """Every machine with Docker, and the containers on it."""
        return {"hosts": hosts()}

    # ------------------------------------------------------------ finding
    def leave_out() -> set[str]:
        """Addresses not worth asking: UniFi's own kit, switches added by hand, and those already answering."""
        switches = settings.values["switches"]
        return unifi_addresses() | {s["host"] for s in switches["told"] if s["host"]}

    def finder_view() -> dict:
        """What Find switches shows."""
        view, switches = network.switches_view(), settings.values["switches"]
        entries = {f"switch:{s['id']}": s for s in switches["watch"]}
        done = [{**{k: row[k] for k in ("id", "name", "model", "address", "stage", "summary", "where", "version")}, "ports": len(row["ports"]), "used": sum(p["up"] for p in row["ports"]),
                 "has_list": row["has_list"], "guessable": entries[row["id"]]["snmp"] == EVERYONES, "called": entries[row["id"]]["name"]}
                for row in view["switches"] if row["kind"] == "asked" and row["id"] in entries]
        waiting = [{"id": i, "name": s["name"] or s["host"], "address": s["host"]} for i, s in entries.items() if i not in {d["id"] for d in done}]
        answering = {s["host"] for s in switches["watch"]}
        return {"name": settings.snmp_name(), "also": switches["also"], "progress": finder.progress, "looked_at": finder.looked_at, "others": finder.others,
                "need": finder.need_something(leave_out() | answering), "done": done, "waiting": waiting, "told": [r for r in view["switches"] if r["kind"] == "told"],
                "unifi": sum(r["kind"] == "unifi" for r in view["switches"]), "hidden": view["hidden"], "addresses": len(finder.addresses()), "speeds": PORT_SPEEDS,
                "models": [dict(zip(("make", "model", "ports", "speed", "uplinks", "uplink_speed", "poe"), m)) for m in MODELS]}

    @api.get("/api/switch-finder")
    async def get_finder():
        """What's been found, and what each one needs."""
        return finder_view()

    @api.post("/api/switch-finder/look")
    async def look():
        """Look for switches, in the background. The page watches the progress."""
        if not finder.addresses():
            raise HTTPException(400, "Box Beacon doesn't know what's on your network yet. Type the address of a switch below, or set up the scan on New devices.")
        if not finder.progress:
            async def go() -> None:
                """Look, and start watching whatever answered."""
                if await finder.look(leave_out()):
                    await watch_changed()
                network.changed()
            look.task = asyncio.create_task(go())  # kept, or Python may tidy the task away while it runs
            await asyncio.sleep(0)                 # so the answer already says it's looking
        return finder_view()

    @api.post("/api/switch-finder/try")
    async def try_one(request: Request):
        """Ask one address, and say what happened."""
        host = str((await body_of(request)).get("host") or "").strip()
        if not finder._usable(host):
            raise HTTPException(400, f"'{host}' isn't an address on your own network. Use one like 192.168.1.2.")
        if finder.progress:
            raise HTTPException(409, "It's still looking. Try again in a moment.")
        found = await finder.look(set(), [host])
        if found:
            await watch_changed()
        network.changed()
        return {**finder_view(), "tried": {"host": host, "answered": bool(found), "other": bool(finder.others)}}

    @api.put("/api/switch-finder/names")
    async def set_names(request: Request):
        """Use your own read-only name, and others to try."""
        body = await body_of(request)
        try:
            settings.set_snmp_names(body.get("name"), body.get("also"))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return finder_view()

    @api.post("/api/switch-finder/ignore")
    async def ignore(request: Request):
        """Stop listing something that isn't a switch."""
        settings.not_a_switch(f"host|{str((await body_of(request)).get('host') or '')[:60]}")
        return finder_view()

    # ------------------------------------------------------------ switches added by hand, and names
    def things_now() -> dict:
        """Everything on the network this moment, including what has only just appeared."""
        network.changed()
        return network.picture()[1]

    def join(thing_id: str, to: str, port: str) -> None:
        """Say what something is plugged into."""
        things = things_now()
        if to and to not in things:
            raise ValueError("Choose what it's plugged into from the list.")
        settings.set_behind(thing_id, to, set(things), port)
        network.changed()

    @api.post("/api/switches")
    async def add_switch(request: Request):
        """Add a switch that can't be asked."""
        body = await body_of(request)
        try:
            to = str(body.get("to") or "")
            if to and to not in things_now():
                raise ValueError("Choose what it's plugged into from the list.")
            entry = settings.save_told_switch(body)
            join(told_id(entry), to, str(body.get("port") or ""))
        except ValueError as why:
            raise HTTPException(400, str(why))
        network.changed()
        await watch_changed()
        return {"id": told_id(entry)}

    @api.put("/api/switches/{switch_id}")
    async def change_switch(switch_id: str, request: Request):
        """Change what was said about a switch added by hand, or what you call one that answers."""
        body, (kind, _, ident) = await body_of(request), switch_id.partition(":")
        try:
            if kind == "told":
                settings.save_told_switch(body, ident)
                if "to" in body:
                    join(switch_id, str(body.get("to") or ""), str(body.get("port") or ""))
            else:
                settings.rename_switch(ident, body.get("name"))
        except ValueError as why:
            raise HTTPException(400, str(why))
        network.changed()
        await watch_changed()
        return {"id": switch_id}

    @api.delete("/api/switches/{switch_id}")
    async def remove_switch(switch_id: str):
        """Stop watching a switch."""
        if not settings.remove_switch(switch_id.partition(":")[2]):
            raise HTTPException(404, "That switch isn't on the list any more.")
        await watch_changed()
        forget_device(switch_id)
        network.changed()
        return {"ok": True}

    # ------------------------------------------------------------ what's in each port
    def a_switch(switch_id: str) -> dict:
        """A switch as the Switches page has it now."""
        row = next((r for r in network.switches_view()["switches"] if r["id"] == switch_id), None)
        if row is None:
            raise HTTPException(404, "That switch isn't on the list any more.")
        return row

    @api.post("/api/switches/{switch_id}/ports")
    async def put_on_switch(switch_id: str, request: Request):
        """Say what's plugged into a switch. A name Box Beacon knows moves that device there. Any other is kept as a name."""
        body = await body_of(request)
        a_switch(switch_id)
        name, port = " ".join(str(body.get("name") or "").split()), str(body.get("port") or "")
        try:
            known = network.called(name) if name else ""
            if known and known != switch_id:
                join(known, switch_id, port)
            else:
                settings.name_on_port(name, switch_id, port)
        except ValueError as why:
            raise HTTPException(400, str(why))
        network.changed()
        return {"known": bool(known)}

    @api.put("/api/switches/{switch_id}/ports")
    async def move_on_switch(switch_id: str, request: Request):
        """Say which port something on a switch is in, or that nobody knows."""
        body, row = await body_of(request), a_switch(switch_id)
        thing, port = str(body.get("thing") or ""), str(body.get("port") or "")
        try:
            if thing.startswith("n-"):
                if not settings.move_named(thing, port):
                    raise HTTPException(404, "That name isn't there any more.")
            elif thing and thing == row["where"]["to"]:
                settings.set_way_out(switch_id, port)
            elif thing not in things_now():
                raise HTTPException(404, "That isn't on the network any more.")
            else:
                join(thing, switch_id, port)
        except ValueError as why:
            raise HTTPException(400, str(why))
        network.changed()
        return {"ok": True}

    @api.delete("/api/switches/{switch_id}/ports/{name_id}")
    async def take_name_away(switch_id: str, name_id: str):
        """Take away a name someone put on a port."""
        if not settings.move_named(name_id, None):
            raise HTTPException(404, "That name isn't there any more.")
        network.changed()
        return {"ok": True}

    # ------------------------------------------------------------ what's plugged into what
    @api.put("/api/joins/{thing_id:path}")
    async def move(thing_id: str, request: Request):
        """Say what something is plugged into, or let Box Beacon work it out again."""
        body = await body_of(request)
        if thing_id not in things_now():
            raise HTTPException(404, "That isn't on the map any more.")
        try:
            join(thing_id, str(body.get("to") or ""), str(body.get("port") or ""))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return {"ok": True}

    @api.post("/api/joins/fine")
    async def fine(request: Request):
        """There's no hidden switch on this port."""
        body = await body_of(request)
        settings.not_a_switch(f"{str(body.get('switch') or '')[:80]}|{str(body.get('port') or '')[:12]}")
        network.changed()
        return {"ok": True}

    return api
