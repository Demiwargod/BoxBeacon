"""
Box Beacon - the web server.

Run locally for development:
    BOXBEACON_CONFIG=config/config.yaml BOXBEACON_DATA_DIR=./data uvicorn app.main:app --reload

Endpoints:
    GET    /                     the dashboard
    GET    /api/state            everything the dashboard shows (JSON)
    GET    /api/events           recent colour changes
    POST   /api/agent/report     agents send their data here, or what has changed in it (needs AGENT_TOKEN)
    DELETE /api/devices/{id}     forget an agent that no longer exists
    GET    /api/settings         what the Settings window shows
    PUT    /api/settings         change a setting (automatic updates on/off)
    POST   /api/updates/check    ask the updater to look for a new version now
    POST   /api/updates/install  ask the updater to install the new version now
    PUT    /api/settings/qnap    save the QNAP login and addresses, and start watching them
    DELETE /api/settings/qnap    clear the QNAP login and addresses, to start over
    GET    /api/settings/backup  every setting as a Markdown file, without passwords, keys or tokens
    PUT    /api/settings/connection/{unifi|homeassistant}         save a connection and start watching it
    DELETE /api/settings/connection/{unifi|homeassistant}         stop watching it (config.yaml is used again)
    POST   /api/settings/connection/{unifi|homeassistant}/adopt   copy it from config.yaml into Settings
    GET    /api/updater/instructions  the updater asks what to do (needs AGENT_TOKEN)
    POST   /api/updater/report   the updater says what it found (needs AGENT_TOKEN)
    GET    /healthz              for Docker / uptime checks

  Device types (Settings → Device types; see app/device_types.py):
    GET    /api/device-types                what Settings → Device types shows
    PUT    /api/device-types/devices/{id}   choose a device's type, or give it back to automatic
    POST   /api/device-types/rules          add one of your own rules
    DELETE /api/device-types/rules/{n}      remove rule number n (counting from 0)

  Sign-in on site (Settings → Sign-in on site; see app/local_tls.py, app/own_certificate.py and app/entra.py):
    GET    /api/signin                the local HTTPS address and Microsoft sign-in, secret left out
    PUT    /api/signin/https          {"enabled": true, "addresses": "192.168.1.50 boxbeacon.local"}
    PUT    /api/signin/entra          {"enabled", "tenant", "client_id", "secret", "allowed"}
    DELETE /api/signin/entra          forget the Entra settings
    GET    /api/signin/certificate    the local CA certificate, to install on PCs and phones
    DELETE /api/signin/own-certificate    stop waiting for your own certificate, once its files are gone
    GET    /auth/signin, /auth/entra/start, /auth/entra/callback, /auth/signout
    POST   /auth/password             the sign-in pages (shown before signing in)

  Wall screen (Settings → Wall screen; the screen itself uses its own port, see app/wall.py):
    GET    /api/wall                  what Settings → Wall screen shows
    PUT    /api/wall                  switch it on or off: {"enabled": true}
    PUT    /api/wall/name             what screens call it: {"name": "wall.example.com"}, or "" to go by what they use
    PUT    /api/wall/building         take turns with the plan of the building, or not: {"on": true}
    PUT    /api/wall/frames           pages allowed to show it inside themselves: {"allowed": ["192.168.1.101:8123"]}
    POST   /api/wall/new-address      replace its secret address, cutting off every screen

  More routes are kept beside what they do, and listed at the top of each file:
    app/api_help_desk.py    issues, mutes and maintenance windows
    app/api_people.py       users and roles
    app/api_watch.py        graphs, certificates and history settings
    app/api_new_devices.py  New devices: scanning, adding and ignoring
    app/api_alerts.py       alerts by email, phone and chat, and whose something new is
    app/api_cloud.py        cloud storage and costs, and Settings → Cloud
    app/api_network.py      switches and what's on their ports, finding them, and the Map
    app/api_patches.py      what's waiting to be updated, on everything
    app/api_internet.py     dropouts and speed tests
    app/api_reports.py      the weekly report, power cuts, and lists as spreadsheets
    app/api_keys.py         keys for other programs, and who changed what
    app/api_outside.py      /api/v1/, the API for other programs
    app/api_assistants.py   which AI assistants may look
    app/assistant_talk.py   /mcp, where an AI assistant asks its questions
    app/assistant_sign_in.py  how an assistant asks to be connected, and the page where an admin says yes
    app/api_office.py       what's too old, Cyber Essentials, stickers, and the pages an office prints
    app/api_building.py     the plan of the building, and the makes of smart things
    app/api_update_controller.py   when each machine is updated, and how it went

  Secure agents for Windows and Mac (see app/secure_agents.py; the reports themselves use their own port, app/agent_listener.py):
    GET    /api/agents                      what Settings → Agents shows
    POST   /api/agents/setup                turn them on: makes the recovery code, shown once
    POST   /api/agents/restore              bring back the agent key from the recovery code
    POST   /api/agents/check-code           check a saved copy of the recovery code is right
    PUT    /api/agents/address              the address PCs use to reach Box Beacon
    PUT    /api/agents/updates              let agents update themselves, or not: {"on": true} (see app/agent_updates.py)
    POST   /api/agents/updates/again        let one try a version again that didn't work: {"id": "pc:..."}
    POST   /api/agents/pcs                  add a PC or Mac: returns its one-time code and install line
    POST   /api/agents/pcs/{id}/code        a fresh one-time code for a PC not installed yet
    PUT    /api/agents/pcs/{id}             rename a PC
    DELETE /api/agents/pcs/{id}             remove a PC and cancel its certificate
    DELETE /api/agents                      start over: forget the agent key and every PC
    GET    /api/enrol/windows, /api/enrol/mac   the agent, for a computer with a valid one-time code
    GET    /api/enrol/linux      the install program for a Pi or Linux machine, with a valid one-time code
    POST   /api/enrol            a PC or Mac joins with its one-time code and certificate request

Login: every page needs a name and password (the one in .env, or someone's own
from Settings → Users and roles), a genuine Cloudflare Access pass when single
sign-on is set up (see app/sso.py), or, on the local HTTPS address, a Microsoft
Entra session (see app/entra.py). What each person may then do depends on their
role, checked here for every request (see app/users.py). The sign-in pages
under /auth/ are the only pages shown before signing in.
The one page without a login, the view-only wall screen, is not served here
at all: it has its own port, local network only (app/wall.py).

/mcp, where an AI assistant asks its questions, has a door of its own. A
person's sign-in doesn't open it, and what does opens nothing else
(app/assistants.py). It can only look. An assistant that asks to be connected
uses the few addresses in NO_LOGIN in app/assistant_sign_in.py. They give
nothing away, and an admin has to sign in here and say yes.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import os
import platform
import re
import secrets
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import psutil
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from . import __version__, api_alerts, api_assistants, api_building, api_cloud, api_help_desk, api_internet, api_keys, api_network, api_new_devices, api_office, api_outside, api_patches, api_people, api_reports, api_update_controller, api_watch, arrivals as who_is_that, assistant_sign_in, assistant_talk, containers, printers_3d, weekly
from .agent_listener import AgentListener, build_app
from .agent_updates import AgentUpdates
from .wall import CHANGES_SHOWN, Screens, WallListener, build_wall_app, check_frame_host, short_key, wall_view
from .wall_web import WallWeb
from .agents import ID_PATTERN, build_device
from .arrivals import Arrivals
from .assistant_sign_in import ABOUT_ADDRESS, ALLOW as ASSISTANTS_ALLOWED_AT, NO_LOGIN as ASSISTANTS_INTRODUCE_AT, SignIns, own_address
from .assistant_tools import Looks
from .assistants import ADDRESS as ASSISTANTS_ASK_AT, NOT_ALLOWED as UNKNOWN_ASSISTANT, Assistants
from .building import Building
from .collectors import REGISTRY, build_collectors
from .collectors.base import Collector, friendly_error
from .collectors.internet import InternetCollector
from .collectors.qnap import QNAPCollector
from .collectors.switch import SwitchCollector
from .collectors.told import ToldCollector
from .collectors.ups import UpsCollector, look_for_one
from .collectors.watched import WatchedCollector, device_id_of
from .config import load_config
from .certs import Certificates
from .change_log import ChangeLog
from .cloud import Cloud
from .cyber import readiness
from .incoming import json_object, read_body
from .episodes import episode
from .entra import COOKIE, PENDING_SECONDS, SESSION_SECONDS, STARTED_COOKIE, EntraSignIn, Sessions, SignInRefused
from .catalogue import CATALOGUE, maker_in
from .device_types import AREAS, MAX_RULES, RULE_FIELDS, TYPES, address_of, Sorted, area_of, comes_and_goes, host_in, maker_and_model, on_your_network, short_name, sort_device
from .forecast import WARN_WITHIN, Forecasts, in_words as full_in_words
from .hardware import build_pc_device
from .history import History
from .internet import FINE, GONE, NOT_KNOWN, InternetRecord
from .issues import STRANGER, Alert, Issues, Problem
from .keys import OPEN_TO_KEYS, Keys
from .lists import Lists
from .local_tls import LocalCertificates, https_link
from .own_certificate import NameInUse, OwnCertificate
from .mailer import GETS, Story, emails_for, letter, send as send_email
from .meanings import explain
from .messages import Channels
from .network import Network, host_of
from .outbox import Outbox
from .patches import Patches
from .pi_installer import PiCodes, program
from .port_listener import PortListener
from .power import PowerCuts, Seen, news as power_news
from .readers import READERS, Nearby
from .reports import RECEIPT, fit_in, is_changes, may_be_quiet_for, with_receipt
from .scan import KINDS, NetworkScan, group_of, made_up, maker_of, tidy_mac
from .models import CATEGORIES, Check, Device, Status, natural_key
from .secure_agents import AgentError, SecureAgents
from .settings import Settings
from .timing import DOWN_CHECKS, STAGE_RANK, good_share, is_down, scale, stage
from .too_old import TooOld, end_of, system_of
from .two_step import StartAgain, TooManyCodes, TwoStep
from .update_controller import Facts as UpdateFacts, UpdateController
from .update_helpers import UpdateHelpers
from .passwords import matches
from .users import MAIN_ADMIN, SavedSessions, SlowDown, TooManyTries, Users, may
from .smart_things import EVERY as SMART_EVERY, SmartThings
from .sso import ACCESS_HEADER, CloudflareAccess
from .snmp import Snmp
from .store import Store
from .switch_finder import SwitchFinder
from .switches import SwitchBook, ports_id
from .this_computer import how_to
from .written_down import WrittenDown

STATIC = Path(__file__).parent / "static"
WINDOWS_AGENT = Path(__file__).parent.parent / "agents" / "windows" / "boxbeacon-secure-agent.ps1"
MAC_AGENT = Path(__file__).parent.parent / "agents" / "mac" / "boxbeacon_mac_agent.py"
MAX_REPORT_BYTES = 256 * 1024
MAX_AGENTS = 500  # that use the token. Someone who got hold of it could otherwise make up machines until the memory ran out

cfg = load_config()
store = Store(cfg["general"]["data_dir"])
collectors: list[Collector] = build_collectors(cfg)
agent_reports: dict[str, tuple[dict, float]] = {}  # id -> (payload, received time)
settings = Settings(cfg["general"]["data_dir"])
history = History(cfg["general"]["data_dir"], lambda: settings.values["history"])
store.on_reading = history.record
forecasts = Forecasts(history)
store.more_checks = lambda device: filling_up(device)
power_cuts = PowerCuts(store.db)
issues = Issues(store.db, lambda: settings.values["maintenance"]["windows"])
outbox = Outbox(store.db, lambda: settings.values["email"], send_email)
channels = Channels(store.db, lambda: settings.values["alerts"]["channels"])
arrivals = Arrivals(store.db)
scan = NetworkScan(store.db, lambda: settings.values["scan"])
cloud = Cloud(store.db, lambda: settings.values["cloud"]["connections"], lambda: settings.values["history"])
pi_codes = PiCodes()
users = Users(cfg["general"]["data_dir"])
slow_down = SlowDown()
two_step = TwoStep(users, off=os.environ.get("BOXBEACON_TWO_STEP", "").strip().lower() == "off")
changes = ChangeLog(store.db)
keys = Keys(settings)
assistants = Assistants(settings)
assistant_sign_ins = SignIns(assistants, cfg["general"]["data_dir"])
too_old = TooOld(settings)
written = WrittenDown(settings)
password_helpers = ThreadPoolExecutor(2, thread_name_prefix="passwords")  # checking one is hard work on purpose: this keeps it away from everything else
wired_to: dict[str, tuple[str, str]] = {}  # an IP or hardware address -> the switch or access point it's connected to and the port, from UniFi
running: list[Collector] = []  # every collector running now: config.yaml's and Settings'
changing_collectors = asyncio.Lock()  # so two people saving Settings together can't start the same collector twice
collector_tasks: dict[str, asyncio.Task] = {}  # each collector's source -> its running loop
heard_from: set[str] = set()  # the sources of the collectors that have answered since Box Beacon started
book = SwitchBook(store.db, history.note)  # what every switch says about its ports
network = Network(store, settings, book, scan, wired_to, classified=lambda now: classified(now),
                  neighbours=lambda: [item for collector in running for item in collector.neighbours],
                  fronts=lambda: {device_id: ports for collector in running for device_id, ports in collector.fronts.items()},
                  hosts=lambda rows: containers.hosts_view(rows, every_report()))
issues.behind = network.connected_through
finder = SwitchFinder(settings, scan)


def home_assistant() -> dict:
    """Home Assistant's address and token, from Settings or else from config.yaml. {} when there isn't one."""
    entries = [entry for kind, entry in settings.connection_entries() if kind == "homeassistant"] or cfg.get("homeassistant") or [{}]
    return entries[0]


# Smart things: a reader for each make, given what's saved for it, and the plan of the building they're on.
smart = SmartThings(store.db, [make(home_assistant if make.key == "homeassistant" else lambda key=make.key: settings.values["smart"][key]) for make in READERS], lambda: settings.values["smart"]["on"])
network.names_from_makers = smart.names
building = Building(settings, smart, network, classified=lambda now: classified(now), mac_of=lambda device: mac_of(device), made_by=lambda device, kind: made_by(device, kind),
                    place_written=lambda device_id: written.about(device_id)["place"])
patches = Patches(store.db, settings, network)
internet_record = InternetRecord(store.db, lambda: settings.values["internet"], router=lambda: own_router())
internet_collector = InternetCollector(internet_record, cfg)
qnap_clashes: list[str] = []  # Settings QNAPs not used because config.yaml has one with the same name

# Secure Windows agents. Inside Docker the agent port is always 8443; BOXBEACON_AGENT_PORT
# is the port PCs use on your network, which docker-compose.yml maps to it.
secure = SecureAgents(cfg["general"]["data_dir"], int(os.environ.get("BOXBEACON_AGENT_PORT") or 8443))
pc_reports: dict[str, tuple[dict, float]] = {}  # PC id -> (its last report, when it arrived)
updates = AgentUpdates(__version__, lambda: settings.values["agent_updates"])


def agents_of(kind: str) -> dict[str, dict]:
    """The last report of every agent of one kind ("windows", "mac" or "linux"), by device id."""
    if kind == "linux":  # not the older Windows agent, nor one someone wrote: those can't be updated from here
        return {f"agent:{name}": report for name, (report, _) in agent_reports.items() if str(report.get("agent_version")).startswith("python ")}
    return {f"pc:{pc_id}": report for pc_id, (report, _) in pc_reports.items() if kind_of(pc_id) == kind}


def kind_of(pc_id: str) -> str:
    """"windows" or "mac", for a computer with the secure agent. "" once it has been removed."""
    pc = secure.pcs().get(pc_id)
    return (pc.get("system") or "windows") if pc else ""


def answer_agent(device: Device, kind: str, report: dict) -> dict:
    """What an agent hears back: a receipt for its report, how long it may stay quiet, and whether to update itself."""
    answer = {"status": device.status.label, "receipt": report[RECEIPT], "quiet_s": may_be_quiet_for(cfg)}
    update = updates.offer(device.id, kind, report, agents_of(kind))
    return {**answer, "update": update} if update else answer


def take_pc_report(pc: dict, message: dict, received: float) -> dict | None:
    """A report arrived on the agent port: update the computer's card, and give the answer. None if a full one is needed."""
    report = fit_in(pc_reports.get(pc["id"]), message, received) if is_changes(message) else message
    if report is None:
        return None
    report = with_receipt(report)
    secure.record_report(pc, report, received)
    device = build_pc_device(pc, report, received, cfg)
    pc_reports[pc["id"]] = (report, received)
    store.upsert(device)
    store.save_report(device.id, report, received)
    return answer_agent(device, kind_of(pc["id"]), report)


def as_count(waiting, name: str) -> int:
    """A number of updates from an agent's report, or 0 if it doesn't say."""
    value = waiting.get(name) if isinstance(waiting, dict) else 0
    return value if type(value) is int and value > 0 else 0


def machines_with_updates() -> list[tuple]:
    """Every machine that could let Box Beacon update it: (id, name, the kind of system, its system in words, how many updates its agent says it's missing, and how many are for security)."""
    out = []
    for device_id, report in every_report().items():
        device, waiting = store.devices.get(device_id), report.get("updates")
        # A PC counts even before Windows has answered its agent: the helper asks for itself.
        system = "windows" if device_id.startswith("pc:") and kind_of(device_id[3:]) == "windows" else "linux" if isinstance(waiting, dict) and waiting.get("by") == "apt" else ""
        if device and system:
            out.append((device_id, device.name, system, str(report.get("os") or system.title())[:60], *(as_count(waiting, k) for k in ("count", "security"))))
    return sorted(out, key=lambda m: natural_key(m[1]))


def not_answering(device_id: str) -> set[str]:
    """What's wrong on one machine as seen from across the network: its own checks, and anything else watched at its address."""
    machine = store.devices.get(device_id)
    if not machine:
        return set()
    here = host_of(machine)
    beside = {d.name for d in store.devices.values() if d.id != device_id and here and host_of(d) == here and d.status == Status.CRIT}
    return beside | {c.name for c in machine.checks if c.status == Status.CRIT and c.name != "Agent"}


def tell_admins(subject: str, detail: str, link: str, level: str) -> None:
    """News about updates. It goes to everyone who's told about anything, because it can't wait and nobody can have muted it."""
    now, story = time.time(), Story(subject, detail, level, f"{settings.link()}/#{link}" if settings.link() else "")
    channels.news(subject, [story], now)
    if settings.values["email"]["enabled"]:
        outbox.add([(person["email"], subject, *letter([story])) for person in settings.values["email"]["recipients"]], now)


update_helpers = UpdateHelpers(secure)
update_controller = UpdateController(store.db, settings, update_helpers, UpdateFacts(
    name=lambda d: store.devices[d].name if d in store.devices else d.split(":", 1)[-1], system=lambda d: "windows" if d.startswith("pc:") else "linux",
    first_seen=lambda d, name: patches.first_seen(d, name), not_answering=not_answering,
    hosts_us=lambda d: str(every_report().get(d, {}).get("hostname") or "?").lower() == platform.node().lower() or any("boxbeacon" in f"{c.get('name')} {c.get('image')}".lower().replace("-", "") for c in every_report().get(d, {}).get("containers") or [] if isinstance(c, dict)),
    server=lambda d: d in store.devices and sort_device(store.devices[d], settings.values["device_types"]).type == "server"), tell_admins)


def answer_helper(helper: dict, message: dict, received: float) -> dict:
    """What an update helper hears back: whether it's its turn, and if there's nothing else for it, a newer version of itself."""
    answer = update_controller.asked(helper, message, received)
    if not {"turn", "ask", "look", "got"} & answer.keys() and (message.get("stage") or "idle") == "idle" and message.get("hello") is not True:
        kind = f"helper-{helper['system']}"
        everyone = {f"up:{d}": {"agent_version": h.get("helper"), "can_update": True, "update_problem": h.get("problem")} for d, h in update_controller.heard.items() if str(h.get("helper")).startswith(helper["system"])}
        me = f"up:{helper['device']}"
        if me in everyone and (update := updates.offer(me, kind, everyone[me], everyone)):
            answer["helper"] = update
    return answer


listener = AgentListener(secure, build_app(secure, take_pc_report, update_helpers, answer_helper),
                         port=int(os.environ.get("BOXBEACON_AGENT_LISTEN_PORT") or 8443))

# The wall screen. Inside Docker its port is always 8082; BOXBEACON_WALL_PORT is the
# port screens use on your network, which docker-compose.yml maps to it.
screens = Screens()
wall_web = WallWeb()


def wall_payload(tall: bool = False) -> dict:
    """What the wall screen shows. If something odd stops its web or the building being drawn, everything else on the screen still is."""
    shown = state_payload()
    try:
        web = wall_web.view(*network.picture(), {d["id"]: d["stage"] for d in shown["devices"]}, tall)
    except Exception as problem:
        trouble("wall screen", problem)
        web = None
    try:
        floors = building.for_the_wall(short_key) if settings.values["wall"]["building"] else []
    except Exception as problem:
        trouble("wall screen", problem)
        floors = []
    return wall_view(shown, store.events(CHANGES_SHOWN), web, floors)


wall_app = build_wall_app(lambda: settings.wall_secret(), wall_payload, screens,
                          lambda: settings.values["wall"]["frame_from"], lambda name: notice(wall_name_in_use, name))
wall_listener = WallListener(wall_app, port=int(os.environ.get("BOXBEACON_WALL_LISTEN_PORT") or 8082))
# The same wall screen over HTTPS (8445 inside Docker), for pages opened at an https://
# address, such as Home Assistant, which browsers won't let show a plain http:// page.
# It uses your own certificate if there is one, and is open whenever the wall screen is. Without
# one it uses Box Beacon's, so it only opens while the local HTTPS address is switched on.
wall_https_listener = WallListener(wall_app, port=int(os.environ.get("BOXBEACON_WALL_HTTPS_LISTEN_PORT") or 8445),
                                   name="wall-https", env_hint="BOXBEACON_WALL_HTTPS_PORT")


# ------------------------------------------------------------------ background loops
# Everything below runs for as long as Box Beacon does. A loop that stopped after one unexpected
# problem would leave things quietly unwatched, so each says what went wrong and carries on.
def trouble(where: str, problem: Exception) -> None:
    """Say in the log that something in the background went wrong."""
    print(f"[{where}] {type(problem).__name__}: {problem}")


async def run_collector(collector: Collector) -> None:
    """Run one collector forever, every `interval` seconds."""
    await asyncio.sleep(1)
    while True:
        try:
            await collect_from(collector)
        except Exception as problem:  # the answer couldn't be kept: a full disk, say
            trouble(collector.source, problem)
        await asyncio.sleep(collector.interval)


async def collect_from(collector: Collector) -> None:
    """Ask one collector for its devices, or show why it couldn't get them."""
    try:
        devices = leave_out_internet(collector, await asyncio.wait_for(collector.collect(), timeout=collector.interval))
        store.replace_source(collector.source, devices)
        learn_from(collector.neighbours, collector.networks)
        if collector.source not in heard_from:
            heard_from.add(collector.source)
            network.changed()  # its first answer: the Map would otherwise show what little was known before it
    except Exception as exc:  # never let one broken collector stop the others
        message = friendly_error(exc)
        print(f"[{collector.source}] {message}")
        store.source_failed(collector.source, collector.name, collector.category, message[:200])


def leave_out_internet(collector: Collector, devices: list[Device]) -> list[Device]:
    """UniFi can have a card for the internet too. Two would mean two alerts, so only what it knows about the provider is kept."""
    if collector is internet_collector or not settings.values["internet"]["on"]:
        return devices
    for device in devices:
        if device.id.endswith(":internet"):
            internet_record.told_by_unifi = device.info
    return [device for device in devices if not device.id.endswith(":internet")]


def own_router(now: float | None = None) -> str:
    """How your own router or firewall is, for the internet record: it says whose fault a dropout was."""
    stages = {row[3] for row in classified(now) if row[1].type in ("firewall", "router")} - {"unknown", "offline"}
    return NOT_KNOWN if not stages else GONE if stages == {"down"} else FINE


def learn_from(neighbours: list[dict], networks: list[dict]) -> None:
    """Take in what UniFi knows: names and hardware addresses and which networks there are, for New devices, and what's connected to what.

    A link is only ever replaced, never cleared. When a switch fails, everything on it drops off UniFi's
    list, and that's exactly when it matters which switch it was on.
    """
    scan.learn_networks(networks)
    if not neighbours:
        return
    scan.learn(neighbours, unifi=True)
    follow_addresses()
    for item in neighbours:
        for address in (item.get("ip"), tidy_mac(item.get("mac"))):
            if address and item.get("behind"):
                wired_to[address] = (item["behind"], item.get("port") or "")


def follow_addresses() -> None:
    """Something that's watched may have been given another address: carry on watching it there."""
    for name in settings.follow(scan.where_now, lambda address: scan.macs.get(address, "")):
        print(f"[watch] {name} has a new address. Following it.")


def look_at_agents() -> None:
    """Look at every agent's last report again, so one that has gone quiet is noticed."""
    for agent_id, (payload, received) in list(agent_reports.items()):
        if f"agent:{agent_id}" in store.devices:
            store.upsert(build_device(agent_id, payload, received, cfg))
    for pc_id, (payload, received) in list(pc_reports.items()):
        pc = secure.pcs().get(pc_id)
        if pc:
            store.upsert(build_pc_device(pc, payload, received, cfg))


async def watchdog() -> None:
    """Every half minute: notice quiet agents, note the colours for the 24-hour bars, and look for issues to alert about.

    Each part is tried on its own, because the last is the one that matters
    most: whatever goes wrong with the others, the alerts still go out.
    """
    while True:
        for part in (look_at_agents, record_areas, look_for_issues, look_for_arrivals, look_for_power_cuts, update_controller.tick, store.write_reports):
            try:
                part()
            except Exception as problem:
                trouble(part.__name__, problem)
        await asyncio.sleep(30)


async def housekeeping() -> None:
    """Once a minute write the waiting readings; once an hour keep everything within the limits in Settings.

    The history can be large, so that part runs in a helper thread and the dashboard carries on meanwhile.
    """
    minutes = 0
    while True:
        await asyncio.sleep(60)
        try:
            if minutes % 60 == 0:
                keep = settings.values["history"]["event_days"]
                store.retention_days = keep
                store.prune()
                issues.prune(keep)
                update_controller.prune()
                cloud.prune()
                internet_record.prune(keep)
                power_cuts.prune(keep)
                changes.prune(keep)
                smart.prune()
                await asyncio.to_thread(history.tidy)
                await asyncio.to_thread(forecasts.look)
            else:
                await asyncio.to_thread(history.flush)
        except Exception as problem:  # a full disk, say: try again next minute
            trouble("history", problem)
        minutes += 1
        try:
            send_weekly_report()
        except Exception as problem:
            trouble("weekly report", problem)


async def send_messages() -> None:
    """Send whatever is waiting: emails, and messages to phones and chat. Checked often, so an alert goes within seconds."""
    async def keep_sending(name: str, send_due) -> None:
        """One way of sending. Email and the rest each have a loop, so a slow mail server doesn't hold up a phone."""
        while True:
            await asyncio.sleep(10)
            try:
                await send_due()
            except Exception as problem:
                trouble(name, problem)
    await asyncio.gather(keep_sending("email", outbox.send_due), keep_sending("messages", channels.send_due))


async def look_for_ups(hosts: list[str] | None = None) -> int:
    """See whether a NAS, a server or a UPS itself has a battery backup that can be asked. Watch any that's found. Returns how many."""
    named = {}  # address -> what the UPS there is called, if it has no name of its own
    for device, kind, *_ in classified():
        if kind.type in ("storage", "server", "ups") and not device.id.startswith("ups:") and (address := host_of(device)):
            named[address] = device.name if kind.type == "ups" else f"UPS on {device.name}"
    for item in scan_view()["new"]:
        if item["kind"] in ("storage", "ups", "linux", "pi"):
            named.setdefault(item["address"], item["name"] if item["kind"] == "ups" else f"UPS on {item['name']}")
    asked, switches = hosts or list(named)[:100], settings.values["switches"]
    snmp, added = Snmp(timeout=1, tries=1), 0
    try:
        for found in await asyncio.gather(*(look_for_one(host, snmp, [n for n in (switches["snmp"], *switches["also"], "public") if n]) for host in asked)):
            added += sum(settings.add_ups(one, named.get(one["host"], "UPS"), wanted=bool(hosts)) for one in found)
    finally:
        snmp.close()
    if added:
        print(f"[ups] {added} battery backup(s) found")
        await apply_settings()
    return added


async def check_certificates_and_scan() -> None:
    """Read certificates as they fall due, scan the network every hour if that's switched on, and look for battery backups."""
    await asyncio.sleep(5)
    looked = 0.0
    while True:
        try:
            await site_certificates.check()
            due = time.time() - (scan.last_scan or 0) >= 3600
            if settings.values["scan"]["auto"] and due and not scan.progress:
                await scan.scan()
                follow_addresses()
            if time.time() - looked >= 3600 and len(heard_from) >= len(running) - 1:  # once everything has had a chance to say what it is
                looked = time.time()
                await look_for_ups()
        except Exception as problem:
            trouble("checks", problem)
        await asyncio.sleep(60)


def things_nearby() -> list[Nearby]:
    """Everything on the network that could be asked what it's called, for the readers of smart things."""
    near: dict[str, Nearby] = {}
    _, things, facts = network.picture()
    for one, thing in things.items():
        fact = facts[one]
        if fact.get("address") and thing.kind not in ("container", "outside") and not thing.on:
            mac = scan.macs.get(fact["address"], "") or min(thing.macs, default="")
            near[fact["address"]] = Nearby(fact["address"], mac, fact["name"], thing.maker or maker_in(fact["name"]), fact["type"], fact["device"])
    found = scan.view(set(), set())
    for item in (*found["new"], *found["ignored"]):
        if item["last_seen"] >= (scan.last_scan or 0):
            near.setdefault(item["address"], Nearby(item["address"], item["mac"], item["name"], item["maker"], item["suggested"]))
    here = {one.mac for one in near.values()}
    for thing in smart.things.values():  # one that was off when the network was last scanned is still asked, so it's noticed as soon as it's back
        if thing.address and thing.mac not in here:
            near.setdefault(thing.address, Nearby(thing.address, thing.mac, thing.name, thing.maker, thing.type))
    return [one for one in near.values() if is_private(one.address)]


def is_private(address: str) -> bool:
    """True for the address of something on this network. A name isn't one."""
    try:
        return ipaddress.ip_address(address).is_private
    except ValueError:
        return False


async def look_at_smart_things() -> None:
    """Read every smart thing once, and call the watched ones what their owner calls them."""
    await smart.read(things_nearby())
    building.changed()
    chosen = {key.removeprefix("at:"): name for key, name in settings.values["smart"]["names"].items() if key.startswith("at:")}
    if renamed := settings.rename_checks(smart.names(), chosen):
        print(f"[smart things] now called what their owner calls them: {', '.join(renamed)}")
        await apply_settings()


async def read_smart_things() -> None:
    """Every half a minute: what each plug, light and heater is called, and whether it's on."""
    await asyncio.sleep(5)
    while True:
        try:
            await look_at_smart_things()
        except Exception as problem:
            trouble("smart things", problem)
        await asyncio.sleep(SMART_EVERY)


async def test_speed() -> None:
    """Test the internet's speed as often as it's set to on the Internet page."""
    while True:
        await asyncio.sleep(60)
        try:
            if internet_record.test_due():
                await internet_record.test()
        except Exception as problem:
            trouble("speed test", problem)


async def read_clouds() -> None:
    """Ask Azure and AWS for whatever is due: sizes every hour, costs at 2 in the morning."""
    await asyncio.sleep(10)
    while True:
        try:
            await cloud.check()
        except Exception as problem:
            trouble("cloud", problem)
        await asyncio.sleep(60)


def classified(now: float | None = None) -> list[tuple]:
    """Every device in name order, with its type (and why), area and stage on the overview."""
    now = now or time.time()
    rows = []
    for device in sorted(store.devices.values(), key=lambda d: natural_key(d.name)):
        try:
            kind = sort_device(device, settings.values["device_types"])
        except Exception as problem:  # every page and every alert goes through here, so one odd device mustn't stop the rest
            trouble(device.id, problem)
            kind = Sorted("other", "Not recognised", False)
        since, crit_since = store.problem_times(device.id)
        st = stage(device, crit_since, now, cfg["timing"], comes_and_goes(kind.type))
        if st == "offline":
            since = store.offline_since(device.id)
        rows.append((device, kind, area_of(kind.type), st, since, crit_since))
    return rows


def may_be_off(device) -> bool:
    """True for a device people switch off (a PC, laptop, phone or tablet), going by its type in Settings."""
    return comes_and_goes(sort_device(device, settings.values["device_types"]).type)


store.may_be_off = may_be_off


def offline_card(shown: dict) -> dict:
    """How an offline PC or phone is shown: its last known readings, but "not answering" in grey, not red."""
    checks = [{**c, "status": "offline"} if c["status"] == "crit" and c["name"].casefold() in DOWN_CHECKS else c
              for c in shown["checks"]]
    missing = next((c["detail"] for c in checks if c["status"] == "offline"), "")
    return {**shown, "status": "offline", "checks": checks, "summary": missing or "Switched off or away"}


def record_areas(now: float | None = None) -> None:
    """Note the worst colour in each area, and each device's own, for the 24-hour bars.

    Offline PCs and phones don't count against their area.
    """
    worst: dict[str, int] = {}
    rows = classified(now)
    for _, _, area, st, _, _ in rows:
        worst[area] = max(worst.get(area, 0), STAGE_RANK[st])
    if worst:
        store.record_areas(worst, now)
        store.record_devices({row[0].id: STAGE_RANK[row[3]] for row in rows}, now)


# ------------------------------------------------------------------ issues and alerts
LEVEL_OF = {Status.WARN: "warn", Status.CRIT: "crit"}


def problems_now(now: float) -> tuple[list[Problem], set, set[str]]:
    """What's wrong now, what can't be judged now, and everything that's known, for app/issues.py."""
    problems, unsure, known = [], set(), set()
    for device, _, area, st, _, _ in classified(now):
        known.add(device.id)
        if st == "offline" or all(check.status == Status.UNKNOWN for check in device.checks):
            unsure.add(device.id)  # switched off, or its connection is failing: nothing new can be said about it
            continue
        gone = is_down(device)
        if gone:  # its other readings are old, so leave any issues about them as they are
            unsure.update((device.id, check) for check in issues.for_device(device.id))
        for check in device.checks:
            down = check.status == Status.CRIT and check.name.casefold() in DOWN_CHECKS
            if check.status == Status.UNKNOWN:
                unsure.add((device.id, check.name))
            elif check.status >= Status.WARN and (down or not gone):
                # "No report for 7m" would change every minute; how long it's been is shown anyway.
                detail = "No report from its agent" if down and check.detail.startswith("No report for") else check.detail
                problems.append(Problem(device.id, device.name, area, check.name, detail,
                                        "down" if down else LEVEL_OF[check.status]))
    for row in site_certificates.rows(now):  # websites added by hand are devices, so they're in the list above
        if row["added"]:
            continue
        known.add(row["device_id"])
        if row["level"] == "unknown":
            unsure.add(row["device_id"])
        elif row["level"] != "ok":
            problems.append(Problem(row["device_id"], row["name"], "internet", "Certificate", row["words"], row["level"]))
    known |= {f"cloud:{connection['id']}" for connection in settings.values["cloud"]["connections"]}
    over, waiting = cloud.problems(now)
    problems += [Problem(device_id, name, "cloud", check, words, level) for device_id, name, check, words, level in over]
    unsure |= waiting
    return problems, unsure, known


def look_for_issues(now: float | None = None) -> None:
    """Open and close issues to match what's wrong now, and tell people about any alerts that are due."""
    now = now or time.time()
    alerts = issues.sync(*problems_now(now), now)
    if settings.has_backup():
        alerts += issues.unanswered(settings.values["alerts"]["nobody_after"] * 60, now)
    if alerts:
        tell_people(alerts, now)


def tell_people(alerts: list[Alert], now: float) -> None:
    """Put alerts in the queue for everyone who asked for them, by email, phone and chat."""
    email, link = settings.values["email"], settings.link()
    if email["enabled"]:
        outbox.add(emails_for(alerts, email["recipients"], network.connected_through, link, now), now)
    channels.alert(alerts, network.connected_through, link, now)


def tell_news(subject: str, stories: list[Story], now: float) -> None:
    """Tell everyone who gets everything about something that isn't a fault: something new on the network, or a power cut that's over."""
    channels.news(subject, stories, now)
    email = settings.values["email"]
    if email["enabled"]:
        outbox.add([(person["email"], subject, *letter(stories)) for person in email["recipients"] if GETS[person["gets"]] == GETS["all"]], now)


# ------------------------------------------------------------------ disks filling up, and power cuts
def filling_up(device: Device) -> list[Check]:
    """A warning for each of a device's disks that will be full within two weeks, unless the disk is already amber or red."""
    fine = {check.name for check in device.checks if check.status == Status.OK}
    return [Check(f"{label} filling up", Status.WARN, full_in_words(days)) for label, days in forecasts.of(device.id).items() if days <= WARN_WITHIN and label in fine]


def look_for_power_cuts(now: float | None = None) -> None:
    """Notice when things started again together, and tell the story once it has settled."""
    now, seen, battery = now or time.time(), [], None
    for device, kind, _, st, _, _ in classified(now):
        seen.append(Seen(device.id, device.name, kind.type, st not in ("down", "offline", "unknown"), device.booted, network.connected_through(device.id)))
        if kind.type == "ups" and "on_battery" in device.extra:
            battery = bool(battery) or device.extra["on_battery"]
    for cut in power_cuts.look(seen, now, battery):
        story = power_news(cut, settings.link())
        tell_news(story.title, [story], now)


# ------------------------------------------------------------------ the weekly report
def write_weekly_report(now: float | None = None) -> dict:
    """Last week in plain words. Everything it says comes from the same places as the pages."""
    now = now or time.time()
    filling = [(device.name, f"device/{quote(device.id, safe='')}", label, days) for device, *_ in classified(now) for label, days in forecasts.of(device.id).items() if days <= WARN_WITHIN]
    return weekly.write_week({
        "issues": issues.listing(now), "watching": len(store.devices), "certificates": site_certificates.rows(now), "filling": filling, "arrivals": arrivals_view(),
        "updates": patches.view(classified(now), every_report(), now)["rows"], "power": power_cuts.view(now - weekly.WEEK), "too_old": too_old.rows(classified(now), made_by, now),
        "internet": internet_record.totals(now - weekly.WEEK, now) if internet_record.since else None,
        "internet_before": internet_record.totals(now - 2 * weekly.WEEK, now - weekly.WEEK) if internet_record.since else None}, now)


def send_weekly_report(now: float | None = None) -> None:
    """On Monday morning, email the report to everyone who's down for it. Once."""
    now, conf = now or time.time(), settings.values["email"]
    people = [person["email"] for person in conf["recipients"] if person.get("weekly")]
    this_week = weekly.due(settings.values["reports"]["weekly_sent"], now)
    if this_week and people and conf["enabled"]:
        settings.values["reports"]["weekly_sent"] = this_week
        settings.save()
        subject, text, html = weekly.email(write_weekly_report(now), settings.link())
        outbox.add([(address, subject, text, html) for address in people], now)


# ------------------------------------------------------------------ who's that?
def look_for_arrivals(now: float | None = None) -> None:
    """Notice anything that has just joined the network, and say so to everyone who gets everything."""
    now = now or time.time()
    if scan.last_scan or scan.unifi_at or book.known:
        arrivals.start(now)
    joined = arrivals.look(network.unwatched_now(now) + scan.without_mac(), now)
    if not joined or not settings.values["alerts"]["new_devices"]:
        return
    tell_news(*who_is_that.news(joined, settings.link(), now), now)


SIGNED_IN = ("homeassistant", "meross", "hue", "tplink")  # what can only be read with its owner's sign-in or button. A Shelly tells anyone, so it could be anyone's


def arrivals_view() -> list[dict]:
    """What has joined lately and hasn't been claimed, with everything that's known about each now. Watching something, ignoring it, or having it in the maker's app, claims it."""
    waiting = arrivals.waiting()
    if not waiting:
        return []
    _, things, facts = network.picture()
    here = {item["mac"]: item for item in network.unwatched_now()}
    watched = {mac for one, thing in things.items() if not one.startswith("mac:") for mac in thing.macs}
    rows = []
    known_by_owner = {thing.mac for thing in smart.things.values() if thing.source in SIGNED_IN} | set(smart.where())
    for row in waiting:
        if row["mac"] and (row["mac"] in watched or row["mac"] in known_by_owner or scan.is_ignored(row["mac"])):
            arrivals.answer(row["key"], True, "")
            continue
        known = here.get(row["mac"]) or {**facts.get(f"mac:{row['mac']}", {}), "where": ""}
        rows.append({"id": row["key"], "mac": row["mac"], "at": row["first_seen"], "unknown": row["verdict"] == "unknown", "name": known.get("name") or row["name"] or row["key"].removeprefix("at:"),
                     "address": known.get("address") or (row["key"].removeprefix("at:") if row["key"].startswith("at:") else ""), "maker": known.get("maker", ""), "where": known["where"],
                     "here": row["mac"] in here or not row["mac"], "hides": made_up(row["mac"]), "type": TYPES.get(known.get("type", ""), ("",))[0]})
    return rows


def whose_is_it(key: str, ours: bool, who: str) -> int | None:
    """Someone has said whether something new is theirs. If nobody recognises it, open an issue that says where it is, and return its number."""
    arrivals.answer(key, ours, who)
    if ours:
        if number := issues.for_device(f"stranger:{key}").get(STRANGER):
            issues.comment(number, who, "It's ours.")
            issues.resolve(number, who)
        return None
    row = next((r for r in arrivals_view() if r["id"] == key), None) or {"name": key, "where": "", "address": "", "mac": ""}
    where = f"It's connected to {row['where']}. " if row["where"] else ""
    facts = ", ".join(filter(None, (row["address"], row["mac"])))
    return issues.raise_by_hand(f"stranger:{key}", row["name"], "network", STRANGER, f"{who} doesn't know what this is. {where}{facts}".strip(), who)


def start_collector(collector: Collector) -> None:
    """Start a collector's loop in the background and remember it, so it can be stopped later."""
    collector_tasks[collector.source] = asyncio.create_task(run_collector(collector))


def is_printer(device: Device) -> bool:
    """True for something in Printers: it's asked about its paper and toner as well."""
    return sort_device(device, settings.values["device_types"]).type == "printer"


def wanted_collectors() -> list[Collector]:
    """The collectors that should be running, from config.yaml and Settings together.

    A UniFi or Home Assistant connection set up in Settings takes the place of
    the config.yaml one, so the same thing is never watched twice. QNAPs from
    Settings run alongside any in config.yaml, unless a name is used by both.
    """
    from_settings = settings.connection_entries()
    replaced = {kind for kind, _ in from_settings}
    wanted = [c for c in collectors if c.kind not in replaced]
    for kind, entry in from_settings:
        wanted.append(REGISTRY[kind](entry, cfg))
    taken = {c.source for c in wanted}
    qnap_clashes.clear()
    for entry in settings.qnap_entries():
        collector = QNAPCollector(entry, cfg)
        if collector.source in taken:
            print(f"[settings] '{entry['name']}' is already in config.yaml; using that one")
            qnap_clashes.append(entry["name"])  # shown as a warning in Settings
            continue
        taken.add(collector.source)
        wanted.append(collector)
    checks, sites = settings.values["watch"]["checks"], settings.values["certificates"]["sites"]
    if checks or sites:
        wanted.append(WatchedCollector(checks, sites, site_certificates.verdict, cfg, is_printer))
    switches = settings.values["switches"]
    wanted += [SwitchCollector(entry, book, cfg) for entry in switches["watch"]]
    if switches["told"]:
        wanted.append(ToldCollector(switches["told"], network, cfg))
    if settings.values["ups"]["watch"]:
        wanted.append(UpsCollector(settings.values["ups"]["watch"], cfg))
    if settings.values["internet"]["on"]:
        wanted.append(internet_collector)
    return wanted


async def apply_settings() -> None:
    """Start and stop collectors to match config.yaml and Settings.

    Runs at start-up and whenever a connection in Settings is saved, so changes
    take effect straight away without restarting Box Beacon. Tiles of anything
    no longer watched are removed.
    """
    async with changing_collectors:
        wanted = wanted_collectors()
        wanted_sources = {c.source for c in wanted}
        for old in running:
            if old in wanted:
                continue  # a config.yaml collector that carries on unchanged
            task = collector_tasks.pop(old.source, None)
            if task:
                task.cancel()
            if old not in collectors:
                await old.close()  # built from Settings; a fresh one is made each time
            if old.source not in wanted_sources:
                store.replace_source(old.source, [])
        for collector in wanted:
            if collector not in running:
                start_collector(collector)
        running[:] = wanted


def bring_back_agents() -> None:
    """After a restart: the agents known about before, as they were when each last reported."""
    for dev_id, payload, received in store.load_reports():
        kind, _, agent_id = dev_id.partition(":")
        try:
            if kind == "agent":
                store.devices[dev_id] = build_device(agent_id, payload, received, cfg)
                agent_reports[agent_id] = (payload, received)
            elif kind == "pc" and agent_id in secure.pcs():  # a removed PC's last report is left out
                store.devices[dev_id] = build_pc_device(secure.pcs()[agent_id], payload, received, cfg)
                pc_reports[agent_id] = (payload, received)
                secure.pcs()[agent_id]["last_report"] = received  # the list in Settings is only written now and then
        except Exception as problem:  # one odd report mustn't stop Box Beacon starting: it comes back when it next reports
            trouble(dev_id, problem)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """What happens when Box Beacon starts, and when it stops."""
    # Slow things (a NAS that isn't answering, a website's certificate) wait in helper threads. On a Pi
    # Python allows 8 of them, so a few slow ones could keep someone waiting to sign in.
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(32, thread_name_prefix="helper"))
    bring_back_agents()
    power_cuts.awake(psutil.boot_time())

    if not cfg["agents"]["token"]:
        print("[agents] WARNING: no AGENT_TOKEN set - agent reports will be refused")
    elif token_can_be_guessed():
        print("[agents] WARNING: AGENT_TOKEN can be guessed, so anyone who can reach Box Beacon could send it made-up reports. See Settings, Agents.")
    print(f"[boxbeacon] {len(collectors)} collector(s): {', '.join(c.source for c in collectors) or 'none'}")

    await apply_settings()
    await listener.start()
    await start_https()  # also opens the wall screen's ports, when it's switched on
    background = [asyncio.create_task(loop()) for loop in
                  (watchdog, https_watch, housekeeping, send_messages, check_certificates_and_scan, read_clouds, test_speed, read_smart_things)]
    yield
    for task in background:
        task.cancel()
    for last_job in (store.write_reports, history.flush, power_cuts.asleep):
        try:
            last_job()
        except sqlite3.Error as problem:
            trouble(last_job.__name__, problem)
    await listener.stop()
    await wall_listener.stop()
    await wall_https_listener.stop()
    await https_listener.stop()
    for task in collector_tasks.values():
        task.cancel()
    for connected in {*collectors, *running, *smart.readers}:
        await connected.close()


app = FastAPI(title="Box Beacon", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
# Squeeze every answer before it's sent: an open dashboard asks for everything every 15 seconds, and this makes that about 7 times smaller.
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)

# ------------------------------------------------------------------ local HTTPS and Microsoft Entra
# The same dashboard, over HTTPS on the local network (needed for Microsoft sign-in).
# Inside Docker its port is always 8444; BOXBEACON_HTTPS_PORT is the port people type.
certificates = LocalCertificates(cfg["general"]["data_dir"])
own_certificate = OwnCertificate(Path(os.environ.get("BOXBEACON_CONFIG") or "/config/config.yaml").parent / "certs",
                                 os.environ.get("BOXBEACON_CERT_FILE", ""), os.environ.get("BOXBEACON_KEY_FILE", ""))
https_listener = PortListener(app, port=int(os.environ.get("BOXBEACON_HTTPS_LISTEN_PORT") or 8444),
                              name="https", env_hint="BOXBEACON_HTTPS_PORT")


wall_name_in_use = NameInUse(lambda: settings.values["wall"]["seen_as"], lambda name: settings.notice_name("wall", name))
dashboard_name_in_use = NameInUse(lambda: settings.values["https"]["seen_as"], lambda name: settings.notice_name("https", name))


def notice(names: NameInUse, name: str) -> None:
    """Somebody on this network opened the wall screen or the dashboard by this name, over https. Only a certificate of yours makes that worth keeping."""
    if using_own_certificate() and own_certificate.covers(name):
        names.saw(name)


def came_from_outside(request: Request) -> bool:
    """True when a request came through Cloudflare. The name it used isn't one on this network."""
    return any(name.lower().startswith("cf-") for name in request.headers)


def using_own_certificate() -> bool:
    """True when somebody's own certificate is the one to use. Once it has been, it stays that way even if its files go missing."""
    return own_certificate.given() or settings.values["https"]["own"]


def my_certificate() -> list[dict]:
    """The certificate Box Beacon shows, as one line for the Certificates page. Nothing while no https address is wanted."""
    dashboard, wall = settings.values["https"]["enabled"], settings.values["wall"]["enabled"]
    if not dashboard and not (wall and using_own_certificate()):
        return []
    listening = https_listener if dashboard else wall_https_listener
    port = int(os.environ.get("BOXBEACON_HTTPS_PORT") or 8444) if dashboard else int(os.environ.get("BOXBEACON_WALL_HTTPS_PORT") or 8445)
    name = (settings.https_address() if dashboard else "") or settings.wall_name() or settings.https_address()
    mine = {"name": "Box Beacon", "port": port, "at": ("127.0.0.1", listening.port)}
    if using_own_certificate():
        # The file it came from says more than one of the names it's for, and is the same on the day it can't be read.
        any_name = next((n.replace("*", "beacon", 1) for n in own_certificate.names), "")
        broken = {} if listening.running else {"problem": own_certificate.problem or listening.problem}
        return [{**mine, "host": name or any_name, "where": str(own_certificate.cert_file), **{k: v for k, v in broken.items() if v}}]
    return [{**mine, "host": name}] if name else []


def watched_over_https() -> list[dict]:
    """The https addresses Box Beacon already uses, so their certificates are checked without being added."""
    addresses = [(entry["name"], entry["url"]) for _, entry in settings.connection_entries()]
    addresses += [(q["name"], f"https://{q['host']}:{q['port']}") for q in settings.values["qnap"]["devices"] if q["ssl"]]
    from_file = [*(cfg.get("unifi") or []), *(cfg.get("homeassistant") or []), *((cfg.get("ping") or {}).get("targets") or [])]
    addresses += [(str(e.get("name") or e["url"]), str(e["url"])) for e in from_file if e.get("url")]
    found = []
    for name, address in addresses:
        parts = urlsplit(address)
        if parts.scheme == "https" and parts.hostname:
            found.append({"name": name, "host": parts.hostname, "port": parts.port or 443})
    return my_certificate() + found


site_certificates = Certificates(lambda: settings.values["certificates"], watched_over_https)
sessions = Sessions()
entra: EntraSignIn | None = None  # set by apply_entra() when sign-in with Microsoft is switched on


def apply_entra() -> None:
    """Use the Entra settings saved in Settings; everyone signed in with Microsoft is signed out."""
    global entra
    saved = settings.values["entra"]
    entra = (EntraSignIn(saved["tenant"], saved["client_id"], saved["secret"], saved["allowed"])
             if settings.entra_ready() else None)
    sessions.close_all()


def local_names() -> list[str]:
    """What the certificate Box Beacon makes has to be for: the addresses typed in Settings, and the wall screen's name if it has one."""
    addresses, wall = settings.values["https"]["addresses"], settings.values["wall"]["name"]
    return addresses + ([wall] if wall and wall not in addresses else [])


async def start_https() -> None:
    """Open (or close) the local HTTPS port to match Settings, with a current certificate.

    Your own certificate is used if you've given one, and nothing else is ever put
    in its place: if it can't be used, the port stays closed and says why. The wall
    screen's ports are opened or closed here too, because its HTTPS port uses the
    same certificate.
    """
    https = settings.values["https"]
    tls, problem = None, ""
    if using_own_certificate():
        tls = await asyncio.to_thread(own_certificate.load)
        settings.certificate_covers, problem = own_certificate.covers, own_certificate.problem
        if tls:
            settings.set_own_certificate(True)
            print(f"[https] certificate: {own_certificate.describe()}")
    elif https["enabled"] and https["addresses"]:
        settings.certificate_covers = lambda address: True
        try:
            tls = await asyncio.to_thread(certificates.context, local_names())
            print(f"[https] certificate: made by Box Beacon, for {', '.join(local_names())}")
        except (OSError, ValueError) as why:
            problem = f"The certificate couldn't be made ({why}). Check the data folder can be written."
    if https["enabled"] and tls:
        await https_listener.start(tls)
    else:
        await https_listener.stop()
        https_listener.problem = ""
    https_listener.problem = https_listener.problem or problem
    for site in my_certificate():
        site_certificates.forget(site.get("where") or f"{site['host']}:{site['port']}")
    apply_entra()
    await start_wall(tls)


async def start_wall(tls=None) -> None:
    """Open the wall screen's ports to match Settings: plain always, HTTPS when there's a certificate."""
    if not settings.values["wall"]["enabled"]:
        await wall_listener.stop()
        await wall_https_listener.stop()
        return
    if not wall_listener.running:
        await wall_listener.start()
    if tls is not None:
        await wall_https_listener.start(tls)  # restarted, so a renewed certificate is used
    else:
        await wall_https_listener.stop()
        wall_https_listener.problem = ""
    if using_own_certificate():
        wall_https_listener.problem = wall_https_listener.problem or own_certificate.problem


def new_certificate_is_ready() -> bool:
    """True when your own certificate's files have changed and the new ones work, so a half-copied pair is left for later."""
    return own_certificate.changed() and OwnCertificate(own_certificate.folder, str(own_certificate.cert_file), str(own_certificate.key_file)).load() is not None


async def https_watch() -> None:
    """Once an hour, replace any of Box Beacon's own certificates that are within 30 days of running out, and look for a new one of yours."""
    while True:
        await asyncio.sleep(3600)
        try:
            https = settings.values["https"]
            if await asyncio.to_thread(new_certificate_is_ready) if using_own_certificate() else https["enabled"] and certificates.needs_new(local_names()):
                await start_https()
            if listener.running and secure.certificate_due():
                await listener.start()
        except Exception as problem:
            trouble("https", problem)


# ------------------------------------------------------------------ login (always required)
UI_USER = os.environ.get("UI_USERNAME", "")
UI_PASS = os.environ.get("UI_PASSWORD", "")
# Agents and the updater use AGENT_TOKEN instead; a PC joining uses its one-time code;
# healthz is for Docker; the logo is public. These are whole addresses, never the start of one:
# /static/logo.svg/../app.js starts like the logo, but it isn't the logo.
OPEN_PATHS = frozenset({"/api/agent/report", "/api/updater/instructions", "/api/updater/report", "/healthz", "/static/logo.svg",
                        "/api/enrol", "/api/enrol/windows", "/api/enrol/mac", "/api/enrol/linux", "/api/enrol/updates", "/api/enrol/updates/linux", "/api/enrol/updates/windows"})
# The sign-in pages themselves: they can't need a login to show (see "sign-in pages" below).
SIGNIN_PATHS = ("/auth/signin", "/auth/password", "/auth/entra/start", "/auth/entra/callback", "/password-signin", "/auth/signout", "/auth/code")
PASSWORD_COOKIE = "bb_login"
MIN_PASSWORD_LENGTH = 12
TOO_MANY = "Lots of passwords are being tried at once. Wait a few seconds, then try again."
SSO = CloudflareAccess.from_env()  # None unless CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD are set
password_sessions = SavedSessions(cfg["general"]["data_dir"], hashlib.sha256(f"{UI_USER}\n{UI_PASS}".encode()).hexdigest())

def typeface_inside(*weights: int) -> str:
    """Style rules with the typeface itself written into them, for the pages shown before anyone has signed in.

    The typeface's files need a sign-in like everything else in the dashboard. So
    instead of opening them to everyone, these pages carry their own copy.
    """
    rules = []
    for weight in weights:
        letters = base64.b64encode((STATIC / "fonts" / f"chakra-petch-{weight}.woff2").read_bytes()).decode()
        rules.append(f'@font-face{{font-family:"Chakra Petch";font-weight:{weight};size-adjust:104%;'
                     f'src:url(data:font/woff2;base64,{letters}) format("woff2")}}')
    return "".join(rules)


TYPEFACE = typeface_inside(400, 600)
ON = how_to()  # Windows or Linux, for the pages that say what to do there

SETUP_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Box Beacon - set a password</title><link rel="icon" type="image/svg+xml" href="/static/logo.svg">
<style>""" + TYPEFACE + """</style></head>
<body style="font-family:'Chakra Petch',system-ui,sans-serif;background:#0E1A2B;color:#F2F2F2;display:grid;place-items:center;min-height:100vh;margin:0">
<main style="max-width:520px;padding:32px"><img src="/static/logo.svg" width="64" height="64" alt="Box Beacon logo"><h1>Box Beacon needs a login</h1>
<p>For your security, the dashboard will not open until a login is set up.</p>
<ol><li>""" + ("Open <code>" + ON["env"] + "</code> as administrator." if ON["windows"] else "Open the <code>.env</code> file next to <code>docker-compose.yml</code>.") + """</li>
<li>Set <code>UI_USERNAME</code> and a <code>UI_PASSWORD</code> of at least 12 characters.</li>
<li>Or set up single sign-on with Cloudflare Access: set <code>CF_ACCESS_TEAM_DOMAIN</code> and <code>CF_ACCESS_AUD</code>.</li>
<li>Run <code>""" + ON["restart"] + "</code> " + ON["where"] + """ and reload this page.</li></ol></main></body></html>"""

SSO_ONLY_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Box Beacon - sign in through Cloudflare</title><link rel="icon" type="image/svg+xml" href="/static/logo.svg">
<style>""" + TYPEFACE + """</style></head>
<body style="font-family:'Chakra Petch',system-ui,sans-serif;background:#0E1A2B;color:#F2F2F2;display:grid;place-items:center;min-height:100vh;margin:0">
<main style="max-width:520px;padding:32px"><img src="/static/logo.svg" width="64" height="64" alt="Box Beacon logo"><h1>Sign in through Cloudflare</h1>
<p>This Box Beacon uses single sign-on. Open it at its Cloudflare address (the one you set up in Cloudflare Access) and sign in there.</p>
<p>To also allow signing in at this address, set <code>UI_USERNAME</code> and a <code>UI_PASSWORD</code> of at least 12 characters in <code>""" + ON["env"] + "</code>, then run <code>" + ON["restart"] + "</code> " + ON["where"] + """.</p></main></body></html>"""


def login_configured() -> bool:
    """True when a username and a long-enough password have been set in .env."""
    return bool(UI_USER) and len(UI_PASS) >= MIN_PASSWORD_LENGTH


async def sso_user(request: Request) -> str | None:
    """The signed-in person's email when the request carries a genuine Cloudflare pass, else None.

    Checking a pass may need to download Cloudflare's keys the first time, so it
    runs in a background thread rather than holding up every other request.
    """
    token = request.headers.get(ACCESS_HEADER, "")
    if SSO is None or not token:
        return None
    return await asyncio.to_thread(SSO.user, token)


def known_at_once(name: str, password: str) -> dict | None:
    """Who a name and password belong to, when that takes no time to tell: the main admin from .env, or someone who has used them before.

    hmac.compare_digest takes the same time whether the guess is nearly right or
    totally wrong, so attackers learn nothing from timing.
    """
    if login_configured() and hmac.compare_digest(name.encode(errors="replace"), UI_USER.encode()) \
            and hmac.compare_digest(password.encode(errors="replace"), UI_PASS.encode()):
        return {"id": MAIN_ADMIN, "name": UI_USER, "role": "admin"}
    return users.checked_before(name, password)


async def person_for(name: str, password: str, address: str) -> dict | None:
    """Who a name and password belong to. None if they're wrong, once whoever tried them has been made to wait.

    Raises TooManyTries, without looking, when a flood of them is being tried at once.
    """
    person = known_at_once(name, password)
    if not person:
        with slow_down.one_try():
            person = await asyncio.get_running_loop().run_in_executor(password_helpers, users.by_password, name, password)
            if not person:
                await slow_down.after_wrong(address)
                return None
    slow_down.right(address)
    return person


async def is_right(password: str, kept: str, request: Request) -> bool:
    """Whether a password is the one that's kept, for someone who's already signed in. A wrong one waits, as it does on the sign-in page."""
    try:
        with slow_down.one_try():
            right = await asyncio.get_running_loop().run_in_executor(password_helpers, matches, password, kept)
            if not right:
                await slow_down.after_wrong(address_of_visitor(request))
    except TooManyTries:
        raise HTTPException(429, TOO_MANY)
    return right


async def is_mine(request: Request, password: str) -> bool:
    """Whether a password belongs to whoever is asking, before something that matters."""
    who = request.state.user.get("id", "")
    if who == MAIN_ADMIN:
        return known_at_once(UI_USER, password) is not None or await is_right(password, "", request)
    return await is_right(password, users.people.get(who, {}).get("password", ""), request)


def address_of_visitor(request: Request) -> str:
    """Where a request came from, as far as anyone can tell."""
    return request.client.host if request.client else ""


def basic_login(header: str) -> tuple[str, str] | None:
    """The name and password in an HTTP "Authorization: Basic ..." header, or None if there isn't one."""
    if not header.lower().startswith("basic "):
        return None
    try:
        name, _, password = base64.b64decode(header[6:]).decode().partition(":")
    except (ValueError, UnicodeDecodeError):
        return None
    return name, password


def passwords_in_use() -> bool:
    """True if anyone can sign in with a name and password."""
    return login_configured() or any(p["password"] for p in users.people.values())


async def who_is_asking(request: Request) -> dict | None:
    """The person making a request: {"id", "name", "email", "role", "via"}, or None if they aren't signed in.

    `role` is None for someone Microsoft or Cloudflare let in who isn't allowed to use Box Beacon.
    """
    email = await sso_user(request)
    via = "Cloudflare" if email else ""
    if not email and request.url.scheme == "https":
        email = sessions.who(request.cookies.get(COOKIE, ""))
        via = "Microsoft" if email else ""
    if email:
        person = users.by_email(email) or {}
        return {"id": person.get("id", ""), "name": person.get("name", email), "email": email.casefold(),
                "role": users.role_for_email(email), "via": via}
    signed_in = password_sessions.who(request.cookies.get(PASSWORD_COOKIE, ""))
    if signed_in == MAIN_ADMIN and login_configured():
        return {"id": MAIN_ADMIN, "name": UI_USER, "email": "", "role": "admin", "via": "password"}
    person = users.people.get(signed_in or "")
    if not person:
        given = basic_login(request.headers.get("authorization", ""))
        if not given:
            return None
        try:
            person = await person_for(*given, address_of_visitor(request))
        except TooManyTries:
            return None
        if not person or two_step.on(person["id"]):  # a name and password alone aren't enough: this way in has nowhere to ask for a code
            return None
    return {"id": person["id"], "name": person["name"], "email": person.get("email", ""), "role": person["role"], "via": "password"}


def from_another_site(request: Request) -> bool:
    """True for a change sent by some other website the person happens to have open.

    Browsers send cookies and saved logins by themselves, so without this another
    site could press buttons here. A web page can't change or leave out the
    headers looked at here; programs such as agents don't send them at all.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return False
    fetched = request.headers.get("sec-fetch-site")  # the browser's own verdict, only sent over https
    if fetched:
        return fetched not in ("same-origin", "none")
    origin = request.headers.get("origin")
    if not origin:
        return False
    # A tunnel or proxy may change the Host header, and then says what it was in X-Forwarded-Host.
    return urlsplit(origin).netloc not in (request.url.netloc, request.headers.get("x-forwarded-host"))


@app.middleware("http")
async def require_login(request: Request, call_next):
    """Every request must be signed in, and allowed for that person's role, except agent reports and the health check.

    If no kind of login has been set up, show a page explaining how, instead of
    leaving the dashboard open to anyone on the network.

    The path is taken from where the page itself is chosen by. request.url is put
    together from what the visitor sends, the name of the site included, and
    someone could choose a name that makes it look like a different page.
    """
    path = request.scope["path"]
    if path in OPEN_PATHS or path in SIGNIN_PATHS:
        return await call_next(request)
    if not passwords_in_use() and SSO is None and entra is None:
        return HTMLResponse(SETUP_PAGE, status_code=503)
    if path == ASSISTANTS_ASK_AT:
        return await let_assistant_in(request, call_next)
    if path in ASSISTANTS_INTRODUCE_AT or path.startswith("/.well-known/"):
        # Signing in is only offered over https. A plain "no" tells an assistant to use a key; a sign-in page for people would only confuse it.
        return await call_next(request) if path in ASSISTANTS_INTRODUCE_AT and request.url.scheme == "https" else JSONResponse({"detail": "Not Found"}, status_code=404)
    if path.startswith(OPEN_TO_KEYS) and request.method == "GET" and (key := keys.whose(request.headers)):
        request.state.user = {"id": key["id"], "name": key["name"], "email": "", "role": "reader", "via": "key"}
        return await call_next(request)
    person = await who_is_asking(request)
    if person is None:
        return ask_to_sign_in(request)
    if person["role"] is None:
        return signin_page("You're not on the list", f"<p>{escape(person['email'])} can't use this Box Beacon yet. "
                           "Ask whoever looks after it to add you in Settings → Users and roles.</p>",
                           BUTTON.format(href="/auth/signout", text="Sign out"), status=403)
    if from_another_site(request):
        return JSONResponse({"detail": "Refused: that request came from another site."}, status_code=403)
    if path == ASSISTANTS_ALLOWED_AT and (person["role"] != "admin" or request.url.scheme != "https"):
        return signin_page("An admin has to do this", "<p>Only an admin can let an AI assistant look, and only at an address that starts with https. Ask whoever looks after Box Beacon.</p>", status=403)
    if not may(person["role"], request.method, path):
        return JSONResponse({"detail": "Your role can't do that. Ask a Box Beacon admin if you need to."}, status_code=403)
    request.state.user = person
    users.seen(person["id"], person["via"])
    changing = request.method not in ("GET", "HEAD", "OPTIONS")
    names = names_now() if changing else {}  # looked up first: afterwards, something that was removed has no name
    response = await call_next(request)
    if changing and response.status_code < 400:
        given = " ".join(filter(None, (names.get(str(value)) for value in request.scope.get("path_params", {}).values())))
        changes.request(request.method, getattr(request.scope.get("route"), "path", path), person, given or getattr(request.state, "named", ""))
    return response


async def let_assistant_in(request: Request, call_next) -> Response:
    """The way in for AI assistants, and only for them: nobody's password, cookie or role opens it, and what opens it opens nothing else."""
    if from_another_site(request):
        return JSONResponse({"detail": "Refused: that request came from another site."}, status_code=403)
    request.state.assistant = assistants.who(request.headers)
    if not request.state.assistant:
        sign_in = f', resource_metadata="{own_address(request)}{ABOUT_ADDRESS}{ASSISTANTS_ASK_AT}", scope="look"' if request.url.scheme == "https" else ""
        return JSONResponse({"detail": UNKNOWN_ASSISTANT}, status_code=401, headers={"WWW-Authenticate": f'Bearer realm="Box Beacon"{sign_in}'})
    return await call_next(request)


def names_now() -> dict[str, str]:
    """What everything with an id is called now, so the change log can say "Main NAS" and not "qnap:main-nas"."""
    names = {"unifi": "UniFi", "homeassistant": "Home Assistant", **{device.id: device.name for device in store.devices.values()}}
    names |= {pc_id: pc.get("name", "") for pc_id, pc in secure.pcs().items()} | {person_id: person["name"] for person_id, person in users.people.items()}
    for things in (settings.values["alerts"]["channels"], settings.values["maintenance"]["windows"], settings.values["certificates"]["sites"], settings.values["cloud"]["connections"], keys.all, assistants.keys.all):
        names |= {thing["id"]: thing["name"] for thing in things}
    return names


# What a page may load and run: only Box Beacon's own files. The names on the dashboard come from whatever is plugged into the
# network, and all of them are made safe before they're shown. If one ever slipped through, a browser still wouldn't run it.
POLICY = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; "
          "object-src 'none'; base-uri 'none'; frame-ancestors 'self'")
SAFETY_HEADERS = {"X-Frame-Options": "SAMEORIGIN", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "Content-Security-Policy": POLICY}


@app.middleware("http")
async def safety_headers(request: Request, call_next):
    """Tell browsers how careful to be: no other website may show the dashboard inside its own pages, where it
    could trick someone into pressing its buttons, or learn which page they came from, and nothing but Box Beacon's
    own scripts may run in it."""
    response = await call_next(request)
    for name, value in SAFETY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


def ask_to_sign_in(request: Request) -> Response:
    """The answer to someone who isn't signed in: the sign-in page for a person, a plain refusal for a program."""
    if request.url.path.startswith("/api/") and "text/html" not in request.headers.get("accept", ""):
        return JSONResponse({"detail": "Signed out. Reload the page to sign in again."}, status_code=401)
    microsoft = entra is not None and request.url.scheme == "https"
    if not passwords_in_use() and not microsoft:
        return HTMLResponse(SSO_ONLY_PAGE, status_code=401)  # single sign-on only: there's no password to ask for here
    if microsoft or "text/html" in request.headers.get("accept", ""):
        then = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/auth/signin?{urlencode({'then': then})}", status_code=303)
    return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Box Beacon"'})


# ------------------------------------------------------------------ sign-in pages
# Keeps the part of the address after #, so a link in an email still opens its issue. It's the one script written into a page
# rather than kept in a file, because files need a sign-in. The policy names it by its fingerprint, so it runs and nothing else does.
KEEP_THE_PLACE = "document.forms[0].then.value += location.hash"
SIGNIN_POLICY = POLICY.replace("script-src 'self'", f"script-src 'sha256-{base64.b64encode(hashlib.sha256(KEEP_THE_PLACE.encode()).digest()).decode()}'")


def signin_page(title: str, message: str, button: str = "", status: int = 200) -> HTMLResponse:
    """A small branded page for signing in, signing out, or saying why sign-in didn't work."""
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Box Beacon - {escape(title)}</title>
<meta name="description" content="Box Beacon watches an office's network, computers and websites. This is a private sign-in page, produced by Demi War Gods Software.">
<meta name="robots" content="noindex"><link rel="icon" type="image/svg+xml" href="/static/logo.svg">
<style>{TYPEFACE}
body{{font-family:"Chakra Petch",system-ui,"Segoe UI",sans-serif;background:#0E1A2B;color:#14202f;display:grid;place-items:center;min-height:100vh;margin:0}}
main{{box-sizing:border-box;width:min(400px,calc(100vw - 32px));margin:24px 0;padding:30px 28px;background:#fff;border-radius:12px;border-top:4px solid #F5B400}}
h1{{font-size:22px;font-weight:600;margin:14px 0 6px}}p{{font-size:15px;line-height:1.55;margin:10px 0;color:#3b4758}}
form{{display:flex;flex-direction:column;gap:14px;margin:18px 0 6px}}label{{display:flex;flex-direction:column;gap:6px;font-size:14px;font-weight:600}}
input[type=text],input[type=password],select{{font:inherit;color:inherit;background:#fff;font-weight:400;font-size:16px;padding:0 12px;min-height:46px;border:1px solid #c9d2de;border-radius:8px}}
input:focus-visible,select:focus-visible,button:focus-visible,a:focus-visible{{outline:2px solid #F5B400;outline-offset:2px}}
summary{{cursor:pointer;font-size:14px;min-height:32px;line-height:32px;color:#2458c6}}
.keep{{flex-direction:row;align-items:center;font-weight:400;min-height:32px}}.keep input{{width:18px;height:18px;margin:0}}
.go{{font:inherit;font-weight:600;font-size:16px;min-height:46px;display:grid;place-items:center;border-radius:8px;border:1px solid #14202f;background:#14202f;color:#fff;text-decoration:none;cursor:pointer}}
.go.plain{{background:#fff;color:#14202f;border-color:#c9d2de}}.or{{display:flex;align-items:center;gap:12px;color:#56627a;font-size:13px;margin:18px 0}}
.or::before,.or::after{{content:"";flex:1;border-top:1px solid #dde3ea}}.wrong{{background:#fbe9e8;color:#a82722;border-radius:8px;padding:10px 12px;font-size:14px}}
small{{display:block;color:#56627a;font-size:12.5px;margin-top:22px}}
</style></head>
<body><main><img src="/static/logo.svg" width="52" height="52" alt="Box Beacon logo">
<h1>{escape(title)}</h1>{message}{button}
<small>Produced by Demi War Gods Software</small></main></body></html>"""
    # Not "no-referrer": with that, a browser won't say where the form came from, and from_another_site() refuses it.
    return HTMLResponse(html, status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "same-origin",
                                                           "X-Frame-Options": "DENY", "Content-Security-Policy": SIGNIN_POLICY})


BUTTON = '<p style="margin-top:18px"><a class="go" href="{href}">{text}</a></p>'


def safe_then(then: str) -> str:
    """Only ever go back to a page on this Box Beacon, never to another site.

    A browser reads /\\ the same as //, which starts another site's address, and
    takes no notice of a tab between the two.
    """
    return then if then.startswith("/") and then[1:2] not in ("/", "\\") and not then.startswith("/auth/") and then.isprintable() else "/"


def signin_form(request: Request, then: str, wrong: str = "", name: str = "", status: int = 200) -> HTMLResponse:
    """The sign-in page: Microsoft when it's on at this address, and a name and password when anyone has one."""
    then = safe_then(then)
    microsoft = entra is not None and request.url.scheme == "https"
    parts = [f'<p class="wrong" role="alert">{escape(wrong)}</p>'] if wrong else []
    if microsoft:
        parts.append(BUTTON.format(href=f"/auth/entra/start?{urlencode({'then': then})}", text="Sign in with Microsoft"))
    if passwords_in_use():
        if microsoft:
            parts.append('<div class="or">or use a password</div>')
        parts.append(f"""<form method="post" action="/auth/password"><input type="hidden" name="then" value="{escape(then)}">
<label>Name<input type="text" name="name" value="{escape(name)}" autocomplete="username" autocapitalize="off" spellcheck="false" required {"" if name else "autofocus"}></label>
<label>Password<input type="password" name="password" autocomplete="current-password" required {"autofocus" if name else ""}></label>
<label class="keep"><input type="checkbox" name="keep" value="1">Keep me signed in on this device</label>
<button class="go{" plain" if microsoft else ""}">Sign in</button></form>
<script>{KEEP_THE_PLACE}</script>""")
    return signin_page("Sign in", "".join(parts), status=status)


@app.get("/auth/signin")
async def signin(request: Request, then: str = "/"):
    """The sign-in page."""
    if not passwords_in_use() and entra is None:
        return RedirectResponse(safe_then(then), status_code=303)
    return signin_form(request, then)


@app.post("/auth/password")
async def signin_password(request: Request):
    """Someone typed their name and password on the sign-in page."""
    if from_another_site(request):
        return signin_page("Refused", "<p>That came from another site. Open Box Beacon and sign in there.</p>", status=403)
    body = await read_body(request, 4096)
    given = {key: values[0] for key, values in parse_qs(body.decode(errors="ignore"), keep_blank_values=True).items()}
    name, then = given.get("name", "").strip(), given.get("then", "/")
    try:
        person = await person_for(name, given.get("password", ""), address_of_visitor(request))
    except TooManyTries:
        return signin_form(request, then, TOO_MANY, name[:60], status=429)
    if not person:
        changes.wrong_password(name, address_of_visitor(request))
        return signin_form(request, then, "That name and password don't match. Check both and try again.", name[:60], status=401)
    if two_step.on(person["id"]):
        return code_form(two_step.ask(person["id"], bool(given.get("keep"))), then)
    return let_in(request, person["id"], bool(given.get("keep")), then)


def let_in(request: Request, who: str, keep: bool, then: str) -> Response:
    """Everything was right: give this browser its cookie, and go to the page that was asked for."""
    changes.note(UI_USER if who == MAIN_ADMIN else users.people[who]["name"], "Signed in", f"from {address_of_visitor(request)}", "password")
    cookie, lasts = password_sessions.open(who, keep)
    response = RedirectResponse(safe_then(then), status_code=303)
    response.set_cookie(PASSWORD_COOKIE, cookie, max_age=lasts, httponly=True, secure=request.url.scheme == "https",
                        samesite="lax", path="/")
    return response


def code_form(token: str, then: str, wrong: str = "", status: int = 200) -> HTMLResponse:
    """The page that asks for the six digits. The token stands for a password that has already been right."""
    said = f'<p class="wrong" role="alert">{escape(wrong)}</p>' if wrong else ""
    return signin_page("One more step", f"""{said}<p>Type the 6-digit code from your authenticator app.</p>
<form method="post" action="/auth/code"><input type="hidden" name="token" value="{escape(token)}"><input type="hidden" name="then" value="{escape(safe_then(then))}">
<label>Code<input type="text" name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="10" autofocus></label>
<button class="go">Sign in</button>
<details><summary>Haven't got your phone?</summary><label>Recovery code<input type="text" name="recovery" autocomplete="off" maxlength="20" autocapitalize="off" spellcheck="false"></label></details></form>
<script>{KEEP_THE_PLACE}</script>""", status=status)


@app.post("/auth/code")
async def signin_code(request: Request):
    """The second step: a code from their phone, or a recovery code."""
    if from_another_site(request):
        return signin_page("Refused", "<p>That came from another site. Open Box Beacon and sign in there.</p>", status=403)
    body = await read_body(request, 4096)
    given = {key: values[0] for key, values in parse_qs(body.decode(errors="ignore"), keep_blank_values=True).items()}
    token, then = given.get("token", ""), given.get("then", "/")
    try:
        with slow_down.one_try():
            who = two_step.waiting.get(token, [""])[0]
            passed = two_step.answer(token, given.get("recovery") or given.get("code", ""))
            if passed is None:
                name = UI_USER if who == MAIN_ADMIN else users.people.get(who, {}).get("name", "")
                changes.wrong_password(name, address_of_visitor(request), what="Had the right password, but not the code")
                await slow_down.after_wrong(address_of_visitor(request))
                return code_form(token, then, "That code isn't right. Wait for the next one and try again.", status=401)
    except StartAgain:
        return signin_form(request, then, "That took too long, or too many codes were wrong. Sign in again.", status=401)
    except TooManyCodes:
        return code_form(token, then, "Too many wrong codes for this account in the last hour. Wait a while, or use a recovery code.", status=429)
    except TooManyTries:
        return code_form(token, then, TOO_MANY, status=429)
    return let_in(request, *passed, then)


@app.get("/password-signin")
async def password_signin(then: str = "/"):
    """An address used by earlier versions: go to the sign-in page."""
    return RedirectResponse(f"/auth/signin?{urlencode({'then': safe_then(then)})}", status_code=303)


@app.get("/auth/entra/start")
async def entra_start(request: Request, then: str = "/"):
    """Off to Microsoft's sign-in page."""
    if entra is None or request.url.scheme != "https":
        return signin_page("Microsoft sign-in isn't on here",
                           "<p>Open Box Beacon at its local HTTPS address, or switch on Microsoft sign-in in "
                           "Settings → Sign-in.</p>", status=404)
    browser = request.cookies.get(STARTED_COOKIE, "") or secrets.token_urlsafe(24)  # the same for every tab, so two can be signing in at once
    response = RedirectResponse(entra.start(f"https://{request.url.netloc}/auth/entra/callback", safe_then(then), browser), status_code=303)
    response.set_cookie(STARTED_COOKIE, browser, max_age=PENDING_SECONDS, httponly=True, secure=True, samesite="lax", path="/auth/")
    return response


@app.get("/auth/entra/callback")
async def entra_callback(request: Request, code: str = "", state: str = "", error: str = "", error_description: str = ""):
    """Back from Microsoft: check the pass, then give this browser a session."""
    again = BUTTON.format(href="/auth/signin", text="Try again")
    if entra is None:
        return signin_page("Microsoft sign-in isn't on here",
                           "<p>It may have just been switched off in Settings.</p>", status=404)
    if error:
        reason = (error_description or error).split("\r")[0].split("\n")[0][:200]
        return signin_page("Sign-in didn't work", f"<p>Microsoft said: {escape(reason)}</p>"
                           "<p>If you weren't given access, ask your administrator to assign you to the Box Beacon "
                           "app in Microsoft Entra.</p>", again, status=401)
    try:
        email, then = await entra.finish(code, state, request.cookies.get(STARTED_COOKIE, ""))
    except SignInRefused as problem:
        return signin_page("Sign-in didn't work", f"<p>{escape(str(problem))}</p>", again, status=401)
    response = RedirectResponse(safe_then(then), status_code=303)
    response.set_cookie(COOKIE, sessions.open(email), max_age=SESSION_SECONDS, httponly=True, secure=True,
                        samesite="lax", path="/")
    print(f"[entra] {email} signed in")
    changes.note((users.by_email(email) or {}).get("name", email), "Signed in", f"from {address_of_visitor(request)}", "Microsoft")
    return response


@app.get("/auth/signout")
async def signout(request: Request):
    """Sign this browser out, however it signed in."""
    sessions.close(request.cookies.get(COOKIE, ""))
    password_sessions.close(request.cookies.get(PASSWORD_COOKIE, ""))
    # Cloudflare keeps its own session, and only it can end that.
    message, button = "<p>You've been signed out of Box Beacon.</p>", BUTTON.format(href="/auth/signin", text="Sign in again")
    if await sso_user(request):
        message, button = "<p>Press the button to sign out of Cloudflare too.</p>", BUTTON.format(href="/cdn-cgi/access/logout", text="Sign out of Cloudflare")
    response = signin_page("Signed out", message, button)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    response.delete_cookie(PASSWORD_COOKIE, path="/", httponly=True, samesite="lax")
    return response


# ------------------------------------------------------------------ API
@app.get("/healthz")
async def healthz():
    return {"ok": True, "version": __version__}


def areas_view(rows: list[tuple], now: float) -> list[dict]:
    """The areas in the menu and the types inside each, with how many devices and the worst colour.

    Only areas and types that have something in them are listed, so nobody opens an empty one.
    """
    order = {stage_name: rank for stage_name, rank in STAGE_RANK.items()}
    history = store.area_history(list(AREAS), now)
    out = []
    for area_key, (area_label, area_icon) in AREAS.items():
        members = [r for r in rows if r[2] == area_key]
        if not members:
            continue
        types = []
        for type_key, (type_label, type_area, type_icon) in TYPES.items():
            inside = [r for r in members if r[1].type == type_key]
            if type_area == area_key and inside:
                types.append({"key": type_key, "label": type_label, "icon": type_icon, "count": len(inside),
                              "worst": max((r[3] for r in inside), key=order.get)})
        slots = history.get(area_key, [])
        out.append({"key": area_key, "label": area_label, "icon": area_icon, "count": len(members),
                    "worst": max((r[3] for r in members), key=order.get), "types": types,
                    "history": slots, "uptime": good_share(slots)})
    return out


@app.get("/api/state")
async def state(request: Request):
    """Everything the dashboard shows, and who is signed in."""
    if request.url.scheme == "https" and not came_from_outside(request):
        notice(dashboard_name_in_use, (request.url.hostname or "").lower())
    user = getattr(request.state, "user", None)
    return {**state_payload(), "user": user and {**user, "two_step": two_step.on(user["id"])}}   # some pages ask for the number from their phone


def mac_of(device: Device) -> str:
    """A device's hardware address: its own word for it, or what the network says is at its address. "" when neither knows."""
    return tidy_mac(device.info.get("MAC")) or scan.macs.get(host_of(device), "")


def made_by(device: Device, type_key: str) -> dict:
    """Who made a device and which model it is, for its page and for grouping the lists. Nothing for a website or a program."""
    if area_of(type_key) in ("internet", "software"):
        return {"maker": "", "model": "", "group": ""}
    maker, model = maker_and_model(device, type_key, settings.values["device_types"]["model"].get(device.id, ""), maker_of(mac_of(device)))
    return {"maker": maker, "model": model, "group": group_of(type_key, maker) if type_key in KINDS else ""}


def state_payload() -> dict:
    """Everything the dashboard shows. The wall screen shows a trimmed copy (app/wall.py)."""
    # Name order everywhere (NAS1, NAS2 ... NAS10), so tiles and cards stay put as statuses change.
    now = time.time()
    rows = classified(now)
    devices = [r[0] for r in rows]
    # A PC or phone that's off isn't a problem, so it's counted on its own and left out of the worst colours.
    off = {r[0].id for r in rows if r[3] == "offline"}
    counts = {**{s.label: 0 for s in Status}, "offline": len(off)}
    for d in devices:
        if d.id not in off:
            counts[d.status.label] += 1

    categories = []
    for key, label in CATEGORIES.items():
        members = [d for d in devices if d.category == key]
        worst = max((d.status for d in members if d.id not in off), default=None)
        categories.append(
            {"key": key, "label": label, "count": len(members), "status": worst.label if worst is not None else None}
        )

    overall = max((d.status for d in devices if d.id not in off), default=Status.OK if off else Status.UNKNOWN)
    bars, tabs = store.device_history(now), network.tab_counts(now)
    hosts = containers.hosts_view(rows, every_report())
    inside = {host["id"]: len(host["containers"]) for host in hosts}
    return {
        "title": cfg["general"]["title"],
        "version": __version__,
        "generated": time.time(),
        "refresh_seconds": cfg["general"]["refresh_seconds"],
        "overall": overall.label,
        "counts": counts,
        "categories": categories,
        "areas": areas_view(rows, now),
        "stages": {name: sum(r[3] == name for r in rows) for name in STAGE_RANK},
        "timing": cfg["timing"],
        "devices": [
            {**(offline_card(device.to_dict()) if st == "offline" else device.to_dict()), "type": kind.type, "type_label": TYPES[kind.type][0], "short": short_of(device),
             "area": area, "stage": st, "key": short_key(device.id),
             "since": since, "scale": scale(st, crit_since, now, cfg["timing"]), "down": st == "down",
             "history": bars.get(device.id, []), "address": address_of(device), **made_by(device, kind.type), "behind": network.connected_through(device.id), "link_found": network.found_link(device.id),
             "full_in": forecasts.of(device.id), "connected": None, "running": None, **tabs.get(device.id, {}), "containers": inside.get(device.id),
             "written": written.about(device.id), "issues": issues.for_device(device.id), "quiet": issues.quiet(device.id, area, now)}
            for device, kind, area, st, since, crit_since in rows
        ],
        "menu": {**menu_counts(now), "containers": containers.counts(hosts)},
        "types": [{"key": key, "label": label, "area": area} for key, (label, area, _) in TYPES.items()],
        "headings": [{"key": key, "label": label, "icon": icon} for key, (label, icon) in AREAS.items()],
        "issues_by_hand": issues.opened_by_hand(),
    }


FOUND_IN_MENU = ("phones", "cctv", "iot")  # areas whose things need nothing installed, so one press starts watching them


def found_in_menu(items: list[dict]) -> list[dict]:
    """What's on the network under these headings and isn't watched yet, counted by type and maker, so the menu has a place for it already."""
    groups: dict[tuple, list[str]] = {}
    for item in items:
        if item["area"] in FOUND_IN_MENU and item["steps"] == "watch":
            groups.setdefault((item["area"], item["suggested"], item["maker"]), []).append(item["name"])
    return [{"area": area, "type": kind, "maker": maker, "count": len(names), "name": names[0]} for (area, kind, maker), names in groups.items()]


def menu_counts(now: float) -> dict:
    """The numbers beside the menu's entries: Building, IoT, Map, Cloud, Issues, New devices, Certificates and the Update controller."""
    bad = [row["level"] for row in site_certificates.rows(now) if row["level"] in ("warn", "crit")]
    try:
        security, old = patches.view(classified(now), every_report(), now)["counts"]["security"], too_old.count(too_old.rows(classified(now), made_by, now))
    except Exception as problem:  # the menu is on every page: better without these numbers than no pages at all
        trouble("updates", problem)
        security, old = 0, 0
    found = scan_view()
    try:
        plan = building.menu(now)
    except Exception as problem:
        trouble("building", problem)
        plan = {"floors": [], "loose": 0, "things": 0, "down": False, "smart": []}
    return {"building": plan, "issues": issues.counts(now), "new_devices": len(found["new"]), "arrivals": sum(not row["unknown"] for row in found["arrivals"]), "found": found_in_menu(found["new"]),
            "certificates": len(bad), "certificates_worst": "crit" if "crit" in bad else "warn" if bad else "ok",
            "cloud": len(cloud.problems(now)[0]), "cloud_on": bool(settings.values["cloud"]["connections"]), "map": network.to_check(),
            "security": security, "old": old, "assist": {"stopped": 1 if update_controller.block else 0}}


class OfficeFacts:
    """Everything the pages in app/api_office.py need to know, each by a name of its own."""

    @staticmethod
    def title() -> str:
        """What this Box Beacon is called."""
        return cfg["general"]["title"]

    @staticmethod
    def too_old() -> list[dict]:
        """The Too old page's lines."""
        return too_old.rows(classified(), made_by)

    @staticmethod
    def devices() -> list[tuple[str, str, str]]:
        """Everything you could put a sticker on: (id, name, type)."""
        return [(device.id, device.name, kind.type) for device, kind, area, *_ in classified() if area not in ("internet", "software")]

    @staticmethod
    def device(device_id: str) -> dict | None:
        """One device, and how it is now."""
        found = next((row for row in classified() if row[0].id == device_id), None)
        return {"id": found[0].id, "name": found[0].name, "area": found[2], "type": found[1].type, "stage": found[3], "summary": found[0].summary} if found else None

    @staticmethod
    def somebody_is_told() -> bool:
        """Whether anyone gets a message about something that isn't urgent, like a report from a sticker."""
        email = settings.values["email"]
        return any(c["on"] and c["gets"] == "all" for c in settings.values["alerts"]["channels"]) or (email["enabled"] and any(p["gets"] == "all" for p in email["recipients"]))

    @staticmethod
    def main_switch() -> str:
        """The switch everything goes through, if there is one."""
        return network.picture()[0].centre

    @staticmethod
    def wall_link() -> str:
        """The wall screen's address, or "" when it's off or nobody has said which address this machine has."""
        if not settings.values["wall"]["enabled"]:
            return ""
        name = settings.wall_name()
        if wall_https_listener.running and (name or settings.https_address()):
            return f"{https_link(name or settings.https_address(), os.environ.get('BOXBEACON_WALL_HTTPS_PORT') or 8445)}/wall/{settings.wall_secret()}/"
        here = urlsplit(settings.link()).hostname or ""
        host = name or secure.address_parts()[0] or (here if on_your_network(here) else "")
        return f"http://{host}:{os.environ.get('BOXBEACON_WALL_PORT') or 8082}/wall/{settings.wall_secret()}/" if host else ""

    @staticmethod
    def cyber() -> dict:
        """What the Cyber Essentials page is made from."""
        now, rows, joined = time.time(), classified(), arrivals_view()
        weak = [UI_USER] if login_configured() and not two_step.on(MAIN_ADMIN) else []
        weak += [p["name"] for p in users.people.values() if p["password"] and not two_step.on(p["id"])]
        return readiness({"devices": rows, "too_old": too_old.rows(rows, made_by, now), "updates": patches.view(rows, every_report(), now)["rows"], "made_by": made_by, "sign_in": weak,
                          "strangers": [a["name"] for a in joined if a["unknown"]], "waiting": [a["name"] for a in joined if not a["unknown"]]}, now)

    @staticmethod
    def handover() -> dict:
        """What the handover pack lists. Nothing in it is a secret."""
        rows, alerts, email = classified(), settings.values["alerts"], settings.values["email"]
        called = lambda device: end.name if (end := end_of(system_of(device))) else system_of(device)  # noqa: E731
        devices = []
        for device, kind, area, *_ in rows:
            made, place = made_by(device, kind.type), network.place_of(device.id)
            if not (address_of(device) or made["maker"]):
                continue  # the internet, or a site as a whole: nothing anyone could go and look at
            devices.append({"id": device.id, "name": device.name, "type": TYPES[kind.type][0], "area": AREAS[area][0], "make": " ".join(filter(None, (made["maker"], made["model"].removeprefix(made["maker"]).strip()))),
                            "address": address_of(device), "mac": mac_of(device), "system": called(device), "to": place["to_name"], "port": place["port"], **written.about(device.id)})
        switches = [{"name": s["name"], "model": s["model"], "address": s["address"], "ports": [[p["number"], s["on"].get(p["number"], {}).get("name", ""), bool(s["on"].get(p["number"], {}).get("filled"))] for p in s["ports"]]}
                    for s in network.switches_view()["switches"] if s.get("ports")]
        told = [{"name": c["name"], "how": c["kind"], "gets": c["gets"]} for c in alerts["channels"] if c["on"]] + [{"name": p["email"], "how": "email", "gets": p["gets"]} for p in email["recipients"] if email["enabled"]]
        line = settings.values["internet"]
        return {"office": cfg["general"]["title"], "devices": devices, "switches": switches, "told": told, "link": settings.link(),
                "internet": {"provider": line["provider"], "phone": written.all["provider_phone"], "down": line["promised_down"], "up": line["promised_up"]},
                "certificates": [{"name": c["name"], "where": c["where"], "expires": c["expires"]} for c in site_certificates.rows()]}


def every_report() -> dict[str, dict]:
    """Every agent's last report, by device id."""
    return {**{f"agent:{i}": report for i, (report, _) in agent_reports.items()}, **{f"pc:{i}": report for i, (report, _) in pc_reports.items()}}


# ------------------------------------------------------------------ what New devices needs to know
def scan_view() -> dict:
    """What the New devices screen shows. Anything already watched is left out, by its address or hardware address."""
    addresses, macs = {"127.0.0.1", secure.address_parts()[0], *settings.values["https"]["addresses"]}, set()
    for device in store.devices.values():
        for name in ("IP", "Address", "URL"):
            text = str(device.info.get(name) or "")
            addresses.add(host_in(text) if "://" in text else text.split(":")[0])
        macs |= {tidy_mac(mac) for mac in (device.info.get("MAC"), *device.macs)}
    addresses |= {q["host"] for q in settings.values["qnap"]["devices"]} | {str(q.get("host")) for q in cfg.get("qnap") or []}
    addresses |= {urlsplit(entry["url"]).hostname for _, entry in settings.connection_entries()}
    for check in settings.values["watch"]["checks"]:  # one that was only just added has no card yet
        addresses.add(check.get("host") or urlsplit(check["url"]).hostname or "")
        macs.add(check.get("mac", ""))
    if settings.values["smart"]["on"]:  # a smart thing that can be read is on the IoT page already
        addresses |= {thing.address for thing in smart.things.values()}
        macs |= {thing.mac for thing in smart.things.values()}
    names = {d.name.casefold() for d in store.devices.values()} | {check["name"].casefold() for check in settings.values["watch"]["checks"]}
    view = {**scan.view(addresses - {""}, macs - {""}, names), "arrivals": arrivals_view()}
    for item in (*view["new"], *view["ignored"]):
        item["area"] = area_of(item["suggested"])
    return {**view, "headings": {key: label for key, (label, _) in AREAS.items()}}


def choose_check_type(check: dict, type_key: str) -> None:
    """Put something added from New devices in the type chosen for it. "Other" isn't a choice: it's left to be recognised by its name, now or later."""
    if type_key in TYPES and type_key != "other":
        settings.set_device_type(device_id_of(check["id"]), type_key, TYPES)


async def stop_watching(dev_id: str) -> bool:
    """Stop a simple check, or a switch, from its device page. True if this device was one."""
    if dev_id.startswith(("switch:", "told:")) and settings.remove_switch(dev_id.partition(":")[2]):
        await apply_settings()
        return True
    if dev_id.startswith("ups:") and settings.remove_ups(dev_id.partition(":")[2]):
        await apply_settings()
        return True
    for check in settings.values["watch"]["checks"]:
        if dev_id == device_id_of(check["id"]):
            settings.remove_check(check["name"])
            settings.set_device_type(dev_id, None, TYPES)
            settings.set_model(dev_id, None, printers_3d.FULL_NAMES)
            await apply_settings()
            return True
    return False


@app.get("/api/events")
async def events(limit: int = 50, device: str = ""):
    """Recent changes, for everything or for one device."""
    return store.events(min(max(limit, 1), 500), device)


def type_of(device_id: str) -> str:
    """The type of a device, or "" when it isn't here any more."""
    device = store.devices.get(device_id)
    return sort_device(device, settings.values["device_types"]).type if device else ""


@app.get("/api/events/{event_id}")
async def one_event(event_id: int):
    """The whole story of one change: what it was, what it means, how long it lasted, and what else happened then."""
    story = story_of(event_id)
    if not story:
        raise HTTPException(404, "That's too old to look up.")
    return story


def story_of(event_id: int) -> dict | None:
    """One change's story, for its box on the dashboard and for an AI assistant. None if it's too old to have been kept."""
    event = store.event(event_id)
    if not event:
        return None
    now = time.time()
    story = episode(event, store.events(2000, event["device_id"]), store.events_between, type_of, network.place_of(event["device_id"]), now)
    device = store.devices.get(event["device_id"])
    return {**story, "here": device is not None, "address": address_of(device) if device else "", "model": device.info.get("Model", "") if device else "",
            "issue": issues.at_the_time(event["device_id"], story["started"], story["ended"] or now)}


def require_agent_token(request: Request) -> None:
    """Refuse the request unless it carries AGENT_TOKEN, as agents and the updater do."""
    token = cfg["agents"]["token"]
    supplied = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(supplied.encode(), token.encode()):
        raise HTTPException(401, "bad or missing agent token")


@app.post("/api/agent/report")
async def agent_report(request: Request):
    """A report from an agent that uses the token: a Pi, a Linux machine, the older Windows agent, or one someone wrote.

    A full report, or only what has changed since the last one (app/reports.py).
    """
    require_agent_token(request)
    payload = await json_object(request, MAX_REPORT_BYTES)
    agent_id = str(payload.get("id") or payload.get("hostname") or "")
    if not ID_PATTERN.fullmatch(agent_id):
        raise HTTPException(400, "id must be 1-64 letters, numbers, dot, dash or underscore")

    if agent_id not in agent_reports and len(agent_reports) >= MAX_AGENTS:
        raise HTTPException(403, f"Box Beacon already has {MAX_AGENTS} agents. Remove one that has gone from its own page first.")

    received = time.time()
    if is_changes(payload):
        payload = fit_in(agent_reports.get(agent_id), payload, received)
        if payload is None:
            raise HTTPException(409, "Send a full report.")
    scan.learn(payload.pop("neighbours", None))  # hardware addresses it has seen, for New devices
    payload = with_receipt(payload)
    device = build_device(agent_id, payload, received, cfg)
    agent_reports[agent_id] = (payload, received)  # only once it's known to make sense
    store.upsert(device)
    store.save_report(device.id, payload, received)
    # Only Box Beacon's own agent for Pis and Linux can be updated from here: not one someone wrote.
    kind = "linux" if str(payload.get("agent_version")).startswith("python ") else ""
    return {"ok": True, **answer_agent(device, kind, payload)}


@app.delete("/api/devices/{dev_id:path}")
async def forget_device(dev_id: str):
    """Forget an agent that no longer exists, or stop a simple check added from New devices."""
    device = store.devices.get(dev_id)
    if await stop_watching(dev_id):
        pass
    elif device and device.removable:
        agent_reports.pop(dev_id.split(":", 1)[1], None)
    else:
        raise HTTPException(404, "not found, or not an agent")
    forget_everything(dev_id)
    return {"ok": True}


def forget_everything(dev_id: str) -> None:
    """A device has been removed: its card, its graphs, its issues, its ports and what it's connected through."""
    store.remove(dev_id)
    history.forget(dev_id)
    history.forget(ports_id(dev_id))
    patches.forget(dev_id)
    book.forget(dev_id)
    issues.forget_device(dev_id)
    update_helpers.take_back(dev_id)
    update_controller.forget(dev_id)
    settings.forget_behind(dev_id)
    written.forget(dev_id)


# ------------------------------------------------------------------ settings and updates
def settings_view() -> dict:
    """What the Settings window shows, plus what config.yaml has for each kind of connection.

    For config.yaml's UniFi and Home Assistant only the address and the kind of
    sign-in are shown, never a key, token or password.
    """
    view = settings.public(__version__)
    view["qnap"]["from_config"] = [str(entry.get("name") or entry.get("host")) for entry in cfg.get("qnap") or []]
    view["qnap"]["clashes"] = list(qnap_clashes)
    for kind in ("unifi", "homeassistant"):
        entries = cfg.get(kind) or []
        view[kind]["from_config"] = [
            {"name": str(e.get("name") or kind), "url": str(e.get("url", "")),
             "sign_in": "API key" if e.get("api_key") else "username and password" if e.get("username") else "token" if e.get("token") else "none"}
            for e in entries
        ]
    return view


CONNECTION_FIELDS = {"unifi": ("url", "api_key", "username", "password", "site"), "homeassistant": ("url", "token")}


@app.put("/api/settings/connection/{kind}")
async def save_connection(kind: str, request: Request):
    """Save the UniFi or Home Assistant connection, and start watching it."""
    if kind not in CONNECTION_FIELDS:
        raise HTTPException(404, "unknown kind of connection")
    body = await json_object(request)
    values = {field: str(body.get(field) or "") for field in CONNECTION_FIELDS[kind]}
    if kind == "homeassistant":
        # What counts as a problem: passed on as given, and checked in settings.py.
        values.update({k: body[k] for k in ("unavailable", "errors", "warn_on_updates", "ignore") if k in body})
    try:
        settings.set_unifi(**values) if kind == "unifi" else settings.set_homeassistant(**values)
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    await apply_settings()
    return settings_view()


@app.delete("/api/settings/qnap")
async def clear_qnaps():
    """Forget the QNAP login and every address, to start over."""
    settings.forget("qnap")
    await apply_settings()
    return settings_view()


@app.get("/api/settings/backup")
async def settings_backup():
    """Download every setting as a Markdown file. Passwords, keys and tokens are never in it."""
    replaced = {kind for kind, _ in settings.connection_entries()}
    note = lambda kind: " (not used: Settings replaces it)" if kind in replaced else ""  # noqa: E731
    from_config = {
        "UniFi": [f"{e.get('url', '')}{note('unifi')}" for e in cfg.get("unifi") or []],
        "Home Assistant": [f"{e.get('url', '')}{note('homeassistant')}" for e in cfg.get("homeassistant") or []],
        "QNAP": [f"{e.get('name') or e.get('host')} ({e.get('host')})" for e in cfg.get("qnap") or []],
    }
    now = time.time()
    names = {dev_id: device.name for dev_id, device in store.devices.items()}
    text = settings.backup_markdown(__version__, now, {k: v for k, v in from_config.items() if v}, names, users.view(), users.new_people)
    filename = f"Box Beacon settings {time.strftime('%Y-%m-%d', time.localtime(now))}.md"
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.delete("/api/settings/connection/{kind}")
async def forget_connection(kind: str):
    if kind not in CONNECTION_FIELDS:
        raise HTTPException(404, "unknown kind of connection")
    settings.forget(kind)
    await apply_settings()
    return settings_view()


@app.post("/api/settings/connection/{kind}/adopt")
async def adopt_connection(kind: str):
    """Copy the config.yaml connection into Settings, so it can be managed from there."""
    if kind not in CONNECTION_FIELDS:
        raise HTTPException(404, "unknown kind of connection")
    entries = cfg.get(kind) or []
    if not entries:
        raise HTTPException(404, "config.yaml has no such connection to copy")
    try:
        settings.adopt(kind, entries[0])
    except ValueError as problem:
        raise HTTPException(400, f"The config.yaml settings could not be used: {problem}")
    await apply_settings()
    return settings_view()


@app.get("/api/settings")
async def get_settings():
    return settings_view()


@app.put("/api/settings/qnap")
async def save_qnaps(request: Request):
    """Save the QNAP login and addresses, and start watching them."""
    body = await json_object(request)
    try:
        settings.set_qnaps(body.get("username", ""), body.get("password", ""), body.get("devices", []))
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    await apply_settings()
    return settings_view()


@app.put("/api/settings")
async def change_settings(request: Request):
    """Turn automatic updates on or off."""
    body = await json_object(request)
    if not isinstance(body.get("auto_update"), bool):
        raise HTTPException(400, "send {\"auto_update\": true} or false")
    settings.set_auto_update(body["auto_update"])
    return settings_view()


@app.post("/api/updates/check")
async def check_for_updates():
    settings.request("check")
    return settings_view()


@app.post("/api/updates/install")
async def install_update():
    if not settings.public(__version__)["update_available"]:
        raise HTTPException(409, "no newer version has been found yet - press Check now first")
    settings.request("update")
    return settings_view()


@app.get("/api/updater/instructions")
async def updater_instructions(request: Request):
    require_agent_token(request)
    return settings.instructions(__version__)


@app.post("/api/updater/report")
async def updater_report(request: Request):
    """What the updater found or did."""
    require_agent_token(request)
    settings.record_report(await json_object(request))
    return {"ok": True}


# ------------------------------------------------------------------ device types
def short_of(device) -> str:
    """The short name in a device's bubble: yours from Settings, or Box Beacon's own."""
    return settings.values["device_types"].get("short", {}).get(device.id) or short_name(device.name)


def device_types_view() -> dict:
    """What Settings → Device types shows: every device with its type and why, the lists, and your rules."""
    chosen = settings.values["device_types"]["assign"]
    devices = []
    for device, kind, area, _, _, _ in classified():
        devices.append({"id": device.id, "name": device.name, "type": kind.type, "how": kind.how, "sure": kind.sure,
                        "chosen": device.id in chosen, "area": area, "address": address_of(device),
                        "short": short_of(device), "short_auto": short_name(device.name),
                        "short_chosen": device.id in settings.values["device_types"].get("short", {}),
                        "model": device.info.get("Model", "")})
    return {
        "areas": [{"key": k, "label": label, "icon": icon} for k, (label, icon) in AREAS.items()],
        "types": [{"key": k, "label": label, "area": area, "icon": icon} for k, (label, area, icon) in TYPES.items()],
        "catalogue": [{k: entry[k] for k in ("maker", "examples", "type", "how")} for entry in CATALOGUE],
        "rule_fields": RULE_FIELDS,
        "rules": settings.values["device_types"]["rules"],
        "devices": devices,
    }


@app.get("/api/device-types")
async def get_device_types():
    return device_types_view()


@app.put("/api/device-types/devices/{dev_id:path}")
async def choose_device_type(dev_id: str, request: Request):
    """Put a device in a type of your choice, give it a short name for its bubble, or say which 3D printer it is.

    {"type": "camera"} or "auto" for automatic sorting; {"short": "MO PC"} or "" for the automatic short name;
    {"model": "Creality K1C"}, from GET /api/printers-3d, or "" to go by its name.
    """
    body = await json_object(request)
    saved = settings.values["device_types"]
    if dev_id not in store.devices and dev_id not in saved["assign"] and dev_id not in saved.get("short", {}):
        raise HTTPException(404, "That device isn't there any more. Close Settings and open it again.")
    if not {"type", "short", "model"} & set(body):
        raise HTTPException(400, 'Send {"type": "camera"}, {"short": "MO PC"} or {"model": "Creality K1C"}.')
    try:
        if "short" in body:
            settings.set_short_name(dev_id, body.get("short"))
        if "type" in body:
            settings.set_device_type(dev_id, body.get("type"), TYPES)
        if "model" in body:
            settings.set_model(dev_id, body.get("model"), printers_3d.FULL_NAMES)
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    return device_types_view()


@app.get("/api/printers-3d")
async def printers_to_choose_from(device: str = ""):
    """Every 3D printer Box Beacon knows, by make, and which one a device is: what was chosen, and what its name says."""
    here = store.devices.get(device)
    return {"makes": printers_3d.by_make(), "chosen": settings.values["device_types"]["model"].get(device, ""), "by_name": printers_3d.which(here.name) if here else ""}


@app.post("/api/device-types/rules")
async def add_device_type_rule(request: Request):
    body = await json_object(request)
    try:
        settings.add_type_rule(str(body.get("field", "")), str(body.get("value", "")), str(body.get("type", "")),
                               RULE_FIELDS, TYPES, MAX_RULES)
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    return device_types_view()


@app.delete("/api/device-types/rules/{index}")
async def remove_device_type_rule(index: int):
    try:
        settings.remove_type_rule(index)
    except ValueError as problem:
        raise HTTPException(404, str(problem))
    return device_types_view()


# ------------------------------------------------------------------ secure Windows agents
EXAMPLE_TOKEN = "change-me-to-a-long-random-string"  # what .env.example came with until 2.3.1, so anyone can look it up


def token_can_be_guessed() -> bool:
    """True when the agents' token is the one from the example file, or only a few letters long."""
    token = str(cfg["agents"]["token"] or "")
    return bool(token) and (token == EXAMPLE_TOKEN or len(token) < 16)


def agents_view() -> dict:
    """What Settings → Agents shows: whether the agent port is open, every agent, and how up to date each one is."""
    view = secure.view(listener.status())
    view["computer"] = how_to()
    view["stale_seconds"] = float(cfg["agents"].get("stale_minutes", 5)) * 60  # when a quiet PC counts as not reporting
    name_of = lambda agent: store.devices[agent].name if agent in store.devices else "another one"  # noqa: E731
    state_of = lambda agent, kind, everyone: updates.state(agent, kind, everyone[agent], everyone, name_of)  # noqa: E731
    everyone = {**agents_of("windows"), **agents_of("mac")}
    for pc in view["pcs"]:
        agent = f"pc:{pc['id']}"
        pc["agent"] = state_of(agent, pc["system"], agents_of(pc["system"])) if agent in everyone else None
    linux = agents_of("linux")
    view["linux"] = sorted(({"id": agent, "name": name_of(agent), "os": str(report.get("os") or "")[:80], "ip": str(report.get("ip") or "")[:45],
                             "last_report": store.devices[agent].last_seen, "agent": state_of(agent, "linux", linux)}
                            for agent, report in linux.items() if agent in store.devices), key=lambda row: natural_key(row["name"]))
    view["updates"] = {"on": settings.values["agent_updates"], "by_hand": updates.by_hand()}
    view["token_can_be_guessed"] = token_can_be_guessed()
    return view


def agent_problem(problem: AgentError) -> HTTPException:
    """Turn a problem from app/secure_agents.py into an answer for the browser or the PC."""
    return HTTPException(problem.status, str(problem))


@app.get("/api/agents")
async def get_agents():
    return agents_view()


@app.post("/api/agents/setup")
async def set_up_agents():
    """Turn on secure agents. The recovery code is in this answer and nowhere else, ever."""
    try:
        code = secure.set_up()
    except AgentError as problem:
        raise agent_problem(problem)
    await listener.start()
    return {**agents_view(), "recovery_code": code}


@app.post("/api/agents/restore")
async def restore_agents(request: Request):
    body = await json_object(request)
    try:
        secure.restore(str(body.get("code", "")))
    except AgentError as problem:
        raise agent_problem(problem)
    await listener.start()
    return agents_view()


@app.post("/api/agents/check-code")
async def check_recovery_code(request: Request):
    """Say whether a saved copy of the recovery code is the right one. Never reveals the code."""
    body = await json_object(request)
    return {"matches": secure.check_code(str(body.get("code", "")))}


@app.put("/api/agents/updates")
async def switch_agent_updates(request: Request):
    """Let agents update themselves, or not: {"on": true}."""
    settings.values["agent_updates"] = bool((await json_object(request)).get("on"))
    settings.save()
    return agents_view()


@app.post("/api/agents/updates/again")
async def try_agent_update_again(request: Request):
    """Let one agent have another go at a version that didn't work: {"id": "pc:pc-1a2b3c"}."""
    agent = str((await json_object(request)).get("id") or "")
    if agent not in {**agents_of("windows"), **agents_of("mac"), **agents_of("linux")}:
        raise HTTPException(404, "That agent isn't there any more. Close Settings and open it again.")
    updates.try_again(agent)
    return agents_view()


@app.put("/api/agents/address")
async def set_agent_address(request: Request):
    body = await json_object(request)
    try:
        secure.set_address(str(body.get("address", "")))
    except AgentError as problem:
        raise agent_problem(problem)
    await listener.start()  # the certificate now names the new address
    return agents_view()


def agent_program(system: str) -> str:
    """The Windows or Mac agent, exactly as it's sent to a computer that's joining. The line pasted there knows its fingerprint."""
    return (MAC_AGENT if system == "mac" else WINDOWS_AGENT).read_text(encoding="utf-8")


@app.post("/api/agents/pcs")
async def add_pc(request: Request):
    """Add a PC or a Mac. Its one-time code and install line are in this answer only."""
    body = await json_object(request)
    try:
        pc, code = secure.add_pc(str(body.get("name", "")), str(body.get("system") or "windows"))
    except AgentError as problem:
        raise agent_problem(problem)
    return {**agents_view(), "added": {"id": pc["id"], "name": pc["name"], "system": pc["system"], "code": code,
                                       "install_line": secure.install_line(code, pc["system"], agent_program(pc["system"]))}}


@app.post("/api/agents/pcs/{pc_id}/code")
async def new_pc_code(pc_id: str):
    try:
        code = secure.new_code(pc_id)
    except AgentError as problem:
        raise agent_problem(problem)
    pc = secure.pcs()[pc_id]
    system = pc.get("system") or "windows"
    return {**agents_view(), "added": {"id": pc_id, "name": pc["name"], "system": system, "code": code,
                                       "install_line": secure.install_line(code, system, agent_program(system))}}


@app.put("/api/agents/pcs/{pc_id}")
async def rename_pc(pc_id: str, request: Request):
    body = await json_object(request)
    try:
        pc = secure.rename(pc_id, str(body.get("name", "")))
    except AgentError as problem:
        raise agent_problem(problem)
    if pc_id in pc_reports:  # show the new name on its card straight away
        store.upsert(build_pc_device(pc, *pc_reports[pc_id], cfg))
    return agents_view()


@app.delete("/api/agents/pcs/{pc_id}")
async def remove_pc(pc_id: str):
    """Remove a PC: its certificate is cancelled at once, and its card goes."""
    try:
        secure.remove(pc_id)
    except AgentError as problem:
        raise agent_problem(problem)
    pc_reports.pop(pc_id, None)
    forget_everything(f"pc:{pc_id}")
    return agents_view()


@app.delete("/api/agents")
async def start_agents_over():
    """Forget the agent key and every PC. Every PC must be installed again."""
    await listener.stop()
    for pc_id in list(secure.pcs()):
        pc_reports.pop(pc_id, None)
        forget_everything(f"pc:{pc_id}")
    secure.start_over()
    return agents_view()


@app.get("/api/enrol/windows")
async def windows_agent_script(request: Request):
    """The Windows agent, for a PC holding a valid one-time code (checked here, used up at enrolment)."""
    try:
        secure.find_waiting(request.headers.get("x-enrol-code", ""))
    except AgentError as problem:
        raise agent_problem(problem)
    return PlainTextResponse(agent_program("windows"), media_type="text/plain; charset=utf-8")


@app.get("/api/enrol/mac")
async def mac_agent_script(request: Request):
    """The Mac agent, for a Mac holding a valid one-time code (checked here, used up at enrolment)."""
    try:
        secure.find_waiting(request.headers.get("x-enrol-code", ""))
    except AgentError as problem:
        raise agent_problem(problem)
    return PlainTextResponse(agent_program("mac"), media_type="text/plain; charset=utf-8")


@app.get("/api/enrol/linux")
async def linux_installer(request: Request):
    """The install program for one Pi or Linux machine. Its one-time code is used up by this."""
    try:
        name = pi_codes.use(request.headers.get("x-enrol-code", ""))
    except ValueError as problem:
        raise HTTPException(403, str(problem))
    return PlainTextResponse(program(secure.dashboard_url(), cfg["agents"]["token"], name), media_type="text/plain; charset=utf-8",
                             headers={"Cache-Control": "no-store"})


@app.post("/api/enrol")
async def enrol_pc(request: Request):
    """A PC joins: it sends its one-time code and a certificate request for the key it made itself."""
    body = await json_object(request, 64 * 1024)
    try:
        return secure.enrol(str(body.get("code", "")), body.get("csr", ""), str(body.get("hostname", "")))
    except AgentError as problem:
        raise agent_problem(problem)


# ------------------------------------------------------------------ the web page
# What a browser is told each file is. Windows keeps a list of its own, but any program can change that,
# and a browser won't run a script that's called plain text.
WHAT_FILES_ARE = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2"}


class FreshFiles(StaticFiles):
    """The page's scripts, styles and pictures. A browser may keep them, but has to ask if they've changed before it uses them again."""

    def file_response(self, full_path, *args, **kwargs):
        """One file, or "you've already got it"."""
        reply = super().file_response(full_path, *args, **kwargs)
        reply.headers["Cache-Control"] = "no-cache"
        if reply.status_code == 200 and (kind := WHAT_FILES_ARE.get(Path(full_path).suffix)):
            reply.headers["Content-Type"] = kind
        return reply


@app.get("/")
async def index():
    """The dashboard's page, with the version on the end of the address of each script and style sheet.

    A browser that kept some of the last version's files would mix them with
    this one's after an update, and the page could come up blank. A new version
    has new addresses, so there's nothing to mix.
    """
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(re.sub(r'"(/static/[\w-]+\.(?:js|css))"', rf'"\1?v={__version__}"', page), headers={"Cache-Control": "no-store"})


app.mount("/static", FreshFiles(directory=STATIC), name="static")


@app.exception_handler(OverflowError)  # a number too big to look up: there's no issue 99999999999999999999
@app.exception_handler(ValueError)
async def bad_json(_request: Request, exc: Exception):
    """Something that was sent makes no sense: say so, rather than "Internal Server Error"."""
    return JSONResponse({"detail": f"bad request: {exc}"}, status_code=400)


# ------------------------------------------------------------------ wall screen (Settings)
def home_assistant_host() -> str:
    """Home Assistant's address and port from Settings, offered as a page allowed to show the wall screen."""
    try:
        return check_frame_host(settings.values["homeassistant"]["url"])
    except ValueError:
        return ""


def own_certificate_view() -> dict | None:
    """What Settings says about your own certificate, or None when Box Beacon's is the one in use."""
    if not using_own_certificate():
        return None
    return {"names": own_certificate.names, "expires": own_certificate.expires, "problem": own_certificate.problem,
            "files": [str(own_certificate.cert_file), str(own_certificate.key_file)], "gone": not own_certificate.given()}


def good_addresses(request: Request) -> list[str]:
    """The names and addresses for the dashboard that the certificate is good for, starting with the one this browser is using now.

    One that came through Cloudflare is left out: it isn't a name on this network.
    """
    here = (request.url.hostname or "").lower()
    first = [here] if using_own_certificate() and not came_from_outside(request) and own_certificate.covers(here) else []
    known = [*settings.values["https"]["addresses"], settings.values["https"]["seen_as"]]
    return first + [a for a in dict.fromkeys(known) if a and settings.certificate_covers(a) and a not in first]


def dashboard_links(request: Request | None) -> list[str]:
    """Where the dashboard opens over https. The wall screen's name is left out, unless it's the only one there is."""
    good = good_addresses(request) if request else settings.values["https"]["addresses"]
    return [https_link(a, os.environ.get("BOXBEACON_HTTPS_PORT") or 8444) for a in ([a for a in good if a != settings.wall_name()] or good)]


def wall_settings_view(request: Request) -> dict:
    """What Settings → Wall screen shows: on or off, its addresses, who may show it, and the screens using it."""
    on, https_on = settings.values["wall"]["enabled"], settings.values["https"]["enabled"] or using_own_certificate()
    return {"enabled": on, "running": wall_listener.running, "problem": wall_listener.problem if on else "",
            "port": int(os.environ.get("BOXBEACON_WALL_PORT") or 8082),
            "https_port": int(os.environ.get("BOXBEACON_WALL_HTTPS_PORT") or 8445),
            "https_on": https_on, "https_running": wall_https_listener.running,
            "https_problem": wall_https_listener.problem if on and https_on else "",
            "https_addresses": good_addresses(request), "own": own_certificate_view(),
            "path": f"/wall/{settings.wall_secret()}/" if on else "",
            "name": settings.values["wall"]["name"], "seen_as": settings.values["wall"]["seen_as"], "use": settings.wall_name(),
            "frame_from": settings.values["wall"]["frame_from"], "building": settings.values["wall"]["building"], "floors": sum(bool(floor["count"]) for floor in building.menu()["floors"]),
            "home_assistant": home_assistant_host(),
            "screens": screens.recent() if on else []}


@app.get("/api/wall")
async def get_wall(request: Request):
    return wall_settings_view(request)


@app.put("/api/wall")
async def switch_wall(request: Request):
    """Switch the wall screen on (opening its port) or off (closing it)."""
    body = await json_object(request)
    if not isinstance(body.get("enabled"), bool):
        raise HTTPException(400, 'Send {"enabled": true} or {"enabled": false}.')
    settings.set_wall(body["enabled"])
    await start_https()  # opens or closes both wall screen ports
    if not body["enabled"]:
        screens.clear()
    return wall_settings_view(request)


@app.put("/api/wall/name")
async def name_wall(request: Request):
    """Say what screens call the wall screen, or leave it to Box Beacon to notice."""
    body = await json_object(request)
    if using_own_certificate() and not own_certificate.names:
        raise HTTPException(400, own_certificate.problem)
    try:
        settings.set_wall_name(body.get("name"))
    except ValueError as problem:
        raise HTTPException(400, str(problem)) from None
    if not using_own_certificate():
        await start_https()  # the certificate Box Beacon makes has to be for this name too
    return wall_settings_view(request)


@app.put("/api/wall/building")
async def wall_building(request: Request):
    """Let the wall screen take turns with the plan of the building."""
    on = (await json_object(request)).get("on")
    if not isinstance(on, bool):
        raise HTTPException(400, 'Send {"on": true} or {"on": false}.')
    settings.set_wall_building(on)
    return wall_settings_view(request)


@app.put("/api/wall/frames")
async def wall_frames(request: Request):
    """Choose the pages allowed to show the wall screen inside themselves, such as Home Assistant."""
    body = await json_object(request)
    try:
        settings.set_wall_frames(body.get("allowed"))
    except ValueError as problem:
        raise HTTPException(400, str(problem))
    return wall_settings_view(request)


@app.post("/api/wall/new-address")
async def new_wall_address(request: Request):
    """Replace the secret address. Screens using the old one stop at their next refresh."""
    settings.new_wall_address()
    screens.clear()
    return wall_settings_view(request)


# ------------------------------------------------------------------ sign-in on site (Settings)
def signin_view(request: Request | None = None) -> dict:
    """What Settings → Sign-in on site shows. The client secret is never sent back, only whether it's saved."""
    https, saved = settings.values["https"], settings.values["entra"]
    port = int(os.environ.get("BOXBEACON_HTTPS_PORT") or 8444)
    return {
        "https": {"enabled": https["enabled"], "addresses": https["addresses"], "port": port,
                  "running": https_listener.running, "problem": https_listener.problem if https["enabled"] else "",
                  "links": [f"{link}/" for link in dashboard_links(request)],
                  "own": own_certificate_view(), "wall_name": settings.wall_name(), "not_covered": [a for a in https["addresses"] if not settings.certificate_covers(a)],
                  "fingerprint": certificates.ca_fingerprint() if https["enabled"] else "",
                  "expires": own_certificate.expires if using_own_certificate() else certificates.expires() if https["enabled"] else None},
        "entra": {"enabled": saved["enabled"], "ready": settings.entra_ready(), "tenant": saved["tenant"],
                  "client_id": saved["client_id"], "secret_set": bool(saved["secret"]), "allowed": saved["allowed"],
                  "redirects": [f"{link}/auth/entra/callback" for link in
                                (dashboard_links(request) if using_own_certificate() else [https_link(a, port) for a in https["addresses"]])]},
        "you": getattr(request.state, "user", None) if request else None,
    }


@app.get("/api/signin")
async def get_signin(request: Request):
    return signin_view(request)


@app.put("/api/signin/https")
async def save_https(request: Request):
    """Switch the local HTTPS address on or off, and set the addresses its certificate covers."""
    body = await json_object(request)
    if not isinstance(body.get("enabled"), bool):
        raise HTTPException(400, 'Send {"enabled": true, "addresses": "192.168.1.50"}.')
    try:
        settings.set_https(body["enabled"], body.get("addresses"))
    except ValueError as problem:
        raise HTTPException(400, str(problem)) from None
    await start_https()
    return signin_view(request)


@app.delete("/api/signin/own-certificate")
async def forget_own_certificate(request: Request):
    """Go back to Box Beacon's own certificate, after the files of yours have been taken away for good."""
    if own_certificate.given():
        raise HTTPException(400, f"Your certificate's files would be used again. Take away {own_certificate.folder} first, "
                                 "and BOXBEACON_CERT_FILE and BOXBEACON_KEY_FILE from .env if they're there.")
    settings.set_own_certificate(False)
    await start_https()
    return signin_view(request)


@app.put("/api/signin/entra")
async def save_entra(request: Request):
    """Save Microsoft Entra sign-in. Everyone signed in with Microsoft signs in again."""
    body = await json_object(request)
    try:
        settings.set_entra(bool(body.get("enabled")), body.get("tenant", ""), body.get("client_id", ""),
                           body.get("secret", ""), body.get("allowed"))
    except ValueError as problem:
        raise HTTPException(400, str(problem)) from None
    apply_entra()
    return signin_view(request)


@app.delete("/api/signin/entra")
async def clear_entra(request: Request):
    """Forget the Entra settings, client secret included."""
    settings.forget_entra()
    apply_entra()
    return signin_view(request)


@app.get("/api/signin/certificate")
async def download_certificate():
    """The local CA certificate, to install on PCs and phones so they trust Box Beacon's HTTPS address."""
    pem = await asyncio.to_thread(certificates.ca_pem)
    return Response(pem, media_type="application/x-x509-ca-cert",
                    headers={"Content-Disposition": 'attachment; filename="BoxBeacon-local-CA.crt"'})


# ------------------------------------------------------------------ the routes kept in their own files
def people_names() -> list[str]:
    """Who an issue can be given to: everyone who may change issues."""
    names = [p["name"] for p in users.people.values() if p["role"] != "reader"]
    return sorted({*names, *([UI_USER] if login_configured() else [])}, key=str.casefold)


app.include_router(api_help_desk.routes(
    issues, settings, who=lambda request: request.state.user["name"],
    device_names=lambda: {**{row["device_id"]: row["name"] for row in site_certificates.rows() if not row["added"]},
                          **{dev_id: device.name for dev_id, device in store.devices.items()}},
    read_json=json_object, people_names=people_names, type_of=type_of))
app.include_router(api_network.routes(
    settings, network, finder, watch_changed=apply_settings, forget_device=forget_everything, read_json=json_object,
    unifi_addresses=lambda: {host_of(device) for device in store.devices.values() if device.id.startswith("unifi:")} - {""},
    hosts=lambda: containers.hosts_view(classified(), every_report())))
app.include_router(api_building.routes(settings, building, smart, read_now=look_at_smart_things, read_json=json_object))
app.include_router(api_update_controller.routes(update_controller, update_helpers, could=machines_with_updates, two_step=two_step, read_json=json_object))
app.include_router(api_patches.routes(settings, patches, everything=lambda: classified(), reports=every_report, read_json=json_object))
lists = Lists(classified, issues, store, lambda: patches.view(classified(), every_report()), network, building, internet_record, history, made_by, mac_of)
app.include_router(api_reports.routes(settings, week=lambda: write_weekly_report(), power_cuts=power_cuts.view, lists=lists.all(), read_json=json_object))
app.include_router(api_office.routes(settings, issues, too_old, written, OfficeFacts, read_json=json_object))
app.include_router(api_keys.routes(keys, changes, read_json=json_object))
app.include_router(api_outside.routes(
    state=state_payload, mac_of=lambda device_id: mac_of(store.devices[device_id]), place_of=network.place_of, about=written.about, issues=lambda: issues.listing(),
    switches=lambda: network.switches_view()["switches"], internet=lambda days: internet_record.view(days=days), version=__version__))
looks = Looks(SimpleNamespace(  # what an AI assistant's questions are answered from. Only what app/assistant_tools.py names in each is ever given out
    state=state_payload, history=history, store=store, issues=issues, internet=internet_record, power_cuts=power_cuts.view, building=building, cloud=cloud, written=written, place_of=network.place_of,
    patches=lambda: patches.view(classified(), every_report()), too_old=lambda: too_old.rows(classified(), made_by), certificates=lambda: site_certificates.rows(), hosts=lambda: containers.hosts_view(classified(), every_report()),
    switches=lambda: network.switches_view()["switches"], story=story_of, meaning=lambda issue: explain(issue["check_name"], issue["detail"], type_of(issue["device_id"])),
    people=lambda: {*(p["name"] for p in users.people.values()), *([UI_USER] if UI_USER else [])}, version=__version__))
app.include_router(assistant_talk.routes(assistants, looks, __version__))
app.include_router(assistant_sign_in.routes(assistant_sign_ins, page=lambda *given, **more: signin_page(*given, **more)))
app.include_router(api_assistants.routes(assistants, through_cloudflare=SSO is not None, read_json=json_object))
app.include_router(api_internet.routes(settings, internet_record, watch_changed=apply_settings, read_json=json_object))
app.include_router(api_cloud.routes(settings, cloud, read_json=json_object, close_issues=issues.forget_device))
app.include_router(api_people.routes(
    users, password_sessions, two_step, main_admin=lambda: UI_USER if login_configured() else "", read_json=json_object, is_right=is_right, is_mine=is_mine,
    cookie_of=lambda request: request.cookies.get(PASSWORD_COOKIE, "")))
app.include_router(api_new_devices.routes(
    settings, scan, pi_codes, look_for_ups=look_for_ups, scan_view=scan_view, scanned=follow_addresses, watch_changed=apply_settings, choose_type=choose_check_type, forget_device=forget_everything,
    dashboard_url=lambda: secure.dashboard_url() if secure.address_parts()[0] else "", agent_token=lambda: cfg["agents"]["token"], token_can_be_guessed=token_can_be_guessed, read_json=json_object))
app.include_router(api_alerts.routes(
    settings, channels, outbox, who=lambda request: request.state.user["name"], whose_is_it=whose_is_it,
    learning_until=arrivals.learning_until, scan_view=scan_view, read_json=json_object))
app.include_router(api_watch.routes(
    settings, history, site_certificates, watch_changed=apply_settings,
    issue_for=lambda device_id: issues.for_device(device_id).get("Certificate"), read_json=json_object))
