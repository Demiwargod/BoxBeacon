"""
The API behind the Reports pages and the Spreadsheet buttons.

What it does:
    GET    /api/reports/week            last week in plain words, and what needs doing
    POST   /api/reports/week/send       {"to"}: email it to one person now
    GET    /api/reports/power           every power cut, and what came back
    GET    /api/export/{what}           a list as a spreadsheet: devices, issues, events, updates, ports, internet,
                                        or readings (?device=...&label=...&span=...)

    Everyone signed in may look, and download what they can see anyway.
    Sending is for admins: app/users.py decides, before a request gets here.

What uses it: app/main.py adds these to the web server.
What it needs: app/weekly.py, app/spreadsheets.py, and the functions named in routes().
"""

from __future__ import annotations

import re
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from .editions import refusal
from .history import RANGES
from .mailer import MailProblem, send
from .settings import Settings
from .spreadsheets import sheet, when
from .weekly import email


def routes(settings: Settings, week, power_cuts, lists, read_json, days_back=lambda days: days) -> APIRouter:
    """The routes. The rest are from app/main.py: `week()` writes the weekly report, `power_cuts()` lists them, and
    `lists` has a function for each spreadsheet, giving its headings and rows, and `days_back(days)` is how far back this edition goes."""
    api = APIRouter()

    @api.get("/api/reports/week")
    async def get_week():
        """The report, and who gets it."""
        conf = settings.values["email"]
        return {**week(), "goes_to": [p["email"] for p in conf["recipients"] if p.get("weekly")], "email_on": conf["enabled"]}

    @api.post("/api/reports/week/send")
    async def send_week(request: Request):
        """Send it to one person on the list now, to see what it looks like."""
        conf, to = settings.values["email"], str((await read_json(request)).get("to") or "").strip().lower()
        if not conf["from"] or to not in [p["email"] for p in conf["recipients"]]:
            raise HTTPException(400, "Choose someone on the email list in Settings → Alerts.")
        try:
            await send(conf, to, *email(week(), settings.link()))
        except MailProblem as why:
            raise HTTPException(400, str(why))
        return {"sent": to}

    @api.get("/api/reports/power")
    async def get_power():
        """Every power cut there's a note of."""
        return {"cuts": power_cuts()}

    @api.get("/api/export/{what}")
    async def export(what: str, device: str = "", label: str = "", span: str = "month"):
        """One list as a file."""
        if what not in lists:
            raise HTTPException(404, "There's no spreadsheet of that.")
        if what == "readings" and days_back(RANGES.get(span, 0) // 86400) < RANGES.get(span, 0) // 86400:
            raise HTTPException(402, refusal("history"))
        headings, rows = lists[what](device, label, span) if what == "readings" else lists[what]()
        name = re.sub(r"[^a-z0-9]+", "-", f"box beacon {what} {label if what == 'readings' else ''}".lower()).strip("-")
        return Response(sheet(headings, rows), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}-{when(time.time())[:10]}.csv"', "Cache-Control": "no-store"})

    return api
