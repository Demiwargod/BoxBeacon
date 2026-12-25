"""
The API for other programs, under /api/v1/. Look only, never change.

What it does:
    GET /api/v1/summary         how many of everything, and whether the internet is up
    GET /api/v1/devices         every device: what it is, how it is, its readings and what it's plugged into
    GET /api/v1/devices/{id}    one of them
    GET /api/v1/issues          open issues, or all of the last month's with ?status=all
    GET /api/v1/switches        every switch, and what's on each port
    GET /api/v1/internet        dropouts and speed tests, ?days=30

    It needs a key from Settings, Other programs, or someone signed in.
    app/main.py checks that, before a request gets here.

    Other people's programs depend on these names, so they're a promise:
    something can be added, but nothing may be renamed or taken away without
    starting a /api/v2/. They're written out here, apart from the dashboard's
    own, so changing a page can't change this by accident.

What uses it: app/main.py adds these to the web server.
What it needs: the functions named in routes().
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException

STATUS = {"ok": "ok", "warn": "warning", "crit": "critical", "purple": "critical", "down": "down", "offline": "offline", "unknown": "unknown", "resting": "not_watched"}


def when(ts: float | None) -> str | None:
    """A time every program understands, e.g. "2026-12-24T14:02:00Z"."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)) if ts else None


def routes(state, mac_of, place_of, about, issues, switches, internet, version: str) -> APIRouter:
    """The routes. All but the last are functions from app/main.py, named after what they give."""
    api = APIRouter(prefix="/api/v1")

    def device(d: dict) -> dict:
        """One device, in the words this API promises."""
        place = place_of(d["id"])
        return {"id": d["id"], "name": d["name"], "type": d["type"], "area": d["area"], "make": d["maker"], "model": d["model"], "address": d["address"], "mac": mac_of(d["id"]),
                "status": STATUS[d["stage"]], "problem": "" if d["stage"] == "ok" else d["summary"], "since": when(d["since"]), "last_seen": when(d["last_seen"]),
                "connected_to": place["to_name"], "port": place["port"], "where": about(d["id"])["place"],
                "readings": [{"name": g["label"], "value": g["value"], "unit": g["unit"].strip()} for g in d["gauges"]],
                "checks": [{"name": c["name"], "status": STATUS[c["status"]], "detail": c["detail"]} for c in d["checks"]]}

    def issue(i: dict) -> dict:
        """One issue."""
        return {"id": i["id"], "device_id": i["device_id"], "device": i["device_name"], "check": i["check_name"], "detail": i["detail"], "level": STATUS[i["level"]], "status": i["status"],
                "opened": when(i["opened"]), "closed": when(i["closed"]), "owner": i["owner"], "comments": i["comments"], "muted": bool(i["quiet"])}

    @api.get("/summary")
    async def summary():
        """The numbers at the top of the Overview."""
        now, line = state(), internet(7)
        counts = {word: 0 for word in dict.fromkeys(STATUS.values())}
        for stage, count in now["stages"].items():
            counts[STATUS[stage]] += count
        return {"version": version, "time": when(time.time()), "devices": len(now["devices"]), "status": counts, "open_issues": now["menu"]["issues"]["open"], "internet_up": line["up"]}

    @api.get("/devices")
    async def devices():
        """Every device."""
        return {"devices": [device(d) for d in state()["devices"]]}

    @api.get("/devices/{device_id:path}")
    async def one_device(device_id: str):
        """One device, by its id."""
        found = next((d for d in state()["devices"] if d["id"] == device_id), None)
        if not found:
            raise HTTPException(404, "There's no device with that id.")
        return device(found)

    @api.get("/issues")
    async def issue_list(status: str = "open"):
        """Open issues, or with ?status=all, the last month's resolved ones too."""
        if status not in ("open", "all"):
            raise HTTPException(400, "status is open or all.")
        return {"issues": [issue(i) for i in issues() if status == "all" or i["status"] == "open"]}

    @api.get("/switches")
    async def switch_list():
        """Every switch, and each of its ports."""
        rows = []
        for s in switches():
            ports = []
            for p in s.get("ports") or []:
                on = s["on"].get(p["number"], {})
                ports.append({"number": p["number"], "in_use": bool(p["up"]), "speed_mbps": p.get("speed") or None, "device": on.get("name", ""), "device_id": on.get("device", ""),
                              "address": on.get("address", ""), "mac": on.get("mac", ""), "guessed": bool(on.get("filled")), "vlan": p.get("vlan") or None, "errors_24h": p.get("errors") or 0})
            rows.append({"id": s["id"], "name": s["name"], "model": s["model"], "address": s["address"], "ports": ports})
        return {"switches": rows}

    @api.get("/internet")
    async def line(days: int = 30):
        """Whether it's up, and its record."""
        if not 1 <= days <= 365:
            raise HTTPException(400, "days is from 1 to 365.")
        now = internet(days)
        return {"up": now["up"], "since": when(now["since"]), "response_ms": now["response"],
                "dropouts": [{"start": when(d["start"]), "end": when(d["end"]), "seconds": round(d["seconds"]), "own_router": d["router"] or "unknown"} for d in now["dropouts"]],
                "speed_tests": [{"time": when(t["ts"]), "down_mbps": t["down"], "up_mbps": t["up"]} for t in now["tests"] if t["down"] is not None]}

    return api
