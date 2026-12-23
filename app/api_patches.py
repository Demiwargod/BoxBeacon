"""
The API behind Maintenance, Updates.

What it does:
    GET    /api/patches           what's waiting to be updated, on everything
    POST   /api/patches/skip      {"key", "skip": true}: leave a line out until there's something newer
    POST   /api/patches/looked    {"device", "looked": true}: someone has looked on a device that can't say

    Everyone signed in can look. Admins and power users can skip and tick off.
    Nothing here installs anything.

What uses it: app/main.py adds these to the web server.
What it needs: app/patches.py and app/settings.py.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .patches import Patches
from .settings import Settings


def routes(settings: Settings, patches: Patches, everything, reports, read_json) -> APIRouter:
    """The routes. `everything()` gives every device with its type, and `reports()` each agent's last report."""
    api = APIRouter()

    def view() -> dict:
        """The page as it is now."""
        return patches.view(everything(), reports())

    @api.get("/api/patches")
    async def get_patches():
        """What's waiting."""
        return view()

    @api.post("/api/patches/skip")
    async def skip(request: Request):
        """Leave a line out, or bring it back."""
        body = await read_json(request)
        if str(body.get("key")) not in {row["key"] for row in view()["rows"]}:
            raise HTTPException(404, "That isn't on the list any more.")
        settings.skip_patch(str(body["key"]), bool(body.get("skip")))
        return view()

    @api.post("/api/patches/looked")
    async def looked(request: Request):
        """Someone has looked by hand."""
        body = await read_json(request)
        if str(body.get("device")) not in {row["device"] for row in view()["rows"]}:
            raise HTTPException(404, "That isn't on the list any more.")
        settings.looked_at(str(body["device"]), bool(body.get("looked")))
        return view()

    return api
