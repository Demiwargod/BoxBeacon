"""
Tests for app/certs.py - reading certificates and deciding when to warn.

One test makes a real certificate and a real encrypted server on this machine
and reads it, so the part that talks to websites is tried for real.
"""

import asyncio
import datetime
import socket
import ssl
import threading
import time

import pytest

from app import pki
from app.certs import Certificates, check_site, judge, look, new_site

DAY = 86400
NOW = 1_800_000_000.0


def found(days, trusted=True, **more):
    return {"checked": NOW, "expires": NOW + days * DAY + 60, "issuer": "Let's Encrypt", "trusted": trusted, "problem": "", **more}


@pytest.mark.parametrize("days, added, trusted, level, words", [
    (71, True, True, "ok", "runs out in 71 days"), (14, True, True, "warn", "runs out in 14 days"),
    (1, True, True, "crit", "runs out in 1 day"), (0, True, True, "crit", "runs out today"),
    (-2, True, True, "crit", "ran out 2 days ago"), (200, True, False, "warn", "Browsers will warn"),
    (200, False, False, "ok", "runs out in 200 days"),  # a NAS that signs its own: only the date counts
    (2, True, False, "crit", "runs out in 2 days")])
def test_when_to_warn(days, added, trusted, level, words):
    got, said = judge({"added": added}, found(days, trusted), 14, 3, NOW)
    assert got == level and words in said


def test_one_that_cant_be_read_is_a_problem_only_if_you_added_it():
    broken = {"checked": NOW, "expires": None, "problem": "shop isn't answering on port 443."}
    assert judge({"added": True}, broken, 14, 3, NOW) == ("crit", "shop isn't answering on port 443.")
    assert judge({"added": False}, broken, 14, 3, NOW)[0] == "unknown"
    assert judge({"added": True}, None, 14, 3, NOW)[0] == "unknown"


@pytest.mark.parametrize("typed, host, port", [
    ("www.example.com", "www.example.com", 443), ("https://Shop.Example.com/basket?x=1", "shop.example.com", 443),
    ("nas.local:5001", "nas.local", 5001), ("192.168.1.7", "192.168.1.7", 443)])
def test_addresses_people_type(typed, host, port):
    assert check_site(typed) == (host, port)


@pytest.mark.parametrize("typed", ["", "http://example.com", "not a site", "example.com:99999", "-bad-.com", "a" * 300])
def test_mistakes_are_explained(typed):
    with pytest.raises(ValueError):
        check_site(typed)


def test_the_same_website_isnt_added_twice():
    first = new_site("Shop", "shop.example.com", [])
    with pytest.raises(ValueError, match="already"):
        new_site("Again", "https://shop.example.com/", [first])


def test_checks_when_due_and_sooner_after_a_failure():
    read = []
    answers = {"good.example": found(50), "bad.example": {"checked": NOW, "expires": None, "problem": "no"}}
    sites = Certificates(lambda: {"sites": [{"id": "1", "name": "Good", "host": "good.example", "port": 443},
                                            {"id": "2", "name": "Bad", "host": "bad.example", "port": 443}], "amber": 14, "red": 3},
                         lambda: [{"name": "Same", "host": "good.example", "port": 443}],
                         lambda host, port: read.append(host) or answers[host])
    asyncio.run(sites.check(now=NOW))
    assert read == ["good.example", "bad.example"]  # the one already used by Box Beacon is only read once
    asyncio.run(sites.check(now=NOW + 700))
    assert read[2:] == ["bad.example"]
    asyncio.run(sites.check(now=NOW + 7 * 3600))
    assert read[3:] == ["good.example", "bad.example"]
    assert [row["name"] for row in sites.rows(NOW)] == ["Bad", "Good"]


def test_reads_a_real_certificate(tmp_path):
    ca_key = pki.agent_key_from_code(pki.new_recovery_code())
    key, cert = pki.make_server_certificate(ca_key, pki.make_ca_certificate(ca_key), ["127.0.0.1"])
    (tmp_path / "k").write_text(pki.pem(key))
    (tmp_path / "c").write_text(pki.pem(cert))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "c", tmp_path / "k")
    door = socket.create_server(("127.0.0.1", 0))

    def serve():
        for _ in range(2):  # once to read it, once to see whether it's trusted
            plain, _ = door.accept()
            try:
                context.wrap_socket(plain, server_side=True).close()
            except OSError:
                pass

    threading.Thread(target=serve, daemon=True).start()
    result = look("127.0.0.1", door.getsockname()[1])
    door.close()
    assert result["problem"] == "" and result["issuer"] == "Box Beacon" and result["trusted"] is False
    assert abs(result["expires"] - cert.not_valid_after_utc.replace(tzinfo=datetime.timezone.utc).timestamp()) < 1
    assert result["renewal"] == "Renews itself"


def test_nobody_there():
    with socket.create_server(("127.0.0.1", 0)) as door:
        port = door.getsockname()[1]
    assert "isn't answering" in look("127.0.0.1", port, time.time())["problem"]
