#!/usr/bin/env python3
"""
Box Beacon installer - puts Box Beacon on a Raspberry Pi or any Linux computer, with one line:

    curl -fsSL https://boxbeacon.co.uk/install | sudo python3 -

What it does:
      1. checks the machine: 64-bit, enough room, and that Box Beacon isn't here already;
      2. installs git and Docker, if they're missing;
      3. downloads the newest published version into /opt/boxbeacon;
      4. makes the settings: a password, a token for the agents, ports that
         nothing else is using, and the router and DNS servers to watch;
      5. builds it and starts it;
      6. switches on automatic updates, and shows the address and the password.

    It asks nothing. If it's stopped halfway, or something goes wrong, run the
    same line again: it carries on from where it was, and never replaces a
    password, a setting or any data.

What uses it: the line above. The website hands out the copy from the newest release.
              The Windows installer (installer/windows) borrows its choice of ports, password and first settings.
What it needs: Python 3 (built into Raspberry Pi OS, Debian and Ubuntu), and the
internet. Only the Python standard library is used, so there is nothing to install first.
"""

from __future__ import annotations

import json
import os
import platform
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

LINE = "curl -fsSL https://boxbeacon.co.uk/install | sudo python3 -"
HELP = "If you're stuck, ask us at https://boxbeacon.co.uk/support and paste in what it says here."
FOLDER = Path("/opt/boxbeacon")
REPO = "Demiwargod/BoxBeacon"
# Only for our own tests: another place to download from, and one exact version.
SOURCE = os.environ.get("BOXBEACON_SOURCE", f"https://github.com/{REPO}.git")
VERSION = os.environ.get("BOXBEACON_VERSION", "")

STEPS = 6
ROOM_NEEDED = 2 * 1024 ** 3     # bytes: the download, what it's built from, and somewhere to start
START_WAIT = 5 * 60             # seconds it gets to start answering
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # without the ones that look like each other, such as l and 1

# The name of each port in .env, and the number we'd like. If that's taken, the next free one from the second number up.
PORTS = {
    "BOXBEACON_PORT": (8080, 8090),
    "BOXBEACON_AGENT_PORT": (8443, 8453),
    "BOXBEACON_WALL_PORT": (8082, 8092),
    "BOXBEACON_HTTPS_PORT": (8444, 8454),
    "BOXBEACON_WALL_HTTPS_PORT": (8445, 8455),
}


class Stop(Exception):
    """Something the person has to put right. Its words say what, and what to do."""


# ------------------------------------------------------------------ small helpers
def step(number: int, words: str) -> None:
    """Say which step this is."""
    print(f"\n{number} of {STEPS}  {words}", flush=True)


def say(words: str) -> None:
    """One more thing about this step."""
    print(f"        {words}", flush=True)


def run(*command: str, folder: Path | None = None) -> str:
    """Run a command and return what it said. Raises CalledProcessError if it fails, and FileNotFoundError if there's no such command."""
    return subprocess.run(command, cwd=folder, check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()


def works(*command: str) -> bool:
    """True if this command is here and does what it should."""
    try:
        run(*command)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def run_slowly(*command: str, folder: Path | None = None) -> None:
    """Run something that takes minutes, with a dot every ten seconds so it's clear that it's still going."""
    with tempfile.TemporaryFile("w+") as said:
        job = subprocess.Popen(command, cwd=folder, stdout=said, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True)
        dots = 0
        while True:
            try:
                job.wait(10)
                break
            except subprocess.TimeoutExpired:
                print("." if dots else "        .", end="", flush=True)
                dots += 1
        if dots:
            print(flush=True)
        if job.returncode:
            said.seek(0)
            raise subprocess.CalledProcessError(job.returncode, command, stderr=said.read())


def fetch(address: str) -> bytes:
    """Download something small."""
    request = urllib.request.Request(address, headers={"User-Agent": "boxbeacon-installer"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return answer.read()


def has_systemd() -> bool:
    """Most Linux computers use systemd to start things. Without it there are no automatic updates."""
    return Path("/run/systemd/system").exists()


# ------------------------------------------------------------------ 1: the machine
def check_machine() -> None:
    """Stop now, before anything is changed, if Box Beacon can't run here."""
    if platform.system() != "Linux":
        raise Stop("This installer is for Raspberry Pi and Linux. For anything else, see https://boxbeacon.co.uk/guide/install")
    if os.geteuid() != 0:
        raise Stop(f"It needs sudo, to install Docker and start by itself. Paste the whole line:\n\n    {LINE}")
    # A Pi can have a 64-bit processor with a 32-bit system on it. Python knows which it was made for.
    if platform.machine() not in ("aarch64", "arm64", "x86_64", "amd64") or struct.calcsize("P") != 8:
        raise Stop("This computer has a 32-bit system, and Box Beacon needs a 64-bit one.\n"
                   "On a Raspberry Pi 4 or 5, write Raspberry Pi OS (64-bit) to the card with Raspberry Pi Imager, then try again.")
    room = shutil.disk_usage(FOLDER.parent if FOLDER.parent.exists() else "/").free
    if room < ROOM_NEEDED and not (FOLDER / ".env").exists():
        raise Stop(f"There's only {room / 1024 ** 3:.1f} GB free, and Box Beacon needs {ROOM_NEEDED // 1024 ** 3} GB. Make some room, then try again.")


def where_it_is() -> Path | None:
    """The folder of a Box Beacon that's already on this machine, or None. It may be one that was put here by hand."""
    try:
        found = run("docker", "inspect", "--format", '{{index .Config.Labels "com.docker.compose.project.working_dir"}}', "boxbeacon")
    except (OSError, subprocess.CalledProcessError):
        return None
    return Path(found) if found else Path("a folder it doesn't say")


# ------------------------------------------------------------------ 2: what it needs
def install_package(name: str) -> None:
    """Install something with whichever program this Linux uses for that."""
    if shutil.which("apt-get"):
        run("apt-get", "update", "-qq")
        run("apt-get", "install", "-y", "-qq", name)
    elif shutil.which("dnf"):
        run("dnf", "install", "-y", "-q", name)
    else:
        raise Stop(f"{name} is missing, and this installer doesn't know how to add it on this kind of Linux. Install {name}, then try again.")


def get_docker() -> None:
    """Install Docker with Docker's own installer, unless it's here, and make sure it's running."""
    if not shutil.which("docker"):
        say("Docker isn't here yet, so this installs it with Docker's own installer. It takes a few minutes.")
        with tempfile.NamedTemporaryFile(suffix=".sh") as script:
            script.write(fetch("https://get.docker.com"))
            script.flush()
            run_slowly("sh", script.name)
    if has_systemd():
        run("systemctl", "enable", "--now", "docker")
    if not works("docker", "info"):
        raise Stop("Docker is installed, but it isn't running. Restart this computer, then try again.")
    if not works("docker", "compose", "version"):
        for name in ("docker-compose-plugin", "docker-compose-v2"):  # Docker's own name for it, then Ubuntu's
            try:
                install_package(name)
                break
            except subprocess.CalledProcessError:
                continue
        if not works("docker", "compose", "version"):
            raise Stop("Docker is here, but without its Compose part. See https://docs.docker.com/compose/install/linux/ for how to add it, then try again.")


# ------------------------------------------------------------------ 3: Box Beacon itself
def newest_version() -> str:
    """The name of the newest published version, such as v2.4.1."""
    return str(json.loads(fetch(f"https://api.github.com/repos/{REPO}/releases/latest"))["tag_name"])


def download() -> None:
    """Put the newest version in its folder. It's downloaded beside it first, so there's never half of one there."""
    if (FOLDER / "docker-compose.yml").exists():
        say(f"It's already in {FOLDER}, so this carries on with that.")
        return
    if FOLDER.exists() and any(FOLDER.iterdir()):
        raise Stop(f"There's something else in {FOLDER}. Move it, then try again.")
    version = VERSION or newest_version()
    coming = FOLDER.with_name(FOLDER.name + ".coming")
    shutil.rmtree(coming, ignore_errors=True)
    run("git", "clone", "--quiet", SOURCE, str(coming))
    run("git", "-c", "advice.detachedHead=false", "checkout", "--quiet", version, folder=coming)
    if FOLDER.exists():
        FOLDER.rmdir()  # empty, as we've just seen
    coming.rename(FOLDER)
    say(f"{version} is in {FOLDER}.")


# ------------------------------------------------------------------ 4: the settings
def is_free(port: int) -> bool:
    """True if nothing on this computer is using a port."""
    with socket.socket() as trying:
        if os.name == "nt":  # on Windows, two programs can share a port unless one of them asks to have it alone
            trying.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            trying.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            trying.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def choose_ports() -> dict[str, int]:
    """A port for everything Box Beacon opens: the usual one, or the next that's free."""
    chosen: dict[str, int] = {}
    for name, (usual, next_best) in PORTS.items():
        for port in (usual, *range(next_best, next_best + 200)):
            if port not in chosen.values() and is_free(port):
                chosen[name] = port
                break
        else:
            raise Stop(f"Ports {next_best} to {next_best + 199} are all in use, so there's nowhere for Box Beacon to answer.")
    return chosen


def make_password() -> str:
    """A password that's hard to guess and easy to type on a phone, such as hq7m-wd4k-9xrt-ce3v."""
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(4))


def time_zone(root: Path = Path("/")) -> str:
    """Where this computer thinks it is, such as Europe/London."""
    try:
        name = (root / "etc/timezone").read_text().strip()
    except OSError:
        name = os.path.realpath(root / "etc/localtime").partition("zoneinfo/")[2]
    return name if re.fullmatch(r"[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*", name) else "UTC"


def fill_in(example: str, values: dict) -> str:
    """The example settings file with our values in. Everything else in it, such as the explanations, stays."""
    lines = []
    for line in example.splitlines():
        name = line.partition("=")[0]
        lines.append(f"{name}={values[name]}" if name in values else line)
    return "\n".join(lines) + "\n"


def find_router(table: str) -> str:
    """The router's address, from the list Linux keeps in /proc/net/route. "" if there isn't one."""
    for line in table.splitlines()[1:]:
        part = line.split()
        if len(part) > 3 and part[1] == "00000000" and int(part[3], 16) & 2:  # 2: it goes by way of another machine
            return socket.inet_ntoa(struct.pack("<L", int(part[2], 16)))
    return ""


def find_dns_servers(*files: str) -> list[str]:
    """The DNS servers this computer uses that are on its own network, from the text of files like /etc/resolv.conf."""
    found: list[str] = []
    for text in files:
        for address in re.findall(r"^\s*nameserver\s+(\d+\.\d+\.\d+\.\d+)\s*$", text, re.MULTILINE):
            if re.match(r"10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.", address) and address not in found:
                found.append(address)
    return found


def answers(address: str, port: int) -> bool:
    """True if something is listening there. A new Box Beacon shouldn't start by warning about something that isn't used."""
    try:
        with socket.create_connection((address, port), timeout=3):
            return True
    except OSError:
        return False


def make_config(router: str, dns_servers: list[str], restart: str = "sudo docker compose restart boxbeacon") -> str:
    """The first config.yaml: the router and any DNS servers. It watches the internet anyway, and the rest is added in the browser."""
    lines = ["# Box Beacon's settings. Nearly everything is added on the dashboard, so you may never need this file.",
             "# Everything that can go here is in config.example.yaml, next to it.",
             f"# After a change:  {restart}", "",
             "general:", "  title: Box Beacon", "",
             "agents:", "  token: ${AGENT_TOKEN}", "",
             "ping:", "  interval: 60"]
    others = [address for address in dns_servers if address != router]
    lines.append("  targets:" if router or others else "  targets: []")
    if router:
        lines.append(f"    - {{ name: Router, host: {router}, category: network }}")
    for number, address in enumerate(others, 1):
        name = "DNS server" if len(others) == 1 else f"DNS server {number}"
        lines.append(f"    - {{ name: {name}, host: {address}, port: 53 }}")
    return "\n".join(lines) + "\n"


def read(path: str) -> str:
    """What's in a file, or "" if it isn't there."""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def make_settings() -> None:
    """Write .env and config.yaml. If either is already there it's left alone, whatever is in it."""
    env, config = FOLDER / ".env", FOLDER / "config" / "config.yaml"
    if env.exists():
        say("Your settings are here already, so they stay as they are.")
    else:
        ports = choose_ports()
        moved = {name: port for name, port in ports.items() if port != PORTS[name][0]}
        if moved:
            say(f"Something else is using {', '.join(str(PORTS[name][0]) for name in moved)}, so Box Beacon uses {', '.join(map(str, moved.values()))}.")
        values = {"AGENT_TOKEN": secrets.token_hex(32), "UI_USERNAME": "admin", "UI_PASSWORD": make_password(), "TZ": time_zone(), **ports}
        text = fill_in((FOLDER / ".env.example").read_text(encoding="utf-8"), values)
        # Only root can read it from the moment it's made, because the password is inside.
        with os.fdopen(os.open(env, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            file.write(text)
    if not config.exists():
        router = find_router(read("/proc/net/route"))
        dns_servers = [address for address in find_dns_servers(read("/etc/resolv.conf"), read("/run/systemd/resolve/resolv.conf"))
                       if answers(address, 53)]
        config.write_text(make_config(router, dns_servers), encoding="utf-8")
        config.chmod(0o644)  # Box Beacon doesn't run as root, and has to read it. There are no secrets in it
        found = ["the internet"] + (["your router"] if router else []) + (["your DNS"] if set(dns_servers) - {router} else [])
        say(f"It starts by watching {', '.join(found[:-1])} and {found[-1]}." if found[1:] else "It starts by watching the internet.")


def setting(name: str) -> str:
    """One value from .env."""
    match = re.search(rf"^{name}=(.*)$", read(str(FOLDER / ".env")), re.MULTILINE)
    return match[1].strip().strip("\"'") if match else ""


# ------------------------------------------------------------------ 5: starting it
def build_and_start() -> None:
    """Build it, unless that's been done, and start it."""
    if not works("docker", "image", "inspect", "boxbeacon:latest"):
        say("This is the long one: about 8 minutes on a Raspberry Pi.")
        try:
            run_slowly("docker", "compose", "build", "--pull", folder=FOLDER)
        except subprocess.CalledProcessError:
            run_slowly("docker", "compose", "build", folder=FOLDER)  # in case only the check for newer parts failed
    run("docker", "compose", "up", "-d", folder=FOLDER)


def wait_for_it(port: str) -> None:
    """Wait until the dashboard answers."""
    deadline = time.time() + START_WAIT
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5):
                return
        except OSError:
            time.sleep(3)
    raise Stop(f"It was started, but isn't answering. This shows why:\n\n    cd {FOLDER} && sudo docker compose logs --tail 40 boxbeacon\n\n{HELP}")


# ------------------------------------------------------------------ 6: the end
def my_address() -> str:
    """This computer's address on the network. Nothing is sent: it only asks which way out it would use."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as way_out:
        try:
            way_out.connect(("1.1.1.1", 53))
            return way_out.getsockname()[0]
        except OSError:
            return "this-computer"


def finish(port: str) -> None:
    """Switch on automatic updates, and say how to get in."""
    if has_systemd():
        run(sys.executable, "updater/boxbeacon_update.py", "install", folder=FOLDER)
        say("It looks for a new version every hour, and updates by itself.")
    else:
        say("This computer has no systemd, so Box Beacon can't update itself here. See https://boxbeacon.co.uk/guide/updating")
    print(f"""
Box Beacon is ready.

    Open       http://{my_address()}:{port}
    Name       {setting("UI_USERNAME")}
    Password   {setting("UI_PASSWORD")}

Keep that password somewhere safe. It's also in {FOLDER}/.env
Next, press New devices, and Box Beacon goes looking.
""", flush=True)


def install() -> None:
    """All six steps."""
    print("Box Beacon installer")
    step(1, "Checking this computer")
    check_machine()
    already = where_it_is()
    if already and already != FOLDER:
        raise Stop(f"Box Beacon is already on this computer, in {already}. Nothing was changed.\nIt updates itself, so there's nothing you need to do.")

    step(2, "Getting what it needs")
    if not shutil.which("git"):
        install_package("git")
    get_docker()

    step(3, "Downloading Box Beacon")
    download()

    step(4, "Making your settings")
    make_settings()

    step(5, "Building and starting it")
    build_and_start()
    wait_for_it(setting("BOXBEACON_PORT") or "8080")

    step(6, "Finishing off")
    finish(setting("BOXBEACON_PORT") or "8080")


def main() -> int:
    """Install it, and turn anything that goes wrong into words. Returns 0 if all went well."""
    try:
        install()
        return 0
    except Stop as why:
        print(f"\nStopped: {why}\n", file=sys.stderr)
    except KeyboardInterrupt:
        print(f"\nStopped. To carry on from here, run the same line again:\n\n    {LINE}\n", file=sys.stderr)
    except subprocess.CalledProcessError as problem:
        said = (problem.stderr or problem.stdout or "").strip().splitlines()[-12:]
        print(f"\nThis didn't work:  {' '.join(problem.cmd)}\n\n" + "\n".join(f"    {line}" for line in said) +
              f"\n\nRun the same line again to carry on from here. {HELP}\n", file=sys.stderr)
    except OSError as problem:  # no internet, most likely
        print(f"\nThis didn't work: {problem}\nCheck this computer can reach the internet, then run the same line again. {HELP}\n", file=sys.stderr)
    return 1


# This has to be the last line: if the download is cut short, nothing at all is run.
if __name__ == "__main__":
    sys.exit(main())
