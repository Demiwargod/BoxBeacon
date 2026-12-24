"""
Cyber Essentials: how ready this office looks for the UK government's scheme.

What it does:
    Cyber Essentials asks about five things. For each, this says what Box
    Beacon can see, and what a person has to check for themselves. It also
    makes the lists the form asks for: which systems the computers run, and
    how many of each, the phones and tablets, and the network equipment.

    It isn't a certificate, and passing it here isn't passing the scheme: Box
    Beacon can't see passwords, accounts, programs or cloud services. It says
    so on the page.

    The scheme's own document is "Cyber Essentials: Requirements for IT
    Infrastructure", version 3.3, April 2026. The words here are ours.

What uses it: app/api_office.py.
What it needs: nothing but the facts it's given.
"""

from __future__ import annotations

from .too_old import EQUIPMENT, end_of, system_of
from .weekly import and_list, count

VERSION = "version 3.3, April 2026"
MOST_DAYS = 14               # to install an update that closes a serious hole
DAY = 86400
GUARDS = ("router", "firewall")
YOURSELF = {
    "firewalls": ["The password the router came with has been changed.", "Its settings page can't be opened from the internet.", "Every port that's open to the internet is still needed, and the reason is written down.",
                  "Laptops used elsewhere have their own firewall on."],
    "setup": ["Accounts and programs nobody uses have been removed.", "Nothing still has the password it came with, printers and cameras included.", "Every computer and phone locks itself, and needs a PIN, a password or a fingerprint."],
    "updates": ["Programs such as Office and web browsers update themselves. Box Beacon sees the system's own updates, not every program's.", "Anything that's no longer supported has been removed, or kept off the internet."],
    "accounts": ["Everyone has an account of their own, and it's closed when they leave.", "Admin accounts are only used for admin work, not for email or browsing.", "Every cloud service asks for a second step, for everyone."],
    "malware": ["Every Windows PC and Mac has protection against malware, switched on and up to date."],
}


def readiness(facts: dict, now: float) -> dict:
    """The page. `facts` has "devices" (app/main.py's rows), "too_old", "updates", "strangers", "waiting", "made_by" and "sign_in"."""
    controls = [{"key": key, "name": name, "found": found, "yourself": YOURSELF[key], "state": "fix" if any(f["kind"] == "crit" for f in found) else "look" if not found or any(f["kind"] != "ok" for f in found) else "ok"}
                for key, name, found in (("firewalls", "Firewalls", firewalls(facts, now)), ("setup", "Secure set-up", secure_setup(facts)), ("updates", "Security updates", security_updates(facts, now)),
                                         ("accounts", "Who can get in", who_can_get_in(facts)), ("malware", "Malware protection", [])) ]
    return {"version": VERSION, "controls": controls, "to_fix": sum(f["kind"] == "crit" for c in controls for f in c["found"]), "lists": lists(facts), "days": MOST_DAYS}


def found(kind: str, text: str, link: str = "") -> dict:
    """One thing Box Beacon can say."""
    return {"kind": kind, "text": text, "link": link}


def firewalls(facts: dict, now: float) -> list[dict]:
    """What's known about the router or firewall."""
    guards = {device.id: device.name for device, kind, *_ in facts["devices"] if kind.type in GUARDS}
    if not guards:
        return [found("warn", "Box Beacon doesn't know which device is your router. Add it, or choose its type.", "new")]
    out = []
    for row in (u for u in facts["updates"] if u["device"] in guards and not u["skipped"]):
        if row["why"] == "security" or (row["why"] == "update" and row["since"] and now - row["since"] > MOST_DAYS * DAY):
            out.append(found("crit", f"{row['name']} has waited {count(int((now - row['since']) / DAY), 'day')} for new firmware.", "maintenance/updates"))
        elif row["why"] == "update":
            out.append(found("warn", f"{row['name']} has new firmware waiting. Install it within {MOST_DAYS} days of the day it came out.", "maintenance/updates"))
        else:
            out.append(found("ok", f"{row['name']} has the newest firmware.") if row["why"] == "ok" else found("warn", f"{row['name']} can't say whether its firmware is up to date. Look on its own page.", "maintenance/updates"))
    return out


def secure_setup(facts: dict) -> list[dict]:
    """Anything on the network that nobody has claimed."""
    out = []
    if facts["strangers"]:
        out.append(found("crit", f"{count(len(facts['strangers']), 'device')} on the network that nobody recognises: {and_list(facts['strangers'])}.", "issues"))
    if facts["waiting"]:
        out.append(found("warn", f"{count(len(facts['waiting']), 'new device')} nobody has claimed yet: {and_list(facts['waiting'])}.", "new"))
    return out or [found("ok", "Nothing new has joined the network that nobody knows about.")]


def security_updates(facts: dict, now: float) -> list[dict]:
    """Systems that get no more fixes, and fixes that have waited too long."""
    out = []
    for row in (r for r in facts["too_old"] if r["state"] == "ended"):
        out.append(found("crit", f"{and_list([d['name'] for d in row['devices']])}: {row['why']}", "maintenance/old"))
    late, soon = [], []
    for row in facts["updates"]:
        if row["why"] == "security" and not row["skipped"]:
            (late if row["since"] and now - row["since"] > MOST_DAYS * DAY else soon).append(row["name"])
    if late:
        out.append(found("crit", f"Security updates have waited more than {MOST_DAYS} days on {and_list(late)}.", "maintenance/updates"))
    if soon:
        out.append(found("warn", f"Security updates are waiting on {and_list(soon)}. They have to be in within {MOST_DAYS} days of the day they came out.", "maintenance/updates"))
    if unknown := [d["name"] for r in facts["too_old"] if r["state"] == "unknown" for d in r["devices"]]:
        out.append(found("warn", f"Box Beacon can't tell whether {and_list(unknown)} still {'gets' if len(unknown) == 1 else 'get'} security fixes.", "maintenance/old"))
    return out or [found("ok", "Every system Box Beacon can see still gets security fixes, and none are waiting.")]


def who_can_get_in(facts: dict) -> list[dict]:
    """Only Box Beacon's own accounts can be seen: who signs in with just a password."""
    weak = facts["sign_in"]
    return [found("warn", f"In Box Beacon itself, {and_list(weak)} {'signs' if len(weak) == 1 else 'sign'} in with only a password. Turn on two-step sign-in.", "settings/users") if weak
            else found("ok", "Everyone who uses Box Beacon signs in with a second step.")]


def lists(facts: dict) -> list[dict]:
    """The lists the form asks for, counted: [{"name", "rows": [[what, how many, their names]], "note"}]."""
    computers, servers, mobiles, network = {}, {}, {}, {}
    for device, kind, *_ in facts["devices"]:
        made = facts["made_by"](device, kind.type)
        called = " ".join(filter(None, (made["maker"], made["model"].removeprefix(made["maker"]).strip()))) or "Make not known"
        end = end_of(system_of(device))
        if kind.type in ("computer", "server"):
            (computers if kind.type == "computer" else servers).setdefault(end.name if end else system_of(device) or "System not known", []).append(device.name)
        elif kind.type in ("mobile", "tablet"):
            mobiles.setdefault(f"{called}, {'tablet' if kind.type == 'tablet' else 'phone'}", []).append(device.name)
        elif kind.type in ("router", "firewall", "switch", "wifi"):
            network.setdefault(f"{called}, {EQUIPMENT[kind.type]}", []).append(device.name)
    named = (("Computers and laptops", computers, "Only the ones with an agent, or added in New devices."), ("Servers", servers, ""),
             ("Phones and tablets", mobiles, "Only the ones Box Beacon watches. Look on each one for its version of iOS or Android."), ("Network equipment", network, ""))
    return [{"name": name, "note": note, "rows": [[what, len(who), sorted(who, key=str.casefold)] for what, who in sorted(groups.items(), key=lambda g: (-len(g[1]), g[0].casefold()))]} for name, groups, note in named]
