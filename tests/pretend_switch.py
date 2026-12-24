"""
A pretend switch that answers SNMP questions, for the tests.

What it does:
    Listens on a spare port of this machine and answers "give me this" and
    "what comes next?" from a list of headings and answers, the way a switch
    does. office_switch() makes the list for a small one: eight ports, a few
    things plugged in, and whatever the test wants to change.
What uses it: tests/conftest.py, for the tests of switches and of what's in each port.
What it needs: the pysnmp library, for reading and writing the messages.
"""

import bisect
import socket
import threading

from pyasn1.codec.ber import decoder, encoder
from pysnmp.proto import api
from pysnmp.proto.rfc1902 import Counter32, Counter64, Gauge32, Integer32, ObjectIdentifier, OctetString, TimeTicks

V2 = api.PROTOCOL_MODULES[api.SNMP_VERSION_2C]
PRINTER, PHONE, SHED = "00:80:77:aa:bb:01", "80:5e:c0:aa:bb:02", "00:80:77:aa:bb:03"  # what's plugged into ports 1, 2 and 8


class PretendSwitch:
    """Answers questions from `answers` ({"1.3.6...": value}) to anyone who uses the right name."""

    def __init__(self, answers: dict, name: str = "looking-only"):
        """Start listening on a free port."""
        self.name, self.asked = name, 0
        self.change(answers)
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def change(self, answers: dict) -> None:
        """Use these answers from now on."""
        self.answers = {tuple(int(n) for n in heading.split(".")): value for heading, value in answers.items()}
        self.order = sorted(self.answers)

    def _serve(self) -> None:
        """Answer until the socket is closed."""
        while True:
            try:
                data, asker = self.socket.recvfrom(65535)
            except OSError:
                return
            message, _ = decoder.decode(data, asn1Spec=V2.Message())
            if bytes(V2.apiMessage.get_community(message)).decode() != self.name:
                continue  # the wrong name: a real switch says nothing at all
            self.asked += 1
            self.socket.sendto(encoder.encode(self._answer(message)), asker)

    def _answer(self, message):
        """The answer to one message."""
        reply = V2.apiMessage.get_response(message)
        question, lines = V2.apiMessage.get_pdu(message), []
        for heading, _ in V2.apiPDU.get_varbinds(question):
            heading = tuple(heading)
            if question.isSameTypeWith(V2.GetRequestPDU()):
                lines.append((heading, self.answers.get(heading, V2.NoSuchObject(""))))
                continue
            at = bisect.bisect_right(self.order, heading)
            for one in self.order[at:at + int(V2.apiBulkPDU.get_max_repetitions(question))] or [None]:
                lines.append((one, self.answers[one]) if one else (heading, V2.EndOfMibView("")))
        V2.apiPDU.set_varbinds(V2.apiMessage.get_pdu(reply), lines)
        return reply

    def close(self) -> None:
        """Stop answering."""
        self.socket.close()


def raw(mac: str) -> OctetString:
    """A hardware address as a switch sends it."""
    return OctetString(hexValue=mac.replace(":", ""))


def office_switch(ports: int = 8, up=(1, 2, 8), plugged: dict | None = None, names: str = "GigabitEthernet{}", version: str = "V2.80(ABTQ.0) | 08/14/2023", model: str = "GS1900-8HP",
                  own: str = "bc:cf:4f:00:00:01", traffic: int = 1_000_000, errors: dict | None = None, minutes: int = 600, maker: int = 890, powered=(2,)) -> dict:
    """What a small switch would answer. `plugged` is {hardware address: port}."""
    ticks = minutes * 6000
    answers = {"1.3.6.1.2.1.1.1.0": OctetString(model), "1.3.6.1.2.1.1.2.0": ObjectIdentifier(f"1.3.6.1.4.1.{maker}.1.15"), "1.3.6.1.2.1.1.3.0": TimeTicks(ticks),
               "1.3.6.1.2.1.1.5.0": OctetString("Office switch"), "1.3.6.1.2.1.17.1.1.0": raw(own),
               "1.3.6.1.4.1.890.1.15.3.1.6.0": OctetString(version), "1.3.6.1.4.1.890.1.15.3.1.11.0": OctetString(model), "1.3.6.1.4.1.890.1.15.3.1.12.0": OctetString("S123"),
               "1.3.6.1.4.1.890.1.15.3.2.7.0": Integer32(19), "1.3.6.1.4.1.890.1.15.3.2.5.0": Integer32(72),
               "1.3.6.1.2.1.2.2.1.3.500": Integer32(6), "1.3.6.1.2.1.31.1.1.1.1.500": OctetString("vlan20")}  # not a port on the front
    for p in range(1, ports + 1):
        on = p in up
        answers.update({
            f"1.3.6.1.2.1.2.2.1.3.{p}": Integer32(6), f"1.3.6.1.2.1.31.1.1.1.1.{p}": OctetString(names.format(p)), f"1.3.6.1.2.1.31.1.1.1.18.{p}": OctetString("To the shed" if p == 8 else ""),
            f"1.3.6.1.2.1.2.2.1.8.{p}": Integer32(1 if on else 2), f"1.3.6.1.2.1.2.2.1.9.{p}": TimeTicks(ticks - 60000 if on else 0), f"1.3.6.1.2.1.31.1.1.1.15.{p}": Gauge32((100 if p == 8 else 1000) if on else 0),
            f"1.3.6.1.2.1.31.1.1.1.6.{p}": Counter64(traffic if on else 0), f"1.3.6.1.2.1.31.1.1.1.10.{p}": Counter64(3 * traffic if on else 0),
            f"1.3.6.1.2.1.2.2.1.14.{p}": Counter32((errors or {}).get(p, 0)), f"1.3.6.1.2.1.17.1.4.1.2.{p}": Integer32(p), f"1.3.6.1.2.1.17.7.1.4.5.1.1.{p}": Gauge32(1),
            f"1.3.6.1.2.1.105.1.1.1.6.1.{p}": Integer32(3 if p in powered else 2)})
    answers["1.3.6.1.2.1.17.7.1.4.3.1.2.20"], answers["1.3.6.1.2.1.17.7.1.4.3.1.4.20"] = OctetString(hexValue="01"), OctetString(hexValue="00")  # VLAN 20 is carried on port 8
    for mac, port in (plugged or {}).items():
        answers["1.3.6.1.2.1.17.7.1.2.2.1.2.1." + ".".join(str(int(part, 16)) for part in mac.split(":"))] = Integer32(port)
    return answers
