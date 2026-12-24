"""
Tests for printers: asking one about itself over IPP (app/ipp.py), and watching
its toner, paper and problems (app/collectors/printer.py).

No real printer is needed: the answers are put together here, in IPP's own form.
"""

import asyncio
import struct

import httpx
import pytest

from app import ipp
from app.collectors.printer import ASK_EVERY, Printers
from app.collectors.watched import WatchedCollector
from app.config import DEFAULTS
from app.models import Check, Device, Status

LASER = {"printer-make-and-model": (0x41, ["Brother HL-L2350DW series"]), "printer-state": (0x23, [3]), "printer-state-reasons": (0x44, ["none"]), "marker-names": (0x42, ["BK", "Drum Unit"]),
         "marker-types": (0x44, ["toner", "opc"]), "marker-levels": (0x21, [70, 88]), "marker-low-levels": (0x21, [10, 10]), "printer-firmware-string-version": (0x41, ["1.55"]),
         "printer-impressions-completed": (0x21, [4210])}


def answer(lines=LASER, status=0, version=(2, 0)) -> bytes:
    """A printer's answer. Each line is {name: (its kind, [values])}; a second value has no name, as in the real thing."""
    out = struct.pack(">BBHI", *version, status, 1) + b"\x01"
    for kind, name, value in ((0x47, "attributes-charset", "utf-8"), (0x48, "attributes-natural-language", "en")):
        out += struct.pack(">BH", kind, len(name)) + name.encode() + struct.pack(">H", len(value)) + value.encode()
    out += b"\x04"
    for name, (kind, values) in lines.items():
        for n, value in enumerate(values):
            called = name.encode() if n == 0 else b""
            data = struct.pack(">i", value) if isinstance(value, int) and kind != 0x22 else bytes([value]) if kind == 0x22 else value if isinstance(value, bytes) else value.encode()
            out += struct.pack(">BH", kind, len(called)) + called + struct.pack(">H", len(data)) + data
    return out + b"\x03"


def said(**changes) -> ipp.Printer:
    """What Box Beacon makes of an answer with some lines changed. Pass a name with _ for each -."""
    return ipp.about(ipp.read_answer(answer({**LASER, **{name.replace("_", "-"): value for name, value in changes.items()}})))


# ------------------------------------------------------------------ the question and the answer
def test_the_question_is_in_the_printers_own_form():
    asked = ipp.question("ipp://192.168.1.30:631/ipp/print")
    assert asked[:8] == b"\x02\x00\x00\x0b\x00\x00\x00\x01" and asked[-1] == 3
    lines = ipp.read_answer(b"\x02\x00\x00\x00" + asked[4:])  # a question has the same form as an answer
    assert lines["attributes-charset"] == ["utf-8"] and lines["printer-uri"] == ["ipp://192.168.1.30:631/ipp/print"]
    assert lines["requested-attributes"] == list(ipp.WANTED)


def test_what_a_laser_printer_says():
    found = said()
    assert (found.model, found.state, found.problems, found.firmware, found.pages) == ("Brother HL-L2350DW", "Ready", [], "1.55", 4210)
    assert found.supplies == [("Black toner", 70, 10), ("Drum Unit", 88, 10)]


def test_what_an_ink_printer_says():
    found = said(marker_names=(0x42, ["Cyan ink", "y", "m", "waste"]), marker_types=(0x44, ["ink-cartridge", "ink-cartridge", "ink-cartridge", "waste-ink"]), marker_levels=(0x21, [55, 4, -3, 90]),
                 marker_low_levels=(0x21, [15, 0]), printer_impressions_completed=(0x21, [-2]))
    # The third doesn't know how full it is, and the fourth is the waste box, which fills up instead.
    assert found.supplies == [("Cyan ink", 55, 15), ("Yellow ink", 4, 10)] and found.pages is None


def test_text_that_comes_with_its_language():
    """Some makes put a language in front of each piece of text."""
    words = lambda text: struct.pack(">H", 5) + b"en-gb" + struct.pack(">H", len(text)) + text.encode()
    assert said(printer_make_and_model=(0x35, [words("Kyocera ECOSYS P2040dn")]), marker_names=(0x36, [words("k")]), marker_levels=(0x21, [9])).supplies == [("Black toner", 9, 10)]
    assert said(printer_make_and_model=(0x35, [words("Kyocera ECOSYS P2040dn")])).model == "Kyocera ECOSYS P2040dn"


@pytest.mark.parametrize("reason, words, stops", [
    ("media-jam-error", "Paper jam", True), ("media-empty", "Out of paper", True), ("toner-low-warning", "Toner is low", False), ("marker-supply-low", "Toner or ink is low", False),
    ("cover-open-error", "A cover is open", True), ("opc-life-over", "The drum needs replacing", True), ("media-low-warning", "Paper is low", False), ("com.maker.widget-lost-error", "Com.maker.widget lost", True)])
def test_what_is_wrong_in_words(reason, words, stops):
    assert ipp.in_words(reason) == (words, stops)


@pytest.mark.parametrize("reason", ["none", "", "connecting-to-device", "cups-waiting-for-job-completed", "power-save-report", "moving-to-paused"])
def test_ordinary_things_arent_problems(reason):
    assert ipp.in_words(reason) is None


@pytest.mark.parametrize("data", [b"", b"\x02\x00", b"<html>not a printer</html>", answer(status=0x0503), answer(status=0x0406)])
def test_anything_else_isnt_a_printer(data):
    with pytest.raises(ipp.NotAPrinter):
        ipp.read_answer(data)


def test_an_answer_cut_short_or_scrambled_does_no_harm():
    import random
    whole, pick = answer(), random.Random(7)
    for end in range(9, len(whole)):
        ipp.about(ipp.read_answer(whole[:end]))
    for _ in range(2000):
        muddled = bytearray(whole)
        for _ in range(6):
            muddled[pick.randrange(9, len(muddled))] = pick.randrange(256)
        found = ipp.about(ipp.read_answer(bytes(muddled)))
        assert all(0 <= level <= 100 for _, level, _ in found.supplies)


class Arriving(httpx.AsyncByteStream):
    """An answer that hasn't been read yet, as from a real printer."""

    def __init__(self, data: bytes):
        """`data` is all of it."""
        self.data = data

    async def __aiter__(self):
        """In one piece."""
        yield self.data


# ------------------------------------------------------------------ asking one
def client_for(respond) -> httpx.AsyncClient:
    """A web client that never leaves this machine: `respond(request)` is the printer."""
    return httpx.AsyncClient(transport=httpx.MockTransport(respond))


def ask(respond) -> ipp.Printer:
    """Ask a pretend printer."""
    async def go():
        """Ask, then hang up."""
        async with client_for(respond) as client:
            return await ipp.ask(client, "192.168.1.30")
    return asyncio.run(go())


def test_it_tries_the_places_and_versions_printers_use():
    seen = []

    def respond(request):
        """An old printer: at another address, and it only knows version 1.1."""
        seen.append((request.url.path, tuple(request.content[:2])))
        assert request.headers["content-type"] == "application/ipp"
        if request.url.path != "/ipp/printer":
            return httpx.Response(404)
        return httpx.Response(200, stream=Arriving(answer() if request.content[:2] == b"\x01\x01" else answer(status=0x0503)))
    assert ask(respond).model == "Brother HL-L2350DW"
    assert seen == [("/ipp/print", (2, 0)), ("/ipp/printer", (2, 0)), ("/ipp/printer", (1, 1))]


def test_one_that_only_answers_over_an_encrypted_connection():
    def respond(request):
        """It hangs up on anything that isn't encrypted."""
        if request.url.scheme == "http":
            raise httpx.RemoteProtocolError("closed")
        return httpx.Response(200, stream=Arriving(answer()))
    assert ask(respond).state == "Ready"


def test_something_that_isnt_a_printer_says_so():
    with pytest.raises(ipp.NotAPrinter):
        ask(lambda request: httpx.Response(200, stream=Arriving(b"<html>A router</html>")))

    def nobody(request):
        """Nothing there."""
        raise httpx.ConnectError("refused")
    with pytest.raises(ipp.NotAPrinter, match="ConnectError"):
        ask(nobody)


# ------------------------------------------------------------------ watching one
def watched(monkeypatch, answers):
    """Look at a printer once for each of `answers` (a Printer, or None for no answer), given as (seconds later, answer). Returns the cards."""
    asked, waiting = [], [a for _, a in answers]

    async def pretend(client, host):
        """The next thing the printer says."""
        asked.append(host)
        found = waiting[len(asked) - 1]
        if found is None:
            raise ipp.NotAPrinter("asleep")
        return found
    monkeypatch.setattr(ipp, "ask", pretend)

    async def go():
        """Look, and look again."""
        printers, cards = Printers(), []
        for at, _ in answers:
            device = Device(id="watched:added:p", name="Printer", category="service", source="watched", checks=[Check("Reachable", Status.OK, "4 ms")])
            await printers.add_to(device, "192.168.1.30", now=10_000.0 + at)
            cards.append(device)
        await printers.close()
        return cards
    return asyncio.run(go()), asked


def test_a_printers_card(monkeypatch):
    low = said(marker_levels=(0x21, [6, 88]), printer_state_reasons=(0x44, ["toner-low-warning"]))
    (card,), _ = watched(monkeypatch, [(0, low)])
    assert [(c.name, c.status, c.detail) for c in card.checks[1:]] == [("Printer", Status.OK, "Ready"), ("Black toner", Status.WARN, "6% left"), ("Drum Unit", Status.OK, "88% left")]
    assert card.info == {"Model": "Brother HL-L2350DW", "Firmware": "1.55", "Pages printed": "4,210"} and [g.value for g in card.gauges] == [6, 88]
    (jammed,), _ = watched(monkeypatch, [(0, said(printer_state=(0x23, [5]), printer_state_reasons=(0x44, ["media-jam-error", "media-low-warning"])))])
    assert (jammed.checks[1].status, jammed.checks[1].detail) == (Status.CRIT, "Paper jam, Paper is low")


def test_its_asked_every_ten_minutes_so_it_can_sleep(monkeypatch):
    """Being asked can wake a printer up. In between, and while it's asleep, what it said last still stands."""
    fine, stuck = said(), said(printer_state_reasons=(0x44, ["media-empty-error"]))
    cards, asked = watched(monkeypatch, [(0, fine)])
    assert len(asked) == 1
    cards, asked = watched(monkeypatch, [(0, fine), (ASK_EVERY, None), (2 * ASK_EVERY, stuck), (2 * ASK_EVERY + 60, fine)])
    assert len(asked) == 4 and cards[1].checks[1].detail == "Ready" and cards[2].checks[1].detail == "Out of paper" and cards[3].checks[1].detail == "Ready"
    asked.clear()

    async def twice():
        """Two looks a minute apart, with nothing wrong: one question."""
        printers = Printers()
        await printers.last_word("192.168.1.30", 10_000.0)
        await printers.last_word("192.168.1.30", 10_060.0)
        await printers.close()

    async def pretend(client, host):
        """Always fine."""
        asked.append(host)
        return fine
    monkeypatch.setattr(ipp, "ask", pretend)
    asyncio.run(twice())
    assert len(asked) == 1


def test_only_things_called_printers_are_asked(monkeypatch):
    asked = []

    async def pretend(client, host):
        """Anything asked."""
        asked.append(host)
        return said()
    monkeypatch.setattr(ipp, "ask", pretend)

    async def go():
        """Watch a printer and a plug."""
        checks = [{"id": "a", "name": "Office printer", "host": "127.0.0.1", "mac": "00:80:77:0a:0b:0c"}, {"id": "b", "name": "Desk plug", "host": "127.0.0.1"}]
        one = WatchedCollector(checks, [], lambda where: ("ok", ""), DEFAULTS, lambda device: "printer" in device.name)
        try:
            return await one.collect()
        finally:
            await one.close()
    printer, plug = asyncio.run(go())
    assert asked == ["127.0.0.1"] and printer.info["Model"] == "Brother HL-L2350DW" and printer.info["MAC"] == "00:80:77:0a:0b:0c" and "Model" not in plug.info
