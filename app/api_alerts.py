"""
The API behind Settings, Alerts, and what people say about something new on the network.

What it does:
    GET    /api/settings/alerts                       phones, Teams, Slack, webhooks, and when to tell people
    PUT    /api/settings/alerts                       {"link", "new_devices", "nobody_after"}
    POST   /api/settings/alerts/channels              add one: {"kind": "phone|teams|slack|webhook", "name", "gets", "url"...}
    PUT    /api/settings/alerts/channels/{id}         change one
    DELETE /api/settings/alerts/channels/{id}
    POST   /api/settings/alerts/channels/{id}/test    send a test now, and say exactly what happened
    GET, PUT /api/settings/email, POST /api/settings/email/test
    POST   /api/arrivals                              {"id", "ours": true}: whose it is, for something new on the network

    The settings are for admins. A power user may also say whether something
    new is yours: app/users.py decides, before a request gets here.

What uses it: app/main.py adds these to the web server.
What it needs: app/messages.py, app/mailer.py, app/outbox.py, app/qr.py and app/settings.py.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .editions import refusal
from .mailer import MailProblem, page, send
from .messages import NTFY, Channels
from .outbox import NotSent, Outbox
from .qr import qr_code
from .settings import Settings


def routes(settings: Settings, channels: Channels, outbox: Outbox, who, whose_is_it, learning_until, scan_view, read_json, every_kind=lambda: True) -> APIRouter:
    """The routes. The last six are functions from app/main.py: `who(request)` names the person asking, `whose_is_it(id, ours, who)`
    takes their answer about something new, `learning_until()` says when that starts, `scan_view()` is the New devices screen, and
    `every_kind()` is False in the free edition, which has one phone."""
    api = APIRouter()

    def room_for(kind: str, ident: str = "") -> None:
        """Refuse a way of being told that needs a licence, when there isn't one."""
        phones = [c for c in settings.values["alerts"]["channels"] if c["kind"] == "phone" and c["on"] and c["id"] != ident]
        if not every_kind() and (kind != "phone" or phones):
            raise HTTPException(402, refusal("alerts"))

    def alerts_view() -> dict:
        """What the page shows."""
        alerts, rows = settings.values["alerts"], channels.view()
        for row in rows:
            if row["kind"] == "phone":
                row["code"] = qr_code(row["link"], "Scan this with an Android phone to listen for alerts")
        return {"channels": rows, "link": alerts["link"], "used_link": settings.link(), "new_devices": alerts["new_devices"], "nobody_after": alerts["nobody_after"],
                "learning_until": learning_until(), "has_backup": settings.has_backup(), "ntfy": NTFY}

    @api.get("/api/settings/alerts")
    async def get_alerts():
        """Everything on the page but email."""
        return alerts_view()

    @api.put("/api/settings/alerts")
    async def save_alerts(request: Request):
        """When to tell people, and the address messages point to."""
        try:
            settings.set_alerts(await read_json(request))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return alerts_view()

    @api.post("/api/settings/alerts/channels")
    async def add_channel(request: Request):
        """Add a phone, a Teams or Slack channel, or a webhook."""
        given = await read_json(request)
        room_for(str(given.get("kind")))
        try:
            entry = settings.save_channel(given)
        except ValueError as why:
            raise HTTPException(400, str(why))
        return {**alerts_view(), "added": entry["id"]}

    @api.put("/api/settings/alerts/channels/{ident}")
    async def change_channel(ident: str, request: Request):
        """Change one. Whatever is left empty stays as it was."""
        given = await read_json(request)
        try:
            settings.save_channel({**settings.channel(ident), "url": "", "token": "", **given}, ident)
        except ValueError as why:
            raise HTTPException(400, str(why))
        return alerts_view()

    @api.delete("/api/settings/alerts/channels/{ident}")
    async def remove_channel(ident: str):
        """Take one away, and whatever was waiting for it."""
        try:
            channels.queue(settings.channel(ident)).forget()
            settings.remove_channel(ident)
        except ValueError as why:
            raise HTTPException(404, str(why))
        return alerts_view()

    @api.post("/api/settings/alerts/channels/{ident}/test")
    async def test_channel(ident: str):
        """Send a test, and say what went wrong if it didn't go."""
        try:
            channel = settings.channel(ident)
            room_for(channel["kind"], ident)
            await channels.test(channel)
        except (NotSent, ValueError) as why:
            raise HTTPException(400, str(why))
        return {"sent": channel["name"]}

    # ------------------------------------------------------------ email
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

    # ------------------------------------------------------------ who's that?
    @api.post("/api/arrivals")
    async def answer_arrival(request: Request):
        """It's ours, or nobody knows it. "Don't know" opens an issue, so somebody looks into it."""
        body = await read_json(request)
        try:
            issue = whose_is_it(str(body.get("id") or ""), bool(body.get("ours")), who(request))
        except KeyError:
            raise HTTPException(404, "That isn't on the list any more.")
        return {**scan_view(), "issue": issue}

    return api
