"""
Test 1 on a real machine: Box Beacon set up with Docker, the way the README says.

GitHub runs this on Ubuntu (.github/workflows/real-machines.yml). It builds the
image, so it takes a few minutes, and it must be run from a fresh copy of the
code: it makes .env and config/config.yaml, and stops if they're already there.

What it checks:
    1. it builds, starts, and Docker calls it healthy;
    2. the dashboard wants a password, and opens with the right one;
    3. the agent that comes with it has put this machine on the dashboard,
       with readings, knows it's kept up to date by Docker, and from inside its
       container finds the same updates waiting as this machine does itself;
    4. what's saved is still there after it's stopped and started again.
What it needs: Docker, with its compose part.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "only-for-this-test"


def compose(*command) -> str:
    """Run docker compose here, and stop with what it said if it fails."""
    done = subprocess.run(["docker", "compose", *command], cwd=ROOT, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"docker compose {' '.join(command)} failed:\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}")
    return done.stdout


def ask(method: str, path: str, body=None, password: str = PASSWORD) -> tuple[int, dict]:
    """Ask the dashboard something. Returns the answer's number and what was in it."""
    login = "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()
    request = urllib.request.Request(f"http://127.0.0.1:8080{path}", method=method, data=json.dumps(body).encode() if body else None,
                                     headers={"Authorization": login, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as problem:
        return problem.code, {}
    except (OSError, ValueError):
        return 0, {}


def until(what: str, ready, seconds: int):
    """Wait for something and return it, or stop and show the logs."""
    began = time.time()
    while time.time() - began < seconds:
        found = ready()
        if found:
            print(f"ok    {what} (after {time.time() - began:.0f} s)", flush=True)
            return found
        time.sleep(3)
    sys.exit(f"WRONG {what}: not after {seconds} s\n{compose('ps')}\n{compose('logs', '--tail', '80')}")


def this_machine() -> dict | None:
    """This machine's page, once its agent has reported."""
    return next((d for d in ask("GET", "/api/state")[1].get("devices", []) if d["id"].startswith("agent:")), None)


def main() -> None:
    """Everything in the list at the top, in that order."""
    env, config = ROOT / ".env", ROOT / "config" / "config.yaml"
    if env.exists() or config.exists():
        sys.exit("There's already a .env or config/config.yaml here. This is for a fresh copy of the code.")
    shutil.copy(ROOT / ".env.example", env)
    shutil.copy(ROOT / "config" / "config.example.yaml", config)
    env.write_text(re.sub(r"(?m)^UI_PASSWORD=$", f"UI_PASSWORD={PASSWORD}", env.read_text()).replace("change-me-to-a-long-random-string", "a-token-only-for-this-test"))

    subprocess.run(["sudo", "apt-get", "update", "-qq"], check=False)  # GitHub's machines start without the lists of what's new
    compose("up", "-d", "--build")
    until("Docker calls it healthy", lambda: "(healthy)" in compose("ps", "boxbeacon"), 120)
    if ask("GET", "/api/state", password="wrong")[0] != 401:
        sys.exit("WRONG the dashboard opened without the right password")
    page = until("this machine is on the dashboard", this_machine, 90)
    print(json.dumps({"gauges": page["gauges"], "checks": [[c["name"], c["status"], c["detail"]] for c in page["checks"]], "info": page["info"]}), flush=True)
    if not any(g["label"] == "Memory" for g in page["gauges"]) or not any(g["label"].startswith("Disk") for g in page["gauges"]):
        sys.exit("WRONG its readings are missing")
    agent = ask("GET", "/api/agents")[1]["linux"][0]["agent"]
    if agent["state"] != "newest":
        sys.exit(f"WRONG its agent isn't the newest: {agent}")
    waiting = [r for r in ask("GET", "/api/patches")[1]["rows"] if r["device"] == page["id"]]
    print(json.dumps([[r["why"], r["title"], r["now"], r["names"][:5], r["source"]] for r in waiting]), flush=True)
    itself = subprocess.run(["apt", "list", "--upgradable"], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"}).stdout.count("[upgradable from")
    if sum(r["count"] for r in waiting if r["why"] in ("security", "update")) != itself:
        about = "-o Dir=/host/root -o Dir::Cache=/tmp -o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache="
        for command in ("apt --version; cat /etc/os-release | head -2", f"LC_ALL=C apt {about} list --upgradable 2>&1 | head -8", f"apt-cache {about} policy 2>&1 | head -70",
                        "cat /host/root/etc/apt/sources.list /host/root/etc/apt/sources.list.d/ubuntu.sources /host/root/etc/apt/apt.conf.d/* 2>/dev/null | grep -v '^#' | head -80",
                        "ls -la /host/root/var/lib/apt/lists | head -40", f"apt-get {about} indextargets --format '$(FILENAME) $(CREATED_BY)' 2>&1 | head -20"):
            print(f"---- {command}\n{compose('exec', '-T', 'agent', 'sh', '-c', command)}", flush=True)
        sys.exit(f"WRONG its agent doesn't say what the machine does itself: {itself} waiting")
    print(f"ok    it says {itself} updates are waiting, and so does the machine")

    ask("PUT", "/api/agents/updates", {"on": False})
    compose("down")
    compose("up", "-d")
    until("it's back", lambda: ask("GET", "/api/state")[0] == 200, 90)
    if ask("GET", "/api/agents")[1]["updates"]["on"] is not False or not this_machine():
        sys.exit("WRONG something that was saved has gone")
    print("ok    what was saved is still there")
    logs = compose("logs", "boxbeacon")
    if "Traceback" in logs:
        sys.exit(f"WRONG something went wrong inside:\n{logs[-5000:]}")
    compose("down", "--volumes")
    print("All of it worked.")


if __name__ == "__main__":
    main()
