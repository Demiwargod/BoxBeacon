"""
The building: its floors and rooms, and which room everything is in.

What it does:
    Puts what's watched (computers, switches, cameras) and every smart thing
    (plugs, lights, heating) on a plan of the building.

    Nobody has to start from nothing. Until a person draws the plan, one is
    made from the rooms that Home Assistant or the Hue app knows about, and from
    room words in names: "Kitchen radio" and "Stock room light" say that there's
    a kitchen and a stock room.

    Each thing's room is worked out in this order:

      1. what a person said, which always wins;
      2. where Home Assistant or the Hue app has it;
      3. a room's name in its own name, or in the one it came with if somebody
         has renamed it;
      4. what somebody wrote in "Where it is", on its page.

    Those are put on the plan. There are also weaker signs: the label on the
    port it's plugged into, or the room of the access point it's on. Those are
    only suggested, under "Not placed yet", until somebody says yes.

What uses it: app/api_building.py, app/main.py (the menu) and the wall screen.
What it needs: app/floor_plans.py for the arithmetic, app/smart_things.py, and
the functions named in Building's first lines.
"""

from __future__ import annotations

import re
import time
from collections import defaultdict

from .device_types import TYPES
from .floor_plans import HIGH, MOST_ROOMS, SHAPES, USUAL_ROOMS, WIDE, lay_out, spread, tidy_room
from .models import natural_key
from .smart_things import SmartThings, picture_for

KEEP_FOR = 5                # seconds an answer is used again: the menu asks for one with every page
MOST_FLOORS, MOST_PLACES = 12, 5000
SCALES = (1, 2, 5)          # metres to a square
GROUND, OUTSIDE = "Ground floor", "Outside"
LEFT_OUT_AREAS = ("internet", "software")          # they aren't anywhere in the building
LEFT_OUT_TYPES = ("mobile", "tablet")              # and these are wherever their owner is
GROUPS = {"iot": "smart", "network": "net", "cctv": "net"}  # which button on the page shows an area. The rest are computers and printers
PROBLEMS = ("down", "crit", "purple", "warn")
IDENT = re.compile(r"^[a-z0-9][a-z0-9.-]{0,79}$")
PAGES = ("place", "shape")   # the pages beside the floors, at #building/place and #building/shape: a floor can't have those as its address

# Words that are rooms, for names like "Stock room light" and "Main office printer". The longer ones come first.
ROOM_WORDS = re.compile(
    r"\b(?:(?:main|front|back|rear|side|upper|lower|small|big|large|left|right|north|south|east|west|new|old|open|shared|upstairs|downstairs|spare|guest|first aid|ladies|gents|staff|post|print|plant|meeting|board|"
    r"conference|training|break|rest|tea|lunch|stock|store|storage|server|comms|switch|quiet|waiting|changing|treatment|consulting|dining|living|sitting|utility|laundry|boiler|bike|bin|play|games|music|sewing|class|show|"
    r"wash|shower|bath|bed|sun|cloak|mail|control|lab|tool|car|loading|sales|accounts|manager'?s?|director'?s?) ?)*"
    r"(?:rooms?|office|kitchen(?:ette)?|reception|hall(?:way)?|corridor|landing|lobby|foyer|entrance|porch|workshop|studio|warehouse|garage|basement|cellar|attic|loft|canteen|cafe|bar|shop|showroom|storeroom|"
    r"stockroom|boardroom|classroom|bathroom|washroom|bedroom|lounge|conservatory|library|gym|surgery|clinic|laboratory|toilets?|wc|loos?|cupboard|pantry|larder|nursery|study|yard|garden|patio|terrace|balcony|car ?park|"
    r"parking|driveway|loading bay|shed|bike store|greenhouse|summerhouse|outbuilding)\b(?: [1-9]\d?\b)?", re.IGNORECASE)
OUTDOORS = re.compile(r"\b(yard|garden|patio|terrace|car ?park|parking|driveway|drive|loading bay|shed|bike store|bin store|greenhouse|summerhouse|outbuilding|outside|outdoors?|gate)\b", re.IGNORECASE)
TOO_COMMON = {"room", "rooms", "office", "the", "area", "floor", "main", "small", "big", "large", "new", "old", "and", "store", "space", "left", "right"}  # words that don't say which room


def room_word(name: str) -> str:
    """A room in the name of something, the way it would be written on a plan: "Stock room" for "Stock room light". "" when there's none."""
    found = ROOM_WORDS.search(name)
    if not found or found.group().casefold() in ("room", "rooms"):
        return ""
    words = " ".join(found.group().split())
    return words[0].upper() + words[1:]


def says(name: str, text: str) -> bool:
    """True when a text has this name in it, as whole words, in capitals or not."""
    return bool(name) and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE) is not None


def ident(text: str, taken: set[str]) -> str:
    """A short id made from a name, and not one that's taken: "ground-floor"."""
    plain = re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")[:60] or "room"
    free, number = plain, 2
    while free in taken:
        free, number = f"{plain}-{number}", number + 1
    taken.add(free)
    return free


def space_for(count: int) -> int:
    """How much space a room wants, from how much is in it. In big steps, so that one more plug doesn't move the walls."""
    return 1 if count <= 4 else 2 if count <= 12 else 3


class Building:
    """The plan, and everything on it."""

    def __init__(self, settings, smart: SmartThings, network, classified, mac_of, made_by, place_written):
        """The last four are functions from app/main.py: every device with its type and stage, a device's hardware address,
        who made it, and what somebody wrote about where it is."""
        self.settings, self.smart, self.network = settings, smart, network
        self.classified, self.mac_of, self.made_by, self.place_written = classified, mac_of, made_by, place_written
        self._kept: tuple[float, dict] | None = None

    @property
    def saved(self) -> dict:
        """{"floors": [...], "places": {what: {"room", "x", "y"}}}. No floors means nobody has drawn the plan."""
        return self.settings.values["building"]

    def changed(self) -> None:
        """Something was just moved or drawn: work it out afresh next time."""
        self._kept = None

    # ------------------------------------------------------------------ everything that could be on the plan
    def items(self, now: float) -> list[dict]:
        """What's watched and every smart thing, with what the pages say about each. Something that's both is there once."""
        things, by_mac = self.smart.view(now), defaultdict(list)
        for row in things:
            if row["mac"]:
                by_mac[row["mac"]].append(row)
        joined, _, facts = self.network.picture(now)
        where, out, done = self.smart.where(), [], set()
        for device, kind, area, stage, since, *_ in self.classified(now):
            if area in LEFT_OUT_AREAS or kind.type in LEFT_OUT_TYPES or device.id.endswith((":site", ":collector")):
                continue
            mac = self.mac_of(device)
            same = by_mac.get(mac, [])
            if same and same[0]["one_of"] > 1:
                continue  # an extension lead: each of its sockets is a thing of its own
            made, place = self.made_by(device, kind.type), self.network.where(device.id, joined, facts)
            item = {"key": f"at:{mac}" if mac else device.id, "keys": [device.id], "name": device.name, "type": kind.type, "icon": picture_for(kind.type, device.name), "group": GROUPS.get(area, "kit"), "stage": stage, "since": since,
                    "maker": made["maker"], "model": made["model"], "device": device.id, "address": facts.get(device.id, {}).get("address", ""), "says": device.summary if stage in PROBLEMS else "",
                    "on": None, "to": place, "written": self.place_written(device.id), "room": "", "floor": "", "told_by": "", "through": ""}
            if mac in where:
                item.update(room=where[mac][0], floor=where[mac][1], told_by="Home Assistant")
            if same:
                done.add(same[0]["id"])
                item = self._both(item, same[0])
            out.append(item)
        for row in things:
            if row["id"] not in done:
                alone = bool(row["mac"]) and row["one_of"] == 1
                place = self.network.where(f"mac:{row['mac']}", joined, facts) if row["mac"] else {}
                out.append({**row, "key": f"at:{row['mac']}" if alone else row["id"], "keys": [row["id"]], "group": GROUPS.get(TYPES[row["type"]][1], "kit"), "device": "", "to": place, "written": "", "says": "", "told_by": row["through"]})
        renamed = self.settings.values["smart"]["names"]
        for item in out:
            item["called"], item["name"] = item["name"], renamed.get(item["key"], item["name"])  # the first is the name it came with
        return sorted(out, key=lambda item: natural_key(item["name"]))

    @staticmethod
    def _both(item: dict, row: dict) -> dict:
        """A smart thing that's watched too: what's on comes from its maker, and any other problem from the watching."""
        worse = item["stage"] in PROBLEMS and item["stage"] != "down" and row["stage"] == "ok"
        kept = {k: item[k] for k in ("key", "device", "to", "written", "name", "says", "group", *(("stage", "since") if worse else ()))}
        room = {"room": row["room"], "floor": row["floor"], "told_by": row["through"]} if row["room"] else {k: item[k] for k in ("room", "floor", "told_by")}
        sort = item["type"] if item["group"] == "smart" and item["type"] != "smart" else row["type"]  # it may have been given a type of its own
        return {**item, **row, **kept, **room, "type": sort, "icon": picture_for(sort, item["name"]), "keys": [item["device"], row["id"]]}

    # ------------------------------------------------------------------ the plan
    def floors(self, items: list[dict]) -> tuple[list[dict], bool]:
        """The floors with their rooms, and whether it's a plan nobody has drawn yet, made from the names there are."""
        return (self.saved["floors"], False) if self.saved["floors"] else (self._draft(items), True)

    def _rooms_named(self, items: list[dict]) -> dict[tuple[str, str], int]:
        """Every room anybody has mentioned, as (floor, room), with how many things are in it."""
        told = {room.casefold(): (floor, room) for room, floor, _ in self.smart.rooms() if room}
        found: dict[tuple[str, str], int] = defaultdict(int)
        for item in items:
            room, floor = item["room"], item["floor"]
            if not room:
                texts = (item["name"], item["called"], item["written"])
                known = next(filter(None, (max((name for name in told if says(name, text)), key=len, default="") for text in texts)), "")
                floor, room = told[known] if known else ("", next(filter(None, map(room_word, texts)), ""))
            if room:
                floor = floor or told.get(room.casefold(), ("",))[0]
                found[(floor, next((r for f, r in found if f == floor and r.casefold() == room.casefold()), room))] += 1
        return found

    def _draft(self, items: list[dict]) -> list[dict]:
        """A plan to start from. Nothing until at least two rooms are known: one room by itself wouldn't tell anyone anything."""
        found = self._rooms_named(items)
        if len(found) < 2:
            return []
        level = {floor: high if high is not None else 50 for _, floor, high in self.smart.rooms() if floor}
        inside = min((floor for floor in level if level[floor] >= 0), key=level.get, default=GROUND)  # where rooms go that nobody has given a floor
        on: dict[str, dict[str, int]] = defaultdict(dict)
        for (floor, room), count in sorted(found.items(), key=lambda pair: natural_key(pair[0][1])):
            on[floor or (OUTSIDE if OUTDOORS.search(room) else inside)][room] = count
        order = sorted(on, key=lambda floor: (floor == OUTSIDE, level.get(floor, 0), natural_key(floor)))
        taken = set(PAGES)
        return [self._floor(floor, lay_out(list(on[floor])[:MOST_ROOMS], "oblong", {room: space_for(count) for room, count in on[floor].items()}), taken) for floor in order[:MOST_FLOORS]]

    @staticmethod
    def _floor(name: str, rooms: list[dict], taken: set[str]) -> dict:
        """A floor, with ids made from the names, so they're the same every time."""
        floor = ident(name, taken)
        return {"id": floor, "name": name, "scale": 1, "rooms": [{"id": ident(f"{floor}.{room['name']}", taken), **room} for room in rooms]}

    def rooms_not_on_it(self, items: list[dict], floors: list[dict]) -> list[str]:
        """Rooms that names mention and the plan hasn't got, for the Shape page to offer."""
        there = {room["name"].casefold() for floor in floors for room in floor["rooms"]}
        named = {room.casefold(): room for _, room in self._rooms_named(items)} | {room.casefold(): room for room, _, _ in self.smart.rooms() if room}
        return sorted((room for small, room in named.items() if small not in there), key=natural_key)[:60]

    # ------------------------------------------------------------------ who's where
    def _match(self, name: str, floor: str, rooms: list[dict]) -> dict | None:
        """The room with this name. When there's one on several floors, the one on this floor."""
        same = [room for room in rooms if room["name"].casefold() == name.casefold()]
        return next((room for room in same if room["floor"].casefold() == floor.casefold()), same[0] if len(same) == 1 or not floor else None) if same else None

    def _in_words(self, text: str, rooms: list[dict]) -> tuple[dict | None, bool]:
        """The room a text mentions, and whether that's certain: with toilets on two floors, "Toilets fan" could be either."""
        named = [room for room in rooms if says(room["name"], text)]
        if not named:
            return None, False
        longest = max(len(room["name"]) for room in named)
        best = [room for room in named if len(room["name"]) == longest]
        on_floor = [room for room in best if says(room["floor"], text)]
        return (on_floor or best)[0], len(best) == 1 or len(on_floor) == 1

    def place(self, item: dict, rooms: list[dict]) -> dict:
        """Which room something is in: {"room": its id or "", "sure", "why", "wants": a room that isn't on the plan}."""
        if item["room"]:
            has = f"{item['told_by'] if item['told_by'] == 'Home Assistant' else 'The ' + item['told_by'] + ' app'} has it in {item['room']}"
            if room := self._match(item["room"], item["floor"], rooms):
                return {"room": room["id"], "sure": True, "why": has, "wants": ""}
            return {"room": "", "sure": False, "why": f"{has}, which isn't on the plan", "wants": item["room"]}
        for text, why in ((item["name"], "Its name says {}"), (item["called"], "The name it came with says {}"), (item["written"], "Somebody wrote that it's in {}")):
            room, certain = self._in_words(text, rooms)
            if room:
                return {"room": room["id"], "sure": certain, "why": why.format(room["name"]), "wants": ""}
        port, to = item["to"].get("port", ""), item["to"].get("to", "")
        label = self.network.port_label(to, port) if port and item["to"].get("link") != "wifi" else ""
        room, _ = self._in_words(label, rooms)
        if room:
            return {"room": room["id"], "sure": False, "why": f"It's in port {port} of {item['to']['to_name']}, which is labelled {label}", "wants": ""}
        words = {word for word in re.findall(r"\w+", item["name"].casefold()) if len(word) > 2} - TOO_COMMON
        near = [room for room in rooms if words & (set(re.findall(r"\w+", room["name"].casefold())) - TOO_COMMON)]
        if len(near) == 1:
            return {"room": near[0]["id"], "sure": False, "why": f"Its name sounds like {near[0]['name']}", "wants": ""}
        return {"room": "", "sure": False, "why": "", "wants": ""}

    # ------------------------------------------------------------------ what the pages show
    def view(self, now: float | None = None) -> dict:
        """The whole of it: floors with their rooms, everything on them, and what isn't on the plan."""
        now = now or time.time()
        if self._kept is None or not 0 <= now - self._kept[0] < KEEP_FOR:
            self._kept = (now, self._work_out(now))
        return self._kept[1]

    def _work_out(self, now: float) -> dict:
        """Put everything in its room, and give it a spot there."""
        items = self.items(now)
        floors, draft = self.floors(items)
        rooms = [{**room, "floor": floor["name"], "floor_id": floor["id"]} for floor in floors for room in floor["rooms"]]
        known, places = {room["id"] for room in rooms}, self.saved["places"]
        inside, loose, off, by_access_point = defaultdict(list), [], [], {}
        for item in items:
            put = next((places[key] for key in (item["key"], *item["keys"]) if key in places), None)
            if put and (put["room"] in known or not put["room"]):
                item.update(at=put["room"], by_hand=True, why="Put here by hand" if put["room"] else "", x=put.get("x"), y=put.get("y"))
                (inside[put["room"]] if put["room"] else off).append(item)
                continue
            guess = self.place(item, rooms)
            item.update(at=guess["room"] if guess["sure"] else "", by_hand=False, why=guess["why"], guess=guess["room"], wants=guess["wants"], x=None, y=None)
            (inside[guess["room"]] if guess["sure"] else loose).append(item)
        for item in items:
            if item["type"] == "wifi" and item.get("at"):
                by_access_point[item["device"]] = item
        for item in loose:  # the weakest sign of all: it's near an access point whose room is known
            near = by_access_point.get(item["to"].get("to", "")) if item["to"].get("link") == "wifi" else None
            if near and not item["guess"] and not item["wants"]:
                item.update(guess=near["at"], why=f"It's on {near['name']}")
        maybe = defaultdict(list)
        for item in loose:
            maybe[item["guess"]].append(item)
        shown = [self._floor_view(floor, inside, maybe) for floor in floors]
        return {"floors": shown, "draft": draft and bool(floors), "things": [self._tidy(item) for item in items], "loose": [item["key"] for item in loose], "off": [item["key"] for item in off],
                "rooms_named": self.rooms_not_on_it(items, floors), "shapes": {key: label for key, (label, *_) in SHAPES.items()}, "usual": USUAL_ROOMS, "size": [WIDE, HIGH], "most": {"floors": MOST_FLOORS, "rooms": MOST_ROOMS}}

    @staticmethod
    def _floor_view(floor: dict, inside: dict[str, list[dict]], maybe: dict[str, list[dict]]) -> dict:
        """One floor: each room with how it's shown, whether a light is on in it, and a spot for everything.

        `maybe` is what might be in each room. Those get spots of their own, as if they had the room to themselves, for the page that asks.
        """
        rooms, spots, guesses = [], [], []
        for room in floor["rooms"]:
            here = inside.get(room["id"], [])
            if asked := maybe.get(room["id"]):
                how, places, more = spread(room, [{"id": item["key"]} for item in asked])
                guesses.append({"room": room["id"], "how": how, "more": more, "spots": [{**place, "room": room["id"]} for place in places]})
            how, places, more = spread(room, [{"id": item["key"], "x": item["x"], "y": item["y"], "matters": item["stage"] in PROBLEMS} for item in here])
            rooms.append({**room, "how": how, "more": more, "count": len(here), "lit": any(item["type"] == "light" and item["on"] for item in here)})
            spots += [{**place, "room": room["id"]} for place in places]
        everything = [item for room in floor["rooms"] for item in inside.get(room["id"], [])]
        return {"id": floor["id"], "name": floor["name"], "scale": floor["scale"], "rooms": rooms, "spots": spots, "guesses": guesses, "count": len(everything), "on": sum(item["on"] is True for item in everything),
                "attention": sum(item["stage"] in PROBLEMS for item in everything)}

    @staticmethod
    def _tidy(item: dict) -> dict:
        """What the page needs to know about one thing."""
        on_wifi = item["to"].get("to_name", "") if item["to"].get("link") == "wifi" else ""
        wanted = ("key", "name", "type", "icon", "group", "stage", "since", "maker", "model", "device", "address", "on", "says", "through", "at", "by_hand", "why")
        more = ("watts", "today_wh", "signal", "left_on", "bars", "one_of", "id")
        return {**{k: item[k] for k in wanted}, **{k: item[k] for k in more if item.get(k) not in (None, "", [])}, "kind": TYPES[item["type"]][0], "wifi": on_wifi,
                **({"guess": item["guess"], "wants": item["wants"]} if not item["at"] and not item["by_hand"] else {})}

    def menu(self, now: float | None = None) -> dict:
        """The numbers beside Building in the menu."""
        view = self.view(now)
        makes: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for thing in view["things"]:
            if thing["group"] == "smart":
                makes[(thing["type"], thing["maker"])].append(thing)
        there = {room["id"] for floor in view["floors"] for room in floor["rooms"]}
        return {"floors": [{"id": f["id"], "name": f["name"], "count": f["count"], "attention": f["attention"]} for f in view["floors"]], "loose": len(view["loose"]) if view["floors"] else 0, "things": len(view["things"]),
                "down": any(thing["stage"] in PROBLEMS[:-1] for thing in view["things"] if thing["at"] in there),
                "smart": [{"type": kind, "maker": maker, "count": len(things), "bad": sum(t["stage"] in PROBLEMS for t in things), "down": any(t["stage"] in PROBLEMS[:-1] for t in things), "name": things[0]["name"], "device": things[0]["device"]}
                          for (kind, maker), things in makes.items()]}

    def for_the_wall(self, key_of, now: float | None = None) -> list[dict]:
        """Every floor with something on it, for the wall screen: rooms, names, what's on and colours. Nothing else, as anybody can see it.

        `key_of(what)` makes a stand-in for something's own id, which can have an address in it.
        """
        view, floors = self.view(now), []
        things = {thing["key"]: thing for thing in view["things"]}
        for floor in view["floors"]:
            if not floor["count"]:
                continue
            number, spots = {room["id"]: str(n) for n, room in enumerate(floor["rooms"])}, []
            for spot in floor["spots"]:
                spots.append({"x": spot["x"], "y": spot["y"], "w": spot["w"], "room": number[spot["room"]]})
                if thing := things.get(spot["id"]):  # the others only say how many more there are
                    spots[-1].update({k: thing[k] for k in ("name", "icon", "stage", "on", "group")}, key=key_of(spot["id"]), long="left_on" in thing)
            floors.append({"name": floor["name"], "count": floor["count"], "on": floor["on"], "attention": floor["attention"], "spots": spots,
                           "rooms": [{"id": number[room["id"]], **{k: room[k] for k in ("name", "x", "y", "w", "h", "how", "more", "lit")}} for room in floor["rooms"]]})
        return floors

    # ------------------------------------------------------------------ changing it
    def put(self, places: list, now: float | None = None) -> list[str]:
        """Take down where things are: [{"id", "room", "x", "y"}]. No room leaves something off the plan, and "auto" gives it back to Box Beacon. Returns their names."""
        items = self.items(now or time.time())
        known, (floors, _) = {item["key"]: item for item in items}, self.floors(items)
        if not places or not all(isinstance(place, dict) and place.get("id") in known for place in places):
            raise ValueError("That isn't here any more. Open the page again.")
        rooms = {room["id"]: room for floor in floors for room in floor["rooms"]}
        new = []
        for place in places:
            if place.get("auto") or not place.get("room"):
                new.append((known[place["id"]], None if place.get("auto") else {"room": ""}))
                continue
            room = rooms.get(place["room"])
            if not room:
                raise ValueError("That room isn't on the plan any more. Choose another.")
            entry = {"room": room["id"]}
            if place.get("x") is not None:
                try:
                    x, y = float(place["x"]), float(place["y"])
                except (KeyError, TypeError, ValueError):
                    raise ValueError("That isn't a place in the room.") from None
                if not (abs(x) < 1000 and abs(y) < 1000):
                    raise ValueError("That isn't a place in the room.")
                entry.update(x=round(min(max(x, 0), room["w"]), 2), y=round(min(max(y, 0), room["h"]), 2))
            new.append((known[place["id"]], entry))
        kept = self.saved["places"]
        for item, entry in new:
            for key in (item["key"], *item["keys"]):  # it may have been kept under an older id
                kept.pop(key, None)
            if entry:
                kept[item["key"]] = entry
        while len(kept) > MOST_PLACES:
            del kept[next(iter(kept))]
        self.saved["floors"] = floors  # the first time, this is where the plan they were looking at becomes theirs, so its rooms stay put
        self.settings.save()
        self.changed()
        return [item["name"] for item, _ in new]

    def draw(self, given) -> None:
        """Save the floors as somebody drew them. ValueError says what's wrong with them."""
        if not isinstance(given, list) or not 1 <= len(given) <= MOST_FLOORS:
            raise ValueError(f"A building has from 1 to {MOST_FLOORS} floors.")
        floors, taken = [], set(PAGES)
        for floor in given:
            rooms = floor.get("rooms") if isinstance(floor, dict) else None
            if not isinstance(rooms, list) or len(rooms) > MOST_ROOMS:
                raise ValueError(f"A floor can have up to {MOST_ROOMS} rooms.")
            floors.append({"id": self._ident(floor, taken), "name": self._name(floor, "floor"), "scale": floor.get("scale") if floor.get("scale") in SCALES else 1,
                           "rooms": [{"id": self._ident(room, taken), "name": self._name(room, "room"), **tidy_room(room)} for room in rooms if isinstance(room, dict)]})
        if len({floor["name"].casefold() for floor in floors}) < len(floors):
            raise ValueError("Two floors have the same name. Give each a name of its own.")
        self.saved["floors"] = floors
        self.settings.save()
        self.changed()

    @staticmethod
    def _ident(given: dict, taken: set[str]) -> str:
        """The id something came with, if it's one of ours, or a new one."""
        one = str(given.get("id") or "")
        if IDENT.match(one) and one not in taken:
            taken.add(one)
            return one
        return ident(str(given.get("name") or ""), taken)

    @staticmethod
    def _name(given: dict, what: str) -> str:
        """The name somebody gave a room or a floor."""
        name = " ".join("".join(c if c.isprintable() else " " for c in str(given.get("name") or "")).split())
        if not 1 <= len(name) <= 40:
            raise ValueError(f"Give each {what} a name of 1 to 40 letters.")
        return name

    def add_room(self, name: str, floor_id: str = "", now: float | None = None) -> dict:
        """Put one more room on the plan, where there's most space for it. Returns it."""
        floors, _ = self.floors(self.items(now or time.time()))
        if not floors:
            raise ValueError("Draw the shape of the building first.")
        name = self._name({"name": name}, "room")
        if any(room["name"].casefold() == name.casefold() for floor in floors for room in floor["rooms"]):
            raise ValueError(f"{name} is on the plan already.")
        floor = next((f for f in floors if f["id"] == floor_id), floors[-1] if OUTDOORS.search(name) and floors[-1]["name"] == OUTSIDE else floors[0])
        if len(floor["rooms"]) >= MOST_ROOMS:
            raise ValueError(f"A floor can have up to {MOST_ROOMS} rooms.")
        taken = {f["id"] for f in floors} | {room["id"] for f in floors for room in f["rooms"]}
        room = {"id": ident(f"{floor['id']}.{name}", taken), "name": name, **_free_space(floor["rooms"])}
        floor["rooms"].append(room)
        self.saved["floors"] = floors
        self.settings.save()
        self.changed()
        return {**room, "floor": floor["id"]}

    def shape(self, shape: str, names: list, now: float | None = None) -> list[dict]:
        """Rooms with these names, laid out in one of the ready shapes. Nothing is saved."""
        if shape not in SHAPES:
            raise ValueError("Choose one of the shapes.")
        view, count = self.view(now), defaultdict(int)
        rooms = {room["id"]: room["name"] for floor in view["floors"] for room in floor["rooms"]}
        for thing in view["things"]:
            count[rooms.get(thing["at"], "")] += 1
        names = list(dict.fromkeys(self._name({"name": name}, "room") for name in names))
        return lay_out(names, shape, {name: space_for(count[name]) for name in names})

    def start_again(self) -> None:
        """Forget what was drawn and what was put where: back to the plan made from names."""
        self.saved.update(floors=[], places={})
        self.settings.save()
        self.changed()

    def rename(self, key: str, name: str) -> None:
        """Call something by another name in Box Beacon, or by its own again when that's empty."""
        names = self.settings.values["smart"]["names"]
        if not any(item["key"] == key for item in self.items(time.time())):
            raise ValueError("That isn't here any more. Open the page again.")
        if str(name or "").strip():
            names[key] = self._name({"name": name}, "thing")
        else:
            names.pop(key, None)
        self.settings.save()
        self.changed()


def _free_space(rooms: list[dict]) -> dict:
    """The biggest space of a few handy sizes that no room is on yet. When the sheet is full, a small one in the middle, to be moved."""
    for w, h in ((7, 7), (6, 5), (5, 4), (4, 3), (3, 3), (2, 2)):
        for y in range(0, int(HIGH - h) + 1):
            for x in range(0, int(WIDE - w) + 1):
                if all(x >= r["x"] + r["w"] or r["x"] >= x + w or y >= r["y"] + r["h"] or r["y"] >= y + h for r in rooms):
                    return {"x": float(x), "y": float(y), "w": float(w), "h": float(h)}
    return {"x": 10.0, "y": 6.0, "w": 4.0, "h": 4.0}
