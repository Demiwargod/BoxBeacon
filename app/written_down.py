"""
What people have written down about the office, and what to do when it breaks.

What it does:
    Keeps what Box Beacon can't work out for itself: where each device is and
    what to know about it, who to call, the internet provider's number, and
    where the passwords are kept. Never a password: the pages these go on are
    made to be printed.

    From that and the Map it writes "If it breaks and I'm not here": what to
    try, in order, from the internet inwards, with the real names of the things
    to look at. Nobody has to write those steps, and they change by themselves
    when the network does.

What uses it: app/api_office.py, the device pages, and the handover pack.
What it needs: app/settings.py, where it's all saved.
"""

from __future__ import annotations

import re

MOST_PEOPLE = 8
MOST_DEVICES = 1000
PHONE = re.compile(r"^\+?[\d][\d ()./-]{2,24}$")
LOSE_FILES = ("storage", "server", "recorder")


def words(value, most: int, what: str, lines: bool = False) -> str:
    """Some text someone typed, tidied. ValueError if it's too long. `lines` keeps the line breaks."""
    text = str(value or "").replace("\r", "")
    text = "\n".join(" ".join(line.split()) for line in text.split("\n")).strip() if lines else " ".join(text.split())
    if len(text) > most:
        raise ValueError(f"{what} can be up to {most} characters. This is {len(text)}.")
    return "".join(c for c in text if c.isprintable() or c == "\n")


def phone(value) -> str:
    """A phone number as someone would write it, or ValueError."""
    number = " ".join(str(value or "").split())
    if number and not PHONE.match(number):
        raise ValueError(f"{number[:30]} doesn't look like a phone number. Use digits and spaces, e.g. 020 7946 0000.")
    return number


class WrittenDown:
    """All of it, in settings.values["written"]."""

    def __init__(self, settings):
        """The saved settings."""
        self.settings = settings

    @property
    def all(self) -> dict:
        """{"devices": {id: {"place", "note"}}, "people": [{"name", "phone", "about"}], "provider_phone", "first", "wall", "passwords", "handover"}."""
        return self.settings.values["written"]

    def about(self, device_id: str) -> dict:
        """Where a device is, and what to know about it."""
        return self.all["devices"].get(device_id) or {"place": "", "note": ""}

    def set_about(self, device_id: str, place, note) -> dict:
        """Write it down, or clear it when both are empty."""
        entry = {"place": words(place, 80, "Where it is"), "note": words(note, 500, "What to know", lines=True)}
        devices = self.all["devices"]
        if not any(entry.values()):
            devices.pop(device_id, None)
        elif device_id not in devices and len(devices) >= MOST_DEVICES:
            raise ValueError(f"That's {MOST_DEVICES} devices with notes, which is as many as fit.")
        else:
            devices[device_id] = entry
        self.settings.save()
        return entry

    def set_away(self, given: dict) -> None:
        """Who to call, the internet provider's number, what to say first, and whether the wall screen's address goes on the page."""
        people = [{"name": words(p.get("name"), 40, "A name"), "phone": phone(p.get("phone")), "about": words(p.get("about"), 80, "What they do")}
                  for p in (given["people"] if isinstance(given.get("people"), list) else []) if isinstance(p, dict) and any(str(p.get(k) or "").strip() for k in ("name", "phone", "about"))]
        if len(people) > MOST_PEOPLE:
            raise ValueError(f"Up to {MOST_PEOPLE} people fit on the page.")
        if any(not p["name"] or not p["phone"] for p in people):
            raise ValueError("Give each person a name and a phone number.")
        self.all.update(people=people, provider_phone=phone(given.get("provider_phone")), first=words(given.get("first"), 400, "What to read first", lines=True), wall=given.get("wall") is True)
        self.settings.save()

    def set_handover(self, given: dict) -> None:
        """What the next person should know, and where the passwords are."""
        self.all.update(passwords=words(given.get("passwords"), 300, "Where the passwords are", lines=True), handover=words(given.get("handover"), 3000, "What to know", lines=True))
        self.settings.save()

    def forget(self, device_id: str) -> None:
        """A device has been removed."""
        if self.all["devices"].pop(device_id, None):
            self.settings.save()

    # ------------------------------------------------------------------ if it breaks and I'm not here
    def steps(self, devices: list[tuple[str, str, str]], main_switch: str, provider: str) -> list[dict]:
        """What to try, in order: [{"do", "how", "things": [{"name", "place"}]}]. `devices` is (id, name, type) for each."""
        named = lambda *types, most=6: [{"name": name, "place": self.about(one)["place"]} for one, name, kind in devices if kind in types][:most]  # noqa: E731
        guards, middle = named("firewall", "router"), [{"name": name, "place": self.about(one)["place"]} for one, name, _ in devices if one == main_switch]
        steps = [{"do": "Is it one thing, or everything?", "how": "If it's one computer, phone or printer, turn it off and on again. If that puts it right, you're done.", "things": []},
                 {"do": "Look for lights", "how": "No lights means no power. Check the plug, the extension lead and the fuse box.", "things": [*named("ups", most=2), *guards, *middle]},
                 {"do": "Restart the router", "how": "Pull its power lead out, count to 30, and put it back. Give it five minutes.", "things": guards or [{"name": f"The box from {provider or 'your internet provider'}", "place": ""}]}]
        if middle:
            steps.append({"do": "Restart the main switch", "how": "The same again. Everything loses the network for a few minutes, then comes back by itself.", "things": middle})
        if wifi := named("wifi", most=8):
            steps.append({"do": "Only the Wi-Fi is down?", "how": "Unplug the cable from the nearest one, count to 30, and plug it back in.", "things": wifi})
        number = self.all["provider_phone"]
        steps.append({"do": "Still no internet?", "how": f"Call {provider or 'the internet provider'}{f' on {number}' if number else ''}. Tell them the router has been restarted.", "things": []})
        return steps

    def careful(self, devices: list[tuple[str, str, str]]) -> list[dict]:
        """What nobody should pull the plug on."""
        return [{"name": name, "place": self.about(one)["place"]} for one, name, kind in devices if kind in LOSE_FILES][:12]
