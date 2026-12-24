"""
The API behind the Issues and Maintenance screens.

What it does:
    GET    /api/issues                 every open issue, and those resolved in the last 30 days
    GET    /api/issues/{id}            one issue with its whole story
    POST   /api/issues/{id}/comment    {"text": "..."}
    POST   /api/issues/{id}/owner      {"owner": "Sam"}, or "" for nobody
    POST   /api/issues/{id}/resolve    it comes back in an hour if it's still wrong
    POST   /api/issues/{id}/reopen
    POST   /api/mutes                  {"kind": "issue|device|area|all", "id": "...", "hours": 2, "note": "..."}
    DELETE /api/mutes/{id}
    GET    /api/maintenance            the windows, when each is next on, and what's muted now
    PUT    /api/maintenance            add a window, or change one (send its id)
    DELETE /api/maintenance/{id}

    Everyone signed in may look. Changing anything needs a power user or an
    admin: app/users.py decides, before a request gets here.

What uses it: app/main.py adds these to the web server.
What it needs: app/issues.py, app/maintenance.py, app/meanings.py and app/settings.py.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request

from .device_types import AREAS
from .issues import Issues
from .maintenance import in_words, next_start, on_until, times
from .meanings import explain
from .settings import Settings


def routes(issues: Issues, settings: Settings, who, device_names, read_json, people_names, type_of) -> APIRouter:
    """The routes. `who(request)` names the person asking; `device_names()` maps device ids to names;
    `people_names()` lists who an issue can be given to; `type_of(device id)` is what sort of device it is."""
    api = APIRouter()

    def in_full(issue_id: int) -> dict:
        """One issue with its story, and what it means in plain words."""
        issue = issues.one(issue_id)
        return {**issue, **explain(issue["check_name"], issue["detail"], type_of(issue["device_id"]))}

    def problem(why: Exception) -> HTTPException:
        """Turn a refusal into an answer the page can show."""
        if isinstance(why, KeyError):
            return HTTPException(404, "That isn't there any more. Someone may have changed it: look again.")
        return HTTPException(400, str(why))

    # ------------------------------------------------------------ issues
    @api.get("/api/issues")
    async def list_issues():
        """The whole list; the page filters it."""
        return {"issues": issues.listing(), "counts": issues.counts(), "people": people_names()}

    @api.get("/api/issues/{issue_id}")
    async def one_issue(issue_id: int):
        """One issue, its story, and when the same thing happened before."""
        try:
            return in_full(issue_id)
        except KeyError as why:
            raise problem(why)

    @api.post("/api/issues/{issue_id}/{what}")
    async def change_issue(issue_id: int, what: str, request: Request):
        """Comment on, give away, resolve or reopen an issue."""
        body, person = await read_json(request), who(request)
        try:
            if what == "comment":
                issues.comment(issue_id, person, body.get("text", ""))
            elif what == "owner":
                owner = str(body.get("owner") or "")
                if owner and owner not in people_names() and owner != person:
                    raise ValueError("Choose someone from the list.")
                issues.give_to(issue_id, owner, person)
            elif what == "resolve":
                issues.resolve(issue_id, person)
            elif what == "reopen":
                issues.reopen(issue_id, person)
            else:
                raise HTTPException(404, "There's no such button.")
            return in_full(issue_id)
        except (KeyError, ValueError) as why:
            raise problem(why)

    # ------------------------------------------------------------ mutes
    @api.post("/api/mutes")
    async def mute(request: Request):
        """Hold back alerts for up to 8 hours."""
        body = await read_json(request)
        kind, target = str(body.get("kind") or ""), str(body.get("id") or "")
        names = device_names()
        try:
            if kind == "device" and target not in names:
                raise ValueError("That device isn't there any more.")
            if kind == "area" and target not in AREAS:
                raise ValueError("Choose an area from the list.")
            if kind == "issue" and not target.isdigit():
                raise ValueError("Choose an issue to mute.")
            name = {"device": names.get(target, target), "area": f"All of {AREAS[target][0]}" if target in AREAS else "",
                    "issue": "", "all": "Everything"}.get(kind, "")
            if kind == "issue":
                found = issues.find(int(target))
                name = f"{found['device_name']}: {found['check_name']}"
            issues.mute(kind, "" if kind == "all" else target, name, body.get("hours"), who(request), str(body.get("note") or ""))
        except (KeyError, ValueError) as why:
            raise problem(why)
        return {"mutes": issues.mutes()}

    @api.delete("/api/mutes/{mute_id}")
    async def unmute(mute_id: int, request: Request):
        """End a mute early."""
        try:
            issues.unmute(mute_id, who(request))
        except KeyError as why:
            raise problem(why)
        return {"mutes": issues.mutes()}

    # ------------------------------------------------------------ maintenance windows
    def maintenance_view() -> dict:
        """Everything the Maintenance screen shows."""
        now, names = time.time(), device_names()
        week = now - (now % 60) + 7 * 86400
        windows = []
        for window in settings.values["maintenance"]["windows"]:
            covers = ["Everything" if t["kind"] == "all" else f"All of {AREAS[t['id']][0]}" if t["kind"] == "area" and t["id"] in AREAS
                      else names.get(t["id"], "A removed device") for t in window["targets"]]
            windows.append({**window, "when": in_words(window), "covers": covers, "on_until": on_until(window, now),
                            "next": next_start(window, now), "week": times(window, now - 86400, week)})
        # What's on now first, then the soonest, then ones that have finished.
        windows.sort(key=lambda w: (w["on_until"] is None, w["next"] is None, w["next"] or 0))
        return {"windows": windows, "mutes": issues.mutes(now), "now": now}

    @api.get("/api/maintenance")
    async def get_maintenance():
        """The windows and mutes."""
        return maintenance_view()

    @api.put("/api/maintenance")
    async def save_window(request: Request):
        """Add a window, or change the one whose id is sent."""
        try:
            settings.save_window(await read_json(request), AREAS)
        except ValueError as why:
            raise problem(why)
        return maintenance_view()

    @api.delete("/api/maintenance/{window_id}")
    async def remove_window(window_id: str):
        """Remove a window."""
        try:
            settings.remove_window(window_id)
        except ValueError as why:
            raise problem(why)
        return maintenance_view()

    return api
