"""What differs between Linux and Windows: ping, the neighbours, and what someone is told to do."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app import files, this_computer
from app.this_computer import how_to, neighbours, ping, ping_command, read_windows_neighbours, understand_ping

ENGLISH = "\r\nPinging 192.168.1.20 with 32 bytes of data:\r\nReply from 192.168.1.20: bytes=32 time=4ms TTL=64\r\n\r\n    Minimum = 4ms, Maximum = 4ms, Average = 4ms\r\n"
GERMAN = "\r\nAntwort von 192.168.1.20: Bytes=32 Zeit<1ms TTL=64\r\n"
NOBODY = "\r\nReply from 192.168.1.5: Destination host unreachable.\r\n\r\n    Packets: Sent = 1, Received = 1, Lost = 0 (0% loss),\r\n"


def test_each_system_has_its_own_ping():
    assert ping_command("192.168.1.20", 2, windows=True) == ["ping", "-n", "1", "-w", "2000", "192.168.1.20"]
    assert ping_command("192.168.1.20", 2, windows=False) == ["ping", "-c", "1", "-W", "2", "192.168.1.20"]


@pytest.mark.parametrize("code, said, answer", [
    (0, ENGLISH, (True, 4)), (0, GERMAN, (True, 1)), (0, "Reply from ::1: time<1ms", (True, 1)),
    (0, NOBODY, (False, None)),  # Windows says 0, all is well, when it's the router that answered to say nobody's there
    (1, "Request timed out.", (False, None))])
def test_what_windows_says(code, said, answer):
    assert understand_ping(code, said, windows=True) == answer


def test_what_linux_says():
    assert understand_ping(0, "64 bytes from 192.168.1.20: icmp_seq=1 ttl=64 time=0.423 ms\n", windows=False) == (True, 0.423)
    assert understand_ping(1, "1 packets transmitted, 0 received, 100% packet loss, time 0ms\n", windows=False) == (False, None)


def test_a_real_ping():
    try:
        answered, ms = asyncio.run(ping("127.0.0.1"))
    except RuntimeError:
        pytest.skip("there's no ping command here")
    assert answered and ms < 1000


def test_no_ping_command_is_said_plainly(monkeypatch):
    monkeypatch.setattr(this_computer.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="not installed"):
        asyncio.run(ping("127.0.0.1"))


def test_reads_linuxs_own_list(tmp_path, monkeypatch):
    monkeypatch.setattr(this_computer, "WINDOWS", False)
    (tmp_path / "arp").write_text("IP address  HW type  Flags  HW address  Mask  Device\n"
                                  "192.168.1.33  0x1  0x2  00:80:77:11:22:33  *  eth0\n192.168.1.44  0x1  0x0  00:00:00:00:00:00  *  eth0\n")
    assert neighbours(str(tmp_path / "arp")) == [{"ip": "192.168.1.33", "mac": "00:80:77:11:22:33"}]
    assert neighbours(str(tmp_path / "nothing")) == []


def test_reads_windowss_list_in_any_language():
    said = ("\r\nSchnittstelle: 192.168.1.5 --- 0x7\r\n  Internetadresse       Physische Adresse     Typ\r\n"
            "  192.168.1.1           9C-05-D6-11-22-33     dynamisch\r\n  192.168.1.255         ff-ff-ff-ff-ff-ff     statisch\r\n"
            "  224.0.0.22            01-00-5e-00-00-16     statisch\r\n")
    assert read_windows_neighbours(said) == [{"ip": "192.168.1.1", "mac": "9c:05:d6:11:22:33"}]


def test_what_to_do_is_right_for_the_system(monkeypatch):
    monkeypatch.delenv("BOXBEACON_ENV_FILE", raising=False)
    assert "docker" in how_to(windows=False)["restart"]
    windows = how_to(windows=True)
    assert windows["windows"] and "docker" not in str(windows).lower() and windows["env"].endswith(".env")


def test_a_file_thats_being_read_just_then_is_tried_again(tmp_path, monkeypatch):
    """A virus checker on Windows opens a file the moment it's written, and nobody can put a new one in its place until it's done."""
    tries, real = [], files.Path.replace

    def busy_twice(self, target):
        tries.append(target)
        if len(tries) < 3:
            raise PermissionError("in use")
        return real(self, target)

    monkeypatch.setattr(files.Path, "replace", busy_twice)
    monkeypatch.setattr(files, "time", SimpleNamespace(sleep=lambda seconds: None))
    files.write_private(tmp_path / "settings.json", "{}")
    assert (tmp_path / "settings.json").read_text() == "{}" and len(tries) == 3
