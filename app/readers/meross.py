"""
Meross plugs, switches and lights.

What it does:
    A Meross plug answers questions on the network itself, but only from
    someone who signs them with the owner's key. The key, and the names the
    owner gave everything, are in their Meross account. So there are two parts:

      1. Once, sign_in() takes the owner's email and password to Meross, and
         comes back with the key and the names. Then it signs out again, and
         the password isn't kept anywhere.
      2. From then on the plugs are asked directly, and Meross isn't involved.

    Newer plugs also want the whole message scrambled, with a password made
    from the key and the plug's own number. Which kind a plug is shows by which
    of the two it answers.

    Meross has never said how any of this works. People have worked it out by
    watching, so a change of theirs could stop it: then the plugs are still
    watched like anything else on the network, only without their names.

What uses it: app/smart_things.py, and app/api_building.py for signing in.
What it needs: httpx and cryptography.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timezone

import httpx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from ..scan import tidy_mac
from .base import Nearby, NeedsPerson, Reader, SmartThing, light_by_name, number, strength, tidy_name

ACCOUNT = "https://iotx-eu.meross.com"   # it says so if somebody's account is kept somewhere else
MAY_MOVE_TO = re.compile(r"^https://[a-z0-9-]+(\.[a-z0-9-]+)*\.meross\.com$")  # and it can only be to another of theirs
SEAL = "23x17ahWarFH6w29"                # the same in every copy of the Meross app: it seals a message, and isn't a secret
MOVED, WRONG_CODE, WANTS_CODE = 1030, 1032, 1033
WHY = {1001: "The password is missing.", 1002: "Meross doesn't know that email address.", 1003: "Meross says this account has been closed.", 1004: "That's not the right email or password.",
       1005: "That isn't an email address.", 1006: "That's not the right password.", 1008: "Meross doesn't know that email address.", 1028: "Meross says that's too many tries. Wait an hour, then try again.",
       1035: "Meross has locked the account for a while. Try again later.", 1042: "Meross says that's too many tries. Wait an hour, then try again.",
       1301: "Meross says too many apps are signed in to this account. Sign out of one first.", WRONG_CODE: "That's not the right code. Wait for a new one and try again."}
SLOW_FACTS_EVERY = 300                   # seconds between asking what it has used today and how good its Wi-Fi is
NO_KEY = "Sign in to your Meross account once, to get their names and their key."


class WantsCode(NeedsPerson):
    """The account has two-step sign-in: Meross wants the code as well."""


# ------------------------------------------------------------------ the account, once
async def _ask_account(client: httpx.AsyncClient, where: str, path: str, what: dict, token: str = "") -> tuple[int, dict | list]:
    """One question to Meross itself. Returns (what went wrong or 0, the answer)."""
    now, once = int(time.time() * 1000), secrets.token_hex(16)
    packed = base64.b64encode(json.dumps(what).encode()).decode()
    seal = hashlib.md5(f"{SEAL}{now}{once}{packed}".encode()).hexdigest()
    reply = await client.post(where + path, json={"timestamp": now, "nonce": once, "params": packed, "sign": seal}, headers={"Authorization": f"Basic {token}"} if token else {})
    reply.raise_for_status()
    said = reply.json()
    return int(said.get("apiStatus") or 0), said.get("data") or {}


async def sign_in(email: str, password: str, code: str = "", transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """Go to the owner's Meross account and come back with {"key", "things": {hardware address: {"uuid", "name", "model", "parts"}}}.

    Raises NeedsPerson with something the owner can put right, or WantsCode when the account has two-step sign-in.
    """
    ask = {"email": email, "password": hashlib.md5(password.encode()).hexdigest(), "accountCountryCode": "eu", "encryption": 1, "agree": 0, **({"mfaCode": code} if code else {})}
    async with httpx.AsyncClient(timeout=20, transport=transport) as client:
        where = ACCOUNT
        try:
            wrong, account = await _ask_account(client, where, "/v1/Auth/signIn", ask)
            if wrong == MOVED and MAY_MOVE_TO.match(str(account.get("domain"))):  # the password only ever goes to Meross
                where = account["domain"]
                wrong, account = await _ask_account(client, where, "/v1/Auth/signIn", ask)
            if wrong == WANTS_CODE:
                raise WantsCode("This account has two-step sign-in. Type the code from your authenticator app as well.")
            if wrong or not account.get("key"):
                raise NeedsPerson(WHY.get(wrong, f"Meross said no, with the number {wrong}." if wrong else "Meross didn't send the key."))
            where = account["domain"] if MAY_MOVE_TO.match(str(account.get("domain"))) else where
            try:
                wrong, listed = await _ask_account(client, where, "/v1/Device/devList", {}, account.get("token", ""))
            finally:
                await _ask_account(client, where, "/v1/Profile/Logout", {}, account.get("token", ""))  # leave nothing open behind us
        except httpx.HTTPError:
            raise NeedsPerson("Couldn't reach Meross. Check the computer Box Beacon runs on can get to the internet, then try again.") from None
        except (AttributeError, TypeError, ValueError):  # not the shape of their answers. A company's web filter sends a page of its own, for one
            raise NeedsPerson("What came back wasn't from Meross. Something on your network may be blocking it, or they're having trouble.") from None
    if wrong:
        raise NeedsPerson(WHY.get(wrong, f"Meross said no, with the number {wrong}."))
    things = {}
    for item in [one for one in listed if isinstance(one, dict)] if isinstance(listed, list) else []:
        uuid = str(item.get("uuid") or "")
        if mac := tidy_mac(uuid[-12:]):  # the end of its number is its hardware address
            things[mac] = {"uuid": uuid, "name": tidy_name(item.get("devName")), "model": tidy_name(item.get("deviceType")),
                           "parts": [tidy_name(part.get("devName")) if isinstance(part, dict) else "" for part in item.get("channels") or []]}
    return {"key": str(account["key"]), "things": things}


# ------------------------------------------------------------------ the plugs, from then on
class MerossReader(Reader):
    """Every Meross thing on the network, once there's a key."""

    key, name, makers, looks_like = "meross", "Meross", ("Meross",), re.compile(r"\bmeross|\bms[slg]\d{3}", re.IGNORECASE)

    def __init__(self, saved=dict, transport=None):
        """`saved()` gives {"key", "things"} from sign_in(), or {}."""
        super().__init__(saved, transport)
        self.scrambled: dict[str, bool] = {}   # hardware address -> whether it wants its messages scrambled
        self.can: dict[str, set[str]] = {}     # hardware address -> what it can be asked
        self.slow: dict[str, tuple[float, float | None, str]] = {}  # hardware address -> (when, what it has used today, how good its Wi-Fi is)

    async def ask_all(self, ones: list[Nearby]) -> list[SmartThing]:
        """Without the key there's no point in asking."""
        if not self.saved().get("key"):
            self.problem = NO_KEY if ones else ""
            return []
        return await super().ask_all(ones)

    async def _send(self, address: str, what: str, payload: dict, scramble: bytes | None) -> dict:
        """Put one question to a plug, signed with the key, and return what it says."""
        ident, now, key = secrets.token_hex(16), int(time.time()), self.saved()["key"]
        message = json.dumps({"header": {"messageId": ident, "namespace": what, "method": "GET", "payloadVersion": 1, "from": "", "timestamp": now, "timestampMs": 0,
                                         "sign": hashlib.md5(f"{ident}{key}{now}".encode()).hexdigest()}, "payload": payload})
        if scramble:
            body, kind = _lock(message, scramble), "application/octet-stream"
        else:
            body, kind = message, "application/json"
        reply = await self.client.post(f"http://{address}/config", content=body, headers={"Content-Type": kind})
        reply.raise_for_status()
        said = json.loads(_unlock(reply.text, scramble) if scramble else reply.text)
        if said["header"]["method"] == "ERROR":
            if (said["payload"].get("error") or {}).get("code") == 5001:
                raise NeedsPerson("It belongs to another Meross account, or the key has changed. Sign in again.")
            raise ValueError("it wouldn't say")
        return said["payload"]

    async def _question(self, one: Nearby, mac: str, what: str, payload: dict) -> dict:
        """The same, the way this plug likes it: plain or scrambled. The first time, both are tried."""
        known, key = self.saved().get("things", {}).get(mac, {}), self.saved()["key"]
        scrambler = _scrambler(known["uuid"], key, mac) if known.get("uuid") else None
        ways = [self.scrambled[mac]] if mac in self.scrambled else [False, True] if scrambler else [False]
        for scrambled in ways:
            try:
                said = await self._send(one.address, what, payload, scrambler if scrambled else None)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                raise  # it's off, or gone: the other way won't do any better
            except (httpx.HTTPError, ValueError, KeyError, TypeError):  # one that wants it scrambled hangs up on anything else
                if scrambled != ways[-1]:
                    continue
                self.scrambled.pop(mac, None)  # an update may have changed its mind, so next time both are tried
                raise
            self.scrambled[mac] = scrambled
            return said
        raise ValueError("it wouldn't say")

    async def ask(self, one: Nearby) -> list[SmartThing]:
        """What one plug says about itself, or about each of its sockets."""
        everything = (await self._question(one, one.mac, "Appliance.System.All", {"all": {}}))["all"]
        hardware, digest = everything["system"]["hardware"], everything.get("digest") or {}
        mac = one.mac or tidy_mac(hardware.get("macAddress"))
        known = self.saved().get("things", {}).get(mac, {})
        model = tidy_name(hardware.get("type") or known.get("model"))
        switches = [s for s in digest.get("togglex") or [] if isinstance(s, dict)]
        if not switches and (older := (everything.get("control") or {}).get("toggle")):  # how the first ones said it
            switches = [{"channel": 0, **older}]
        if not switches and (warm := (digest.get("thermostat") or {}).get("mode")):  # on is when it's heating, not when it's only waiting to
            switches = [{"channel": mode.get("channel"), "onoff": mode.get("onoff") and mode.get("state")} for mode in warm]
        if len(switches) > 1:
            switches = [s for s in switches if s.get("channel")]  # 0 is all the sockets at once
        if mac not in self.can:
            self.can[mac] = set((await self._question(one, mac, "Appliance.System.Ability", {"ability": {}})).get("ability") or {})
        today, signal = await self._slower(one, mac)
        watts = await self._watts(one, mac) if len(switches) == 1 else None
        name, parts = known.get("name") or one.name, known.get("parts") or []
        is_light, things = "light" in digest or model.startswith("msl"), []
        for s in switches or [{"channel": 0}]:
            part = s.get("channel") or 0
            called = (parts[part] if part < len(parts) else "") or (name if len(switches) <= 1 else f"{name} {part}")
            usually = "light" if is_light else "smartswitch" if model.startswith("mss5") else "plug" if model.startswith("mss") else "heating" if model.startswith("mts") else "smart"
            things.append(SmartThing(id=f"meross:{mac or one.address}:{part}", name=called, type=light_by_name(called, usually) if usually == "smartswitch" else usually, maker="Meross", model=model,
                                     on=bool(s["onoff"]) if "onoff" in s else None, mac=mac, address=one.address, watts=watts, today_wh=today if len(switches) == 1 else None,
                                     since=number(s.get("lmTime")) or None, signal=signal, one_of=max(1, len(switches))))
        return things

    async def _watts(self, one: Nearby, mac: str) -> float | None:
        """What it's using now, for one that can measure it. It counts in thousandths of a watt."""
        if "Appliance.Control.Electricity" not in self.can.get(mac, ()):
            return None
        try:
            power = number((await self._question(one, mac, "Appliance.Control.Electricity", {"electricity": {"channel": 0}}))["electricity"].get("power"))
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return None
        return power / 1000 if power is not None else None

    async def _slower(self, one: Nearby, mac: str) -> tuple[float | None, str]:
        """What it has used today and how good its Wi-Fi is, asked now and then. Neither matters enough to miss the rest for."""
        at, today, signal = self.slow.get(mac, (0.0, None, ""))
        if time.time() - at < SLOW_FACTS_EVERY:
            return today, signal
        can = self.can.get(mac, set())
        try:
            if "Appliance.Control.ConsumptionX" in can:
                days = (await self._question(one, mac, "Appliance.Control.ConsumptionX", {"consumptionx": []})).get("consumptionx") or []
                date = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
                today = next((number(day.get("value")) for day in days if day.get("date") == date), 0.0)
            if "Appliance.System.Runtime" in can:
                signal = strength(percent=((await self._question(one, mac, "Appliance.System.Runtime", {"runtime": {}})).get("runtime") or {}).get("signal"))
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, NeedsPerson):
            pass
        self.slow[mac] = (time.time(), today, signal)
        return today, signal


# ------------------------------------------------------------------ scrambling, for the newer ones
def _scrambler(uuid: str, key: str, mac: str) -> bytes:
    """The password a plug scrambles its messages with: made from parts of its number, the key and its hardware address."""
    return hashlib.md5(f"{uuid[3:22]}{key[1:9]}{mac}{key[10:28]}".encode()).hexdigest().encode()


def _lock(text: str, password: bytes) -> str:
    """Scramble a message the way the plugs do."""
    plain = text.encode()
    plain += bytes(16 - len(plain) % 16)
    lock = Cipher(algorithms.AES(password), modes.CBC(b"0" * 16)).encryptor()
    return base64.b64encode(lock.update(plain) + lock.finalize()).decode()


def _unlock(text: str, password: bytes) -> str:
    """The message in something that was scrambled."""
    key = Cipher(algorithms.AES(password), modes.CBC(b"0" * 16)).decryptor()
    return (key.update(base64.b64decode(text)) + key.finalize()).decode().rstrip("\0")
