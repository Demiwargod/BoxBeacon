"""
What the free edition has, and what a licence adds.

What it does:
    Box Beacon is one program. Everything is always in it, and a licence
    switches some of it on. This file is the only place that says which:

        FEATURES   the parts that need a licence, with a name and a line about
                   each, for the page that says so
        ROUTES     which requests belong to which part

    Finding things, watching them, keeping them safe and being told on one
    phone are free, for up to FREE_DEVICES devices. How many devices a licence
    covers comes with the licence itself (app/licence.py).

    Looking at old settings and removing them always works. Nobody should need
    a licence to take something away.

What uses it: app/main.py, for every request, app/licence.py and app/api_licence.py.
What it needs: nothing else.
"""

from __future__ import annotations

FREE_DEVICES = 10
FREE_DAYS = 7  # how far back graphs and the internet record go

# Each part that needs a licence: its name, and what it does.
FEATURES: dict[str, tuple[str, str]] = {
    "alerts": ("More ways to get alerts", "Email, Teams, Slack, webhooks, more than one phone, and a backup who's told when nobody responds."),
    "history": ("A longer history", "Graphs and the internet record for the last month in full, and a year of daily averages."),
    "people": ("More people", "As many as you need, each with a role of their own, and a log of who changed what."),
    "downtime": ("Planned downtime", "Tell Box Beacon when you'll be working on something, and it won't send alerts about it."),
    "reports": ("Reports for the office", "The weekly report, Cyber Essentials, the handover pack and stickers to scan."),
    "cloud": ("Cloud", "How much is in your Azure and AWS storage, and what each account costs."),
    "keys": ("Other programs", "Keys that let a dashboard, a help desk or a script read what Box Beacon knows."),
}

LOOK, ADD, CHANGE, ANY = ("GET", "HEAD", "OPTIONS"), ("POST",), ("POST", "PUT"), ("GET", "HEAD", "OPTIONS", "POST", "PUT", "DELETE")
# The start of each address that belongs to a part above, and what someone would be doing there.
ROUTES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("/api/users", CHANGE, "people"),
    ("/api/settings/changes", LOOK, "people"),
    ("/api/maintenance", CHANGE, "downtime"),
    ("/api/reports/week", ANY, "reports"),
    ("/api/reports/cyber", ANY, "reports"),
    ("/api/reports/handover", ANY, "reports"),
    ("/api/reports/stickers", ANY, "reports"),
    ("/api/handover", CHANGE, "reports"),
    ("/api/cloud/", ANY, "cloud"),
    ("/api/settings/cloud", CHANGE, "cloud"),
    ("/api/settings/keys", ADD, "keys"),
    ("/api/v1/", ANY, "keys"),
    ("/api/settings/email", CHANGE, "alerts"),
)


def needed_for(method: str, path: str) -> str:
    """The part a request belongs to, or "" for everything that's free."""
    return next((feature for start, methods, feature in ROUTES if method in methods and path.startswith(start)), "")


def refusal(feature: str) -> str:
    """What someone is told when they ask for something their licence doesn't have."""
    return f"{FEATURES[feature][0]} needs a licence. An admin can add one in Settings → Licence."
