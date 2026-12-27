"""
Test 1 on a real machine: Box Beacon put on it with the installer, the way a customer does.

GitHub runs this on Ubuntu (.github/workflows/real-machines.yml), on this version
of the code rather than the newest release. It needs sudo and Docker, and builds
Box Beacon, so it takes a few minutes. Never run it on a machine that has a Box
Beacon you want to keep: it takes away the one it made.

What it checks:
    1. with something else already on port 8080, it finds another and starts;
    2. the password it shows is the one that works, and nothing opens without it;
    3. Docker calls it healthy, and doesn't call its agent unhealthy;
    4. running it again changes nothing;
    5. automatic updates are on, on a machine with systemd.
What it needs: Docker, git and curl.
"""

from __future__ import annotations

import base64
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = Path("/opt/boxbeacon")


def command(*words: str) -> str:
    """Run something as root, and return what it said."""
    return subprocess.run(["sudo", *words] if os.geteuid() else list(words), check=True, capture_output=True, text=True).stdout.strip()


def install() -> str:
    """Send the installer to Python the way curl does, and return what it showed."""
    version = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    settings = [f"BOXBEACON_SOURCE={ROOT}", f"BOXBEACON_VERSION={version}"]
    done = subprocess.run([*(["sudo"] if os.geteuid() else []), "env", *settings, "python3", "-"], text=True, capture_output=True,
                          input=(ROOT / "installer" / "install.py").read_text(encoding="utf-8"))
    print(done.stdout, done.stderr)
    if done.returncode:
        sys.exit("The installer stopped.")
    return done.stdout


def look(address: str, password: str = "") -> int:
    """What the dashboard answers: 200 is in, 401 is not."""
    request = urllib.request.Request(f"{address}/api/state")
    if password:
        request.add_header("Authorization", "Basic " + base64.b64encode(f"admin:{password}".encode()).decode())
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            json.loads(answer.read())
            return answer.status
    except urllib.error.HTTPError as problem:
        return problem.code


def check(what: str, right: bool) -> None:
    """Say how one thing went, and stop if it went wrong."""
    print(("ok    " if right else "WRONG ") + what, flush=True)
    if not right:
        sys.exit(1)


def main() -> None:
    """All of it, in order."""
    if FOLDER.exists():
        sys.exit(f"{FOLDER} is already here. This is only for a machine without a Box Beacon.")
    other = http.server.HTTPServer(("127.0.0.1", 8080), http.server.SimpleHTTPRequestHandler)
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        said = install()
        address, password = re.search(r"Open\s+(\S+)", said)[1], re.search(r"Password\s+(\S+)", said)[1]
        check(f"it stepped over the port that was taken ({address})", address.endswith(":8090"))
        check("the password it shows works", look(address, password) == 200)
        check("nothing opens without it", look(address) == 401)
        files = [command("sha256sum", str(FOLDER / name)) for name in (".env", "config/config.yaml")]
        again = install()
        check("running it again shows the same password", password in again)
        check("and changes nothing", files == [command("sha256sum", str(FOLDER / name)) for name in (".env", "config/config.yaml")])
        time.sleep(100)  # long enough for Docker to make up its mind
        containers = command("docker", "ps", "--format", "{{.Names}} {{.Status}}")
        check("Docker calls it healthy", bool(re.search(r"^boxbeacon .*\(healthy\)", containers, re.MULTILINE)))
        check("and has nothing against its agent", "boxbeacon-agent" in containers and "unhealthy" not in containers)
        if Path("/run/systemd/system").exists():
            check("it keeps itself up to date", command("systemctl", "is-active", "boxbeacon-updater.timer") == "active")
    finally:
        other.shutdown()
        if (FOLDER / "docker-compose.yml").exists():
            if Path("/run/systemd/system").exists():
                command("python3", str(FOLDER / "updater/boxbeacon_update.py"), "uninstall")
            command("docker", "compose", "--project-directory", str(FOLDER), "down", "--volumes")


if __name__ == "__main__":
    main()
