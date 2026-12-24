"""
The API behind graphs, certificates, email alerts and history settings.

What it does:
    GET    /api/history/{device id}?label=CPU&span=month   one graph, and what else can be graphed
    GET    /api/certificates            every certificate, soonest to run out first
    POST   /api/certificates            {"name", "address"}: check another website
    PUT    /api/certificates            {"amber": 14, "red": 3}
    POST   /api/certificates/check      read them all again now
    DELETE /api/certificates/{id}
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
from .settings import Settings


def routes(settings: Settings, history: History, certificates: Certificates, outbox: Outbox, watch_changed, issue_for, read_json) -> APIRouter:
    """The routes. The last three arguments are functions from app/main.py, named after what they do."""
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
        await certificates.check(everything=True)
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
