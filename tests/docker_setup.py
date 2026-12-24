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
    4. what's saved is still there after it's stopped and started again;
    5. the updater takes it to a newer version, and when a version doesn't
       start, puts back the one there was, with everything still saved.
What it needs: Docker, with its compose part, and git.
"""

from __future__ import annotations

import base64
import importlib.util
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


def git(*command) -> str:
    """Run git here, as nobody in particular, and return what it said."""
    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *command], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def pretend_release(version: str, broken: bool = False) -> str:
    """Make a release that's only here: this code with another number, and perhaps a mistake in it. Returns its tag."""
    here, start = git("rev-parse", "HEAD"), ROOT / "app" / "main.py"
    (ROOT / "app" / "__init__.py").write_text(f'__version__ = "{version}"\n')
    if broken:
        start.write_text('raise SystemExit("broken on purpose")\n' + start.read_text())
    git("commit", "--quiet", "--all", "--message", f"a pretend {version}")
    git("tag", f"v{version}")
    git("checkout", "--quiet", "--detach", here)
    return f"v{version}"


def updates_itself() -> None:
    """The updater, for real: once to a version that works, and once to one that doesn't."""
    found = importlib.util.spec_from_file_location("boxbeacon_update", ROOT / "updater" / "boxbeacon_update.py")
    updater = importlib.util.module_from_spec(found)
    found.loader.exec_module(updater)
    updater.HEALTH_WAIT_SECONDS = 90
    good, bad = pretend_release("99.0.0"), pretend_release("99.0.1", broken=True)
    for tag, wanted in ((good, "updated"), (bad, "failed")):
        began = time.time()
        state, words, _ = updater.update_to(tag, "8080", current="99.0.0")
        version = ask("GET", "/healthz")[1].get("version")
        saved = ask("GET", "/api/agents")[1].get("updates", {}).get("on")
        if state != wanted or version != "99.0.0" or saved is not False:
            sys.exit(f"WRONG updating to {tag}: {state}, {words} It's running {version}, and what was saved is {saved}\n{compose('logs', '--tail', '40')}")
        print(f"ok    updating to {tag}: {words} ({time.time() - began:.0f} s)", flush=True)
    if left := subprocess.run(["docker", "image", "ls", "--quiet", "boxbeacon:before"], capture_output=True, text=True).stdout.strip():
        sys.exit(f"WRONG the version from before was left behind: {left}")


def main() -> None:
    """Everything in the list at the top, in that order."""
    env, config = ROOT / ".env", ROOT / "config" / "config.yaml"
    if env.exists() or config.exists():
        sys.exit("There's already a .env or config/config.yaml here. This is for a fresh copy of the code.")
    shutil.copy(ROOT / ".env.example", env)
    shutil.copy(ROOT / "config" / "config.example.yaml", config)
    env.write_text(re.sub(r"(?m)^UI_PASSWORD=$", f"UI_PASSWORD={PASSWORD}", re.sub(r"(?m)^AGENT_TOKEN=$", "AGENT_TOKEN=a-token-only-for-this-test", env.read_text())))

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
        quiet = "-o Dir::Cache::pkgcache= -o Dir::Cache::srcpkgcache="
        for command in (f"LC_ALL=C chroot /host/root apt {quiet} list --upgradable 2>&1 | head -8", "chroot /host/root /usr/bin/true; echo $?; grep Cap /proc/self/status; chroot /host/root ls -ld /tmp /dev/null /var/cache/apt",
                        f"LC_ALL=C apt -o Dir=/host/root {quiet} list --upgradable 2>&1 | head -8", "ls /host/root/var/lib/apt/lists | head -30"):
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
    updates_itself()
    compose("down", "--volumes")
    print("All of it worked.")


if __name__ == "__main__":
    main()
