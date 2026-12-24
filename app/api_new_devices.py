"""
The API behind the New devices screen: scanning, adding and ignoring.

What it does:
    GET    /api/scan            what's on the network that isn't watched, each with its heading and group
    PUT    /api/scan            {"networks": "192.168.1.0/24, 192.168.2.0/24", "auto": true}
    POST   /api/scan/start      scan now
    POST   /api/scan/ignore     {"address", "ignored": true}, or {"addresses": [...]} for several
    POST   /api/checks          watch something with nothing to install
    POST   /api/checks/many     {"addresses": [...]}: watch several things that were found, under the names and types they show
    POST   /api/checks/stop     {"devices": [...]}: stop watching several things added this way
    POST   /api/checks/linux    a one-time line that adds a Pi or Linux machine

What uses it: app/main.py adds these to the web server.
What it needs: the parts named in routes() below.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from .collectors.watched import device_id_of
from .mailer import HOST
from .pi_installer import PiCodes, check_name, fingerprint_of, install_line, program
from .scan import NetworkScan
from .settings import MAX_CHECKS, Settings


def routes(settings: Settings, scan: NetworkScan, codes: PiCodes, look_for_ups, scan_view, scanned, watch_changed, choose_type, forget_device, dashboard_url, agent_token, token_can_be_guessed, read_json) -> APIRouter:
    """The routes. Everything after `codes` is a function from app/main.py, named after what it does."""
    api = APIRouter()

    @api.get("/api/scan")
    async def get_scan():
        """What's been found and isn't watched."""
        return scan_view()

    @api.put("/api/scan")
    async def save_scan(request: Request):
        """Choose the networks, and whether to look every hour."""
        body = await read_json(request)
        try:
            settings.set_scan(body.get("networks"), bool(body.get("auto")))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return scan_view()

    @api.post("/api/scan/start")
    async def start_scan():
        """Scan now, in the background. The page watches the progress."""
        if not settings.values["scan"]["networks"]:
            raise HTTPException(400, "Type the network to scan first, e.g. 192.168.1.0/24.")
        if not scan.progress:
            scan.progress = (0, 1)  # shown until the scan works out how many addresses there are

            async def go() -> None:
                """Clear the placeholder, then scan."""
                scan.progress = None
                await scan.scan()
                scanned()
            start_scan.task = asyncio.create_task(go())  # kept, or Python may tidy the task away while it runs
        return scan_view()

    @api.post("/api/scan/ignore")
    async def ignore(request: Request):
        """Hide things that were found, or bring them back."""
        body = await read_json(request)
        several = body.get("addresses")
        try:
            for address in several if isinstance(several, list) else [body.get("address")]:
                scan.ignore(str(address), bool(body.get("ignored")))
        except KeyError:
            raise HTTPException(404, "That isn't on the list any more.")
        return scan_view()

    @api.post("/api/checks")
    async def add_check(request: Request):
        """Start watching something with nothing to install."""
        body = await read_json(request)
        host = str(body.get("host") or "").strip()
        if body.get("type") == "ups" and HOST.match(host) and await look_for_ups([host]):
            return scan_view()  # it can say how its battery is, which is a lot more than whether it's answering
        try:
            check = settings.add_check(body.get("name", ""), body.get("how", ""), body.get("host", ""), body.get("port"), body.get("url", ""),
                                       scan.macs.get(str(body.get("host") or "").strip(), ""))
            choose_type(check, str(body.get("type") or ""))
        except ValueError as why:
            raise HTTPException(400, str(why))
        await watch_changed()
        return scan_view()

    @api.post("/api/checks/many")
    async def add_many(request: Request):
        """Watch several things that were found, all at once. What they're called and what they are is what the list shows."""
        asked = (await read_json(request)).get("addresses")
        wanted = set(map(str, asked if isinstance(asked, list) else []))
        found = [item for item in scan_view()["new"] if item["address"] in wanted]
        if not found:
            raise HTTPException(404, "Those aren't on the list any more.")
        if any(item["steps"] != "watch" for item in found):
            raise HTTPException(400, "Computers and Pis need a line pasted on each one, so add those one at a time.")
        space = MAX_CHECKS - len(settings.values["watch"]["checks"])
        if len(found) > space:
            raise HTTPException(400, f"You can watch up to {MAX_CHECKS} things this way, so there's room for {space} more.")
        try:
            added = settings.add_checks([{"name": item["name"], "host": item["address"], "mac": item["mac"], "type": item["suggested"]} for item in found], device_id_of)
        except ValueError as why:
            raise HTTPException(400, str(why))
        await watch_changed()
        return {**scan_view(), "added": len(added)}

    @api.post("/api/checks/stop")
    async def stop_many(request: Request):
        """Stop watching several things, and forget their graphs and history."""
        asked = (await read_json(request)).get("devices")
        stopped = settings.remove_checks(set(map(str, asked if isinstance(asked, list) else [])), device_id_of)
        if not stopped:
            raise HTTPException(404, "Those aren't being watched any more.")
        await watch_changed()
        for device_id in stopped:
            forget_device(device_id)
        return {"stopped": len(stopped)}

    @api.post("/api/checks/linux")
    async def add_linux(request: Request):
        """A one-time line to paste on a Raspberry Pi or Linux machine."""
        url = dashboard_url()
        if not agent_token():
            raise HTTPException(400, "Set AGENT_TOKEN in the .env file first: it's how agents prove who they are.")
        if token_can_be_guessed():
            raise HTTPException(400, "First change AGENT_TOKEN: the one you have can be guessed. Settings → Agents says how.")
        if not url:
            raise HTTPException(400, "First save the address machines use to reach Box Beacon, in Settings → Agents.")
        try:
            name = check_name((await read_json(request)).get("name"))
            return {"line": install_line(url, codes.add(name), fingerprint_of(program(url, agent_token(), name)))}
        except ValueError as why:
            raise HTTPException(400, str(why))

    return api
