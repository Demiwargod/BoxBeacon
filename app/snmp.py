"""
Asking a switch questions, over SNMP.

What it does:
    SNMP is how nearly every managed switch answers questions about itself. The
    questions are numbered headings that every make shares: 1.3.6.1.2.1.2.2.1.8,
    for example, is "which of your ports are up?". This file sends a question and
    turns the answer into plain Python: whole numbers, bytes and text.

    It can only read. SNMP also has a way to change a switch, and there is
    nothing in Box Beacon that uses it.

    Who is asking is shown by a name (switches call it a "community"), which
    works like a password for looking. A switch that doesn't know the name says
    nothing at all, so a wrong name and a switch with SNMP turned off look the
    same: no answer.

What uses it: app/switch_ports.py, app/collectors/switch.py and app/switch_finder.py.
What it needs: the pysnmp library, and to reach the switch on UDP port 161.
"""

from __future__ import annotations

from pyasn1.type.univ import OctetString
from pysnmp.hlapi.v3arch.asyncio import (CommunityData, ContextData, ObjectIdentity, ObjectType, SnmpEngine, UdpTransportTarget,
                                         bulk_walk_cmd, get_cmd)

PORT = 161
AT_A_TIME = 25     # lines in one answer: more than this and some older switches cut the answer short
MAX_LINES = 20000  # far more than any switch has; stops a faulty one from talking for ever


class NoAnswer(Exception):
    """The switch didn't answer: it's off, SNMP is switched off, or it doesn't know the name."""


def plain(value):
    """An answer as a whole number, bytes or text, or None when the switch has nothing to say."""
    kind = value.__class__.__name__
    if kind in ("NoSuchObject", "NoSuchInstance", "EndOfMibView", "Null"):
        return None
    if kind in ("ObjectIdentifier", "ObjectIdentity", "IpAddress"):
        return value.prettyPrint()
    # Text stays as it is, even when it's all digits: a serial number can start with zeros, and they matter.
    return bytes(value) if isinstance(value, OctetString) else int(value)


def words(value) -> str:
    """An answer as tidy text. Switches pad names with spaces and zeros, and older ones don't use UTF-8."""
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            value = value.decode("latin-1")
    text = "".join(c if c.isprintable() else " " for c in str("" if value is None else value))
    return " ".join(text.split())


class Snmp:
    """Asks questions. One of these can ask any number of switches; close() it when done."""

    def __init__(self, timeout: float = 3, tries: int = 2, port: int = PORT):
        """How long to wait for each answer, and how many times to ask."""
        self.timeout, self.tries, self.port = timeout, tries, port
        self.engine: SnmpEngine | None = None

    async def _where(self, host: str) -> UdpTransportTarget:
        """The address in the form the library wants."""
        if self.engine is None:
            self.engine = SnmpEngine()
        return await UdpTransportTarget.create((host, self.port), timeout=self.timeout, retries=self.tries - 1)

    async def get(self, host: str, name: str, *headings: str) -> list:
        """One answer for each heading, None where the switch doesn't have it."""
        where = await self._where(host)
        problem, refused, _, lines = await get_cmd(
            self.engine, CommunityData(name, mpModel=1), where, ContextData(), *(ObjectType(ObjectIdentity(h)) for h in headings), lookupMib=False)
        if problem:
            raise NoAnswer(str(problem))
        return [None] * len(headings) if refused else [plain(value) for _, value in lines]

    async def walk(self, host: str, name: str, heading: str) -> dict[str, object]:
        """Everything under one heading: what comes after the heading (a port's number, say) -> the answer."""
        where, found = await self._where(host), {}
        async for problem, refused, _, lines in bulk_walk_cmd(
                self.engine, CommunityData(name, mpModel=1), where, ContextData(), 0, AT_A_TIME, ObjectType(ObjectIdentity(heading)),
                lexicographicMode=False, lookupMib=False, maxRows=MAX_LINES):
            if problem:
                raise NoAnswer(str(problem))
            if refused:
                break
            for line, value in lines:
                line, value = str(line), plain(value)
                if line.startswith(heading + ".") and value is not None:
                    found[line[len(heading) + 1:]] = value
        return found

    def close(self) -> None:
        """Let go of the network connection."""
        if self.engine is not None:
            self.engine.close_dispatcher()
            self.engine = None
