"""
Where everything sits on the Map: a spider's web, with the main switch in the middle.

What it does:
    Takes the joins worked out by app/joins.py and gives every device a place:

      * the way out to the internet goes straight up from the middle;
      * everything joined to the middle goes round it, clockwise from the top,
        each with a slice of the circle as wide as what's behind it needs;
      * things plugged straight into the middle, with nothing behind them, sit
        together on the left, where their names read best;
      * anything that's watched is a small circle with a picture and a name.
        Phones, and anything Box Beacon isn't watching, are dots.

    Then it finds a clear spot for each name: beside, above or below its circle,
    whichever touches the fewest lines and other names. When there's no room for
    one that wouldn't land on another, it's left off: pressing the circle says
    what it is.

    The browser only has to draw what comes out. `narrow` is the version for a
    phone: just the switches and access points, each with a number for how many
    things are behind it, and larger writing. The wall screen has sizes of its own
    (a `Look`) and its own way of placing names: see app/wall_web.py.

What uses it: app/network.py (the Map) and app/wall_web.py (the wall screen).
What it needs: app/joins.py.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass

from .joins import INTERNET, Joined

MOST_NAMES = 12       # named things on the left of the middle; any more become dots
MOST_BEHIND = 10      # and behind any one other switch
ROW = 13              # dots in one row before a second starts behind it
DOT_STEP = 15.5       # from one dot to the next
# The places a name can go, by number: right, left, below, above, then the four corners. For a small circle, only the ones on its outer side.
OUTER_SIDE = {"right": (0, 4, 6), "left": (1, 5, 7), "below": (2, 5, 4), "above": (3, 7, 6)}
WIDE_LETTERS, THIN_LETTERS = set("mwMWGOQ"), set("il.,-1 I'")


@dataclass
class Look:
    """The sizes for one kind of screen."""

    rings: tuple[float, ...]       # how far out each step from the middle is
    leaves: float                  # how far out things plugged straight into the middle are
    middle: float                  # the size of the middle circle, then of others by how far out they are
    circles: tuple[float, ...]
    words: float                   # the size of names, then of the smaller line under them
    small: float
    spokes: int
    step: float = 27               # from one named circle with nothing behind it to the next
    named: tuple[float, float, float] = (13, 14, 10)  # and how big those are: on the left of the middle, out on the internet, and on another switch
    dot: float = 6
    stretch: tuple[float, float] = (1, 1)             # how much wider and taller than a circle it is
    ports: bool = True             # whether names say which port it's on
    spread: bool = False           # whether a small network uses the room there is all the way round


WIDE = Look((0, 172, 292, 392, 470, 540), 250, 38, (22, 19, 17, 15, 14), 13.5, 11.5, 24)
NARROW = Look((0, 98, 163, 222, 272, 320), 98, 25, (17, 15, 14, 13, 12), 11.5, 10.5, 16)


@dataclass
class Spot:
    """One thing's place on the map."""

    id: str
    x: float
    y: float
    size: float
    kind: str                      # "middle", "hub", "leaf" or "dot"
    words: list[str]
    anchor: str = "middle"         # which end of the name touches the circle
    word_x: float = 0
    word_y: float = 0
    count: int = 0                 # on a phone: how many things are behind it
    joined: tuple[float, float] | None = None  # on a wall screen: where a line from the circle meets a name that's further out


def place(angle: float, distance: float) -> tuple[float, float]:
    """A point this far from the middle, by the clock: 0 is straight up and 90 is to the right."""
    a = math.radians(angle)
    return distance * math.sin(a), -distance * math.cos(a)


def text_width(text: str, size: float) -> float:
    """Roughly how wide some writing is."""
    return sum(0.36 if c in THIN_LETTERS else 0.68 if c in WIDE_LETTERS else 0.57 for c in text) * size * 1.06


def cut_short(text: str, most: int) -> str:
    """Writing that fits, with … in place of whatever didn't."""
    return text if len(text) <= most else text[:most - 1].rstrip(" -_.(") + "…"


def in_lines(name: str, most: int = 17) -> list[str]:
    """A name on one line, or two if it's long. It breaks at a space, or else after a dash, a dot or a _."""
    if len(name) <= most:
        return [name]
    breaks = [found.end() for found in re.finditer(r"[ _.-]", name) if len(name[:found.end()].rstrip()) <= most]
    at = max([n for n in breaks if name[n - 1] == " "] or breaks, default=0)
    first, rest = name[:at].rstrip(), name[at:].strip()
    return [first, cut_short(rest, most)] if first and rest else [cut_short(name, most)]


class _Web:
    """Works out one map."""

    def __init__(self, joined: Joined, names: dict[str, str], hubs: set[str], order: dict[str, tuple], named: set[str], watched: set[str], narrow: bool, look: Look | None = None):
        """See lay_out() for what each of these is."""
        self.joined, self.names, self.hubs, self.order, self.named, self.watched, self.narrow = joined, names, hubs, order, named, watched, narrow
        self.look = look or (NARROW if narrow else WIDE)
        self.spots: dict[str, Spot] = {}
        self.lines: list[tuple[str, str]] = []
        self.middle = joined.centre
        self.near = self._neighbours()

    def _neighbours(self) -> dict[str, list[str]]:
        """What's joined to each thing, leading away from the middle whichever way the join points."""
        near = defaultdict(list)
        for one, join in self.joined.joins.items():
            near[join.to].append(one)
        up, at = [], self.middle
        while at in self.joined.joins and at not in dict(up):      # turn the path from the middle to the internet the other way round
            to = self.joined.joins[at].to
            near[to] = [one for one in near[to] if one != at]
            up.append((at, to))
            at = to
        self.way_out = [to for _, to in up]
        for at, to in up:
            near[at].insert(0, to)
        return near

    def is_hub(self, one: str) -> bool:
        """True for anything drawn as a big circle: a switch, an access point, the way out, or a machine with more on it. A phone has no room for the last."""
        return one in self.hubs or one in self.way_out or (bool(self.near.get(one)) and not self.narrow)

    def split(self, one: str) -> tuple[list[str], list[str]]:
        """What's joined to this one: the hubs, and everything else."""
        members = sorted(self.near.get(one, []), key=lambda i: self.order.get(i, (9,)))
        return [i for i in members if self.is_hub(i)], [i for i in members if not self.is_hub(i)]

    def sorted_out(self, others: list[str], depth: int) -> tuple[list[str], list[str], float, float]:
        """Things with nothing behind them: the ones to name, the ones that are dots, and how many degrees each lot needs."""
        outer = self.look.rings[min(depth + 1, 5)]
        leaves = [one for one in others if one in self.watched][:MOST_BEHIND]
        dots = [one for one in others if one not in leaves]
        across = len(dots) if len(dots) <= ROW else math.ceil(len(dots) / math.ceil(len(dots) / ROW))
        return leaves, dots, math.degrees(len(leaves) * self.look.step + 8) / outer if leaves else 0.0, math.degrees(across * DOT_STEP + 8) / outer if dots else 0.0

    def share(self, one: str, depth: int) -> float:
        """How many degrees this thing needs, with everything behind it."""
        hubs, others = self.split(one)
        ring = self.look.rings[min(depth, 5)]
        own = math.degrees(2 * self.look.circles[min(depth, 5) - 1] + (26 if self.narrow else 34)) / ring
        inner = sum(self.share(hub, depth + 1) for hub in hubs)
        if one == INTERNET and 0 < len(others) <= 4:
            return max(own, inner + 17 * len(others))
        if others and not self.narrow:
            inner += sum(self.sorted_out(others, depth)[2:])
        return max(own, inner)

    def put(self, one: str, angle: float, distance: float, size: float, kind: str, words: list[str]) -> None:
        """Give something its place: this far round from the top, and this far from the middle."""
        (x, y), (wider, taller) = place(angle, distance), self.look.stretch
        self.spots[one] = Spot(one, x * wider, y * taller, size, kind, [line for line in words if line])

    def words_for(self, one: str, parent: str) -> list[str]:
        """The name, and the port it's on."""
        lines = in_lines(self.names.get(one, ""), 13 if self.narrow else 17)
        join, up = self.joined.joins.get(one), self.joined.joins.get(parent)
        port = join.port if join and join.to == parent else up.own_port if up and up.to == one else ""
        return [*lines, f"port {port}"] if port and self.look.ports and not self.narrow else lines

    def spread(self, one: str, start: float, end: float, depth: int, parent: str) -> None:
        """Put a hub in the middle of its slice, and share the slice out among what's behind it."""
        angle, far = (start + end) / 2, self.look.rings[min(depth, 5)]
        self.put(one, angle, far, self.look.circles[min(depth, 5) - 1], "hub", self.words_for(one, parent))
        self.lines.append((parent, one))
        hubs, others = self.split(one)
        if self.narrow:
            self.spots[one].count = len(others)
            others = []
        needs = [(hub, self.share(hub, depth + 1)) for hub in hubs]
        if one == INTERNET and len(others) <= 4:  # websites and clouds: few enough to have their names beside them
            fans = [(others, 17.0 * len(others), True)] if others else []
        else:
            leaves, dots, leaf_room, dot_room = self.sorted_out(others, depth)
            fans = [fan for fan in ((leaves, leaf_room, True), (dots, dot_room, False)) if fan[0]]
        room = sum(wide for _, wide, _ in fans)
        total = sum(need for _, need in needs) + room
        # Behind a lone hub there may be room to spare: keep things close to it rather than spread right across.
        width = min(end - start, max(total * 1.25, 8)) if total else 0
        scale, at = (width / total if total else 0), angle - width / 2
        half = len(needs) // 2
        for n in range(len(needs) + 1):
            if n == half:
                for members, wide, circles in fans:
                    self.fan(one, members, at, at + wide * scale, depth + 1, circles)
                    at += wide * scale
            if n < len(needs):
                hub, need = needs[n]
                self.spread(hub, at, at + need * scale, depth + 1, one)
                at += need * scale

    def fan(self, parent: str, members: list[str], start: float, end: float, depth: int, circles: bool = False) -> None:
        """A fan of things with nothing behind them: small circles with names, or dots, in several rows when there are a lot of them."""
        one_row = circles or (self.look.spread and math.radians(end - start) * self.look.rings[min(depth, 5)] >= DOT_STEP * len(members))
        rows = 1 if one_row else math.ceil(len(members) / ROW)
        across, outside = math.ceil(len(members) / rows), parent == INTERNET
        for n, one in enumerate(members):
            row, column = divmod(n, across)
            in_row = min(across, len(members) - row * across)
            step = (column + 0.5 + (0.5 if row % 2 else 0)) / (in_row + (0.5 if rows > 1 else 0))
            # One long row goes in and out like teeth. With several rows, each sits in the gaps of the one before.
            distance = self.look.rings[min(depth, 5)] + (row * 19 if rows > 1 else 11 if not circles and in_row > 5 and column % 2 else 0)
            name = self.names.get(one, "")
            words = [] if not circles else in_lines(name, 20) if outside and len(members) <= 4 else [cut_short(name, 24)]
            size = self.look.named[1 if outside else 2] if circles else self.look.dot
            self.put(one, start + (end - start) * step, distance, size, "leaf" if circles else "dot", words)
            self.lines.append((parent, one))

    def draw(self) -> None:
        """Share the circle out, starting from the top."""
        look, middle = self.look, self.middle
        self.put(middle, 0, 0, look.middle, "middle", in_lines(self.names.get(middle, ""), 17))
        hubs, others = self.split(middle)
        up = hubs.pop(hubs.index(self.way_out[0])) if self.way_out and self.way_out[0] in hubs else ""
        leaves = [one for one in others if one in self.named][:MOST_NAMES]
        dots = [one for one in others if one not in leaves]
        needs = [(hub, self.share(hub, 1)) for hub in hubs]
        top = max(30.0, self.share(up, 1)) if up else 0.0
        if self.narrow:                    # one circle stands for everything on its own port
            self.spots[middle].count = len(others)
            leaves, dots = [], []
        each = math.degrees(look.step) / look.leaves
        left = len(leaves) * each + (12 if leaves else 0)
        dots_need = math.degrees(min(len(dots), ROW * 2) * DOT_STEP + 14) / look.rings[2] if dots else 0.0
        right: list[str] = []
        if look.spread:
            taken = top + sum(need for _, need in needs)
            if len(leaves) > 3 and taken - top + dots_need + (len(leaves) + 1) * each / 2 < 150:  # little else to draw, so there's room for names on both sides
                leaves, right = leaves[::2], leaves[1::2]
                each = max(each, min(1.8 * each, 100 / len(leaves), (150 - taken + top - dots_need) / len(leaves)))
                left = len(leaves) * each + 12
            free = 360 - taken - left - len(right) * each - (top if right else 0)
            dots_need = max(dots_need, min(len(dots) * math.degrees(2 * DOT_STEP) / look.rings[2], free * .9)) if dots else 0.0
        total = top + sum(need for _, need in needs) + left + dots_need + len(right) * each
        scale = min(1.0, 360 / total)
        if look.spread and scale < 1:  # names have to stay far enough apart to read, so everything else squeezes up instead
            scale = (360 - left) / (total - left)
            each, left = each / scale, left / scale
        if up:
            self.spread(up, -top * scale / 2, top * scale / 2, 1, middle)
        rest = [(hub, need * scale) for hub, need in needs] + ([("", dots_need * scale)] if dots else [])
        slices = self.both_sides(rest, len(right) * each, left) if right else self.round_the_clock(rest, top * scale / 2, left * scale)
        for one, start, end in slices:
            if one == "leaves":
                self.put_leaves(leaves, start, each * scale)
            elif one == "right":
                self.put_leaves(right, start - 6 * (each * scale > 5), each * scale)
            elif one:
                self.spread(one, start, end, 1, middle)
            else:
                self.fan(middle, dots, start, end, 2)

    @staticmethod
    def both_sides(slices: list[tuple[str, float]], right: float, left: float) -> list[tuple[str, float, float]]:
        """Where each slice starts and ends on a small network, with named things on both sides: they're level with the middle, and everything else goes underneath."""
        at = 90 + right / 2
        gap = (270 - left / 2 - at - sum(wide for _, wide in slices)) / (len(slices) + 1)
        out = [("right", 90 - right / 2, at)]
        for one, wide in slices:
            out.append((one, at + gap, at + gap + wide))
            at += gap + wide
        return [*out, ("leaves", 270 - left / 2, 270 + left / 2)]

    @staticmethod
    def round_the_clock(slices: list[tuple[str, float]], first: float, left: float) -> list[tuple[str, float, float]]:
        """Where each slice starts and ends, clockwise from `first`, with the named things ("leaves") on the left.

        Their names read towards the left, one under another, so they go as near
        nine o'clock as the slices either side of them allow. Any room to spare
        is shared out on each side.
        """
        if not left:
            room = (360 - 2 * first - sum(wide for _, wide in slices)) / (len(slices) + 1)
            out, at = [], first + room
            for one, wide in slices:
                out.append((one, at, at + wide))
                at += wide + room
            return out
        best = None
        for n in range(len(slices) + 1):                     # try the leaves after none of the slices, after one, two...
            before, after = sum(wide for _, wide in slices[:n]), sum(wide for _, wide in slices[n:])
            soonest, latest = first + before, 360 - first - after - left
            start = min(max(270 - left / 2, soonest), latest)
            tight = min((start - soonest) / (n + 1), (latest - start) / (len(slices) - n + 1), 6)
            score = (abs(start + left / 2 - 270) - 2 * tight, n)
            if best is None or score < best[0]:
                best = (score, n, start, (start - soonest) / (n + 1), (latest - start) / (len(slices) - n + 1))
        _, n, start, room_before, room_after = best
        out, at = [], first + room_before
        for one, wide in slices[:n]:
            out.append((one, at, at + wide))
            at += wide + room_before
        out.append(("leaves", start, start + left))
        at = start + left + room_after
        for one, wide in slices[n:]:
            out.append((one, at, at + wide))
            at += wide + room_after
        return out

    def put_leaves(self, leaves: list[str], start: float, each: float) -> None:
        """The named things that are plugged straight into the middle, one under another."""
        for n, one in enumerate(leaves):
            self.put(one, start + 6 * (each > 5) + (n + 0.5) * each, self.look.leaves, self.look.named[0], "leaf", [cut_short(self.names.get(one, ""), 24)])
            self.lines.append((self.middle, one))

    # ---------------------------------------------------------------- names
    def choices(self, spot: Spot) -> list[tuple]:
        """The places a name could go round its circle: (which end touches, x, first line's y, the box it fills)."""
        size, small, gap = self.look.words, self.look.small, spot.size + 7
        high, wide = size * 1.18 * len(spot.words), max(text_width(t, small if t.startswith("port ") else size) for t in spot.words)
        out = []
        for right, down in ((1, 0), (-1, 0), (0, 1), (0, -1), (.72, .72), (-.72, .72), (.72, -.72), (-.72, -.72)):
            x, y = spot.x + right * gap, spot.y + down * gap
            anchor = "start" if right > .1 else "end" if right < -.1 else "middle"
            left = x if anchor == "start" else x - wide if anchor == "end" else x - wide / 2
            top = y - high / 2 if not down else y if down > 0 else y - high
            out.append((anchor, x, top + size * .92, (left - 2, top, left + wide + 2, top + high)))
        return out

    def name_them(self) -> None:
        """Choose the clearest place for every name. A few passes, as moving one name can free up room for another."""
        named = [s for s in self.spots.values() if s.words]
        options = {s.id: self.choices(s) for s in named}
        circles = [(s.id, (s.x - s.size - 3, s.y - s.size - 3, s.x + s.size + 3, s.y + s.size + 3)) for s in self.spots.values()]
        lines = [((self.spots[a].x, self.spots[a].y), (self.spots[b].x, self.spots[b].y), .5 if self.spots[b].kind == "dot" else .9) for a, b in self.lines]
        cost, chosen, places = {}, {}, {}
        for spot in named:
            # Names of small circles read away from the middle, so a row of them down one side lines up.
            side = ("left" if spot.x < 0 else "right") if abs(spot.x) > abs(spot.y) * .6 else "below" if spot.y > 0 else "above"
            places[spot.id] = OUTER_SIDE[side] if spot.kind == "leaf" else tuple(range(8))
            cost[spot.id] = {}
            for rank, n in enumerate(places[spot.id]):
                box = options[spot.id][n][3]
                c = (4 if spot.kind == "leaf" else .4) * rank
                c += sum(.12 * overlap(box, other) for one, other in circles if one != spot.id)
                c += sum(weight * length_inside(box, a, b) for a, b, weight in lines)
                cost[spot.id][n] = c
            chosen[spot.id] = min(cost[spot.id], key=cost[spot.id].get)
        for _ in range(6):
            for spot in named:
                def total(n: int) -> float:
                    """This place's cost, with the other names where they are now."""
                    box = options[spot.id][n][3]
                    return cost[spot.id][n] + sum(.5 * overlap(box, options[o.id][chosen[o.id]][3]) for o in named if o is not spot)
                chosen[spot.id] = min(places[spot.id], key=total)
        self.boxes = [box for _, box in circles]
        for spot in sorted(named, key=lambda s: (s.kind == "leaf", s.size < 13)):  # the switches first: if there isn't room for both, a switch keeps its name
            spot.anchor, spot.word_x, spot.word_y, box = options[spot.id][chosen[spot.id]]
            covers = sum(overlap(box, other) for other in self.boxes[len(circles):]) + sum(overlap(box, other) for one, other in circles if one != spot.id)
            if spot.kind == "leaf" and covers > .12 * (box[2] - box[0]) * (box[3] - box[1]):
                spot.words = []
            else:
                self.boxes.append(box)


def overlap(p: tuple, q: tuple) -> float:
    """How much of two boxes is in the same place."""
    return max(0.0, min(p[2], q[2]) - max(p[0], q[0])) * max(0.0, min(p[3], q[3]) - max(p[1], q[1]))


def length_inside(box: tuple, a: tuple, b: tuple) -> float:
    """How much of a line lies inside a box: cut the line at each side of the box in turn, and measure what's left."""
    start, end, dx, dy = 0.0, 1.0, b[0] - a[0], b[1] - a[1]
    for step, near, far in ((dx, box[0] - a[0], box[2] - a[0]), (dy, box[1] - a[1], box[3] - a[1])):
        if abs(step) < 1e-9:
            if near > 0 or far < 0:
                return 0.0
            continue
        first, last = sorted((near / step, far / step))
        start, end = max(start, first), min(end, last)
    return max(0.0, end - start) * math.hypot(dx, dy)


def lay_out(joined: Joined, names: dict[str, str], hubs: set[str], order: dict[str, tuple], named: set[str], watched: set[str], narrow: bool = False,
            look: Look | None = None, put_names=None) -> dict:
    """The whole map, ready to draw.

    `names` is what to call each thing, `hubs` the ones drawn as large circles,
    `order` which comes first, `named` the things with a name of their own, and
    `watched` the ones Box Beacon looks after, which get their names wherever they are.
    `look` is other sizes than the Map's, and `put_names(spots, lines, look)` another
    way of finding each name its place, which gives back the boxes everything fills.
    """
    if not joined.centre:
        return {"spots": [], "lines": [], "frame": [0, 0, 0, 0], "rings": [], "spokes": 0}
    web = _Web(joined, names, hubs, order, named, watched, narrow, look)
    web.draw()
    if put_names:
        web.boxes = put_names(list(web.spots.values()), [(web.spots[a], web.spots[b]) for a, b in web.lines], web.look)
    else:
        web.name_them()
    look, (wider, taller) = web.look, web.look.stretch
    reach = max(math.hypot(s.x / wider, s.y / taller) + s.size for s in web.spots.values())
    rings = [r for r in (look.rings[1] / 2, look.rings[1], (look.rings[1] + look.rings[2]) / 2, *look.rings[2:]) if r < reach + 40][:7]
    left, top = min(box[0] for box in web.boxes) - 8, min(box[1] for box in web.boxes) - 8
    right, bottom = max(box[2] for box in web.boxes) + 8, max(box[3] for box in web.boxes) + 8
    return {
        "spots": [{"id": s.id, "x": round(s.x, 1), "y": round(s.y, 1), "size": s.size, "kind": s.kind, "words": s.words, "anchor": s.anchor,
                   "word_x": round(s.word_x, 1), "word_y": round(s.word_y, 1), "count": s.count, **({"joined": [round(n, 1) for n in s.joined]} if s.joined else {})} for s in web.spots.values()],
        "lines": [[a, b] for a, b in web.lines],
        "frame": [round(left), round(top), round(right - left), round(bottom - top)],
        "rings": rings, "spokes": look.spokes, "stretch": list(look.stretch), "words": look.words, "small": look.small,
    }
