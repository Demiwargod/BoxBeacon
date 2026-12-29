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
      5. It shows names, types, colours, times, how things are joined up and,
         if that's switched on, which room they're in and whether they're on:
         no addresses, no details, no settings and nothing to press.
      6. Other pages can't show it inside themselves, except the ones named
         in Settings → Wall screen (for example a Home Assistant dashboard).

    It can also be opened over HTTPS (8445 inside the container;
    BOXBEACON_WALL_HTTPS_PORT on your network), with your own certificate (see
    app/own_certificate.py) or once the local HTTPS address is switched on in
    Settings → Sign-in on site. A page opened over HTTPS, such
    as Home Assistant at an https:// address, can only show the HTTPS one.

    Routes on this port (nothing else is served here):
        GET /wall/<secret>/         the page (without the last / it is sent there)
        GET /wall/<secret>/state    what the page shows (JSON, names and colours only); ?tall=1 for
                                    a web that's higher than it's wide
        GET /wall/<secret>/wall.js, wall.css, logo.svg and so on
                                    the page's own files, and its typeface: see FILES

What uses it: app/main.py starts and stops it, and gives it what to show.
What it needs: app/port_listener.py to open its port, app/wall_web.py for the network's half of the screen, and
app/building.py for the floors.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import time
from urllib.parse import urlsplit
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response

from .port_listener import PortListener
from .wall_web import PROBLEMS, network_day

STATIC = Path(__file__).parent / "static"
# The only files this port ever serves: the name asked for, where it is, and what kind of file it is.
FILES = {
    **{name: (name, "text/javascript") for name in ("circle.js", "pictures.js", "front.js", "web.js", "plan.js", "wall.js")},
    **{name: (name, "text/css") for name in ("front.css", "plan.css", "wall.css")},
    "logo.svg": ("logo.svg", "image/svg+xml"),
    **{name: (f"fonts/{name}", "font/woff2") for name in (f"chakra-petch-{weight}.woff2" for weight in (400, 500, 600, 700))},
}
CHANGES_SHOWN = 5  # they run along the bottom after the issues, and shouldn't keep those waiting long
SCREENS_KEPT_SECONDS = 24 * 3600  # Settings lists the screens seen in the last day
MAX_SCREENS = 50
MAX_FRAME_HOSTS = 10

# Sent with everything on the wall port: never cached, never passing the secret
# address on to another site, never indexed. Who may show it inside their own
# page is added by headers_for().
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex, nofollow",
}
POLICY = ("default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; "
          "connect-src 'self'; base-uri 'none'; form-action 'none'; ")

# A name or IPv4 address, then an optional :port (:* is any port). Kept this strict because
# it goes straight into a header: no spaces, quotes or semicolons can get through.
FRAME_HOST = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*(?::(\d{1,5}|\*))?$")
SECURE = "https://"


def check_frame_host(text: str) -> str:
    """Tidy one "allowed to show the wall screen" entry, or raise ValueError saying what to type.

    Takes what people paste: a whole address such as
    http://192.168.1.101:8123/lovelace/0 becomes 192.168.1.101:8123, which lets
    that page in however it's opened. An https:// address keeps its https://,
    and then only that exact address is let in.
    """
    text = str(text or "").strip().lower()
    secure = SECURE if text.startswith(SECURE) else ""
    if "://" in text:
        text = urlsplit(text).netloc
    text = text.split("/")[0].rsplit("@", 1)[-1]
    found = FRAME_HOST.match(text)
    if not found or (found.group(1) not in (None, "*") and not 0 < int(found.group(1)) < 65536):
        raise ValueError(f"\"{text or '(empty)'}\" isn't an address: type a name or IP address, "
                         "with its port if it has one, e.g. 192.168.1.101:8123 or homeassistant.local:8123.")
    return secure + text if secure else text.removesuffix(":*")


def check_frame_hosts(given: list) -> list[str]:
    """Tidy the whole list, in the order it was typed.

    A finished "frame-ancestors 'self' http://… https://…" line can be pasted as it
    is, and any line of whole addresses is taken apart. The https:// half of a page that's let in both ways
    already isn't kept twice.
    """
    tidy: list[str] = []
    for line in given:
        line = str(line or "").strip()
        for one in re.split(r"[\s,;]+", re.sub(r"(?i)^frame-ancestors\s|'self'", " ", line)) if "://" in line else [line]:
            checked = check_frame_host(one) if one else ""
            if checked and checked not in tidy and checked.removeprefix(SECURE).removesuffix(":*") not in tidy:
                tidy.append(checked)
    if len(tidy) > MAX_FRAME_HOSTS:
        raise ValueError(f"Up to {MAX_FRAME_HOSTS} addresses can show the wall screen.")
    return tidy


def headers_for(frame_hosts: list[str]) -> dict:
    """The headers for every answer. With no hosts, no other page may show the wall screen.

    A host without a port is allowed on any port, so Home Assistant's :8123 works.
    Both http and https are listed so the page works whichever way it's opened,
    unless it was given as an https:// address: then it's that one and no other.
    """
    headers = dict(HEADERS)
    if not frame_hosts:
        headers["X-Frame-Options"] = "DENY"  # for old browsers that ignore frame-ancestors
        headers["Content-Security-Policy"] = POLICY + "frame-ancestors 'none'"
        return headers
    sources = []
    for host in frame_hosts:
        if host.startswith(SECURE):
            sources.append(host)
            continue
        where = host if ":" in host else f"{host}:*"
        sources += [f"http://{where}", f"https://{where}"]
    # X-Frame-Options can't name more than one page, so only frame-ancestors is sent.
    headers["Content-Security-Policy"] = POLICY + "frame-ancestors 'self' " + " ".join(sources)
    return headers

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


def wall_view(state: dict, events: list[dict] = (), web: dict | None = None, building: list[dict] = ()) -> dict:
    """What the wall screen may show, taken from the dashboard's state and its latest changes.

    Only the fields listed here are copied, so anything added to the dashboard
    later stays off the wall unless it is added here on purpose. A change is
    when, what and which colour: never what was wrong. `web` is the network and
    `building` the floors it takes turns with, already cut down in the same way
    by app/wall_web.py and app/building.py.
    """
    devices = [
        {"key": d.get("key") or short_key(d["id"]), "name": d["name"], "short": d["short"], "type": d["type"], "type_label": d["type_label"],
         "area": d["area"], "stage": d["stage"], "since": d["since"], "scale": d["scale"], "muted": bool(d.get("quiet")) and d["stage"] in PROBLEMS}
        for d in state["devices"]
    ]
    areas = [
        {"key": a["key"], "label": a["label"], "icon": a["icon"], "count": a["count"], "worst": a["worst"],
         "history": a["history"], "uptime": a["uptime"]}
        for a in state["areas"]
    ]
    return {"title": state["title"], "version": state["version"], "generated": state["generated"],
            "refresh_seconds": state["refresh_seconds"], "timing": state["timing"], "stages": state["stages"],
            "areas": areas, "devices": devices, "web": web, "building": list(building), "network": network_day(state["devices"], len(areas)),
            "changes": [{"ts": e["ts"], "name": e["device_name"], "stage": e["new_status"]} for e in events[:CHANGES_SHOWN]]}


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


def build_wall_app(get_secret, get_view, screens: Screens, get_frame_hosts=lambda: [], saw_name=lambda name: None) -> FastAPI:
    """The small web app behind the wall ports (plain and HTTPS serve the same app).

    `get_secret()` gives the current secret ("" when the wall screen is off);
    `get_view(tall)` gives what to show, already trimmed by wall_view();
    `get_frame_hosts()` gives the pages allowed to show it inside themselves;
    `saw_name(name)` is told what a screen called this machine, over https.
    """
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    api.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)  # a wall screen asks every 15 seconds, all day

    @api.middleware("http")
    async def local_only(request: Request, call_next):
        """Refuse anything from outside the local network, and add the safety headers to every answer."""
        client = request.client.host if request.client else ""
        if not from_local_network(client, request.headers):
            response = HTMLResponse(AWAY_PAGE, status_code=403)
        else:
            response = await call_next(request)
        response.headers.update(headers_for(get_frame_hosts()))
        return response

    def allowed(secret: str) -> bool:
        """True when the wall screen is on and the address's secret part is right."""
        return secret_matches(secret, get_secret())

    def saw(request: Request) -> None:
        """Remember a screen that was let in, and the name it used."""
        screens.saw(request.client.host, request.headers.get("user-agent", ""))
        if request.url.scheme == "https":
            saw_name((request.url.hostname or "").lower())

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
        saw(request)
        return FileResponse(STATIC / "wall.html", media_type="text/html")

    @api.get("/wall/{secret}/state")
    async def state(secret: str, request: Request):
        """Names, types and colours for the page, refreshed every few seconds."""
        if not allowed(secret):
            return Response(status_code=404)
        saw(request)
        return JSONResponse(get_view(request.query_params.get("tall") == "1"))

    @api.get("/wall/{secret}/{name}")
    async def file(secret: str, name: str):
        """The page's own script, styles, logo and typeface."""
        if not allowed(secret) or name not in FILES:
            return Response(status_code=404)
        path, kind = FILES[name]
        return FileResponse(STATIC / path, media_type=kind)

    return api


class WallListener(PortListener):
    """Opens and closes the wall port. A busy port shows as a message in Settings."""

    def __init__(self, app: FastAPI, host: str = "0.0.0.0", port: int = 8082,
                 name: str = "wall", env_hint: str = "BOXBEACON_WALL_PORT"):
        """`port` is the port inside the container; screens may use another one mapped to it."""
        super().__init__(app, port, name, env_hint, host)
