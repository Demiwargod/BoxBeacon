"""
The wall screen: a view-only page for a TV or a spare screen, with no login.

What it does:
    A TV can't sign in, so the wall screen is the one page that works without
    a login. To make sure it can't be exposed by accident, it is kept apart
    from the dashboard:

      1. It is off until someone who is signed in switches it on in Settings.
      2. It has its own port (8082 inside the container; BOXBEACON_WALL_PORT
         on your network). The dashboard's port never serves it, so a
         Cloudflare tunnel pointed at the dashboard can't reach it.
      3. It only answers screens on the local network, and refuses anything
         that arrived through Cloudflare, even from inside.
      4. Its address has a long secret part, which can be replaced in
         Settings to cut off every screen at once.
      5. It shows names, types and colours only: no addresses, no details,
         no settings and nothing to press.

    Routes on this port (nothing else is served here):
        GET /wall/<secret>/         the page (without the last / it is sent there)
        GET /wall/<secret>/state    what the page shows (JSON, names and colours only)
        GET /wall/<secret>/circle.js, wall.js, wall.css, logo.svg   the page's own files

What uses it: app/main.py starts and stops it, and gives it what to show.
What it needs: uvicorn (already used to run Box Beacon).
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from uvicorn.protocols.http.h11_impl import H11Protocol
from uvicorn.server import ServerState

STATIC = Path(__file__).parent / "static"
FILES = {"circle.js": "text/javascript", "wall.js": "text/javascript", "wall.css": "text/css", "logo.svg": "image/svg+xml"}
SCREENS_KEPT_SECONDS = 24 * 3600  # Settings lists the screens seen in the last day
MAX_SCREENS = 50

# Sent with everything on the wall port: never cached, never framed by another
# site, never passing the secret address on to another site, never indexed.
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-Robots-Tag": "noindex, nofollow",
    "Content-Security-Policy": "default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
}

AWAY_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Box Beacon wall screen</title></head>
<body style="font-family:system-ui,sans-serif;background:#F4F6FA;color:#0E1A2B;display:grid;place-items:center;min-height:100vh;margin:0">
<main style="max-width:560px;padding:32px"><h1>The wall screen only works on site</h1>
<p>For your security, the wall screen only opens on a screen connected to your local network, and never through
Cloudflare or the internet.</p><p>Connect this screen to your office Wi-Fi or network and open the wall screen address
again. To see Box Beacon while you're away, use the dashboard and sign in.</p></main></body></html>"""


def secret_matches(given: str, secret: str) -> bool:
    """True if the address's secret part is right. Takes the same time whether it's nearly right or way off."""
    return bool(secret) and hmac.compare_digest(given.encode(), secret.encode())


def from_local_network(client_ip: str, headers) -> bool:
    """True only for a screen on the local network that didn't come through Cloudflare.

    Two checks, because one isn't enough: a Cloudflare tunnel can run on the
    same machine, so its requests look like they come from inside. The cf-
    headers it adds give it away.
    """
    if any(str(name).lower().startswith("cf-") for name in headers):
        return False
    try:
        address = ipaddress.ip_address(str(client_ip))
    except ValueError:
        return False  # not an address at all: refuse
    return address.is_private and not address.is_loopback


def short_key(device_id: str) -> str:
    """A stand-in for a device's id: keeps its bubble in the same place without showing the id
    (ids can hold MAC or IP addresses)."""
    return hashlib.sha256(device_id.encode()).hexdigest()[:12]


def wall_view(state: dict) -> dict:
    """What the wall screen may show, taken from the dashboard's state.

    Only the fields listed here are copied, so anything added to the dashboard
    later stays off the wall unless it is added here on purpose.
    """
    devices = [
        {"key": short_key(d["id"]), "name": d["name"], "type": d["type"], "type_label": d["type_label"],
         "area": d["area"], "stage": d["stage"], "since": d["since"], "scale": d["scale"]}
        for d in state["devices"]
    ]
    areas = [
        {"key": a["key"], "label": a["label"], "icon": a["icon"], "count": a["count"], "worst": a["worst"],
         "history": a["history"], "uptime": a["uptime"]}
        for a in state["areas"]
    ]
    return {"title": state["title"], "version": state["version"], "generated": state["generated"],
            "refresh_seconds": state["refresh_seconds"], "timing": state["timing"], "stages": state["stages"],
            "areas": areas, "devices": devices}


class Screens:
    """The screens that opened the wall screen recently, for Settings to list."""

    def __init__(self):
        self.seen: dict[str, dict] = {}

    def saw(self, address: str, browser: str, now: float | None = None) -> None:
        """Remember a screen: its address on the network and what kind of browser it is."""
        now = now or time.time()
        self.seen[address] = {"address": address, "browser": describe_browser(browser), "seen": now}
        self.prune(now)

    def prune(self, now: float | None = None) -> None:
        """Forget screens not seen for a day, and keep the list short."""
        now = now or time.time()
        recent = [s for s in self.seen.values() if now - s["seen"] < SCREENS_KEPT_SECONDS]
        recent.sort(key=lambda s: s["seen"], reverse=True)
        self.seen = {s["address"]: s for s in recent[:MAX_SCREENS]}

    def recent(self, now: float | None = None) -> list[dict]:
        """The screens seen in the last day, newest first."""
        self.prune(now)
        return list(self.seen.values())

    def clear(self) -> None:
        """Forget every screen (after the address is replaced, none of them can get in)."""
        self.seen = {}


def describe_browser(user_agent: str) -> str:
    """A short, plain name for the kind of screen, e.g. "Fire TV" or "Chrome on Windows"."""
    ua = str(user_agent or "")
    for marker, name in (("AFT", "Fire TV"), ("Silk", "Fire tablet"), ("Tizen", "Samsung TV"), ("Web0S", "LG TV"),
                         ("CrKey", "Chromecast"), ("Android TV", "Android TV"), ("iPad", "iPad"),
                         ("iPhone", "iPhone"), ("Android", "Android"), ("Windows", "Windows"),
                         ("Macintosh", "Mac"), ("CrOS", "Chromebook"), ("Linux", "Linux")):
        if marker in ua:
            return name
    return "Unknown screen"


def build_wall_app(get_secret, get_view, screens: Screens) -> FastAPI:
    """The small web app behind the wall port.

    `get_secret()` gives the current secret ("" when the wall screen is off);
    `get_view()` gives what to show, already trimmed by wall_view().
    """
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @api.middleware("http")
    async def local_only(request: Request, call_next):
        """Refuse anything from outside the local network, and add the safety headers to every answer."""
        client = request.client.host if request.client else ""
        if not from_local_network(client, request.headers):
            response = HTMLResponse(AWAY_PAGE, status_code=403)
        else:
            response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    def allowed(secret: str) -> bool:
        """True when the wall screen is on and the address's secret part is right."""
        return secret_matches(secret, get_secret())

    @api.get("/wall/{secret}")
    async def without_slash(secret: str):
        """Add the last /, so the page's own files are found next to it."""
        if not allowed(secret):
            return Response(status_code=404)
        return RedirectResponse(f"/wall/{secret}/", status_code=307)

    @api.get("/wall/{secret}/")
    async def page(secret: str, request: Request):
        """The wall screen itself."""
        if not allowed(secret):
            return Response(status_code=404)
        screens.saw(request.client.host, request.headers.get("user-agent", ""))
        return FileResponse(STATIC / "wall.html", media_type="text/html")

    @api.get("/wall/{secret}/state")
    async def state(secret: str, request: Request):
        """Names, types and colours for the page, refreshed every few seconds."""
        if not allowed(secret):
            return Response(status_code=404)
        screens.saw(request.client.host, request.headers.get("user-agent", ""))
        return JSONResponse(get_view())

    @api.get("/wall/{secret}/{name}")
    async def file(secret: str, name: str):
        """The page's own script, styles and logo."""
        if not allowed(secret) or name not in FILES:
            return Response(status_code=404)
        return FileResponse(STATIC / name, media_type=FILES[name])

    return api


class WallListener:
    """Opens and closes the wall port inside Box Beacon's own process.

    Like the agent port, a busy port just shows as a message in Settings and
    the dashboard carries on.
    """

    def __init__(self, app: FastAPI, host: str = "0.0.0.0", port: int = 8082):
        """`port` is the port inside the container; screens may use another one mapped to it."""
        self.app, self.host, self.port = app, host, port
        self.server: asyncio.base_events.Server | None = None
        self.state = ServerState()
        self.problem = ""

    @property
    def running(self) -> bool:
        return self.server is not None

    async def start(self) -> None:
        """Open the wall port. Problems are kept for Settings to show, not raised."""
        await self.stop()
        try:
            # The address of each screen must be its own: don't take one from a header.
            config = uvicorn.Config(self.app, lifespan="off", log_level="warning", proxy_headers=False,
                                    server_header=False)
            config.load()
            loop = asyncio.get_running_loop()
            self.server = await loop.create_server(
                lambda: H11Protocol(config=config, server_state=self.state, app_state={}, _loop=loop),
                host=self.host, port=self.port)
            self.problem = ""
            print(f"[wall] wall screen port open on {self.port}")
        except OSError as problem:
            self.server = None
            self.problem = (f"Port {self.port} couldn't be opened ({problem.strerror or problem}). "
                            "Another program may be using it: change BOXBEACON_WALL_PORT in .env.")
            print(f"[wall] {self.problem}")

    async def stop(self) -> None:
        """Close the wall port and any screens connected to it."""
        if self.server is None:
            return
        self.server.close()
        for connection in list(self.state.connections):
            connection.shutdown()
        try:
            await asyncio.wait_for(self.server.wait_closed(), timeout=5)
        except asyncio.TimeoutError:
            pass
        self.server = None
        print("[wall] wall screen port closed")
