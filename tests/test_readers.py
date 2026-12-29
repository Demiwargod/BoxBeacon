"""
Tests for the readers of smart things (app/readers).

Each make has a pretend device here that answers the way the real ones do, and
refuses what the real ones refuse: a message that isn't signed with the right
key, or a sign-in that's somebody else's. They also refuse anything that isn't
a question, so a reader that tried to switch something would fail its tests.
"""

import asyncio
import base64
import hashlib
import json
import re
import secrets
import struct
import time
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from app.readers import READERS, HueReader, MerossReader, Nearby, ShellyReader, TPLinkReader
from app.readers import base, hue, meross, tplink
from app.readers.base import NeedsPerson, light_by_name, number, strength, tidy_name

NOW = time.time()


def near(address: str, name: str = "", maker: str = "", mac: str = "", type_: str = "plug") -> Nearby:
    """Something on the network."""
    return Nearby(address, mac, name or address, maker, type_)


def read(reader, *nearby, times: int = 1) -> list:
    """What a reader makes of these things, by name."""
    async def go():
        """The same event loop for every try, as a connection belongs to one."""
        for _ in range(times):
            things = await reader.read(list(nearby))
        await reader.close()
        return things
    return sorted(asyncio.run(go()), key=lambda thing: thing.name)


# ------------------------------------------------------------------ what they share
def test_names_numbers_and_signals_are_tidied():
    """Names come from people and from plugs anywhere in the world, so nothing in them can upset a page."""
    assert tidy_name("  Fan \n heater\x00 ") == "Fan heater" and tidy_name(None, "Plug") == "Plug" and len(tidy_name("x" * 500)) == 60
    assert number("12.5") == 12.5 and [number(odd) for odd in ("", None, "nan", float("inf"), {}, "12 W")] == [None] * 6
    assert [strength(dbm=v) for v in (-50, -70, -85, 0, None)] == ["Good", "Fair", "Weak", "", ""] and [strength(percent=v) for v in (100, 45, 10)] == ["Good", "Fair", "Weak"]
    assert light_by_name("Hall lights", "smartswitch") == "light" and light_by_name("Extractor", "smartswitch") == "smartswitch"


def test_one_that_fails_does_not_stop_the_others():
    """A plug that's off, one that talks nonsense and one that wants somebody: the rest are still read."""
    class Pretend(base.Reader):
        """A reader whose things go wrong in every way there is."""
        key, name, makers = "pretend", "Pretend", ("Acme",)

        async def ask(self, one):
            """Do what the thing's name says."""
            if one.name == "wants":
                raise NeedsPerson("Press the button.")
            if one.name != "fine":
                raise {"off": httpx.ConnectError("off"), "odd": KeyError("odd")}[one.name]
            return [base.SmartThing(one.address, one.name, "plug")]

    reader = Pretend()
    things = read(reader, near("10.0.0.1", "off", "Acme"), near("10.0.0.2", "odd", "Acme"), near("10.0.0.3", "wants", "Acme"), near("10.0.0.4", "fine", "Acme"), near("10.0.0.5", "fine", "Somebody else"))
    assert [thing.id for thing in things] == ["10.0.0.4"] and reader.locked == {"10.0.0.3": "Press the button."}
    assert reader.view() == {"key": "pretend", "name": "Pretend", "found": 4, "locked": 1, "problem": ""}


def test_nothing_in_the_readers_could_switch_anything():
    """They only look. None of the words that make a plug, a light or Home Assistant do something is in them."""
    code = "\n".join(path.read_text(encoding="utf-8") for path in (Path(base.__file__).parent).glob("*.py"))
    for word in ("call_service", "turn_on", "turn_off", "Switch.Set", "Light.Set", "turn=", "set_relay_state", "set_device_info", "transition_light_state", '"SET"', "PUSH", "Unbind", "client.put", "client.delete", "client.patch", "reboot"):
        assert word not in code, word


# ------------------------------------------------------------------ Shelly
SHELLYS = {
    # A newer plug, a newer box with four relays, an older plug, an older relay with nothing measured, one with a password, one that moves a blind.
    "10.0.1.1": {"/shelly": {"name": "Kettle", "id": "shellyplusplugs-1", "mac": "A8032AB1C201", "gen": 2, "app": "PlusPlugUK", "auth_en": False},
                 "/rpc/Shelly.GetStatus": {"switch:0": {"id": 0, "output": True, "apower": 2210.4, "aenergy": {"total": 5120.2}}, "wifi": {"rssi": -58}, "sys": {}},
                 "/rpc/Shelly.GetConfig": {"switch:0": {"name": None}, "sys": {"device": {"name": "Kettle"}}}},
    "10.0.1.2": {"/shelly": {"name": None, "id": "shellypro4pm-1", "mac": "A8032AB1C202", "gen": 2, "app": "Pro4PM", "auth_en": False},
                 "/rpc/Shelly.GetStatus": {"switch:0": {"output": False, "apower": 0}, "switch:1": {"output": True, "apower": 36.5}, "light:0": {"output": True}, "input:0": {"state": True}, "wifi": {"rssi": None}},
                 "/rpc/Shelly.GetConfig": {"switch:0": {"name": "Extractor"}, "switch:1": {"name": "Yard lights"}, "light:0": {"name": ""}, "sys": {"device": {"name": "Workshop box"}}}},
    "10.0.1.3": {"/shelly": {"type": "SHPLG-S", "mac": "A8032AB1C203", "auth": False},
                 "/status": {"relays": [{"ison": True}], "meters": [{"power": 61.2, "is_valid": True, "total": 60 * 340}], "wifi_sta": {"rssi": -72}},
                 "/settings": {"name": "Fridge", "relays": [{"name": None}]}},
    "10.0.1.4": {"/shelly": {"type": "SHSW-1", "mac": "A8032AB1C204", "auth": False},
                 "/status": {"relays": [{"ison": False}], "meters": [{"power": 0, "is_valid": False}], "wifi_sta": {}}, "/settings": {"name": None, "relays": [{"name": None}]}},
    "10.0.1.5": {"/shelly": {"id": "shellyplus1-1", "mac": "A8032AB1C205", "gen": 2, "app": "Plus1", "auth_en": True}},
    "10.0.1.6": {"/shelly": {"type": "SHSW-25", "mac": "A8032AB1C206", "auth": False}, "/status": {"relays": [{"ison": True}, {"ison": False}], "rollers": [{"state": "stop"}]}, "/settings": {"mode": "roller", "name": "Blind"}},
}


def shelly_house(request: httpx.Request) -> httpx.Response:
    """Every pretend Shelly, and something else with the same chip in it."""
    assert request.method == "GET", "a reader only looks"
    if request.url.host == "10.0.1.9":
        return httpx.Response(200, text="<html>A thermometer somebody made</html>")
    pages = SHELLYS[request.url.host]
    return httpx.Response(200, json=pages[request.url.path]) if request.url.path in pages else httpx.Response(404)


def test_shelly_old_and_new():
    """Every kind says its name, whether it's on and what it's using, and one with a password is counted but left alone."""
    reader = ShellyReader(transport=httpx.MockTransport(shelly_house))
    kettle, blind = near("10.0.1.1", "shellyplusplugs-1", "Espressif", "a8:03:2a:b1:c2:01"), near("10.0.1.6", "shellyswitch25", "Espressif")
    things = read(reader, kettle, near("10.0.1.2", "Shelly Pro", "Espressif"), near("10.0.1.3", "Smart plug", "Shelly"), near("10.0.1.4", "Shelly smart switch c2:04", "Shelly"), near("10.0.1.5", "shellyplus1", "Shelly"), blind,
                  near("10.0.1.9", "espressif", "Espressif", type_="smart"), near("10.0.1.8", "Brother printer", "Brother", type_="printer"))
    got = {thing.name: thing for thing in things}
    assert set(got) == {"Kettle", "Extractor", "Yard lights", "Workshop box 3", "Fridge", "Shelly smart switch c2:04"}
    assert (got["Kettle"].type, got["Kettle"].on, got["Kettle"].watts, got["Kettle"].total_wh, got["Kettle"].signal, got["Kettle"].model) == ("plug", True, 2210.4, 5120.2, "Good", "PlusPlugUK")
    assert (got["Extractor"].type, got["Extractor"].on, got["Extractor"].one_of) == ("smartswitch", False, 3) and got["Yard lights"].type == "light" and got["Workshop box 3"].type == "light"
    assert (got["Fridge"].type, got["Fridge"].total_wh, got["Fridge"].signal, got["Fridge"].mac) == ("plug", 340, "Fair", "a8:03:2a:b1:c2:03")  # it counts in watt-minutes
    assert got["Shelly smart switch c2:04"].watts is None and got["Shelly smart switch c2:04"].on is False
    assert reader.locked == {"10.0.1.5": "It has a password, so it won't say."}
    assert "10.0.1.9" not in {one.address for one in reader.found} and not reader.wants(near("10.0.1.9", "espressif", "Espressif", type_="smart"))  # it isn't asked again today
    assert len({thing.id for thing in things}) == len(things)


# ------------------------------------------------------------------ Meross
KEY = "0123456789abcdefghijklmnopqrstuv"


class PretendMeross:
    """A Meross plug: it wants every message signed with its key, and the newer ones want it scrambled as well."""

    def __init__(self, uuid: str, kind: str, digest: dict, scrambled: bool = False, abilities: dict | None = None, control: dict | None = None):
        """`digest` is how it says what's on."""
        self.uuid, self.kind, self.digest, self.control, self.abilities = uuid, kind, digest, control, abilities or {}
        self.mac = ":".join(re.findall("..", uuid[-12:]))
        self.password = hashlib.md5(f"{uuid[3:22]}{KEY[1:9]}{self.mac}{KEY[10:28]}".encode()).hexdigest().encode() if scrambled else None

    def _cipher(self) -> Cipher:
        """How it scrambles."""
        return Cipher(algorithms.AES(self.password), modes.CBC(b"0" * 16))

    def answer(self, request: httpx.Request) -> httpx.Response:
        """Answer one message."""
        assert request.method == "POST" and request.url.path == "/config"
        text, asked = request.content.decode(), None
        try:
            asked = json.loads(text)
        except ValueError:
            if self.password:
                key = self._cipher().decryptor()
                asked = json.loads((key.update(base64.b64decode(text)) + key.finalize()).decode().rstrip("\0"))
        if asked is None or (self.password and text.startswith("{") and asked["header"]["namespace"] != "Appliance.System.Ability"):
            raise httpx.RemoteProtocolError("it hung up")
        head = asked["header"]
        assert head["method"] == "GET", "a reader only looks"
        method, said = "GETACK", self.says(head["namespace"], asked["payload"])
        if head["sign"] != hashlib.md5(f"{head['messageId']}{KEY}{head['timestamp']}".encode()).hexdigest():
            method, said = "ERROR", {"error": {"code": 5001}}
        reply = json.dumps({"header": {**head, "method": method}, "payload": said})
        if self.password and not text.startswith("{"):
            lock, plain = self._cipher().encryptor(), reply.encode()
            plain += bytes(16 - len(plain) % 16)
            reply = base64.b64encode(lock.update(plain) + lock.finalize()).decode()
        return httpx.Response(200, text=reply)

    def says(self, what: str, payload: dict) -> dict:
        """What it knows."""
        if what == "Appliance.System.All":
            about = {"system": {"hardware": {"type": self.kind, "uuid": self.uuid, "macAddress": self.mac}}, "digest": self.digest}
            return {"all": {**about, "control": self.control} if self.control else about}
        if what == "Appliance.System.Ability":
            return {"ability": {name: {} for name in self.abilities}}
        assert what in self.abilities, f"it was asked for {what}, which it hasn't got"
        return self.abilities[what]


def uuid_for(number_: int) -> str:
    """A made-up Meross number, which ends in the plug's hardware address."""
    return f"230412345678901{number_:05d}48e1e9{number_:06x}"


TODAY = time.strftime("%Y-%m-%d")
MEASURES = {"Appliance.Control.Electricity": {"electricity": {"channel": 0, "power": 1_920_400, "voltage": 2391}},
            "Appliance.Control.ConsumptionX": {"consumptionx": [{"date": "2026-01-01", "value": 9}, {"date": TODAY, "value": 21_480}]}, "Appliance.System.Runtime": {"runtime": {"signal": 42}}}
MEROSS = {
    "10.0.2.1": PretendMeross(uuid_for(1), "mss310", {"togglex": [{"channel": 0, "onoff": 1, "lmTime": int(NOW) - 7200}]}, abilities=MEASURES),
    "10.0.2.2": PretendMeross(uuid_for(2), "mss305", {"togglex": [{"channel": 0, "onoff": 0, "lmTime": 0}]}, scrambled=True, abilities={**MEASURES, "Appliance.Encrypt.ECDHE": {}}),
    "10.0.2.3": PretendMeross(uuid_for(3), "mss425f", {"togglex": [{"channel": 0, "onoff": 1}, {"channel": 1, "onoff": 1}, {"channel": 2, "onoff": 0}]}),
    "10.0.2.4": PretendMeross(uuid_for(4), "msl120", {"togglex": [{"channel": 0, "onoff": 1}], "light": {"luminance": 100}}),
    "10.0.2.5": PretendMeross(uuid_for(5), "mss110", {}, control={"toggle": {"onoff": 1, "lmTime": 5}}),
    "10.0.2.6": PretendMeross(uuid_for(6), "mts200b", {"thermostat": {"mode": [{"channel": 0, "onoff": 1, "state": 0}]}}),
    "10.0.2.7": PretendMeross(uuid_for(7), "mss510", {"togglex": [{"channel": 0, "onoff": 0}]}),
}
SAVED = {"key": KEY, "things": {one.mac: {"uuid": one.uuid, "name": name, "model": one.kind, "parts": parts} for one, name, parts in zip(
    MEROSS.values(), ("Fan heater", "Dehumidifier", "Bench strip", "Reception lamp", "Front sign", "Radiator", "Hall lights"), ([""], [""], ["", "Soldering iron", ""], [], [""], [], [""]))}}


def meross_house(request: httpx.Request) -> httpx.Response:
    """Every pretend Meross plug."""
    if request.url.host not in MEROSS:
        raise httpx.ConnectError("nobody's there")
    return MEROSS[request.url.host].answer(request)


def meross_nearby() -> list[Nearby]:
    """All of them, as the scan would list them, and one that's switched off."""
    return [*(near(address, f"Meross smart plug {one.mac[-5:]}", "Meross", one.mac) for address, one in MEROSS.items()), near("10.0.2.9", "Meross smart plug 00:09", "Meross", "48:e1:e9:00:00:09")]


def test_meross_old_and_new():
    """Plain and scrambled, plugs, strips, lights and heating, with the names from the account."""
    reader = MerossReader(lambda: SAVED, transport=httpx.MockTransport(meross_house))
    things = read(reader, *meross_nearby(), times=2)
    got = {thing.name: thing for thing in things}
    assert set(got) == {"Fan heater", "Dehumidifier", "Soldering iron", "Bench strip 2", "Reception lamp", "Front sign", "Radiator", "Hall lights"}
    heater = got["Fan heater"]
    assert (heater.type, heater.on, heater.watts, heater.today_wh, heater.signal, heater.model) == ("plug", True, 1920.4, 21_480, "Fair", "mss310") and heater.since == int(NOW) - 7200
    assert (got["Dehumidifier"].on, got["Dehumidifier"].since) == (False, None) and reader.scrambled["48:e1:e9:00:00:02"] is True and reader.scrambled["48:e1:e9:00:00:01"] is False
    assert (got["Soldering iron"].on, got["Bench strip 2"].on, got["Soldering iron"].one_of) == (True, False, 2) and got["Soldering iron"].watts is None  # 0 is all the sockets at once
    assert got["Reception lamp"].type == "light" and got["Hall lights"].type == "light" and got["Front sign"].on is True
    assert (got["Radiator"].type, got["Radiator"].on) == ("heating", False)  # it's waiting for the room to get cold
    assert not reader.locked and len(reader.found) == 8


def test_meross_without_its_key():
    """Nothing is asked until somebody has signed in, and the wrong key says so instead of leaving people guessing."""
    asked = []
    reader = MerossReader(dict, transport=httpx.MockTransport(lambda request: asked.append(1)))
    assert read(reader, *meross_nearby()) == [] and "Sign in" in reader.problem and not asked and len(reader.found) == 8
    reader = MerossReader(lambda: {**SAVED, "key": "not-the-right-key-not-the-right-key"}, transport=httpx.MockTransport(meross_house))
    assert read(reader, meross_nearby()[0]) == [] and "Sign in again" in reader.locked["10.0.2.1"]


class PretendAccount:
    """Meross itself: the account, its list of plugs, and signing out again."""

    def __init__(self, code: str = "", moved: bool = False):
        """`code` is for an account with two-step sign-in, and `moved` for one that's kept somewhere else."""
        self.code, self.moved, self.asked = code, moved, []

    def answer(self, request: httpx.Request) -> httpx.Response:
        """Answer one message."""
        body = json.loads(request.content)
        assert body["sign"] == hashlib.md5(f"23x17ahWarFH6w29{body['timestamp']}{body['nonce']}{body['params']}".encode()).hexdigest()
        given, path = json.loads(base64.b64decode(body["params"])), request.url.path
        self.asked.append((request.url.host, path))
        say = lambda status, data=None: httpx.Response(200, json={"apiStatus": status, "data": data or {}})  # noqa: E731
        if path == "/v1/Auth/signIn":
            if self.moved and request.url.host == "iotx-eu.meross.com":
                return say(1030, {"domain": "https://iotx-us.meross.com"})
            if given["password"] != hashlib.md5(b"correct horse").hexdigest():
                return say(1004)
            if self.code and "mfaCode" not in given:
                return say(1033)
            if self.code and given["mfaCode"] != self.code:
                return say(1032)
            return say(0, {"key": KEY, "token": "a-token", "domain": f"https://{request.url.host}"})
        assert request.headers["authorization"] == "Basic a-token"
        if path == "/v1/Device/devList":
            return say(0, [{"uuid": uuid_for(1), "devName": "Fan heater", "deviceType": "mss310", "channels": [{}]}, {"uuid": uuid_for(3), "devName": "Bench strip", "deviceType": "mss425f", "channels": [{}, {"devName": "Soldering iron"}]},
                           {"uuid": "odd", "devName": "No number"}])
        assert path == "/v1/Profile/Logout"
        return say(0)


def test_meross_account_is_used_once():
    """The names and the key come back, it signs out again, and the password isn't in what's kept."""
    account = PretendAccount(code="123456", moved=True)
    sign = lambda **given: asyncio.run(meross.sign_in("sam@example.com", given.pop("password", "correct horse"), transport=httpx.MockTransport(account.answer), **given))  # noqa: E731
    with pytest.raises(meross.WantsCode):
        sign()
    with pytest.raises(NeedsPerson, match="isn't the right code|not the right code"):
        sign(code="000000")
    with pytest.raises(NeedsPerson, match="email or password"):
        sign(password="wrong")
    saved = sign(code="123456")
    assert saved["key"] == KEY and saved["things"] == {"48:e1:e9:00:00:01": {"uuid": uuid_for(1), "name": "Fan heater", "model": "mss310", "parts": [""]},
                                                       "48:e1:e9:00:00:03": {"uuid": uuid_for(3), "name": "Bench strip", "model": "mss425f", "parts": ["", "Soldering iron"]}}
    assert account.asked[-3:] == [("iotx-us.meross.com", "/v1/Auth/signIn"), ("iotx-us.meross.com", "/v1/Device/devList"), ("iotx-us.meross.com", "/v1/Profile/Logout")]
    assert "correct horse" not in json.dumps(saved) and hashlib.md5(b"correct horse").hexdigest() not in json.dumps(saved)


def test_meross_password_only_goes_to_meross():
    """An answer that sends the sign-in somewhere else isn't followed."""
    went = []

    def elsewhere(request):
        """Say the account has moved to somebody else's machine."""
        went.append(request.url.host)
        return httpx.Response(200, json={"apiStatus": 1030, "data": {"domain": "https://meross.com.example.net"}})

    with pytest.raises(NeedsPerson):
        asyncio.run(meross.sign_in("sam@example.com", "correct horse", transport=httpx.MockTransport(elsewhere)))
    assert went == ["iotx-eu.meross.com"]


def raises(what: Exception):
    """A way of answering that only ever fails."""
    def answer(request):
        """Fail."""
        raise what
    return httpx.MockTransport(answer)


ODD = [{"text": "<html>"}, {"json": []}, {"json": ["no"]}, {"json": 7}, {"json": {"data": ["no"]}}, {"json": {"apiStatus": {}}}, {"json": [{"success": "yes", "error": 3}]}, {"json": [None]}]


@pytest.mark.parametrize("odd", ODD, ids=str)
def test_a_sign_in_that_comes_back_odd_is_said_in_plain_words(odd):
    """A web filter's own page, or nonsense: never a crash, and never a programmer's word for it."""
    back = httpx.MockTransport(lambda request: httpx.Response(200, **odd))
    with pytest.raises(NeedsPerson) as from_meross:
        asyncio.run(meross.sign_in("sam@example.com", "correct horse", transport=back))
    with pytest.raises(NeedsPerson) as from_hue:
        asyncio.run(hue.pair(httpx.AsyncClient(transport=back), "10.0.3.1"))
    assert "Meross" in str(from_meross.value) and "10.0.3.1" in str(from_hue.value)
    assert not re.search(r"Error|Exception|None|object", f"{from_meross.value} {from_hue.value}")


def test_no_answer_at_all_says_what_to_check():
    """The internet for one, and the bridge's plug for the other."""
    nobody = raises(httpx.ConnectError("[Errno 111]"))
    with pytest.raises(NeedsPerson, match="Couldn't reach Meross. Check"):
        asyncio.run(meross.sign_in("sam@example.com", "correct horse", transport=nobody))
    with pytest.raises(NeedsPerson, match="didn't answer. Check"):
        asyncio.run(hue.pair(httpx.AsyncClient(transport=nobody), "10.0.3.1"))


# ------------------------------------------------------------------ Philips Hue
class PretendBridge:
    """A Hue Bridge: it gives a key once its button has been pressed, and says nothing without one."""

    def __init__(self):
        """Nobody has pressed it yet."""
        self.pressed = False

    def answer(self, request: httpx.Request) -> httpx.Response:
        """Answer one message."""
        path = request.url.path
        assert request.url.scheme == "https"
        if path == "/api/0/config":
            return httpx.Response(200, json={"name": "Hue Bridge", "bridgeid": "ECB5FAFFFE000001", "mac": "ec:b5:fa:00:00:01"})
        if path == "/api":
            assert request.method == "POST" and json.loads(request.content)["devicetype"].startswith("box_beacon#")
            return httpx.Response(200, json=[{"success": {"username": "a-key", "clientkey": "X"}}] if self.pressed else [{"error": {"type": 101, "address": "", "description": "link button not pressed"}}])
        assert request.method == "GET", "a reader only looks"
        if request.headers.get("hue-application-key") != "a-key":
            return httpx.Response(403, json={"errors": [{"description": "unauthorized"}], "data": []})
        rid = lambda one, kind="device": {"rid": one, "rtype": kind}  # noqa: E731
        lists = {
            "light": [{"id": "l1", "owner": rid("d1"), "metadata": {"name": "Meeting lights", "archetype": "sultan_bulb"}, "on": {"on": True}},
                      {"id": "l2", "owner": rid("d2"), "metadata": {"name": "Sign", "archetype": "plug"}, "on": {"on": False}},
                      {"id": "l3", "owner": rid("d3"), "metadata": {"name": "Track 1"}, "on": {"on": True}}, {"id": "l4", "owner": rid("d3"), "metadata": {"name": "Track 2"}, "on": {"on": False}},
                      {"id": "l5", "owner": rid("d5"), "metadata": {"name": "Desk lamp"}, "on": {"on": True}}],
            "device": [{"id": one, "metadata": {"name": name, "archetype": kind}, "product_data": {"model_id": "LCA001", "product_name": "Hue colour lamp"}} for one, name, kind in
                       (("d1", "Meeting lights", "sultan_bulb"), ("d2", "Window sign", "plug"), ("d3", "Track", "hue_centris"), ("d5", "Desk lamp", "sultan_bulb"))],
            "room": [{"id": "r1", "metadata": {"name": "Meeting room"}, "children": [rid("d1"), rid("d5")]}, {"id": "r2", "metadata": {"name": "Shop"}, "children": [rid("d2"), rid("d3")]}],
            "zigbee_connectivity": [{"owner": rid("d1"), "status": "connected"}, {"owner": rid("d5"), "status": "connectivity_issue"}],
        }
        return httpx.Response(200, json={"errors": [], "data": lists[path.rsplit("/", 1)[1]]})


def test_hue_wants_its_button_pressed_once():
    """Until then it says what to do. After that, everything it knows comes with its name and its room."""
    bridge, kept = PretendBridge(), {}
    reader = HueReader(lambda: kept, transport=httpx.MockTransport(bridge.answer))
    here = near("10.0.3.1", "Philips-hue", "Philips Hue", "ec:b5:fa:00:00:01", "hub")

    async def go():
        """Try before it's pressed, and after."""
        assert await reader.read([here]) == [] and reader.locked == {"10.0.3.1": hue.PRESS}
        with pytest.raises(NeedsPerson, match="round button"):
            await hue.pair(reader.client, "10.0.3.1")
        bridge.pressed = True
        kept["bridges"] = {"ec:b5:fa:00:00:01": await hue.pair(reader.client, "10.0.3.1")}
        things = await reader.read([here])
        kept["bridges"] = {"ec:b5:fa:00:00:01": "an-old-key"}
        assert await reader.read([here]) == [] and "forgotten" in reader.locked["10.0.3.1"]
        return things

    got = {thing.name: thing for thing in asyncio.run(go())}
    assert set(got) == {"Meeting lights", "Window sign", "Track 1", "Track 2", "Desk lamp"}
    assert (got["Meeting lights"].on, got["Meeting lights"].room, got["Meeting lights"].type) == (True, "Meeting room", "light") and got["Window sign"].type == "plug"
    assert (got["Desk lamp"].on, got["Desk lamp"].answering) == (None, False)  # somebody switched it off at the wall
    assert got["Track 1"].one_of == 2 and got["Track 1"].room == "Shop"


# ------------------------------------------------------------------ Kasa and Tapo
class PretendOldKasa:
    """An older Kasa plug on port 9999, which answers anybody."""

    def __init__(self, info: dict, meter: dict | None = None):
        """`info` is what it says about itself."""
        self.says = {"system": {"get_sysinfo": info}, **({"emeter": {"get_realtime": meter}} if meter else {"emeter": {"err_code": -1}})}

    async def talk(self, reader, writer):
        """Answer one message, the way they do."""
        size = struct.unpack(">I", await reader.readexactly(4))[0]
        asked = json.loads(tplink.undisguise(await reader.readexactly(size)))
        assert asked == {"system": {"get_sysinfo": {}}, "emeter": {"get_realtime": {}}}, "a reader only looks"
        said = tplink.disguise(json.dumps(self.says))
        writer.write(struct.pack(">I", len(said)) + said)
        await writer.drain()
        writer.close()


def test_kasa_message_is_disguised_the_way_the_plugs_want():
    """The start of the message every Kasa app sends, letter by letter: 171 changed by '{' is 208, and so on."""
    assert tplink.disguise('{"system"')[:3] == bytes([0xD0, 0xF2, 0x81]) and tplink.undisguise(tplink.disguise('{"é": 1}')) == '{"é": 1}'


def test_older_kasa_tell_anyone():
    """A plug, a strip, a bulb and a switch on the wall."""
    plugs = {"10.0.4.1": PretendOldKasa({"alias": "Coffee machine", "model": "HS110(UK)", "mac": "50:C7:BF:00:00:01", "relay_state": 1, "on_time": 600, "rssi": -61}, {"power_mw": 9100, "total_wh": 1500}),
             "10.0.4.2": PretendOldKasa({"alias": "Bench", "model": "KP303(UK)", "mac": "50:C7:BF:00:00:02", "children": [{"alias": "Drill", "state": 0, "on_time": 0}, {"alias": "", "state": 1, "on_time": 30}]}),
             "10.0.4.3": PretendOldKasa({"alias": "Porch", "model": "KL110(EU)", "mic_mac": "50C7BF000003", "light_state": {"on_off": 0}}),
             "10.0.4.4": PretendOldKasa({"alias": "Fan", "model": "HS210(US)", "mac": "50:C7:BF:00:00:04", "relay_state": 0}, {"power": 0.0, "total": 0.5})}

    async def go():
        """Each on a port of its own, on this machine."""
        ports = {}
        for address, plug in plugs.items():
            server = await asyncio.start_server(plug.talk, "127.0.0.1", 0)
            ports[address] = server.sockets[0].getsockname()[1]

        async def old(address, what):
            """The real way of asking, at the pretend plug's port."""
            return await tplink.ask_old("127.0.0.1", what, ports[address])

        async def no_answer(address):
            """They don't know the newer way."""
            return {}

        reader = TPLinkReader(old=old, sort=no_answer)
        others = [near("10.0.4.9", "Archer", "TP-Link", type_="router"), Nearby("10.0.4.8", name="Shop switch", maker="TP-Link", type="switch", device="told:1")]
        things = await reader.read([near(address, "TP-Link network kit", "TP-Link", type_="switch") for address in ports] + others)  # with no name, that's what they look like
        again = await reader.read([near(address, "HS110", "TP-Link") for address in ports])
        await reader.close()
        assert len(again) == len(things) and reader.older == 4 and not reader.problem
        return things

    got = {thing.name: thing for thing in asyncio.run(go())}
    assert set(got) == {"Coffee machine", "Drill", "Bench 2", "Porch", "Fan"}
    coffee = got["Coffee machine"]
    assert (coffee.type, coffee.on, coffee.watts, coffee.total_wh, coffee.signal, coffee.mac) == ("plug", True, 9.1, 1500, "Good", "50:c7:bf:00:00:01") and abs(coffee.since - (time.time() - 600)) < 5
    assert (got["Drill"].on, got["Bench 2"].on, got["Drill"].one_of, got["Drill"].type) == (False, True, 2, "plug")
    assert (got["Porch"].type, got["Porch"].on, got["Porch"].mac) == ("light", False, "50:c7:bf:00:00:03") and got["Fan"].total_wh == 500


class PretendTapo:
    """A Tapo plug: it proves who it is, checks who's asking, and scrambles everything after that."""

    def __init__(self, email: str, password: str, version: int, answers: dict):
        """It belongs to this account. `answers` is what it says to each question."""
        self.mixture, self.version, self.answers, self.talk, self.hands = bytes.fromhex(tplink.mix(email, password)[str(version)]), version, answers, None, 0

    def answer(self, request: httpx.Request) -> httpx.Response:
        """Answer one message."""
        body, path = request.content, request.url.path
        if path == "/app/handshake1":
            self.ours, self.theirs, self.hands = body, secrets.token_bytes(16), self.hands + 1
            proof = hashlib.sha256((self.ours + self.theirs if self.version == 2 else self.ours) + self.mixture).digest()
            return httpx.Response(200, content=self.theirs + proof, headers={"Set-Cookie": "TP_SESSIONID=ABC;TIMEOUT=86400"})
        assert request.headers["cookie"] == "TP_SESSIONID=ABC"
        if path == "/app/handshake2":
            if body != hashlib.sha256((self.theirs + self.ours if self.version == 2 else self.theirs) + self.mixture).digest():
                return httpx.Response(403)
            seed = self.ours + self.theirs + self.mixture
            first = hashlib.sha256(b"iv" + seed).digest()
            self.talk = {"key": hashlib.sha256(b"lsk" + seed).digest()[:16], "iv": first[:12], "seal": hashlib.sha256(b"ldk" + seed).digest()[:28], "count": struct.unpack(">i", first[-4:])[0]}
            return httpx.Response(200)
        if not self.talk:
            return httpx.Response(403)
        count = struct.pack(">i", int(request.url.params["seq"]))
        assert int(request.url.params["seq"]) == self.talk["count"] + 1 and body[:32] == hashlib.sha256(self.talk["seal"] + count + body[32:]).digest()
        self.talk["count"] += 1
        cipher = Cipher(algorithms.AES(self.talk["key"]), modes.CBC(self.talk["iv"] + count))
        key, unpad = cipher.decryptor(), padding.PKCS7(128).unpadder()
        asked = json.loads(unpad.update(key.update(body[32:]) + key.finalize()) + unpad.finalize())
        said = self.answers.get(asked.get("method") or "old", {"error_code": -1})
        lock, pad = cipher.encryptor(), padding.PKCS7(128).padder()
        text = lock.update(pad.update(json.dumps(said).encode()) + pad.finalize()) + lock.finalize()
        return httpx.Response(200, content=hashlib.sha256(self.talk["seal"] + count + text).digest() + text)


ACCOUNT = tplink.mix("Sam@example.com", "correct horse")


def tapo_house():
    """A Tapo plug, a Tapo bulb, a Kasa plug with newer software, one from another account, one that's out of date and a hub."""
    name = lambda text: base64.b64encode(text.encode()).decode()  # noqa: E731
    mine = lambda version, answers: PretendTapo("Sam@example.com", "correct horse", version, answers)  # noqa: E731
    plugs = {
        "10.0.5.1": mine(2, {"get_device_info": {"error_code": 0, "result": {"nickname": name("Dishwasher"), "model": "P110", "mac": "F0-A7-31-00-00-01", "device_on": True, "on_time": 1200, "rssi": -55}},
                             "get_energy_usage": {"error_code": 0, "result": {"current_power": 1_850_000, "today_energy": 640}}}),
        "10.0.5.2": mine(2, {"get_device_info": {"error_code": 0, "result": {"nickname": "", "model": "L530", "mac": "F0-A7-31-00-00-02", "device_on": False, "rssi": -80}}}),
        "10.0.5.3": mine(1, {"old": {"system": {"get_sysinfo": {"alias": "Laminator", "model": "HS100(UK)", "mac": "F0:A7:31:00:00:03", "relay_state": 0}}}}),
        "10.0.5.4": PretendTapo("someone@example.com", "else", 2, {}),
    }
    klap = lambda version: {"encrypt_type": "KLAP", "lv": version, "http_port": 80, "is_support_https": False}  # noqa: E731
    sorts = {"10.0.5.1": {"device_type": "SMART.TAPOPLUG", "device_model": "P110(UK)", "mac": "F0-A7-31-00-00-01", "mgt_encrypt_schm": klap(2)}, "10.0.5.2": {"device_type": "SMART.TAPOBULB", "mgt_encrypt_schm": klap(2)},
             "10.0.5.3": {"device_type": "IOT.SMARTPLUGSWITCH", "mgt_encrypt_schm": klap(None)}, "10.0.5.4": {"device_type": "SMART.TAPOPLUG", "mgt_encrypt_schm": klap(2)},
             "10.0.5.5": {"device_type": "SMART.TAPOPLUG", "mgt_encrypt_schm": {"encrypt_type": "AES", "http_port": 80}}, "10.0.5.6": {"device_type": "SMART.TAPOHUB", "mgt_encrypt_schm": klap(2)},
             "10.0.5.8": {"device_type": "SMART.TAPOPLUG", "mgt_encrypt_schm": {"encrypt_type": "TPAP"}}}
    return plugs, sorts


def tapo_reader(saved) -> tuple:
    """A reader in that house, and the house."""
    plugs, sorts = tapo_house()

    async def sort(address):
        """What each says about itself without a sign-in."""
        return sorts.get(address, {})

    async def nobody(address, what):
        """None of them listens on the old port."""
        raise ConnectionRefusedError

    return TPLinkReader(lambda: saved, transport=httpx.MockTransport(lambda request: plugs[request.url.host].answer(request)), old=nobody, sort=sort), plugs, [near(address, "Tapo", "TP-Link", type_="smart") for address in sorts]


def test_tapo_with_the_right_sign_in():
    """Both generations of the handshake, with what each plug says once it's happy."""
    reader, plugs, nearby = tapo_reader(ACCOUNT)
    things = read(reader, *nearby, near("10.0.5.7", "Tapo camera", "TP-Link", type_="camera"), times=3)
    got = {thing.name: thing for thing in things}
    assert set(got) == {"Dishwasher", "Tapo", "Laminator"}
    assert (got["Dishwasher"].type, got["Dishwasher"].on, got["Dishwasher"].watts, got["Dishwasher"].today_wh, got["Dishwasher"].maker, got["Dishwasher"].model, got["Dishwasher"].mac) == ("plug", True, 1850, 640, "Tapo", "P110", "f0:a7:31:00:00:01")
    assert (got["Tapo"].type, got["Tapo"].on, got["Tapo"].signal) == ("light", False, "Weak") and (got["Laminator"].type, got["Laminator"].on) == ("plug", False)
    assert reader.locked == {"10.0.5.4": tplink.WRONG, "10.0.5.5": tplink.OLD_SOFTWARE, "10.0.5.8": tplink.APPS_ONLY} and not reader.problem
    assert {one.address for one in reader.found} == {"10.0.5.1", "10.0.5.2", "10.0.5.3", "10.0.5.4", "10.0.5.5", "10.0.5.8"}  # the hub isn't something to switch
    assert plugs["10.0.5.1"].hands == 1  # they shake hands once, not every time


def test_tapo_that_was_restarted_is_spoken_to_again():
    """It has forgotten the handshake, so they shake hands again and carry on."""
    reader, plugs, nearby = tapo_reader(ACCOUNT)

    async def go():
        """Read it, switch it off and on, and read it again."""
        await reader.read(nearby[:1])
        plugs["10.0.5.1"].talk = None
        return await reader.read(nearby[:1])

    assert [thing.name for thing in asyncio.run(go())] == ["Dishwasher"] and plugs["10.0.5.1"].hands == 2


def test_tapo_that_only_talks_to_its_own_app():
    """It turns the first message away, so the page says which setting in the app to change."""
    _, sorts = tapo_house()

    async def sort(address):
        """It says it can be asked, all the same."""
        return sorts["10.0.5.1"]

    reader = TPLinkReader(lambda: ACCOUNT, transport=httpx.MockTransport(lambda request: httpx.Response(403)), sort=sort)
    assert read(reader, near("10.0.5.1", "Tapo", "TP-Link", type_="smart")) == [] and reader.locked == {"10.0.5.1": tplink.APPS_ONLY}


def test_tapo_without_a_sign_in():
    """They're counted, and the page says what to do. The password can't be got back out of what's kept."""
    reader, _, nearby = tapo_reader({})
    assert read(reader, *nearby) == [] and reader.problem == tplink.SIGN_IN and len(reader.locked) == 6
    assert set(ACCOUNT) == {"1", "2"} and all(re.fullmatch("[0-9a-f]+", text) for text in ACCOUNT.values()) and "horse" not in json.dumps(ACCOUNT)


def test_a_plug_is_asked_which_sort_it_is():
    """The short message on port 20002, and the answer with 16 odd letters in front."""
    async def go(says):
        """A pretend plug on this machine."""
        class Plug(asyncio.DatagramProtocol):
            """Answers whoever asks."""
            def connection_made(self, transport):
                """Remember how to answer."""
                self.transport = transport

            def datagram_received(self, data, address):
                """Say what it is, if that's what was asked."""
                assert data == bytes.fromhex("020000010000000000000000463cb5d3")
                self.transport.sendto(b"\x02\x00\x00\x01" + bytes(12) + says, address)

        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(Plug, local_addr=("127.0.0.1", 0))
        try:
            return await tplink.which_sort("127.0.0.1", transport.get_extra_info("sockname")[1])
        finally:
            transport.close()

    assert asyncio.run(go(b'{"result": {"device_type": "SMART.TAPOPLUG"}, "error_code": 0}')) == {"device_type": "SMART.TAPOPLUG"} and asyncio.run(go(b"nonsense")) == {}


def test_every_reader_is_ready_to_use():
    """Each has a key, a name and a way of asking, and does nothing when there's nothing of its make here."""
    assert [one.key for one in READERS] == ["homeassistant", "shelly", "meross", "hue", "tplink"]
    for make in READERS:
        reader = make()
        assert reader.name and read(reader) == [] and not reader.problem and reader.view()["found"] == 0
