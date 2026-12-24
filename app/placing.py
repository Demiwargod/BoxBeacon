"""
Which port each thing is drawn in, on a switch's own page.

What it does:
    Most switches say what's on each port. Some only say which ports are in
    use, and a switch added by hand says nothing at all. This puts what's on
    those into ports, so their pages can be drawn the same way:

      1. anything whose port is known goes in that port;
      2. everything else goes in the next free one, marked "filled", so the
         page can say it's only a place to draw it;
      3. whatever doesn't fit is given back by name, so the page can say so.

    A name a person puts on a port wins over the one Box Beacon worked out.

What uses it: app/network.py, for the Switches page.
What it needs: nothing. It works on plain dictionaries, which makes it easy to test.
"""

from __future__ import annotations

from .models import natural_key


def ports_of_told(ports: int, uplinks: int) -> list[dict]:
    """The ports of a switch added by hand, numbered from 1, with the uplinks at the end. Nothing is known about any of them."""
    return [{"number": str(n), "unit": 1, "fibre": False, "uplink": n > ports, "note": "", "vlan": 0, "tagged": [], "called": "", "up": False, "speed": 0, "power": False,
             "errors": 0, "bad": False, "since": None, "down": None, "back": None} for n in range(1, ports + uplinks + 1)]


def free_ports(ports: list[dict], on: dict[str, dict], told: bool) -> list[str]:
    """The ports something without a number can be drawn in. A switch that says which ports are in use only has room in those."""
    return [p["number"] for p in ports if p["number"] not in on and (told or p["up"])]


def fill_in(on: dict[str, dict], loose: list[dict], free: list[str], last: dict | None = None) -> list[str]:
    """Put the things without a port into the free ones, in name order. Returns the names of those that don't fit.

    `last` is what the switch itself is plugged into: it's drawn in the last free port, where the uplink usually is.
    """
    free = list(free)
    if last and free:
        on[free.pop()] = {**last, "filled": True}
    loose = sorted(loose, key=lambda one: natural_key(one["name"]))
    for one, port in zip(loose, free):
        on[port] = {**one, "filled": True}
    return [one["name"] for one in loose[len(free):]]


def put_names_on(on: dict[str, dict], named: list[dict], numbers: set[str], tag_for) -> list[dict]:
    """Add what a person said is in each port. Returns the ones they gave no port for (or one it hasn't got).

    `named` is [{"id", "name", "port"}], and `tag_for` makes the short label for a cable.
    """
    loose = []
    for item in named:
        port, label = item["port"], {"name": item["name"], "tag": tag_for(item["name"]), "named": item["id"]}
        if port in on:
            on[port] = {**on[port], **label}
        elif port in numbers:
            on[port] = {**nothing_known(), **label}
        else:
            loose.append({**nothing_known(), **label})
    return loose


def nothing_known() -> dict:
    """What's said about something that's only a name so far."""
    return {"id": "", "name": "", "tag": "?", "address": "", "mac": "", "behind": 0, "names": [], "device": "", "model": "", "stage": "unknown", "type": "", "how": "told", "way_out": False, "link": "cable"}
