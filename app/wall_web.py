"""
The right-hand side of the wall screen: the network as a spider's web, and its last 24 hours.

What it does:
    Takes the network as the Map knows it and cuts it down to what a screen
    with no sign-in may show: where to draw each thing, a picture of what it
    is, its colour, and a few names. The ids stay behind, because they hold
    hardware addresses, and so does everything the Map can say about a device.

    The Map names everything, for someone sitting in front of it. A wall is
    read from across a room, so here only these have a name:

      * the gateway, the switches and the access points;
      * anything with a problem, drawn bigger and in its colour;
      * on a small network, everything that's watched, as there's room.

    The rest are dots. Something that's watched but that no switch has seen is
    drawn on the middle with a dashed line, as a best guess: it's better to see
    it's broken than to wonder why it isn't there.

    Under the web go the network's own 24-hour bars: the internet, DNS, each
    gateway and switch, and Wi-Fi as a whole.

What uses it: app/main.py, for the wall screen (app/wall.py).
What it needs: app/web_layout.py, which works out where everything sits, and
    app/wall_names.py, which finds each name its place.
"""

from __future__ import annotations

from dataclasses import replace

from .device_types import TYPES
from .joins import INTERNET, Join, Joined, Thing
from .switch_ports import by_number
from .timing import STAGE_RANK, good_share
from .wall_names import put_names
from .web_layout import Look, lay_out

PROBLEMS = ("warn", "crit", "purple", "down")
JOINERS = ("gateway", "switch", "wifi")   # things made for joining others together
ROOM_FOR_NAMES = 12                       # with no more watched things than this, every one of them has its name
FEWEST_ROWS = 5                           # 24-hour bars there's always room for
# The web's sizes for a wall: circles and writing to be seen from across a room, wider than it's tall, or the other way round where there's more height.
WIDE = Look((0, 158, 262, 336, 385, 420), 238, 46, (32, 27, 23, 20, 18), 25, 20, 24, step=41, named=(18, 20, 14), dot=6.5, stretch=(1.36, .96), ports=False, spread=True)
TALL = replace(WIDE, stretch=(.84, 1.22))
SMALLEST = (900, 560)                     # the least that's shown, in the web's own sizes
GATEWAYS = ("firewall", "router")


class WallWeb:
    """The web for the wall screen. Where everything goes is only worked out again when something has changed."""

    def __init__(self):
        """Nothing drawn yet."""
        self._kept: dict[bool, tuple[tuple, dict]] = {}

    def view(self, joined: Joined, things: dict[str, Thing], facts: dict[str, dict], stages: dict[str, str], tall: bool = False) -> dict | None:
        """The web, ready to draw, or None when there's nothing to join up.

        The first three are Network.picture(), `stages` is how each watched
        device is right now, and `tall` is for a space higher than it's wide.
        """
        watched = {one for one, thing in things.items() if thing.watched and one in facts}
        if not watched:
            return None
        now = {one: stages.get(fact.get("device"), fact.get("stage", "ok")) for one, fact in facts.items()}
        ill = {one for one in {*watched, INTERNET} if now.get(one) in PROBLEMS}
        whole = _with_the_rest(joined, watched)
        names = {one: fact["name"] for one, fact in facts.items() if one == INTERNET or one in watched or (fact.get("real_name") and one in things)}
        if not joined.centre and not facts[INTERNET].get("device"):
            names[INTERNET] = "Network"  # nobody has said there's a way out, so it's only what everything is on
        joiners = {one for one, thing in things.items() if thing.kind in JOINERS} | set(joined.hidden) | {INTERNET}
        few = len([one for one in watched if one not in joiners]) <= ROOM_FOR_NAMES
        named = watched if few else ill
        order = {one: (one not in named, -STAGE_RANK.get(now[one], 0) if one in ill else 0, by_number(whole.joins[one].port) if one in whole.joins else (), names.get(one, "").casefold(), one)
                 for one in facts}
        drawn = self._laid_out(whole, names, joiners, order, named, ill, tall)
        return _only_whats_seen(drawn, whole, things, facts, now, tall)

    def _laid_out(self, whole: Joined, names: dict[str, str], joiners: set[str], order: dict[str, tuple], named: set[str], ill: set[str], tall: bool) -> dict:
        """Where everything goes: the same answer as last time if it's the same question."""
        question = (whole.centre, sorted((one, join.to) for one, join in whole.joins.items()), names, joiners, order, named, ill)
        if tall not in self._kept or self._kept[tall][0] != question:
            self._kept[tall] = question, lay_out(whole, names, joiners, order, named, named, look=TALL if tall else WIDE,
                                                 put_names=lambda *drawn: put_names(*drawn, first=ill))
        return self._kept[tall][1]


def _with_the_rest(joined: Joined, watched: set[str]) -> Joined:
    """The same network, with a middle, and everything watched on it. What no switch has seen goes on the middle, as a guess."""
    centre = joined.centre or INTERNET
    lost = {one: Join(centre, how="guess") for one in sorted(watched) if one not in joined.joins and one != centre}
    return replace(joined, centre=centre, joins={**joined.joins, **lost})


def _only_whats_seen(drawn: dict, whole: Joined, things: dict[str, Thing], facts: dict[str, dict], now: dict[str, str], tall: bool) -> dict:
    """The drawing with numbers in place of ids, and nothing in it that isn't on the screen."""
    number = {spot["id"]: n for n, spot in enumerate(drawn["spots"])}
    spots = []
    for spot in drawn["spots"]:
        one, kind = spot["id"], things[spot["id"]].kind if spot["id"] in things else ""
        stage = now.get(one, "ok")
        seen = {"x": spot["x"], "y": spot["y"], "size": spot["size"], "kind": spot["kind"], "stage": stage if stage in STAGE_RANK else "unknown"}
        if spot["kind"] != "dot":
            seen.update(icon=_picture(one, kind, facts.get(one, {}).get("type", "")), full=kind in JOINERS or one == INTERNET)
        if spot["words"]:
            seen.update({key: spot[key] for key in ("words", "anchor", "word_x", "word_y", "joined") if key in spot})
        spots.append(seen)
    return {"spots": spots, "lines": [[number[a], number[b], _how_joined(a, b, whole)] for a, b in drawn["lines"]],
            "frame": _framed(drawn["frame"], SMALLEST[::-1] if tall else SMALLEST), **{key: drawn[key] for key in ("rings", "spokes", "stretch", "words")}}


def _framed(frame: list[int], smallest: tuple[int, int]) -> list[int]:
    """What the screen shows, with more round it if there's little to show: a router and two PCs shouldn't be drawn as big as dinner plates."""
    left, top, wide, tall = frame
    wider, taller = max(0, smallest[0] - wide), max(0, smallest[1] - tall)
    return [round(left - wider / 2), round(top - taller / 2), wide + wider, tall + taller]


def _picture(one: str, kind: str, type_key: str) -> str:
    """The name of the picture for something, from app/static/pictures.js."""
    if one == INTERNET:
        return "internet"
    if kind in ("gateway", "container"):
        return {"gateway": "router"}.get(kind, kind)
    return "cloud" if type_key == "cloud" else TYPES.get(type_key, TYPES["switch" if not kind else "other"])[2]


def _how_joined(a: str, b: str, whole: Joined) -> str:
    """What the line between two things stands for: "cable", "wifi", "inside" for a program or a container, or "guess"."""
    join = whole.joins.get(b)
    if not join or join.to != a:
        join = whole.joins.get(a)
    return "cable" if not join else "guess" if join.how == "guess" else join.link


# ------------------------------------------------------------------ the bars under it
def network_day(devices: list[dict], most: int = FEWEST_ROWS) -> list[dict]:
    """The network's 24-hour bars, `most` of them at most: [{"label", "history", "uptime"}].

    `devices` is what the dashboard shows. Gateways and switches have a bar
    each. If there are more than there's room for, the ones with the most
    trouble keep theirs and the rest share one.
    """
    most = max(most, FEWEST_ROWS)
    dns = [d for d in devices if is_dns(d.get("address"))]
    of = lambda *types: [d for d in devices if d["type"] in types and d not in dns]
    internet, wifi, each = of("connection"), of("wifi"), [*of(*GATEWAYS), *of("switch")]
    room = most - sum(map(bool, (internet, dns, wifi)))
    rest = []
    if len(each) > room:
        keep = sorted(range(len(each)), key=lambda n: (-_trouble(each[n].get("history")), n))[:room - 1]
        rest = [d for n, d in enumerate(each) if n not in keep]
        each = [each[n] for n in sorted(keep)]
    rows = [("Internet", internet), ("DNS", dns), *((d["name"], [d]) for d in each), (f"{len(rest)} more", rest), ("Wi-Fi", wifi)]
    return [_bar(label, [d.get("history") or [] for d in members]) for label, members in rows if members]


def is_dns(address: str | None) -> bool:
    """True for something watched on the port DNS servers answer on, e.g. "192.168.1.2:53". An IPv6 address can end the same way without a port."""
    host, _, port = str(address or "").rpartition(":")
    return port == "53" and bool(host) and (":" not in host or host.endswith("]"))


def _trouble(slots: list | None) -> int:
    """How bad a day something had: red counts for far more than amber."""
    return sum(50 if rank >= STAGE_RANK["crit"] else 1 for rank in slots or [] if rank is not None and rank >= STAGE_RANK["warn"])


def _bar(label: str, histories: list[list]) -> dict:
    """One bar: in each half hour, the worst that any of these was."""
    longest = max(map(len, histories), default=0)
    slots = [max((h[n] for h in histories if len(h) == longest and h[n] is not None), default=None) for n in range(longest)]
    return {"label": label, "history": slots, "uptime": good_share(slots)}
