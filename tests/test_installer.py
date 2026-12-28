"""
The one-line installer, without installing anything: everything it would run is written down instead.

tests/real_install.py does it for real, on GitHub's machines.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import socket
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.conftest import not_on_windows

pytestmark = not_on_windows  # the whole file

ROOT = Path(__file__).parent.parent


@pytest.fixture
def installer(tmp_path, monkeypatch):
    """The installer, with a folder of its own, and a list of what it ran."""
    spec = importlib.util.spec_from_file_location("installer", ROOT / "installer" / "install.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ran = []

    def pretend(*command, folder=None):
        """Write it down. `git clone` leaves a copy of what matters, and nothing was here before."""
        module.ran.append(" ".join(map(str, command)))
        if command[:2] == ("git", "clone"):
            to = Path(command[-1])
            (to / "config").mkdir(parents=True)
            for name in ("docker-compose.yml", ".env.example", "config/config.example.yaml"):
                (to / name).write_text((ROOT / name).read_text(encoding="utf-8"), encoding="utf-8")
        if command[:2] == ("docker", "inspect"):
            raise subprocess.CalledProcessError(1, command)
        return ""

    monkeypatch.setattr(module, "FOLDER", tmp_path / "boxbeacon")
    monkeypatch.setattr(module, "run", pretend)
    monkeypatch.setattr(module, "run_slowly", pretend)
    monkeypatch.setattr(module, "works", lambda *command: command[1] != "image")
    monkeypatch.setattr(module, "fetch", lambda address: json.dumps({"tag_name": "v9.9.9"}).encode())
    monkeypatch.setattr(module, "wait_for_it", lambda port: module.ran.append(f"wait for {port}"))
    monkeypatch.setattr(module, "has_systemd", lambda: True)
    monkeypatch.setattr(module, "answers", lambda address, port: True)
    monkeypatch.setattr(module.os, "geteuid", lambda: 0)
    monkeypatch.setattr(module.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(module.platform, "machine", lambda: "aarch64")
    return module


def test_all_of_it(installer, capsys):
    assert installer.main() == 0
    said = capsys.readouterr().out
    folder = installer.FOLDER
    assert (folder / "docker-compose.yml").exists() and not (folder.parent / "boxbeacon.coming").exists()
    in_order = ["git clone", "checkout --quiet v9.9.9", "docker compose build --pull", "docker compose up -d", "wait for", "boxbeacon_update.py install"]
    places = [next(i for i, line in enumerate(installer.ran) if want in line) for want in in_order]
    assert places == sorted(places)

    password = installer.setting("UI_PASSWORD")
    assert re.fullmatch(r"([a-z2-9]{4}-){3}[a-z2-9]{4}", password) and password in said
    assert f":{installer.setting('BOXBEACON_PORT')}" in said and "admin" in said
    assert re.fullmatch(r"[0-9a-f]{64}", installer.setting("AGENT_TOKEN")) and installer.setting("AGENT_TOKEN") not in said
    assert stat.S_IMODE((folder / ".env").stat().st_mode) == 0o600, "it has a password in it"
    assert stat.S_IMODE((folder / "config/config.yaml").stat().st_mode) & 0o004, "Box Beacon has to be able to read it"


def test_running_it_again_changes_nothing(installer):
    installer.main()
    env, config = installer.FOLDER / ".env", installer.FOLDER / "config/config.yaml"
    env.write_text(env.read_text().replace("UI_USERNAME=admin", "UI_USERNAME=pat"))
    before = env.read_text(), config.read_text()
    installer.ran.clear()
    assert installer.main() == 0
    assert (env.read_text(), config.read_text()) == before
    assert not any("clone" in line for line in installer.ran)


def test_carrying_on_after_stopping_halfway(installer, monkeypatch, capsys):
    """The power goes during the build. The same line again finishes it, with the same password."""
    slowly = installer.run_slowly
    monkeypatch.setattr(installer, "run_slowly", lambda *command, folder=None: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert installer.main() == 1 and "run the same line again" in capsys.readouterr().err
    password = installer.setting("UI_PASSWORD")
    monkeypatch.setattr(installer, "run_slowly", slowly)
    assert installer.main() == 0 and installer.setting("UI_PASSWORD") == password


def test_half_a_download_is_never_used(installer, monkeypatch):
    (installer.FOLDER.parent / "boxbeacon.coming" / "old").mkdir(parents=True)
    assert installer.main() == 0 and not (installer.FOLDER / "old").exists()


@pytest.mark.parametrize("change, words", [
    (lambda i, m: m.setattr(i.os, "geteuid", lambda: 1000), "needs sudo"),
    (lambda i, m: m.setattr(i.platform, "machine", lambda: "armv7l"), "64-bit"),
    (lambda i, m: m.setattr(i.struct, "calcsize", lambda _: 4), "64-bit"),
    (lambda i, m: m.setattr(i.platform, "system", lambda: "Darwin"), "for Raspberry Pi and Linux"),
    (lambda i, m: m.setattr(i.shutil, "disk_usage", lambda _: type("Disk", (), {"free": 1024 ** 3})), "1.0 GB free"),
    (lambda i, m: m.setattr(i, "where_it_is", lambda: Path("/srv/beacon")), "already on this computer, in /srv/beacon"),
    (lambda i, m: (i.FOLDER.mkdir(), (i.FOLDER / "photos").touch()), "something else in"),
    (lambda i, m: m.setattr(i, "works", lambda *c: c[1] != "info"), "isn't running"),
])
def test_it_stops_and_says_why(installer, monkeypatch, capsys, change, words):
    change(installer, monkeypatch)
    assert installer.main() == 1
    assert words in capsys.readouterr().err
    assert not (installer.FOLDER / ".env").exists() and not any(line.startswith("docker compose") for line in installer.ran)


def test_what_went_wrong_is_shown(installer, monkeypatch, capsys):
    def broken(*command, folder=None):
        raise subprocess.CalledProcessError(17, command, stderr="line one\nno space left on device\n")

    monkeypatch.setattr(installer, "run_slowly", broken)
    assert installer.main() == 1
    said = capsys.readouterr().err
    assert "docker compose build" in said and "no space left on device" in said and "same line again" in said


def test_no_internet_is_said_plainly(installer, monkeypatch, capsys):
    monkeypatch.setattr(installer, "fetch", lambda address: (_ for _ in ()).throw(OSError("Name or service not known")))
    assert installer.main() == 1 and "reach the internet" in capsys.readouterr().err


def test_docker_is_only_installed_when_its_missing(installer, monkeypatch):
    installer.get_docker()
    assert not any(line.startswith("sh ") for line in installer.ran)
    monkeypatch.setattr(installer.shutil, "which", lambda name: None if name == "docker" else f"/usr/bin/{name}")
    installer.get_docker()
    assert any(line.startswith("sh ") for line in installer.ran)


def test_a_port_in_use_is_stepped_over(installer, monkeypatch):
    monkeypatch.setattr(installer, "is_free", lambda port: port not in (8080, 8090, 8444))
    assert installer.choose_ports() == {"BOXBEACON_PORT": 8091, "BOXBEACON_AGENT_PORT": 8443, "BOXBEACON_WALL_PORT": 8082,
                                        "BOXBEACON_HTTPS_PORT": 8454, "BOXBEACON_WALL_HTTPS_PORT": 8445}


def test_it_can_tell_whether_a_port_is_in_use(installer):
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        assert not installer.is_free(other.getsockname()[1])


def test_the_settings_it_fills_in_are_all_in_the_example(installer):
    """Or they'd be left out without a word."""
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for name in ("AGENT_TOKEN", "UI_USERNAME", "UI_PASSWORD", "TZ", *installer.PORTS):
        assert re.search(rf"^{name}=", example, re.MULTILINE), name
    assert installer.fill_in("# A\nA=1\nAB=2\n", {"A": "x"}) == "# A\nA=x\nAB=2\n"


def test_finding_the_router_and_dns(installer):
    table = ("Iface\tDestination\tGateway\tFlags\n" "eth0\t0000A8C0\t00000000\t0001\n" "eth0\t00000000\t0100A8C0\t0003\n")
    assert installer.find_router(table) == "192.168.0.1" and installer.find_router("Iface\n") == ""
    assert installer.find_dns_servers("nameserver 127.0.0.53\n", "nameserver 192.168.0.1\n nameserver 192.168.0.9\nnameserver 1.1.1.1\nnameserver 172.20.0.2") \
        == ["192.168.0.1", "192.168.0.9", "172.20.0.2"]


@pytest.mark.parametrize("router, dns, names", [
    ("192.168.0.1", ["192.168.0.1", "192.168.0.9"], ["Router", "DNS server"]),
    ("192.168.0.1", ["192.168.0.8", "192.168.0.9"], ["Router", "DNS server 1", "DNS server 2"]),
    ("", [], [])])
def test_the_first_config_is_one_box_beacon_understands(installer, router, dns, names):
    settings = yaml.safe_load(installer.make_config(router, dns))
    assert [target["name"] for target in settings["ping"]["targets"]] == names
    assert set(settings) == {"general", "agents", "ping"} and settings["agents"]["token"] == "${AGENT_TOKEN}"


def test_the_time_zone(installer, tmp_path):
    (tmp_path / "etc").mkdir()
    assert installer.time_zone(tmp_path) == "UTC"
    (tmp_path / "etc/timezone").write_text("Europe/London\n")
    assert installer.time_zone(tmp_path) == "Europe/London"
    (tmp_path / "etc/timezone").write_text("Europe/London; rm -rf\n")
    assert installer.time_zone(tmp_path) == "UTC"


def test_a_download_cut_short_runs_nothing():
    """It's run straight from the internet, so nothing may happen before the very last line."""
    text = (ROOT / "installer" / "install.py").read_text(encoding="utf-8")
    assert text.rstrip().endswith('if __name__ == "__main__":\n    sys.exit(main())')
    half = text[:text.rindex("sys.exit(main())")]
    done = subprocess.run(["python3", "-"], input=half + "pass\n", capture_output=True, text=True, env={**os.environ, "PATH": "/nonexistent"}, executable="/usr/bin/python3")
    assert done.returncode == 0 and not done.stdout


def test_the_agents_container_isnt_judged_by_a_dashboard_it_doesnt_have():
    """It borrowed the image's check, which looks for a dashboard on 8080, and was "unhealthy" on any other port."""
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    assert services["agent"]["healthcheck"] == {"disable": True} and "healthcheck" not in services["boxbeacon"]
