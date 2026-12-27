"""
The API behind the Internet page: dropouts, speed tests and what the provider promised.

What it does:
    GET    /api/internet?days=30    how it is now, and the record for that many days
    PUT    /api/internet            {"on", "tests_a_day", "provider", "promised_down", "promised_up"}
    POST   /api/internet/test       test the speed now, in the background. The page watches how it's going

    Everyone signed in may look. A power user may start a test. Only an admin
    changes the settings: app/users.py decides, before a request gets here.

What uses it: app/main.py adds these to the web server.
What it needs: app/internet.py and app/settings.py.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from .internet import InternetRecord
from .settings import Settings

SPANS = (7, 30, 90, 365)


def routes(settings: Settings, record: InternetRecord, watch_changed, read_json, days_back=lambda days: days) -> APIRouter:
    """The routes. The last three are functions from app/main.py. `days_back(days)` is how far back this edition lets someone look."""
    api = APIRouter()

    @api.get("/api/internet")
    async def get_internet(days: int = 30):
        """The page, for the last week, month, quarter or year."""
        if days not in SPANS:
            raise HTTPException(400, "Choose 7, 30, 90 or 365 days.")
        return record.view(days=days_back(days))

    @api.put("/api/internet")
    async def save_internet(request: Request):
        """How often to test, and what the provider promised."""
        was_on = settings.values["internet"]["on"]
        try:
            settings.set_internet(await read_json(request))
        except ValueError as why:
            raise HTTPException(400, str(why))
        if settings.values["internet"]["on"] != was_on:
            await watch_changed()
        return record.view(days=days_back(30))

    @api.post("/api/internet/test")
    async def test_now():
        """Start a test, unless one is running."""
        if record.open:
            raise HTTPException(400, "The internet isn't answering, so there's no speed to test.")
        if not record.testing:
            test_now.task = asyncio.create_task(record.test())  # kept, or Python may tidy the task away while it runs
            await asyncio.sleep(0.05)  # so the answer already says it's running
        return record.view(days=days_back(30))

    return api
