"""
The API behind Settings, AI assistants. Only for admins.

What it does:
    GET    /api/settings/assistants                who may look, what was looked at, and what can be asked
    POST   /api/settings/assistants                {"name", "lasts"}: make a key for one. The answer has the key, once
    POST   /api/settings/assistants/{id}/connect   {"lasts"}: let one on the list look again, from now
    POST   /api/settings/assistants/{id}/stop      stop one from looking, at once. It stays on the list
    DELETE /api/settings/assistants/{id}           take one off the list

    `lasts` is how long it stays connected: hour, day, week or always. One that
    signs in, and has no key pasted into it, is let in on a page of its own
    (app/assistant_sign_in.py).

What uses it: app/main.py adds these to the web server.
What it needs: app/assistants.py.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .assistant_tools import QUESTIONS
from .assistants import ADDRESS, Assistants

GONE = "That isn't there any more. Reload the page to see what is."


def routes(assistants: Assistants, through_cloudflare: bool, read_json) -> APIRouter:
    """The routes. `through_cloudflare` is whether people can sign in to this Box Beacon through Cloudflare."""
    api = APIRouter()

    def view() -> dict:
        """The whole page."""
        return {**assistants.view(), "address": ADDRESS, "through_cloudflare": through_cloudflare, "can_ask": [q.title for q in QUESTIONS.values()]}

    @api.get("/api/settings/assistants")
    async def get_assistants():
        """The page, without any key."""
        return view()

    @api.post("/api/settings/assistants")
    async def make_key(request: Request):
        """A key for one assistant."""
        given = await read_json(request)
        try:
            _, key = assistants.make(given.get("name"), request.state.user["name"], given.get("lasts", "day"))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return {**view(), "key": key}

    @api.post("/api/settings/assistants/{ident}/connect")
    async def connect(ident: str, request: Request):
        """Let one look again."""
        try:
            assistants.connect(ident, (await read_json(request)).get("lasts", "day"))
        except KeyError:
            raise HTTPException(404, GONE)
        except ValueError as why:
            raise HTTPException(400, str(why))
        return view()

    @api.post("/api/settings/assistants/{ident}/stop")
    async def stop(ident: str):
        """Stop one from looking."""
        try:
            assistants.stop(ident)
        except KeyError:
            raise HTTPException(404, GONE)
        return view()

    @api.delete("/api/settings/assistants/{ident}")
    async def remove(ident: str):
        """Take one off the list."""
        try:
            assistants.remove(ident)
        except KeyError:
            raise HTTPException(404, GONE)
        return view()

    return api
