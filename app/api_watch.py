"""
The API behind graphs, certificates and history settings.

What it does:
    GET    /api/history/{device id}?label=CPU&span=month   one graph, and what else can be graphed
    GET    /api/certificates            every certificate, soonest to run out first
    POST   /api/certificates            {"name", "address"}: check another website
    PUT    /api/certificates            {"amber": 14, "red": 3}
    POST   /api/certificates/check      read them all again now
    DELETE /api/certificates/{id}
    GET, PUT /api/settings/history

What uses it: app/main.py adds these to the web server.
What it needs: the parts named in routes() below.
"""

from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, HTTPException, Request

from .certs import Certificates
from .editions import refusal
from .history import RANGES, History
from .settings import Settings


def routes(settings: Settings, history: History, certificates: Certificates, watch_changed, issue_for, read_json, days_back=lambda days: days) -> APIRouter:
    """The routes. The last four arguments are functions from app/main.py, named after what they do."""
    api = APIRouter()

    # ------------------------------------------------------------ graphs
    @api.get("/api/history/{device_id:path}")
    async def graph(device_id: str, label: str = "", span: str = "day"):
        """The points for one graph. Without a label, just the list of what can be graphed."""
        if span not in RANGES:
            raise HTTPException(400, "Choose day, week, month or year.")
        if days_back(RANGES[span] // 86400) < RANGES[span] // 86400:
            raise HTTPException(402, refusal("history"))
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

    return api
