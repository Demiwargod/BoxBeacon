"""
Asking a printer about itself, over IPP.

What it does:
    Nearly every network printer made since about 2010, on a cable or on Wi-Fi,
    answers IPP, the Internet Printing Protocol: it's how phones and tablets
    print. The same way of asking works for every make. This asks a printer its
    make and model, whether it's ready, printing or stopped, what's wrong (a
    paper jam, no paper, toner low) and how full each toner or ink is.

    A question is a web request with a few lines in IPP's own compact form:
    each line has a letter for its kind, its name and its value, each with its
    length in front. The answer comes back the same way. Nothing is ever
    printed and nothing on the printer is changed.

What uses it: app/scan.py (which printer is this?) and app/collectors/printer.py
(watching one).
What it needs: httpx.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

import httpx

PORT = 631
PLACES = ("/ipp/print", "/ipp/printer", "/ipp/port1", "/ipp")  # where printers keep it: the first is the usual one
LONGEST_ANSWER = 200_000
LONGEST_REASON = 60  # letters
GET_PRINTER_ATTRIBUTES = 0x000B
# The letters for each kind of line, from the IPP standard (RFC 8010).
CHARSET, LANGUAGE, URI, KEYWORD, END = 0x47, 0x48, 0x45, 0x44, 0x03
NUMBER, ENUM, YES_NO, WITH_LANGUAGE = 0x21, 0x23, 0x22, (0x35, 0x36)
VERSIONS = ((2, 0), (1, 1))  # a few old ones only know the second
TOO_NEW = 0x0503
WANTED = ("printer-make-and-model", "printer-info", "printer-name", "printer-state", "printer-state-reasons", "marker-names", "marker-types", "marker-levels",
          "marker-low-levels", "printer-firmware-string-version", "printer-impressions-completed")
STATES = {3: "Ready", 4: "Printing", 5: "Stopped"}
# What a printer says is wrong, in words. Each ends in -error, -warning or -report on most printers.
REASONS = {
    "media-jam": "Paper jam", "media-empty": "Out of paper", "media-needed": "Needs paper", "media-low": "Paper is low", "cover-open": "A cover is open", "door-open": "A door is open",
    "interlock-open": "A cover is open", "input-tray-missing": "A paper tray is missing", "output-tray-missing": "The output tray is missing", "output-area-full": "The output tray is full",
    "output-area-almost-full": "The output tray is nearly full", "toner-empty": "Out of toner", "toner-low": "Toner is low", "marker-supply-empty": "Out of toner or ink",
    "marker-supply-low": "Toner or ink is low", "marker-waste-full": "The waste toner box is full", "marker-waste-almost-full": "The waste toner box is nearly full",
    "opc-life-over": "The drum needs replacing", "opc-near-eol": "The drum is nearly worn out", "fuser-over-temp": "The fuser is too hot", "fuser-under-temp": "The fuser is too cold",
    "paused": "Paused", "shutdown": "Switching itself off", "offline": "Switched to offline", "developer-low": "Developer is low", "developer-empty": "Out of developer",
}
ORDINARY = {"none", "", "moving-to-paused", "connecting-to-device", "timed-out", "stopping", "stopped-partly", "spool-area-full", "cups-waiting-for-job-completed", "wifi-not-configured-report"}
# It can still print with these, or someone chose it.
STILL_PRINTS = {"media-low", "toner-low", "marker-supply-low", "output-area-almost-full", "marker-waste-almost-full", "opc-near-eol", "developer-low", "paused"}


class NotAPrinter(Exception):
    """Nothing there answers IPP. `code` is the printer's own number for why, if it gave one."""

    def __init__(self, why: str, code: int = 0):
        """`why` is in words, for the page."""
        super().__init__(why)
        self.code = code


@dataclass
class Printer:
    """What a printer says about itself."""

    model: str = ""
    state: str = ""                                          # "Ready", "Printing" or "Stopped"
    problems: list[tuple[str, bool]] = field(default_factory=list)  # (in words, True when it can't print until someone comes)
    supplies: list[tuple[str, int, int]] = field(default_factory=list)  # (name, % left, the % that counts as low)
    firmware: str = ""
    pages: int | None = None


# ------------------------------------------------------------------ the question
def _line(kind: int, name: str, value: str) -> bytes:
    """One line of a question."""
    return struct.pack(">BH", kind, len(name)) + name.encode() + struct.pack(">H", len(value.encode())) + value.encode()


def question(address: str, version: tuple[int, int] = VERSIONS[0]) -> bytes:
    """"Tell me these things about yourself", in IPP's own form. `address` is the printer's, like ipp://192.168.1.30/ipp/print."""
    lines = [_line(CHARSET, "attributes-charset", "utf-8"), _line(LANGUAGE, "attributes-natural-language", "en"), _line(URI, "printer-uri", address)]
    lines += [_line(KEYWORD, "requested-attributes" if n == 0 else "", name) for n, name in enumerate(WANTED)]
    return struct.pack(">BBHI", *version, GET_PRINTER_ATTRIBUTES, 1) + b"\x01" + b"".join(lines) + bytes([END])


# ------------------------------------------------------------------ the answer
def read_answer(data: bytes) -> dict[str, list]:
    """An answer as {name: [values]}. Raises NotAPrinter when it isn't one, or the printer wouldn't say."""
    if len(data) < 9 or data[0] not in (1, 2):
        raise NotAPrinter("That isn't an answer from a printer.")
    status = struct.unpack(">H", data[2:4])[0]
    if status > 0x00FF:
        raise NotAPrinter(f"The printer wouldn't say (IPP error {status:#06x}).", status)
    found: dict[str, list] = {}
    at, name = 8, ""
    try:
        while at < len(data) and data[at] != END:
            kind = data[at]
            at += 1
            if kind < 0x10:          # the start of a new part of the answer, not a line
                continue
            size = struct.unpack(">H", data[at:at + 2])[0]
            if size:                 # without a name of its own, it's one more value for the line before
                name = data[at + 2:at + 2 + size].decode("ascii", "replace")
            at += 2 + size
            size = struct.unpack(">H", data[at:at + 2])[0]
            value = data[at + 2:at + 2 + size]
            at += 2 + size
            if kind in (NUMBER, ENUM) and size == 4:
                found.setdefault(name, []).append(struct.unpack(">i", value)[0])
            elif kind == YES_NO:
                found.setdefault(name, []).append(value == b"\x01")
            else:
                if kind in WITH_LANGUAGE:    # the language first, then the words, each with its length in front
                    skip = 2 + struct.unpack(">H", value[:2])[0]
                    value = value[skip + 2:]
                found.setdefault(name, []).append(value.decode("utf-8", "replace").strip("\x00 "))
    except struct.error:             # cut short: what was read still counts
        pass
    return found


def in_words(reason: str) -> tuple[str, bool] | None:
    """What's wrong in words, and whether it stops the printer: "toner-low-warning" is ("Toner is low", False)."""
    plain = reason
    for ending in ("-error", "-warning", "-report"):
        plain = plain.removesuffix(ending)
    if plain in ORDINARY or reason in ORDINARY or reason.endswith("-report"):
        return None
    words = REASONS.get(plain) or plain[:LONGEST_REASON].replace("-", " ").capitalize()
    return words, plain not in STILL_PRINTS and not reason.endswith("-warning")


def supply_name(name: str, kind: str) -> str:
    """A toner's or ink's name for people: Brother calls its black toner "BK"."""
    colours = {"bk": "Black", "k": "Black", "c": "Cyan", "m": "Magenta", "y": "Yellow", "black": "Black"}
    short = colours.get(name.strip().lower(), "")
    if short:
        return f"{short} {'ink' if 'ink' in kind.lower() else 'toner'}"
    return (name.strip()[:1].upper() + name.strip()[1:40]) or "Toner"


def about(found: dict[str, list]) -> Printer:
    """A Printer from the lines of an answer."""
    def one(name: str, kind: type, default):
        """The first value of a line, if it's of the right kind."""
        value = next(iter(found.get(name, [])), default)
        return value if isinstance(value, kind) else default

    names, kinds, levels, lows = (found.get(f"marker-{part}", []) for part in ("names", "types", "levels", "low-levels"))
    supplies = []
    for n, level in enumerate(levels):
        kind = str(kinds[n]) if n < len(kinds) else ""
        if not isinstance(level, int) or not 0 <= level <= 100 or "waste" in kind:  # below 0 is how a printer says it doesn't know
            continue
        low = lows[n] if n < len(lows) and isinstance(lows[n], int) and 0 < lows[n] < 100 else 10
        supplies.append((supply_name(str(names[n]) if n < len(names) else "", kind), level, low))
    problems = dict.fromkeys(filter(None, (in_words(str(reason)) for reason in found.get("printer-state-reasons", []))))
    model = one("printer-make-and-model", str, "") or one("printer-info", str, "") or one("printer-name", str, "")
    pages = one("printer-impressions-completed", int, None)
    return Printer(model=re.sub(r"\s+series$", "", model, flags=re.IGNORECASE)[:80], state=STATES.get(one("printer-state", int, 0), ""), problems=list(problems)[:6], supplies=supplies[:12],
                   firmware=one("printer-firmware-string-version", str, "")[:40], pages=pages if pages and pages > 0 else None)


async def ask(client: httpx.AsyncClient, host: str, port: int = PORT) -> Printer:
    """Ask the printer at an address about itself. Raises NotAPrinter if nothing there answers."""
    why = NotAPrinter("Nothing there answers the way printers do.")
    for scheme in ("http", "https"):  # a few only answer over an encrypted connection
        for place, version in [(place, version) for place in PLACES for version in VERSIONS]:
            if version != VERSIONS[0] and why.code != TOO_NEW:
                continue                # it understood the newer way of asking: the older one won't change its mind
            try:
                data = await _post(client, f"{scheme}://{host}:{port}{place}", question(f"ipp://{host}:{port}{place}", version))
            except httpx.HTTPError as problem:
                why = NotAPrinter(f"It didn't answer ({type(problem).__name__}).")
                break                   # nobody's there by this way: asking for another page won't help
            try:
                return about(read_answer(data))
            except NotAPrinter as problem:
                why = problem
    raise why


async def _post(client: httpx.AsyncClient, address: str, content: bytes) -> bytes:
    """Send a question and return the answer, or as much of it as anyone could need. Empty for a page that isn't there.

    It's asked for, and read, just as it was sent. A small answer that's been squeezed could open out into one
    big enough to fill a Pi's memory, and printers have no reason to squeeze a page of text.
    """
    data = b""
    async with client.stream("POST", address, content=content, headers={"Content-Type": "application/ipp", "Accept-Encoding": "identity"}) as answer:
        if answer.status_code != 200:
            return data
        async for piece in answer.aiter_raw():
            data += piece
            if len(data) > LONGEST_ANSWER:
                break
    return data
