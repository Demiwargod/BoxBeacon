"""
The API behind graphs, certificates, New devices, email alerts and history settings.

What it does:
    GET    /api/history/{device id}?label=CPU&span=month   one graph, and what else can be graphed
    GET    /api/certificates            every certificate, soonest to run out first
    POST   /api/certificates            {"name", "address"}: check another website
    PUT    /api/certificates            {"amber": 14, "red": 3}
    POST   /api/certificates/check      read them all again now
    DELETE /api/certificates/{id}
    GET    /api/scan                    what's on the network that isn't watched
    PUT    /api/scan                    {"networks": "192.168.1.0/24", "auto": true}
    POST   /api/scan/start              scan now
    POST   /api/scan/ignore             {"address", "ignored": true}
    POST   /api/checks                  watch something with nothing to install
    POST   /api/checks/linux            a one-time line that adds a Pi or Linux machine
    PUT    /api/behind/{device id}      {"behind": "..."}: what it's connected through
    GET, PUT /api/settings/email, POST /api/settings/email/test
    GET, PUT /api/settings/history

What uses it: app/main.py adds these to the web server.
What it needs: the parts named in routes() below.
"""

from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, HTTPException, Request

from .certs import Certificates
from .history import RANGES, History
from .mailer import MailProblem, Outbox, page, send
from .pi_installer import PiCodes, install_line
from .scan import NetworkScan
from .settings import Settings


def routes(settings: Settings, history: History, certificates: Certificates, scan: NetworkScan, outbox: Outbox,
           codes: PiCodes, scan_view, watch_changed, choose_type, dashboard_url, agent_token, known_devices, issue_for, read_json) -> APIRouter:
    """The routes. The last few arguments are functions from app/main.py, named after what they do."""
    api = APIRouter()

    # ------------------------------------------------------------ graphs
    @api.get("/api/history/{device_id:path}")
    async def graph(device_id: str, label: str = "", span: str = "day"):
        """The points for one graph. Without a label, just the list of what can be graphed."""
        if span not in RANGES:
            raise HTTPException(400, "Choose day, week, month or year.")
        labels = history.labels(device_id)
        points = await asyncio.to_thread(history.graph, device_id, label, span) if label else []
        now = time.time()
        return {"labels": labels, "label": label, "span": span, "from": now - RANGES[span], "to": now, "points": points}

    @api.get("/api/settings/history")
    async def get_history():
        """The limits, and how much space is used."""
        return {**settings.values["history"], "usage": history.usage()}

    @api.put("/api/settings/history")
    async def save_history(request: Request):
        """Change the limits. They're applied straight away."""
        try:
            settings.set_history(await read_json(request))
        except ValueError as why:
            raise HTTPException(400, str(why))
        history.tidy()
        return {**settings.values["history"], "usage": history.usage()}

    # ------------------------------------------------------------ certificates
    def certificates_view() -> dict:
        """What the Certificates screen shows."""
        limits = settings.values["certificates"]
        return {"rows": [{**row, "issue": issue_for(row["device_id"])} for row in certificates.rows()], "amber": limits["amber"], "red": limits["red"]}

    @api.get("/api/certificates")
    async def get_certificates():
        """Every certificate."""
        return certificates_view()

    @api.post("/api/certificates")
    async def add_site(request: Request):
        """Add a website, and read its certificate at once."""
        body = await read_json(request)
        try:
            site = settings.add_site(body.get("name", ""), body.get("address", ""))
        except ValueError as why:
            raise HTTPException(400, str(why))
        await certificates.check(only=f"{site['host']}:{site['port']}")
        await watch_changed()
        return certificates_view()

    @api.put("/api/certificates")
    async def certificate_limits(request: Request):
        """Choose when to warn."""
        body = await read_json(request)
        try:
            settings.set_certificate_limits(body.get("amber"), body.get("red"))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return certificates_view()

    @api.post("/api/certificates/check")
    async def check_certificates():
        """Read every certificate again."""
        certificates.found.clear()
        await certificates.check()
        return certificates_view()

    @api.delete("/api/certificates/{site_id}")
    async def remove_site(site_id: str):
        """Stop checking a website that was added."""
        try:
            settings.remove_site(site_id)
        except ValueError as why:
            raise HTTPException(404, str(why))
        await watch_changed()
        return certificates_view()

    # ------------------------------------------------------------ New devices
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
            start_scan.task = asyncio.create_task(go())  # kept, or Python may tidy the task away while it runs
        return scan_view()

    @api.post("/api/scan/ignore")
    async def ignore(request: Request):
        """Hide something found, or bring it back."""
        body = await read_json(request)
        try:
            scan.ignore(str(body.get("address")), bool(body.get("ignored")))
        except KeyError:
            raise HTTPException(404, "That isn't on the list any more.")
        return scan_view()

    @api.post("/api/checks")
    async def add_check(request: Request):
        """Start watching something with nothing to install."""
        body = await read_json(request)
        try:
            check = settings.add_check(body.get("name", ""), body.get("how", ""), body.get("host", ""), body.get("port"), body.get("url", ""))
            choose_type(check, str(body.get("type") or ""))
        except ValueError as why:
            raise HTTPException(400, str(why))
        await watch_changed()
        return scan_view()

    @api.post("/api/checks/linux")
    async def add_linux(request: Request):
        """A one-time line to paste on a Raspberry Pi or Linux machine."""
        url = dashboard_url()
        if not agent_token():
            raise HTTPException(400, "Set AGENT_TOKEN in the .env file first: it's how agents prove who they are.")
        if not url:
            raise HTTPException(400, "First save the address machines use to reach Box Beacon, in Settings → Agents.")
        try:
            return {"line": install_line(url, codes.add((await read_json(request)).get("name", "")))}
        except ValueError as why:
            raise HTTPException(400, str(why))

    @api.put("/api/behind/{device_id:path}")
    async def behind(device_id: str, request: Request):
        """Say what a device is connected through, so a failed switch sends one email, not twenty."""
        try:
            settings.set_behind(device_id, str((await read_json(request)).get("behind") or ""), known_devices())
        except ValueError as why:
            raise HTTPException(400, str(why))
        return {"ok": True}

    # ------------------------------------------------------------ email alerts
    @api.get("/api/settings/email")
    async def get_email():
        """The email settings, without secrets, and how sending is going."""
        return {**settings.email_view(), "status": outbox.status()}

    @api.put("/api/settings/email")
    async def save_email(request: Request):
        """Save the email settings."""
        try:
            settings.set_email(await read_json(request))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return {**settings.email_view(), "status": outbox.status()}

    @api.post("/api/settings/email/test")
    async def test_email(request: Request):
        """Send a test to one address straight away, with the saved settings, and say exactly what happened."""
        conf, to = settings.values["email"], str((await read_json(request)).get("to") or "").strip().lower()
        if not conf["from"]:
            raise HTTPException(400, "Fill in and save the settings above first.")
        if to not in [p["email"] for p in conf["recipients"]]:
            raise HTTPException(400, "Choose one of the people on the saved list.")
        text = "This is a test from Box Beacon. Email alerts are working."
        try:
            await send(conf, to, "Test from Box Beacon", text, page(f'<p style="margin:0 0 14px;font-size:15px">{text}</p>'))
        except MailProblem as why:
            raise HTTPException(400, str(why))
        return {"sent": to}

    return api
