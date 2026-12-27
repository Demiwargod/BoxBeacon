"""
Asking a DNS server a real question: "where is example.com?"

DNS turns names into addresses, so when it stops, nothing seems to work. Knowing
that something is listening on port 53 isn't enough: AdGuard, Pi-hole or a
router can still be listening long after it has stopped finding anything. So
this asks it to look up a name, the way every PC and phone does, and times that.

One slow answer means nothing. A single packet gets lost now and then on any
network, and waiting to send it again takes a whole second. So a question that's
lost or slow is asked again straight away, and the better answer counts. When it
happens often, that's a fault worth hearing about, so LostQuestions keeps count.

What uses it: app/collectors/ping.py, for anything watched on port 53.
What it needs: nothing but Python.
"""

from __future__ import annotations

import asyncio
import secrets
import socket
import struct
import time
from collections import deque
from typing import NamedTuple

PORT = 53
ASK_FOR = "example.com"     # set aside for uses like this one by the people who look after internet names
WAITS = (2.0, 3.0)          # seconds to wait for the first try, and for the second
WAIT_TCP = 4.0

# What a DNS server can say
FOUND = "found"             # it looked the name up (even if the answer is that there's no such name)
COULD_NOT = "could not"     # it tried, and couldn't find out
WILL_NOT = "will not"       # it doesn't look things up for this machine


class Answer(NamedTuple):
    """What came back from a DNS server, and what it took to get it."""

    said: str
    ms: float | None    # None when it never answered
    lost: bool          # nobody answered the first time, but the second worked
    over_tcp: bool      # it only answered the way that hardly anything asks


def question(name: str, number: int) -> bytes:
    """The packet that asks for a name's address. `number` comes back in the answer, so we know it's ours."""
    head = struct.pack(">HHHHHH", number, 0x0100, 1, 0, 0, 0)  # 0x0100: "please look it up for me"
    words = b"".join(bytes([len(word)]) + word for word in name.rstrip(".").encode("idna").split(b"."))
    return head + words + b"\0" + struct.pack(">HH", 1, 1)  # an ordinary address, on the internet


def understand(packet: bytes, number: int) -> str | None:
    """What an answer says, or None if it isn't the answer to our question."""
    if len(packet) < 12 or packet[:2] != struct.pack(">H", number) or not packet[2] & 0x80:
        return None
    return {2: COULD_NOT, 5: WILL_NOT}.get(packet[3] & 0x0F, FOUND)


class _Listener(asyncio.DatagramProtocol):
    """Waits for the answer to one question, and takes no notice of anything else."""

    def __init__(self, number: int):
        self.number = number
        self.said: asyncio.Future = asyncio.get_running_loop().create_future()

    def datagram_received(self, data: bytes, _address) -> None:
        """A packet has arrived: keep it if it's our answer."""
        said = understand(data, self.number)
        if said and not self.said.done():
            self.said.set_result(said)

    def error_received(self, problem: OSError) -> None:
        """The machine says nothing is listening there."""
        if not self.said.done():
            self.said.set_exception(problem)


async def _ask_udp(host: str, port: int, name: str, wait: float) -> tuple[str, float]:
    """Ask once the usual way, over UDP. Returns what it said and how long that took, in milliseconds."""
    number = secrets.randbelow(65536)
    line, listener = await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: _Listener(number), remote_addr=(host, port))
    try:
        start = time.perf_counter()
        line.sendto(question(name, number))
        said = await asyncio.wait_for(listener.said, wait)
        return said, (time.perf_counter() - start) * 1000
    finally:
        line.close()


async def _ask_tcp(host: str, port: int, name: str) -> tuple[str, float]:
    """Ask once over TCP, where each message has its length in front of it."""
    number = secrets.randbelow(65536)
    start = time.perf_counter()
    reader, writer = await asyncio.open_connection(host, port)
    try:
        packet = question(name, number)
        writer.write(struct.pack(">H", len(packet)) + packet)
        await writer.drain()
        size = struct.unpack(">H", await reader.readexactly(2))[0]
        said = understand(await reader.readexactly(size), number)
    finally:
        writer.close()
    if said is None:
        raise ValueError("That wasn't an answer to a DNS question")
    return said, (time.perf_counter() - start) * 1000


async def look_up(host: str, port: int = PORT, name: str = ASK_FOR, slow: float = 100) -> Answer:
    """Ask a DNS server to look up a name, twice if need be.

    `slow` is how many milliseconds is worth asking again for. Raises OSError or
    TimeoutError when there's nothing listening at all.
    """
    best, lost = None, False
    for attempt, wait in enumerate(WAITS):
        try:
            said, ms = await _ask_udp(host, port, name, wait)
        except socket.gaierror:
            raise  # the server's own name couldn't be found, so asking again won't help
        except asyncio.TimeoutError:
            lost = lost or attempt == 0
            continue
        except OSError:
            continue
        if best is None or (said != COULD_NOT, -ms) > (best.said != COULD_NOT, -best.ms):
            best = Answer(said, ms, lost, False)
        if said != COULD_NOT and ms < slow:
            break
    if best:
        return best._replace(lost=lost)
    # Silence. Is it off, or is it on and stuck? Some say nothing at all while they wait for a server of their own that has gone.
    try:
        said, ms = await asyncio.wait_for(_ask_tcp(host, port, name), WAIT_TCP)
        if said == FOUND:
            return Answer(said, ms, False, True)
    except (ValueError, asyncio.IncompleteReadError, ConnectionResetError):
        pass  # it's on, and that's all it can do
    except asyncio.TimeoutError:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 2)  # raises if it's off
        writer.close()
    return Answer(COULD_NOT, None, False, False)


class LostQuestions:
    """Counts how often a DNS server had to be asked twice, over about the last half hour."""

    LATEST = 30         # how many questions are looked at
    ENOUGH = 10         # fewer than this proves nothing
    TOO_MANY = 0.2      # one in five is worth a warning...
    FEW_AGAIN = 0.1     # ...which stays until it's under one in ten, so it doesn't come and go

    def __init__(self) -> None:
        self.asked: deque[bool] = deque(maxlen=self.LATEST)
        self.bad = False
        self.has_answered = False  # the usual way, over UDP, since Box Beacon started

    def add(self, lost: bool) -> tuple[bool, str]:
        """Note one more question. Returns whether too many are being lost, and that in words."""
        self.asked.append(lost)
        count, total = sum(self.asked), len(self.asked)
        if total >= self.ENOUGH:
            self.bad = count / total >= (self.FEW_AGAIN if self.bad else self.TOO_MANY)
        if not count:
            return self.bad, "None"
        return self.bad, f"{count} of the last {total} had to be asked again"
