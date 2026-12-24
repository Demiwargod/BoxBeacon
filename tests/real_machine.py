"""
Test 1 on real machines: the agent installed, updated and removed for real.

GitHub runs this on Windows, macOS and Ubuntu (.github/workflows/real-machines.yml).
It installs things on the machine it runs on, so don't run it on your own.

What it does:
    Starts a Box Beacon on this machine and adds the machine to it, with the
    very line a person would paste. Then it checks that:
      1. the agent from the last release goes on, and moves to this one by
         itself if this one is newer;
      2. the machine's page has real readings on it;
      3. when nothing changes nothing is sent, and what is sent gets smaller;
      4. a newer version is fetched, checked, tried and put in place by the
         agent itself, running the way it does for real: as a Scheduled Task,
         a launchd job or a systemd service;
      5. a version that doesn't work is left alone, and so is a file that isn't
         the right one, and the version that was there carries on;
      6. removing the agent leaves nothing behind;
      7. this version goes on from scratch with its own line, and the line
         refuses a program that was changed on its way here.

    A little web server here plays GitHub. The address of the official releases
    is built into the agent and nothing can change it from outside, so the copy
    of Box Beacon under test has that one address changed in its files.

What it needs: requirements.txt installed, the tags of earlier releases, and an
administrator (Windows) or sudo without a password (macOS and Linux).
"""

from __future__ import annotations

import base64
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYSTEM = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")
AGENT = {"windows": "agents/windows/boxbeacon-secure-agent.ps1", "mac": "agents/mac/boxbeacon_mac_agent.py", "linux": "agents/python/boxbeacon_agent.py"}[SYSTEM]
OFFICIAL = b"https://raw.githubusercontent.com/Demiwargod/BoxBeacon/refs/tags"
WEB, AGENTS, GITHUB = 8080, 8443, 9100      # what Box Beacon listens on, and the pretend GitHub
SEEN_WEB, SEEN_AGENTS = 8090, 8453          # the same two as the agent sees them: the bytes are counted on the way through
LOGIN = "Basic " + base64.b64encode(b"admin:only-for-this-test").decode()


def say(text: str) -> None:
    """One line in GitHub's log."""
    print(f"{time.strftime('%H:%M:%S')}  {text}", flush=True)


def check(what: str, true, more="") -> None:
    """Stop with everything known if something isn't as it should be."""
    say(f"{'ok    ' if true else 'WRONG '}{what}" + (f": {more}" if more and not true else ""))
    if not true:
        sys.exit(1)


def run(*command, wrong_is_fine: bool = False) -> str:
    """Run a command and return what it printed."""
    # GitHub starts this from PowerShell 7, which leaves behind a list of its own modules that Windows' PowerShell
    # can't use. A terminal someone opens doesn't have it.
    fresh = {name: value for name, value in os.environ.items() if name.upper() != "PSMODULEPATH"}
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", env=fresh)
    if done.returncode and not wrong_is_fine:
        check(" ".join(str(c) for c in command)[:200], False, f"exit {done.returncode}\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}")
    return done.stdout + done.stderr


def until(what: str, ready, seconds: int):
    """Wait for something, and return it. Stops the test if it never comes."""
    began, found = time.time(), None
    while time.time() - began < seconds:
        found = ready()
        if found:
            say(f"ok    {what} (after {time.time() - began:.0f} s)")
            return found
        time.sleep(2)
    show_logs()
    check(what, False, f"not after {seconds} s")


# ------------------------------------------------------------------ the pieces
def pointed_here(name: str, text: bytes) -> bytes:
    """A file of Box Beacon's, with the address of the official releases changed to the pretend GitHub's."""
    check(f"{name} has the official address once", text.count(OFFICIAL) == 1)
    return text.replace(OFFICIAL, f"http://127.0.0.1:{GITHUB}/refs/tags".encode()).replace(b'"=https"', b'"=http"')


class Counter:
    """Sits between the agent and Box Beacon, passes everything on, and counts the bytes of each visit."""

    def __init__(self, listen: int, onward: int):
        """Listens on one port and passes everything on to the other."""
        self.visits: list[list[int]] = []  # [bytes sent by the agent, bytes sent back], for each connection
        self.onward = onward
        self.door = socket.create_server(("127.0.0.1", listen))
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        """Take each visitor in turn."""
        while True:
            agent, _ = self.door.accept()
            try:
                beacon = socket.create_connection(("127.0.0.1", self.onward))
            except OSError:  # Box Beacon is being started again
                agent.close()
                continue
            visit = [0, 0]
            self.visits.append(visit)
            for source, target, way in ((agent, beacon, 0), (beacon, agent, 1)):
                threading.Thread(target=self.pass_on, args=(source, target, visit, way), daemon=True).start()

    @staticmethod
    def pass_on(source, target, visit, way) -> None:
        """Copy one direction until it ends."""
        try:
            while data := source.recv(65536):
                visit[way] += len(data)
                target.sendall(data)
        except OSError:
            pass
        for end in (source, target):
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Site:
    """A Box Beacon on this machine, made from a copy of the code so its agent can be swapped for others."""

    def __init__(self):
        """Copy the code, and point the agent's one address at the pretend GitHub."""
        home = Path(tempfile.mkdtemp())
        self.folder, self.data, self.process, self.tampered = home / "site", home / "data", None, False
        shutil.copytree(ROOT, self.folder, ignore=shutil.ignore_patterns(".git", "__pycache__", "data"))
        (home / "config.yaml").write_text("agents: {stale_minutes: 2}\n")  # so an agent says hello every minute, not every two
        self.config = home / "config.yaml"
        for name in (AGENT, "app/agent_updates.py"):
            (self.folder / name).write_bytes(pointed_here(name, (self.folder / name).read_bytes()))
        self.this_one = (self.folder / AGENT).read_bytes()
        self.release = re.search(r'"([\d.]+)"', (self.folder / "app/__init__.py").read_text()).group(1)

    def start(self) -> None:
        """Start it, and wait until it answers."""
        self.log = open(self.data.with_name("server.log"), "ab")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(WEB)], cwd=self.folder, stdout=self.log, stderr=self.log,
            env={**os.environ, "UI_USERNAME": "admin", "UI_PASSWORD": "only-for-this-test", "AGENT_TOKEN": "a-token-only-for-this-test", "PYTHONUTF8": "1",
                 "BOXBEACON_CONFIG": str(self.config), "BOXBEACON_DATA_DIR": str(self.data), "BOXBEACON_AGENT_PORT": str(SEEN_AGENTS), "BOXBEACON_AGENT_LISTEN_PORT": str(AGENTS)})
        until("Box Beacon answers", lambda: self.ask("GET", "/api/settings", quietly=True), 60)

    def stop(self) -> None:
        """Stop it."""
        self.process.terminate()
        self.process.wait(30)

    def ask(self, method: str, path: str, body=None, quietly: bool = False):
        """Ask it something, as an admin."""
        request = urllib.request.Request(f"http://127.0.0.1:{WEB}{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                         headers={"Authorization": LOGIN, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return json.loads(answer.read())
        except (OSError, ValueError) as problem:
            if quietly:
                return None
            check(f"{method} {path}", False, problem.read() if isinstance(problem, urllib.error.HTTPError) else problem)

    def comes_with(self, agent: bytes) -> None:
        """Start again as a Box Beacon that comes with this agent."""
        self.stop()
        (self.folder / AGENT).write_bytes(agent)
        self.start()

    def newer(self, version: str, broken: bool = False) -> bytes:
        """This agent with a higher number, and with something wrong in it if asked."""
        text = re.sub(rb"(?m)^(\$?V(?:ERSION|ersion) = ['\"])[\d.]+", rb"\g<1>" + version.encode(), self.this_one, count=1)
        check(f"made a version {version}", version.encode() in text)
        if broken:  # it starts, and falls over when it's time to report
            before, after = {"windows": (b"function Get-AgentConfig {", b"function Get-AgentConfig {\n    throw 'Broken on purpose'"),
                             "mac": (b"def report(folder: Path) -> str:\n", b"def report(folder: Path) -> str:\n    raise RuntimeError('Broken on purpose')\n"),
                             "linux": (b"def build_report(server_url: str) -> dict:\n", b"def build_report(server_url: str) -> dict:\n    raise RuntimeError('Broken on purpose')\n")}[SYSTEM]
            check("broke it", text.count(before) == 1)
            text = text.replace(before, after)
        return text

    # ---- what it knows about this machine
    def row(self) -> dict | None:
        """This machine in Settings → Agents, once its agent has reported."""
        view = self.ask("GET", "/api/agents")
        rows = view["linux"] if SYSTEM == "linux" else [pc for pc in view["pcs"] if pc["agent"]]
        return rows[0] if rows else None

    def is_on(self, version: str) -> dict | None:
        """The same, once it's on this version and that's the newest."""
        row = self.row()
        return row if row and row["agent"]["version"] == version and row["agent"]["state"] == "newest" else None

    def page(self) -> dict:
        """This machine's page."""
        return next(d for d in self.ask("GET", "/api/state")["devices"] if d["id"].startswith("agent:" if SYSTEM == "linux" else "pc:"))


def play_github(site: Site) -> None:
    """Serve the agent this Box Beacon comes with, at the address GitHub would have it."""
    class Shelf(http.server.BaseHTTPRequestHandler):
        """One file, for any release."""

        def do_GET(self):
            """The agent, with something extra in it when the test wants a file that isn't the right one."""
            right = re.fullmatch(rf"/refs/tags/v{re.escape(site.release)}/{re.escape(AGENT)}", self.path)
            data = (site.folder / AGENT).read_bytes() + (b"\n# something extra\n" if site.tampered else b"")
            self.send_response(200 if right else 404)
            self.send_header("Content-Length", str(len(data) if right else 0))
            self.end_headers()
            if right:
                self.wfile.write(data)

        def log_message(self, *_):
            """Say nothing."""

    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", GITHUB), Shelf).serve_forever, daemon=True).start()


# ------------------------------------------------------------------ what differs between the three systems
FOLDER = {"windows": Path(os.environ.get("ProgramData", "C:/ProgramData")) / "BoxBeacon" / "SecureAgent",
          "mac": Path("/Library/Application Support/BoxBeacon"), "linux": Path("/opt/boxbeacon-agent")}[SYSTEM]


def paste(line: str, wrong_is_fine: bool = False) -> str:
    """Do what a person does with a line from Box Beacon: paste it in a terminal opened as administrator."""
    if SYSTEM == "windows":
        return run("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", line, wrong_is_fine=wrong_is_fine)
    return run("bash", "-c", line, wrong_is_fine=wrong_is_fine)


def add_this_machine(site: Site) -> str:
    """Add this machine in Box Beacon, and return the line it gives."""
    if SYSTEM == "linux":
        return site.ask("POST", "/api/checks/linux", {"name": "Real machine"})["line"]
    return site.ask("POST", "/api/agents/pcs", {"name": "Real machine", "system": SYSTEM})["added"]["install_line"]


def look_now() -> str:
    """Have the agent take a look straight away. On Linux it's always running and looks by itself."""
    if SYSTEM == "windows":
        return run("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(FOLDER / "boxbeacon-secure-agent.ps1"))
    return run("sudo", "/usr/bin/python3", str(FOLDER / "agent.py"), "report")


def show_logs() -> None:
    """Everything the agent and Box Beacon wrote down, for when something has gone wrong."""
    if SYSTEM == "windows":
        for name in ("agent.log", "update-problem.json"):
            print(run("cmd", "/c", "type", str(FOLDER / name), wrong_is_fine=True))
        print(run("schtasks", "/query", "/tn", "Box Beacon Secure Agent", "/v", "/fo", "list", wrong_is_fine=True))
    elif SYSTEM == "mac":
        print(run("sudo", "cat", "/Library/Logs/BoxBeacon.log", wrong_is_fine=True), run("sudo", "ls", "-la", str(FOLDER), wrong_is_fine=True))
    else:
        print(run("sudo", "journalctl", "-u", "boxbeacon-agent", "--no-pager", "-n", "80", wrong_is_fine=True), run("ls", "-la", str(FOLDER), wrong_is_fine=True))
    print(SITE.data.with_name("server.log").read_text(errors="replace")[-4000:])


def left_behind() -> str:
    """Anything of the agent's that's still on this machine."""
    if SYSTEM == "windows":
        task = "ERROR" not in run("schtasks", "/query", "/tn", "Box Beacon Secure Agent", wrong_is_fine=True)
        keys = run("powershell.exe", "-NoProfile", "-Command", "(Get-ChildItem Cert:\\LocalMachine\\My, Cert:\\LocalMachine\\REQUEST | "
                   "Where-Object { $_.Subject -like 'CN=pc-*' -or $_.Subject -eq 'CN=Box Beacon agent' } | Measure-Object).Count").strip()
        return " ".join(filter(None, ["the task" if task else "", "its folder" if FOLDER.exists() else "", f"{keys} certificates" if keys != "0" else ""]))
    job = run("sudo", "launchctl", "print", "system/com.demiwargods.boxbeacon", wrong_is_fine=True) if SYSTEM == "mac" else "Could not find"
    return " ".join(filter(None, ["the job" if "Could not find" not in job else "", "its folder" if FOLDER.exists() else ""]))


def last_release() -> tuple[str, bytes, str]:
    """The newest published release before this one, its agent for this system, and that agent's version."""
    tags = [t for t in run("git", "-C", str(ROOT), "tag", "--sort=-creatordate").split() if re.fullmatch(r"[vV][\d.]+", t) and t[1:] != SITE.release]
    old = subprocess.run(["git", "-C", str(ROOT), "show", f"{tags[0]}:{AGENT}"], capture_output=True, check=True).stdout
    return tags[0], old, version_of(old)


# ------------------------------------------------------------------ the test itself
def start_from_the_last_release() -> None:
    """Install what people have today, and see it move to this version without anyone's help."""
    tag, agent, version = last_release()
    say(f"The last release was {tag}, with agent {version}. This one is {ours()}.")
    SITE.comes_with(pointed_here(f"the agent in {tag}", agent))
    line = add_this_machine(SITE)
    if SYSTEM == "mac" and b"--program" not in agent:  # it checks its own file since 2.3.1, and before that its line didn't ask it to
        line = re.sub(r" --program \w+$", "", line)
    say(paste(line).strip().splitlines()[-1])
    before = until(f"agent {version} has reported", lambda: SITE.is_on(version), 90)
    if version == ours():  # nothing to move to. But an agent that changed without a new number would never reach anyone.
        check("the agent hasn't changed since", agent.replace(b"\r\n", b"\n") == (ROOT / AGENT).read_bytes().replace(b"\r\n", b"\n"))
        return
    SITE.comes_with(SITE.this_one)
    after = until(f"it moved to {ours()}, all by itself", lambda: SITE.is_on(ours()), 240)
    check("it's still the same machine", after["id"] == before["id"], after)


def version_of(agent: bytes) -> str:
    """The version written in an agent's file."""
    return re.search(rb"(?m)^\$?V(?:ERSION|ersion) = ['\"]([\d.]+)", agent).group(1).decode()


def ours() -> str:
    """The version of the agent in this copy of the code."""
    return version_of(SITE.this_one)


def take_it_off() -> None:
    """Remove the agent the way the guide says, and make sure it's all gone."""
    if SYSTEM == "windows":
        run("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(FOLDER / "boxbeacon-secure-agent.ps1"), "-Uninstall")
    elif SYSTEM == "mac":
        run("sudo", "/usr/bin/python3", str(FOLDER / "agent.py"), "uninstall")
    else:
        run("sudo", "bash", "-c", "systemctl disable --now boxbeacon-agent && rm -rf /opt/boxbeacon-agent /etc/boxbeacon-agent.env /etc/systemd/system/boxbeacon-agent.service")
    check("nothing is left behind", not left_behind(), left_behind())


def from_scratch() -> None:
    """Put this version on with its own line. First with a program that was changed after the line was made, as someone in between could do."""
    SITE.comes_with(SITE.this_one)
    for pc in SITE.ask("GET", "/api/agents")["pcs"]:
        SITE.ask("DELETE", f"/api/agents/pcs/{pc['id']}")
    line = add_this_machine(SITE)
    (SITE.folder / AGENT).write_bytes(SITE.this_one + b"\n# changed on the way\n")
    said = paste(line, wrong_is_fine=True)
    check("a program changed on the way is refused", "isnottheprogramyourBoxBeaconmade" in "".join(said.split()), said)  # PowerShell starts a new line wherever it likes
    check("and nothing was put on", not left_behind(), left_behind())
    (SITE.folder / AGENT).write_bytes(SITE.this_one)
    if SYSTEM == "linux":  # its code works for one download. A PC's or a Mac's works until the agent has joined, so the same line will do
        line = add_this_machine(SITE)
    say(paste(line).strip().splitlines()[-1])
    until(f"with the right one, {ours()} goes on and reports", lambda: SITE.is_on(ours()), 120)
    take_it_off()


def main() -> None:
    """Everything in the list at the top, in that order."""
    play_github(SITE)
    web, agents = Counter(SEEN_WEB, WEB), Counter(SEEN_AGENTS, AGENTS)
    wire = web if SYSTEM == "linux" else agents
    SITE.start()
    SITE.ask("POST", "/api/agents/setup")
    SITE.ask("PUT", "/api/agents/address", {"address": f"127.0.0.1:{SEEN_WEB}"})

    say("---- 1. From the last release")
    start_from_the_last_release()

    say("---- 2. Its page")
    page = SITE.page()
    say(json.dumps({"checks": [[c["name"], c["status"], c["detail"]] for c in page["checks"]], "gauges": page["gauges"], "info": page["info"]}))
    labels = [g["label"] for g in page["gauges"]]
    check("processor, memory and a disk are on it", "CPU" in labels and "Memory" in labels and any(name.startswith("Disk") for name in labels), labels)

    waiting = [r for r in SITE.ask("GET", "/api/patches")["rows"] if r["device"] == page["id"]]
    say(json.dumps([[r["why"], r["title"], r["now"], r["names"][:5], r["source"]] for r in waiting]))
    check("it says which updates are waiting, or that it can't", waiting and "old" not in waiting[0]["title"], waiting)
    if SYSTEM == "linux":  # GitHub's Windows and Mac machines have their own update services switched off
        check("and Linux knows", waiting[0]["source"] == "Its agent asked the system", waiting)
    if SYSTEM == "windows":  # what the agent kept, and what Windows says when it's asked directly
        say((FOLDER / "updates.json").read_text(encoding="utf-8-sig", errors="replace")[:1500])
        say(run("powershell", "-NoProfile", "-Command", "(New-Object -ComObject Microsoft.Update.AutoUpdate).Results.LastSearchSuccessDate; $s = (New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher(); "
                "$s.QueryHistory(0, 3) | ForEach-Object { \"$($_.Date) $($_.Title)\" }", wrong_is_fine=True).strip()[:900])

    say("---- 3. Saying only what's new")
    if SYSTEM == "linux":
        run("sudo", "bash", "-c", "echo BOXBEACON_INTERVAL=10 >> /etc/boxbeacon-agent.env && systemctl restart boxbeacon-agent")
        time.sleep(5)
        wire.visits.clear()
        run("sudo", "systemctl", "restart", "boxbeacon-agent")
        time.sleep(100)
        looks = 10
        while len(wire.visits) < 2 and looks < 30:  # it says "still here" 2 minutes after the last message
            time.sleep(10)
            looks += 1
    else:
        remove = ("cmd", "/c", "del", str(FOLDER / "known.json")) if SYSTEM == "windows" else ("sudo", "rm", str(FOLDER / "known.json"))
        run(*remove)
        wire.visits.clear()
        looks = 0
        while looks < 4 or looks < 20 and len(wire.visits) == looks:  # these machines can be very busy at first
            look_now()
            looks += 1
            time.sleep(1)
        while len(wire.visits) < 2 and looks < 40:  # it says "still here" 2 minutes after the last message
            time.sleep(8)
            look_now()
            looks += 1
    visits = list(wire.visits)
    say(f"{looks} looks, {len(visits)} messages. Bytes up and down, encryption included: {visits}")
    check("it stayed quiet at least once", 0 < len(visits) < looks, visits)
    check("the later messages are smaller than the first", len(visits) > 1 and all(visit[0] < visits[0][0] for visit in visits[1:]), visits)

    say("---- 4. Updating itself")
    SITE.comes_with(SITE.newer("9.0.1"))
    until("it's on 9.0.1, all by itself", lambda: SITE.is_on("9.0.1"), 240)

    say("---- 5. Versions it must not use")
    SITE.comes_with(SITE.newer("9.0.2", broken=True))
    row = until("it tried 9.0.2 and thought better of it", lambda: (r := SITE.row())["agent"]["state"] == "failed" and r, 300)
    check("it says why, and it's still on 9.0.1", "Broken on purpose" in row["agent"]["words"] and row["agent"]["version"] == "9.0.1", row)
    SITE.tampered = True
    SITE.comes_with(SITE.newer("9.0.3"))
    row = until("it refused a file that isn't the right one", lambda: (r := SITE.row())["agent"]["state"] == "failed" and "isn't the one" in r["agent"]["words"] and r, 240)
    SITE.tampered = False
    SITE.ask("POST", "/api/agents/updates/again", {"id": row["id"] if SYSTEM == "linux" else f"pc:{row['id']}"})
    until("asked to try again, it's on 9.0.3", lambda: SITE.is_on("9.0.3"), 240)
    check("its page still has readings on it", len(SITE.page()["gauges"]) >= 3)

    say("---- 6. Taking it off")
    take_it_off()

    say("---- 7. This version, from scratch")
    from_scratch()
    SITE.stop()
    say("All of it worked.")


if __name__ == "__main__":
    SITE = Site()
    try:
        main()
    finally:
        if SITE.process:
            SITE.process.kill()
