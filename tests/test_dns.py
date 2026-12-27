"""
A DNS server is asked a real question, and twice before anyone's told it's slow.

The servers here are pretend ones on this machine. Each one misbehaves in its own way.
"""

from __future__ import annotations

import asyncio
import copy
import struct

import pytest

from app import meanings
from app.collectors import dns
from app.collectors.ping import PingCollector
from app.config import DEFAULTS
from app.models import Status


class Pretend(asyncio.DatagramProtocol):
    """A DNS server that does as it's told. `plan` has one word for each question: what to do with it. The last goes on for ever."""

    def __init__(self, *plan: str):
        self.plan, self.asked = list(plan), []

    def connection_made(self, line) -> None:
        self.line = line

    def next_move(self, packet: bytes) -> str:
        """What to do with this question."""
        self.asked.append(packet)
        return self.plan.pop(0) if len(self.plan) > 1 else self.plan[0]

    def reply_to(self, packet: bytes, move: str) -> bytes:
        """The answer, with the number that says how it went."""
        code = {"nothing by that name": 3, "could not": 2, "will not": 5}.get(move, 0)
        number = b"\xff\xff" if move == "somebody else's" else packet[:2]
        return number + bytes([0x81, 0x80 | code]) + packet[4:]

    def datagram_received(self, packet: bytes, address) -> None:
        move = self.next_move(packet)
        if move == "lose it":
            return
        asyncio.get_running_loop().call_later(0.15 if move == "slowly" else 0, self.line.sendto, self.reply_to(packet, move), address)

    async def over_tcp(self, reader, writer) -> None:
        """The same, for a question over TCP."""
        packet = await reader.readexactly(struct.unpack(">H", await reader.readexactly(2))[0])
        move = self.next_move(packet)
        if move == "hang up":
            writer.close()
        elif move != "lose it":
            answer = self.reply_to(packet, move)
            writer.write(struct.pack(">H", len(answer)) + answer)


def ask(udp: Pretend | None = None, tcp: Pretend | None = None, monkeypatch=None):
    """Start the pretend servers, ask them, and stop them. Returns the answer."""
    async def go():
        loop, port, line, server = asyncio.get_running_loop(), 0, None, None
        if udp:
            line, _ = await loop.create_datagram_endpoint(lambda: udp, local_addr=("127.0.0.1", 0))
            port = line.get_extra_info("sockname")[1]
        if tcp:
            server = await asyncio.start_server(tcp.over_tcp, "127.0.0.1", port)
            port = server.sockets[0].getsockname()[1]
        try:
            return await dns.look_up("127.0.0.1", port or 9, slow=100)
        finally:
            if line:
                line.close()
            if server:
                server.close()
    return asyncio.run(go())


@pytest.fixture(autouse=True)
def in_a_hurry(monkeypatch):
    """The waits, a good deal shorter."""
    monkeypatch.setattr(dns, "WAITS", (0.3, 0.3))
    monkeypatch.setattr(dns, "WAIT_TCP", 0.3)


def test_the_question_is_the_one_every_computer_asks():
    packet = dns.question("example.com", 0x1234)
    assert packet == bytes.fromhex("1234 0100 0001 0000 0000 0000 07 6578616d706c65 03 636f6d 00 0001 0001".replace(" ", ""))


def test_only_the_answer_to_our_own_question_counts():
    asked = dns.question("example.com", 7)
    answer = asked[:2] + b"\x81\x80" + asked[4:]
    assert dns.understand(answer, 7) == dns.FOUND
    assert dns.understand(answer, 8) is None and dns.understand(asked, 7) is None and dns.understand(b"\0\7", 7) is None


def test_a_good_server_is_asked_once():
    server = Pretend("answer")
    answer = ask(server)
    assert answer.said == dns.FOUND and not answer.lost and not answer.over_tcp and answer.ms < 100
    assert len(server.asked) == 1


def test_no_such_name_is_a_good_answer_too():
    """It means the server went and found out. Networks with only names of their own say this."""
    assert ask(Pretend("nothing by that name")).said == dns.FOUND


def test_a_lost_question_is_asked_again_and_isnt_called_slow():
    server = Pretend("lose it", "answer")
    answer = ask(server)
    assert answer.lost and answer.ms < 100, "it's the second answer that's timed, without the wait before it"
    assert len(server.asked) == 2


def test_one_slow_answer_is_asked_again():
    server = Pretend("slowly", "answer")
    answer = ask(server)
    assert answer.ms < 100 and not answer.lost and len(server.asked) == 2


def test_slow_twice_is_slow():
    answer = ask(Pretend("slowly"))
    assert answer.ms >= 100 and not answer.lost


def test_a_wrong_number_is_ignored():
    """Somebody else's answer isn't ours, however quickly it comes."""
    assert ask(Pretend("somebody else's", "answer")).lost


def test_a_server_that_cant_look_up():
    server = Pretend("could not")
    assert ask(server).said == dns.COULD_NOT and len(server.asked) == 2
    assert ask(Pretend("could not", "answer")).said == dns.FOUND, "it may just have been busy"
    assert ask(Pretend("will not")).said == dns.WILL_NOT


def test_the_ways_of_being_half_open():
    assert ask(tcp=Pretend("answer")).over_tcp
    for stuck in ("lose it", "hang up", "could not", "will not"):  # "will not" is what a real one says when its own servers have gone
        answer = ask(Pretend("lose it"), Pretend(stuck))
        assert answer == (dns.COULD_NOT, None, False, False), "it's on, but stuck"
    with pytest.raises(OSError):
        ask()


def test_losing_a_few_is_normal_and_losing_many_is_a_fault():
    count = dns.LostQuestions()
    assert count.add(False) == (False, "None")
    assert count.add(True) == (False, "1 of the last 2 had to be asked again"), "too soon to say"
    for _ in range(28):
        bad, words = count.add(False)
    assert not bad and words == "1 of the last 30 had to be asked again"
    for _ in range(6):
        bad, words = count.add(True)
    assert bad and words == "6 of the last 30 had to be asked again"
    said = [count.add(False)[0] for _ in range(30)]
    assert said[0] and not said[-1] and sum(1 for a, b in zip(said, said[1:]) if a != b) == 1, "it clears once, and doesn't come and go"


# ---- on the card
def card(monkeypatch, answer, target=None, times: int = 1):
    """The card for a DNS server that gave this answer."""
    asked = []

    async def pretend(host, port=53, name=dns.ASK_FOR, slow=100):
        asked.append((host, name, slow))
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(dns, "look_up", pretend)
    collector = PingCollector({"targets": [target or {"name": "Office DNS", "host": "192.0.2.53", "port": 53}]}, copy.deepcopy(DEFAULTS))

    async def go():
        for _ in range(times):
            devices = await collector.collect()
        await collector.close()
        return devices[0]

    device = asyncio.run(go())
    return device, {check.name: check for check in device.checks}, asked


@pytest.mark.parametrize("answer, status, words", [
    (dns.Answer(dns.FOUND, 8, False, False), Status.OK, "Looks names up (8 ms)"),
    (dns.Answer(dns.WILL_NOT, 8, False, False), Status.WARN, "It won't look names up for Box Beacon"),
    (dns.Answer(dns.COULD_NOT, 8, False, False), Status.CRIT, "It's on, but it can't look names up"),
    (dns.Answer(dns.COULD_NOT, None, False, False), Status.CRIT, "It's on, but it can't look names up"),
    (dns.Answer(dns.FOUND, 8, False, True), Status.WARN, "It only answers over TCP, and most things ask over UDP"),
    (ConnectionRefusedError(), Status.CRIT, "Port 53 closed or not answering"),
    (TimeoutError(), Status.CRIT, "Port 53 closed or not answering"),
    (OSError("No route to host"), Status.CRIT, "Can't connect - host down or wrong address"),
])
def test_what_the_card_says(monkeypatch, answer, status, words):
    device, checks, _ = card(monkeypatch, answer)
    assert (checks["Reachable"].status, checks["Reachable"].detail) == (status, words)
    assert device.info["Address"] == "192.0.2.53:53"
    if status != Status.OK:  # and everything that can go wrong is explained in words of its own
        told = meanings.explain("Reachable", words, "server")
        assert told and "couldn't be reached" not in str(told)


def test_a_server_that_keeps_losing_questions(monkeypatch):
    _, checks, _ = card(monkeypatch, dns.Answer(dns.FOUND, 8, True, False), times=12)
    assert checks["Reachable"].status == checks["Latency"].status == Status.OK
    assert checks["Lost questions"].status == Status.WARN and checks["Lost questions"].detail.startswith("12 of the last 12")
    assert "cable" in str(meanings.explain("Lost questions", checks["Lost questions"].detail, "server"))


def test_losing_both_questions_isnt_a_blocked_port(monkeypatch):
    """Once it has answered over UDP, needing TCP only means that both questions got lost."""
    collector = PingCollector({"targets": [{"name": "Office DNS", "host": "192.0.2.53", "port": 53}]}, copy.deepcopy(DEFAULTS))
    answers = [dns.Answer(dns.FOUND, 8, False, False), dns.Answer(dns.FOUND, 9, False, True)]

    async def pretend(*_, **__):
        return answers.pop(0)

    monkeypatch.setattr(dns, "look_up", pretend)
    asyncio.run(collector.collect())
    checks = {check.name: check for check in asyncio.run(collector.collect())[0].checks}
    assert checks["Reachable"].status == Status.OK and checks["Lost questions"].detail == "1 of the last 2 had to be asked again"


def test_a_network_with_only_names_of_its_own(monkeypatch):
    target = {"name": "Office DNS", "host": "192.0.2.53", "port": "53", "ask": "fileserver.example.lan"}
    _, _, asked = card(monkeypatch, dns.Answer(dns.FOUND, 8, False, False), target)
    assert asked == [("192.0.2.53", "fileserver.example.lan", 100)]
