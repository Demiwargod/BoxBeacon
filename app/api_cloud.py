"""
The API behind the Cloud pages and Settings → Cloud.

What it does:
    GET    /api/cloud/storage          every storage account and bucket, with a month of sizes
    GET    /api/cloud/costs            what was spent: ?connection=c-1234 (or all) and ?month=2026-12
    PUT    /api/cloud/budget/{id}      {"budget": 200}, or "" for none
    POST   /api/cloud/check            ask for storage sizes now
    GET    /api/settings/cloud         the connections, without their secrets, and how each is doing
    PUT    /api/settings/cloud         add a connection, or change one (send its id), and try it straight away
    DELETE /api/settings/cloud/{id}    forget a connection and everything read from it

    Everyone signed in may look at the Cloud pages. The rest is for admins:
    app/users.py decides, before a request gets here.

What uses it: app/main.py adds these to the web server.
What it needs: app/cloud.py and app/settings.py.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request

from .cloud import Cloud
from .cloud_aws import POLICY
from .settings import Settings


PATIENCE = 45  # seconds a page waits for a cloud; Cloudflare gives up on a page after 100


def routes(settings: Settings, cloud: Cloud, read_json, close_issues) -> APIRouter:
    """The routes. `close_issues(id)` closes any open issues about a connection that's being removed."""
    api = APIRouter()
    carrying_on: set[asyncio.Task] = set()  # questions still being asked after their page stopped waiting

    async def ask(**what) -> None:
        """Ask the clouds, and wait for the answer for a while. A long one carries on by itself, and the page says so."""
        task = asyncio.create_task(cloud.check(**what))
        carrying_on.add(task)
        task.add_done_callback(carrying_on.discard)
        await asyncio.wait({task}, timeout=PATIENCE)

    @api.get("/api/cloud/storage")
    async def storage():
        """What the Storage page shows."""
        return cloud.storage_view()

    @api.get("/api/cloud/costs")
    async def costs(connection: str = "", month: str = ""):
        """What the Costs page shows."""
        return cloud.costs_view(connection, month)

    @api.put("/api/cloud/budget/{connection_id}")
    async def budget(connection_id: str, request: Request):
        """Change one connection's monthly budget."""
        try:
            settings.set_cloud_budget(connection_id, (await read_json(request)).get("budget"))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return cloud.costs_view(connection_id)

    @api.post("/api/cloud/check")
    async def check_now():
        """Ask for sizes now. Costs aren't included: they only change once a day, and AWS charges for each question."""
        await ask(storage_now=True)
        return cloud.storage_view()

    def settings_view() -> dict:
        """What Settings → Cloud shows. `signin_app` is the app already used for Microsoft sign-in, to save typing."""
        entra = settings.values["entra"]
        return {"connections": [{**view, "status": cloud.status(view)} for view in settings.cloud_view()], "aws_policy": POLICY,
                "signin_app": {"tenant": entra["tenant"], "client_id": entra["client_id"]} if entra["secret"] else None}

    @api.get("/api/settings/cloud")
    async def get_connections():
        """The connections."""
        return settings_view()

    @api.put("/api/settings/cloud")
    async def save_connection(request: Request):
        """Save a connection and try it, so a wrong key or missing role shows at once."""
        given = await read_json(request)
        whose = lambda c: [c.get(name) for name in ("tenant", "client_id", "access_key")]  # noqa: E731 - whose account it opens
        before = next((whose(c) for c in settings.values["cloud"]["connections"] if c["id"] == given.get("id")), None)
        try:
            saved = settings.save_cloud(given)
        except ValueError as why:
            raise HTTPException(400, str(why))
        if before and before != whose(saved):
            cloud.forget(saved["id"])  # a different account: the old one's sizes and costs must not be mixed in
        # Costs are only asked for if they haven't been read today, or saving twice would cost AWS customers twice.
        about = cloud.about(saved["id"])
        await ask(only=saved["id"], storage_now=True, costs_now=not about["costs_ok"] or bool(about["costs_problem"]))
        return {**settings_view(), "saved": saved["id"]}

    @api.delete("/api/settings/cloud/{connection_id}")
    async def remove_connection(connection_id: str):
        """Forget a connection."""
        try:
            settings.remove_cloud(connection_id)
        except ValueError as why:
            raise HTTPException(404, str(why))
        cloud.forget(connection_id)
        close_issues(f"cloud:{connection_id}")
        return settings_view()

    return api
