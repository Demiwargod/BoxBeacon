"""
Adding a Raspberry Pi or Linux machine with one line.

What it does:
    Gives out one-time codes, and turns a used code into an install program: a
    Python file holding the agent, this Box Beacon's address and the agent
    token. The person pastes one line on the Pi; it fetches the program with
    the code and runs it. The program does the same as agents/python/install.sh.

    A code works once, within an hour, and only its hash is kept. The program
    has the agent token in it, which is why it needs a code, and why it is run
    straight from the network and never saved.

    The line also holds the program's fingerprint. It's about to run with
    sudo, so if anyone on the network changed it on the way, it isn't run.

What uses it: app/main.py and app/api_new_devices.py (New devices, and
/api/enrol/linux), and app/secure_agents.py for the Mac's line.
What it needs: agents/python/boxbeacon_agent.py.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from pathlib import Path

AGENT = Path(__file__).parent.parent / "agents" / "python" / "boxbeacon_agent.py"
# Shown by a line whose program has been changed. It's inside two sorts of quotation marks there, so it has none of its own.
NOT_OURS = "This is not the program your Box Beacon made, so nothing was run. Make a new line in Box Beacon and try again."
LIFETIME = 3600
MAX_WRONG = 10

# The program sent to the Pi. The four values at the top are filled in by program() below.
TEMPLATE = '''#!/usr/bin/env python3
"""Sets up the Box Beacon agent on a Raspberry Pi, Debian or Ubuntu machine. Made for one use by your Box Beacon."""
import os, pwd, subprocess, sys
from pathlib import Path

URL, TOKEN, NAME = {url}, {token}, {name}
AGENT = {agent}
FOLDER, SETTINGS = Path("/opt/boxbeacon-agent"), Path("/etc/boxbeacon-agent.env")
SERVICE = Path("/etc/systemd/system/boxbeacon-agent.service")

def run(*command):
    """Run a command, and stop with a clear message if it fails."""
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"This didn't work: {{' '.join(command)}}\\n{{done.stderr.strip()[-400:]}}")

if os.geteuid() != 0:
    sys.exit("Put sudo in front of the line and try again.")
if not Path("/run/systemd/system").exists():
    sys.exit("This machine doesn't use systemd. See the README for running the agent another way.")
print("1 of 3  Installing what the agent needs")
run("apt-get", "update", "-qq")
run("apt-get", "install", "-y", "-qq", "python3-venv", "ca-certificates")
try:
    pwd.getpwnam("boxbeacon")
except KeyError:
    run("useradd", "--system", "--no-create-home", "--shell", "/usr/sbin/nologin", "boxbeacon")
groups = {{line.split(":")[0] for line in Path("/etc/group").read_text().splitlines()}}
if "video" in groups:  # lets the agent read a Pi's power and heat warnings
    run("usermod", "-aG", "video", "boxbeacon")
print("2 of 3  Installing the agent")
FOLDER.mkdir(parents=True, exist_ok=True)
(FOLDER / "boxbeacon_agent.py").write_text(AGENT, encoding="utf-8")
run("python3", "-m", "venv", str(FOLDER / "venv"))
run(str(FOLDER / "venv/bin/pip"), "install", "-q", "psutil>=5.9")
SETTINGS.touch(mode=0o600)
os.chmod(SETTINGS, 0o600)  # it holds the token
SETTINGS.write_text(f"BOXBEACON_URL={{URL}}\\nBOXBEACON_TOKEN={{TOKEN}}\\nBOXBEACON_NAME={{NAME}}\\n", encoding="utf-8")
SERVICE.write_text(f"""[Unit]
Description=Box Beacon agent
After=network-online.target
Wants=network-online.target

[Service]
User=boxbeacon
{{'SupplementaryGroups=docker' if 'docker' in groups else ''}}
EnvironmentFile={{SETTINGS}}
# When Box Beacon says a newer version is out, the agent leaves a note in /run/boxbeacon-agent and stops. This starts
# it again, and the line with the + first puts the new version in place, which the agent itself has no right to do.
Environment=BOXBEACON_SELF_UPDATE=1
RuntimeDirectory=boxbeacon-agent
RuntimeDirectoryPreserve=restart
ExecStartPre=-+{{FOLDER}}/venv/bin/python {{FOLDER}}/boxbeacon_agent.py --update
ExecStart={{FOLDER}}/venv/bin/python {{FOLDER}}/boxbeacon_agent.py
TimeoutStartSec=180
Restart=always
RestartSec=15
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=true

[Install]
WantedBy=multi-user.target
""")
print("3 of 3  Starting it, now and whenever this machine starts")
run("systemctl", "daemon-reload")
run("systemctl", "enable", "boxbeacon-agent")
run("systemctl", "restart", "boxbeacon-agent")
print(f"Done. {{NAME}} appears on the dashboard within a minute.")
'''


def check_name(name) -> str:
    """A machine's name, tidied, or ValueError saying what to type. It goes in a settings file on the Pi, where quotes, # and $ mean something."""
    name = " ".join(str(name or "").split())
    if not 1 <= len(name) <= 60 or any(ch in "\"'`$#\\=<>" or ord(ch) < 32 for ch in name):
        raise ValueError("Give it a name of 1 to 60 letters, numbers and spaces, e.g. Door sign Pi.")
    return name


class PiCodes:
    """One-time codes for Pis and Linux machines. Kept in memory: a restart cancels any not used yet."""

    def __init__(self):
        self.waiting: dict[str, tuple[str, float]] = {}  # hash of the code -> (name, when it stops working)
        self.wrong: list[float] = []

    def add(self, name: str, now: float | None = None) -> str:
        """A new code for a machine with this name."""
        name, now = check_name(name), now or time.time()
        self.waiting = {h: kept for h, kept in self.waiting.items() if kept[1] > now}
        code = "-".join(f"{secrets.randbelow(1000):03d}" for _ in range(4))
        self.waiting[hashlib.sha256(code.encode()).hexdigest()] = (name, now + LIFETIME)
        return code

    def use(self, code: str, now: float | None = None) -> str:
        """Swap a code for the name it was made for. It can't be used again. ValueError if it isn't right."""
        now = now or time.time()
        self.wrong = [ts for ts in self.wrong if now - ts < 600]
        if len(self.wrong) >= MAX_WRONG:
            raise ValueError("Too many wrong codes were tried. Wait 10 minutes, then make a new one.")
        name, until = self.waiting.pop(hashlib.sha256(str(code).strip().encode()).hexdigest(), ("", 0))
        if until <= now:
            self.wrong.append(now)
            raise ValueError("That code isn't right, has run out, or was already used. Make a new one in Box Beacon.")
        return name


def program(url: str, token: str, name: str) -> str:
    """The install program for one machine. ascii() writes each value as safe Python text, whatever letters are in it."""
    return TEMPLATE.format(url=ascii(url), token=ascii(token), name=ascii(name), agent=ascii(AGENT.read_text(encoding="utf-8")))


def fingerprint_of(program: str) -> str:
    """A program's fingerprint: 64 characters that would all be different if one letter of it were."""
    return hashlib.sha256(program.encode()).hexdigest()


def checked_line(address: str, code: str, fingerprint: str) -> str:
    """The part that fetches a program and runs it with sudo, but only if it has this fingerprint. For Linux, and Macs.

    Python reads all of it first and works out its fingerprint. Only then is any of it run. When nothing
    came, curl has already said why.
    """
    check = f"import hashlib,sys;p=sys.stdin.buffer.read();exec(p) if hashlib.sha256(p).hexdigest()=='{fingerprint}' else sys.exit(p and '{NOT_OURS}' or 1)"
    return f"curl -fsS -H 'X-Enrol-Code: {code}' {address} | sudo python3 -c \"{check}\""


def install_line(url: str, code: str, fingerprint: str) -> str:
    """The one line to paste on the Pi. `fingerprint` is the program's: see fingerprint_of()."""
    return checked_line(f"{url}/api/enrol/linux", code, fingerprint)
