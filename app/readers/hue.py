"""
Philips Hue lights and plugs, through the Hue Bridge.

What it does:
    Hue lights aren't on the network themselves: the bridge is, and it knows
    all of them, with the names and rooms from the Hue app. It gives a key to
    anyone who asks within half a minute of its round button being pressed,
    which proves they're in the same room as it. pair() asks for that key. With
    it, the bridge says what every light is called, where it is, whether it's
    on, and whether it can still be reached: one that's switched off at the
    wall can't.

What uses it: app/smart_things.py, and app/api_building.py for the button.
What it needs: httpx.
"""

from __future__ import annotations

import re

import httpx

from .base import Nearby, NeedsPerson, Reader, SmartThing, tidy_name

NOT_PRESSED = 101
PRESS = "Press the round button on the Hue Bridge."
LISTS = ("light", "device", "room", "zigbee_connectivity")


async def pair(client: httpx.AsyncClient, address: str) -> str:
    """Ask the bridge at an address for a key. Raises NeedsPerson until its button has been pressed."""
    try:
        reply = await client.post(f"https://{address}/api", json={"devicetype": "box_beacon#office", "generateclientkey": True})
        first = reply.json()[0]
        key, wrong = (first.get("success") or {}).get("username"), first.get("error") or {}
        not_pressed, reason = wrong.get("type") == NOT_PRESSED, wrong.get("description")
    except httpx.HTTPError:
        raise NeedsPerson(f"The bridge at {address} didn't answer. Check it's switched on, and plugged into your network.") from None
    except (AttributeError, LookupError, TypeError, ValueError):  # not the shape of a bridge's answer
        raise NeedsPerson(f"What's at {address} answered, but not the way a Hue Bridge does. Turn the bridge off and on again, and give it a minute.") from None
    if key:
        return str(key)
    raise NeedsPerson(PRESS if not_pressed else f"The bridge at {address} said no: {tidy_name(reason, 'it gave no reason')}.")


class HueReader(Reader):
    """Everything behind each Hue Bridge on the network."""

    key, name, makers, looks_like = "hue", "Philips Hue", ("Philips Hue",), re.compile(r"\bhue\b|philips-hue", re.IGNORECASE)

    def wants(self, one: Nearby) -> bool:
        """A bridge. Anything else with Hue in its name is behind one."""
        return super().wants(one) and one.type in ("hub", "smart", "light", "other", "")

    async def ask(self, one: Nearby) -> list[SmartThing]:
        """Everything one bridge knows."""
        key = (self.saved().get("bridges") or {}).get(one.mac or one.address)
        if not key:
            about = (await self.client.get(f"https://{one.address}/api/0/config")).json()
            if not about.get("bridgeid"):  # it has the maker's name, but it isn't a bridge
                raise ValueError("not a bridge")
            raise NeedsPerson(PRESS)
        lights, devices, rooms, links = [await self._list(one.address, key, what) for what in LISTS]
        about = {d["id"]: d for d in devices}
        room_of = {child["rid"]: tidy_name(room["metadata"].get("name")) for room in rooms for child in room.get("children") or []}
        gone = {link["owner"]["rid"] for link in links if link.get("status") not in ("connected", None)}
        count: dict[str, int] = {}
        for light in lights:
            count[light["owner"]["rid"]] = count.get(light["owner"]["rid"], 0) + 1
        things = []
        for light in lights:
            owner = light["owner"]["rid"]
            device, says = about.get(owner, {}), light.get("metadata") or {}
            made = device.get("product_data") or {}
            is_plug = says.get("archetype") == "plug" or (device.get("metadata") or {}).get("archetype") == "plug"
            name = tidy_name((device.get("metadata") or {}).get("name") if count[owner] == 1 else says.get("name")) or tidy_name(says.get("name"), "Hue light")
            on = (light.get("on") or {}).get("on")
            things.append(SmartThing(id=f"hue:{light['id']}", name=name, type="plug" if is_plug else "light", maker="Philips Hue", model=tidy_name(made.get("product_name") or made.get("model_id")),
                                     on=on if isinstance(on, bool) and owner not in gone else None, answering=owner not in gone, room=room_of.get(owner, ""), one_of=count[owner]))
        return things

    async def _list(self, address: str, key: str, what: str) -> list[dict]:
        """One of the bridge's lists."""
        reply = await self.client.get(f"https://{address}/clip/v2/resource/{what}", headers={"hue-application-key": key})
        if reply.status_code in (401, 403):
            raise NeedsPerson("The bridge has forgotten Box Beacon. Press its round button, then connect it again.")
        reply.raise_for_status()
        return reply.json().get("data") or []
