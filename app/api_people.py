"""
The API behind Settings → Users and roles, and changing your own password.

What it does:
    GET    /api/users            the people, and what happens to someone new
    POST   /api/users            add someone
    PUT    /api/users/new        {"what": "reader"} or {"what": "refuse"}
    PUT    /api/users/{id}       change someone
    DELETE /api/users/{id}       remove someone
    PUT    /api/me/password      {"old": "...", "new": "..."}: anyone, for themselves

What uses it: app/main.py adds these to the web server.
What it needs: app/users.py.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .passwords import check_password, make_hash
from .users import ROLES, SavedSessions, Users


def routes(users: Users, saved: SavedSessions, main_admin, read_json, is_right, cookie_of) -> APIRouter:
    """The routes. `main_admin()` is the name in the .env file, or "" when none is set there. `is_right()` checks a password, and slows down wrong ones."""
    api = APIRouter()

    def view(request: Request) -> dict:
        """What the page shows."""
        return {"people": users.view(), "roles": ROLES, "new_people": users.new_people, "main_admin": main_admin(),
                "switched_on": users.switched_on, "you": request.state.user}

    def last_admin(person_id: str) -> bool:
        """True if changing this person would leave nobody who can open Settings."""
        others = [p for p in users.people.values() if p["role"] == "admin" and p["id"] != person_id]
        return not main_admin() and not others and users.people.get(person_id, {}).get("role") == "admin"

    @api.get("/api/users")
    async def get_users(request: Request):
        """Everyone who may sign in."""
        return view(request)

    @api.post("/api/users")
    async def add_user(request: Request):
        """Add someone. If they're the first, whoever is adding them becomes an admin on the list too."""
        body, me = await read_json(request), request.state.user
        email = str(body.get("email") or "").strip().casefold()
        try:
            first = not users.switched_on
            users.add(body.get("name", ""), email, body.get("role", ""), str(body.get("password") or ""), main_admin())
            if first and me.get("email") and me["email"] != email:
                # Signed in with Microsoft or Cloudflare: without this they'd turn into a Reader the moment roles start.
                name = me["email"].split("@")[0][:40]
                taken = name.casefold() in {p["name"].casefold() for p in users.people.values()}
                users.add(me["email"][:40] if taken else name, me["email"], "admin")
            elif first and me.get("email") and body.get("role") != "admin" and not main_admin():
                users.change(users.by_email(email)["id"], body.get("name", ""), email, "admin", "")
        except ValueError as why:
            raise HTTPException(400, str(why))
        return view(request)

    @api.put("/api/users/new")
    async def new_people(request: Request):
        """What happens when Microsoft or Cloudflare lets in someone who isn't on the list."""
        try:
            users.set_new_people(str((await read_json(request)).get("what")))
        except ValueError as why:
            raise HTTPException(400, str(why))
        return view(request)

    @api.put("/api/users/{person_id}")
    async def change_user(person_id: str, request: Request):
        """Change someone's name, email, role or password. A new password signs them out everywhere."""
        body = await read_json(request)
        password = str(body.get("password") or "")
        if last_admin(person_id) and body.get("role") != "admin":
            raise HTTPException(400, "They're the only admin, so nobody could open Settings. Make someone else an admin first.")
        try:
            users.change(person_id, body.get("name", ""), body.get("email", ""), body.get("role", ""), password)
        except KeyError:
            raise HTTPException(404, "They aren't on the list any more.")
        except ValueError as why:
            raise HTTPException(400, str(why))
        if password:
            mine = person_id == request.state.user.get("id")  # changing your own shouldn't sign you out of this page
            saved.close_for(person_id, cookie_of(request) if mine else "")
        return view(request)

    @api.delete("/api/users/{person_id}")
    async def remove_user(person_id: str, request: Request):
        """Remove someone and sign them out."""
        if request.state.user.get("id") == person_id:
            raise HTTPException(400, "That's you. Ask another admin to remove you.")
        if last_admin(person_id):
            raise HTTPException(400, "They're the only admin, so nobody could open Settings. Make someone else an admin first.")
        try:
            users.remove(person_id)
        except KeyError:
            raise HTTPException(404, "They aren't on the list any more.")
        saved.close_for(person_id)
        return view(request)

    @api.put("/api/me/password")
    async def my_password(request: Request):
        """Change your own password, and sign out everywhere else."""
        body, person = await read_json(request), users.people.get(request.state.user.get("id", ""))
        if not person or not person["password"]:
            raise HTTPException(400, "You don't sign in with a password kept here, so there's nothing to change.")
        if not await is_right(str(body.get("old") or ""), person["password"], request):
            raise HTTPException(400, "Your current password isn't right.")
        try:
            person["password"] = make_hash(check_password(str(body.get("new") or "")))
        except ValueError as why:
            raise HTTPException(400, str(why))
        users.save()
        saved.close_for(person["id"], cookie_of(request))
        return {"ok": True}

    return api
