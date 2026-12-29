"""
TP-Link's Kasa and Tapo plugs, switches and bulbs.

What it does:
    There are two sorts, and each is asked in its own way:

      * older Kasa ones answer anybody, on port 9999. The message is only
        lightly disguised: every letter is changed by the one before it;
      * Tapo ones, and Kasa ones with newer software, want proof that you have
        the owner's TP-Link email and password. Neither is ever sent. Both
        sides mix them with some random numbers, and see whether they got the
        same answer. Everything after that is scrambled with it.

    So for the second sort Box Beacon has to keep something of the sign-in, for
    as long as it's to read them. It keeps the mixture and not the password
    itself: that's enough to talk to the plugs, but nobody could sign in to a
    TP-Link account with it.

    Which sort something is, it says itself when it's asked with a short
    message on port 20002. The newest software only talks to TP-Link's own apps
    until somebody turns on "Third-Party Compatibility" in one of them.

What uses it: app/smart_things.py, and app/api_building.py for signing in.
What it needs: httpx and cryptography.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import secrets
import struct
import time

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from ..scan import tidy_mac
from .base import PATIENCE, Nearby, NeedsPerson, Reader, SmartThing, light_by_name, number, strength, tidy_name

OLD_PORT, FIND_PORT = 9999, 20002
WHO_ARE_YOU = bytes.fromhex("020000010000000000000000463cb5d3")  # the short message they all answer
LOOK_AGAIN = 3600            # seconds between asking which sort something is
OTHER_KIT = ("router", "firewall", "wifi", "switch", "camera", "recorder", "doorbell", "printer", "computer", "server", "storage")
SIGN_IN = "Sign in with your TP-Link account once, to read these."
WRONG = "It belongs to another TP-Link account, or the password has changed. Sign in again."
OLD_SOFTWARE = "Its software is an old one. Update it in the Tapo app, then it can be read."
APPS_ONLY = "It only talks to its own app. In the Tapo app, turn on Third-Party Compatibility: it's under Me, Third-Party Services."


def mix(email: str, password: str) -> dict[str, str]:
    """What's kept of a TP-Link sign-in: the two mixtures that the two generations of plug use. The password can't be got back out of them."""
    small = lambda text: hashlib.sha1(text.encode()).digest()  # noqa: E731
    older = lambda text: hashlib.md5(text.encode()).digest()  # noqa: E731
    return {"2": hashlib.sha256(small(email) + small(password)).hexdigest(), "1": hashlib.md5(older(email) + older(password)).hexdigest()}


# ------------------------------------------------------------------ the older ones
def disguise(text: str) -> bytes:
    """Change every letter by the one before it, starting from 171."""
    out, last = bytearray(), 171
    for letter in text.encode():
        last ^= letter
        out.append(last)
    return bytes(out)


def undisguise(data: bytes) -> str:
    """The other way round."""
    out, last = bytearray(), 171
    for letter in data:
        out.append(last ^ letter)
        last = letter
    return out.decode(errors="replace")


async def ask_old(address: str, what: dict, port: int = OLD_PORT) -> dict:
    """One question to an older Kasa one."""
    reader, writer = await asyncio.wait_for(asyncio.open_connection(address, port), timeout=PATIENCE)
    try:
        message = disguise(json.dumps(what))
        writer.write(struct.pack(">I", len(message)) + message)
        await writer.drain()
        size = struct.unpack(">I", await asyncio.wait_for(reader.readexactly(4), timeout=PATIENCE))[0]
        if size > 256 * 1024:
            raise ValueError("that isn't a plug")
        return json.loads(undisguise(await asyncio.wait_for(reader.readexactly(size), timeout=PATIENCE)))
    finally:
        writer.close()


# ------------------------------------------------------------------ the newer ones
class Talk:
    """A conversation with one newer plug, once both sides know the other has the sign-in."""

    def __init__(self, ours: bytes, theirs: bytes, mixture: bytes):
        """`ours` and `theirs` are the random numbers each side picked."""
        seed = ours + theirs + mixture
        first = hashlib.sha256(b"iv" + seed).digest()
        self.key, self.start = hashlib.sha256(b"lsk" + seed).digest()[:16], first[:12]
        self.seal = hashlib.sha256(b"ldk" + seed).digest()[:28]
        self.count = struct.unpack(">i", first[-4:])[0]
        self.cookie, self.until = "", time.monotonic() + 3600

    def _cipher(self) -> Cipher:
        """The lock for the message with this number: each has its own."""
        return Cipher(algorithms.AES(self.key), modes.CBC(self.start + struct.pack(">i", self.count)))

    def lock(self, text: str) -> bytes:
        """Scramble the next message, with a seal in front that shows nobody has changed it."""
        self.count += 1
        pad, lock = padding.PKCS7(128).padder(), self._cipher().encryptor()
        body = lock.update(pad.update(text.encode()) + pad.finalize()) + lock.finalize()
        return hashlib.sha256(self.seal + struct.pack(">i", self.count) + body).digest() + body

    def unlock(self, data: bytes) -> str:
        """What the answer to it says."""
        seal, body = data[:32], data[32:]
        if not secrets.compare_digest(seal, hashlib.sha256(self.seal + struct.pack(">i", self.count) + body).digest()):
            raise ValueError("the seal is broken")
        key, unpad = self._cipher().decryptor(), padding.PKCS7(128).unpadder()
        return (unpad.update(key.update(body) + key.finalize()) + unpad.finalize()).decode()


async def shake_hands(client: httpx.AsyncClient, base: str, mixture: bytes, version: int) -> Talk:
    """Prove to a newer plug that we have the sign-in, and check that it has too. NeedsPerson if they aren't the same."""
    ours = secrets.token_bytes(16)
    client.cookies.clear()  # each plug has its own, and they're sent by hand
    reply = await client.post(f"{base}/app/handshake1", content=ours)
    if 400 <= reply.status_code < 500:
        raise NeedsPerson(APPS_ONLY)
    reply.raise_for_status()
    theirs, proof = reply.content[:16], reply.content[16:]
    if len(proof) != 32:
        raise ValueError("that isn't a plug")
    if proof != hashlib.sha256(ours + theirs + mixture if version == 2 else ours + mixture).digest():
        raise NeedsPerson(WRONG)
    cookie = reply.cookies.get("TP_SESSIONID") or ""
    back = await client.post(f"{base}/app/handshake2", content=hashlib.sha256(theirs + ours + mixture if version == 2 else theirs + mixture).digest(),
                             headers={"Cookie": f"TP_SESSIONID={cookie}"} if cookie else {})
    back.raise_for_status()
    talk = Talk(ours, theirs, mixture)
    talk.cookie = cookie
    return talk


class Finder(asyncio.DatagramProtocol):
    """Asks one address what sort of thing it is, and waits for the answer."""

    def __init__(self):
        """Nothing has been said yet."""
        self.answer: asyncio.Future = asyncio.get_running_loop().create_future()

    def connection_made(self, transport) -> None:
        """Ready: ask."""
        transport.sendto(WHO_ARE_YOU)

    def datagram_received(self, data: bytes, _from) -> None:
        """It said something."""
        if not self.answer.done():
            self.answer.set_result(data)

    def error_received(self, problem: Exception) -> None:
        """Nobody listens there."""
        if not self.answer.done():
            self.answer.set_exception(problem)


async def which_sort(address: str, port: int = FIND_PORT) -> dict:
    """What a newer one says about itself without any sign-in: {"device_type", "device_model", "mac", "mgt_encrypt_schm"...}. {} when it doesn't answer."""
    transport, finder = await asyncio.get_running_loop().create_datagram_endpoint(Finder, remote_addr=(address, port))
    try:
        said = json.loads((await asyncio.wait_for(finder.answer, timeout=2))[16:])
        return said.get("result") or {}
    except (OSError, asyncio.TimeoutError, ValueError):
        return {}
    finally:
        transport.close()


class TPLinkReader(Reader):
    """Every Kasa and Tapo plug, switch and bulb on the network."""

    key, name, makers, looks_like = "tplink", "Tapo and Kasa", ("TP-Link", "Tapo", "Kasa"), re.compile(r"\b(tapo|kasa|hs1\d\d|kp1\d\d|p1[01]\d|kl\d{3}|l5[0-9]{2})\b", re.IGNORECASE)

    def __init__(self, saved=dict, transport=None, old=ask_old, sort=which_sort):
        """`saved()` gives the two mixtures from mix(), or {}. Tests bring their own `old` and `sort`."""
        super().__init__(saved, transport)
        self.ask_old, self.which_sort = old, sort
        self.sorts: dict[str, tuple[float, dict | None]] = {}  # address -> (when, what it said about itself, or None for an older one)
        self.not_ours: dict[str, float] = {}   # address -> when it turned out to be something else of TP-Link's
        self.talks: dict[str, Talk] = {}
        self.older = 0                         # how many of them don't need the sign-in
        self.uuid = secrets.token_hex(16)      # every app that asks gives itself a number

    def wants(self, one: Nearby) -> bool:
        """Anything of TP-Link's that could be a plug. They make routers, access points and cameras too, but one nobody has named only looks like a switch."""
        maybe = one.type not in OTHER_KIT or (one.type == "switch" and not one.device)
        return super().wants(one) and maybe and time.time() - self.not_ours.get(one.address, 0) > LOOK_AGAIN

    async def read(self, nearby: list[Nearby]) -> list[SmartThing]:
        """Ask all of them, and leave out what isn't one."""
        things = await super().read(nearby)
        self.found = [one for one in self.found if one.address not in self.not_ours]
        self.older = sum(self.sorts.get(one.address, (0, {}))[1] is None for one in self.found)
        self.problem = SIGN_IN if self.locked and not self.saved().get("2") else ""
        return things

    async def ask(self, one: Nearby) -> list[SmartThing]:
        """What one of them says about itself, or about each of its sockets."""
        at, sort = self.sorts.get(one.address, (0.0, {}))
        if time.time() - at > LOOK_AGAIN:
            sort = await self.which_sort(one.address)
            if not sort:
                try:
                    things = self._older(one, await self.ask_old(one.address, {"system": {"get_sysinfo": {}}, "emeter": {"get_realtime": {}}}))
                except (OSError, asyncio.TimeoutError, ValueError, KeyError, asyncio.IncompleteReadError):
                    self.not_ours[one.address] = time.time()
                    raise
                self.sorts[one.address] = (time.time(), None)
                return things
            self.sorts[one.address] = (time.time(), sort)
        if sort is None:
            return self._older(one, await self.ask_old(one.address, {"system": {"get_sysinfo": {}}, "emeter": {"get_realtime": {}}}))
        return await self._newer(one, sort)

    # ------------------------------------------------------------------ the older ones
    @staticmethod
    def _older(one: Nearby, said: dict) -> list[SmartThing]:
        """An older Kasa one's own words, as things."""
        info, meter = said["system"]["get_sysinfo"], (said.get("emeter") or {}).get("get_realtime") or {}
        mac = one.mac or tidy_mac(info.get("mac") or info.get("mic_mac"))
        name, model = tidy_name(info.get("alias"), one.name), tidy_name(info.get("model"))
        watts = number(meter.get("power")) if "power" in meter else (number(meter.get("power_mw")) or 0) / 1000 if "power_mw" in meter else None
        total = number(meter.get("total_wh")) if "total_wh" in meter else (number(meter.get("total")) or 0) * 1000 if "total" in meter else None
        is_light = "light_state" in info
        parts = info.get("children") or [{"alias": name, "state": (info.get("light_state") or {}).get("on_off") if is_light else info.get("relay_state"), "on_time": info.get("on_time")}]
        things = []
        for place, part in enumerate(parts):
            called = tidy_name(part.get("alias"), name if len(parts) == 1 else f"{name} {place + 1}")
            on = bool(part["state"]) if part.get("state") is not None else None
            ran = number(part.get("on_time"))
            usually = "light" if is_light else "plug" if re.match(r"(HS1|HS3|KP[1-3]|EP)", model) else light_by_name(called, "smartswitch")
            things.append(SmartThing(id=f"tplink:{mac or one.address}:{place}", name=called, type=usually, maker="TP-Link", model=model, on=on, mac=mac, address=one.address,
                                     watts=watts if len(parts) == 1 else None, total_wh=total if len(parts) == 1 else None, since=time.time() - ran if on and ran and ran > 0 else None,
                                     signal=strength(info.get("rssi")), one_of=len(parts)))
        return things

    # ------------------------------------------------------------------ the newer ones
    async def _newer(self, one: Nearby, sort: dict) -> list[SmartThing]:
        """A Tapo one, or a Kasa one with newer software."""
        locks, kind = sort.get("mgt_encrypt_schm") or {}, str(sort.get("device_type"))
        if not re.search("PLUG|SWITCH|BULB", kind):  # a hub, a camera or a vacuum
            self.not_ours[one.address] = time.time()
            raise ValueError("not a plug or a bulb")
        if locks.get("encrypt_type") != "KLAP":
            raise NeedsPerson(OLD_SOFTWARE if locks.get("encrypt_type") == "AES" else APPS_ONLY)
        if not self.saved().get("2"):
            raise NeedsPerson(SIGN_IN)
        base = f"{'https' if locks.get('is_support_https') else 'http'}://{one.address}:{int(locks.get('http_port') or 80)}"
        version = 2 if int(locks.get("lv") or 1) >= 2 else 1
        if kind.startswith("IOT."):  # it speaks the new way, but still says the same things as the older ones
            return self._older(one, await self._question(base, version, {"system": {"get_sysinfo": {}}, "emeter": {"get_realtime": {}}}))
        info = self._result(await self._question(base, version, self._method("get_device_info")))
        mac = one.mac or tidy_mac(info.get("mac") or sort.get("mac"))
        called = tidy_name(base64.b64decode(str(info.get("nickname") or "")).decode(errors="ignore"), one.name)
        used = {}
        if "PLUG" in kind:
            try:
                used = self._result(await self._question(base, version, self._method("get_energy_usage")))
            except (httpx.HTTPError, ValueError):  # only some of them can measure it
                pass
        on, ran = info.get("device_on"), number(info.get("on_time"))
        power = number(used.get("current_power"))
        return [SmartThing(id=f"tplink:{mac or one.address}:0", name=called, type="light" if "BULB" in kind else "plug" if "PLUG" in kind else light_by_name(called, "smartswitch"), maker="Tapo" if "TAPO" in kind else "TP-Link",
                           model=tidy_name(info.get("model") or sort.get("device_model")), on=on if isinstance(on, bool) else None, mac=mac, address=one.address,
                           watts=power / 1000 if power is not None else None, today_wh=number(used.get("today_energy")), since=time.time() - ran if on and ran else None, signal=strength(info.get("rssi")))]

    def _method(self, name: str) -> dict:
        """A question the way the Tapo app puts it."""
        return {"method": name, "request_time_milis": round(time.time() * 1000), "terminal_uuid": self.uuid}

    @staticmethod
    def _result(said: dict) -> dict:
        """The answer inside an answer, if it is one."""
        if said.get("error_code"):
            raise ValueError(f"it said no, with the number {said['error_code']}")
        return said.get("result") or {}

    async def _question(self, base: str, version: int, what: dict) -> dict:
        """One question to a newer one, shaking hands first if that hasn't been done lately."""
        for again in (False, True):
            talk = self.talks.get(base)
            if again or not talk or time.monotonic() > talk.until:
                talk = self.talks[base] = await shake_hands(self.client, base, bytes.fromhex(self.saved()[str(version)]), version)
            message = talk.lock(json.dumps(what))
            reply = await self.client.post(f"{base}/app/request", params={"seq": talk.count}, content=message, headers={"Cookie": f"TP_SESSIONID={talk.cookie}"} if talk.cookie else {})
            if reply.status_code == 200:
                return json.loads(talk.unlock(reply.content))
            self.talks.pop(base, None)  # it has forgotten us, perhaps because it was restarted
        raise ValueError(f"it answered with {reply.status_code}")
