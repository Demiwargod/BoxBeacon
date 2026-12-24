"""
The API behind Settings, Other programs, and Settings, Change log. Both are for admins.

What it does:
    GET    /api/settings/keys              the keys there are
    POST   /api/settings/keys              {"name"}: make one. The answer has the key, once
    DELETE /api/settings/keys/{id}         take one away
    GET    /api/settings/changes           who changed what: ?search=...&before=...
    GET    /api/settings/changes/sheet     all of it as a spreadsheet

What uses it: app/main.py adds these to the web server.
What it needs: app/keys.py, app/change_log.py and app/spreadsheets.py.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from .change_log import ChangeLog
from .keys import Keys
from .spreadsheets import sheet, when


def routes(keys: Keys, changes: ChangeLog, read_json) -> APIRouter:
    """The routes."""
    api = APIRouter()

    @api.get("/api/settings/keys")
    async def get_keys():
        """The list, without the keys themselves."""
        return {"keys": keys.view()}

    @api.post("/api/settings/keys")
    async def make_key(request: Request):
        """A new key for one program."""
        try:
            _, key = keys.make((await read_json(request)).get("name"), request.state.user["name"])
        except ValueError as why:
            raise HTTPException(400, str(why))
        return {"keys": keys.view(), "key": key}

    @api.delete("/api/settings/keys/{ident}")
    async def remove_key(ident: str):
        """Take a key away. Whatever uses it stops working at once."""
        try:
            keys.remove(ident)
        except KeyError:
            raise HTTPException(404, "That key isn't there any more.")
        return {"keys": keys.view()}

    @api.get("/api/settings/changes")
    async def get_changes(search: str = "", before: int = 0):
        """A page of the log, newest first."""
        return {"changes": changes.listing(search[:100], before)}

    @api.get("/api/settings/changes/sheet")
    async def changes_sheet():
        """The last 20,000 changes, for a spreadsheet."""
        rows = [[when(c["ts"]), c["who"], c["what"], c["about"], c["how"]] for c in changes.listing(limit=20_000)]
        return Response(sheet(["When", "Who", "What", "What it was about", "Signed in with"], rows), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="box-beacon-changes-{when(time.time())[:10]}.csv"', "Cache-Control": "no-store"})

    return api
