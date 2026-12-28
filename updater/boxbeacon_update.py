#!/usr/bin/env python3
"""
Box Beacon updater - keeps a Box Beacon install on the newest published version.

What it does:
    Runs every 5 minutes (a systemd timer starts it). Each time it:
      1. asks the Box Beacon dashboard what to do: are automatic updates on,
         and has anyone pressed "Check now" or "Update now" in Settings?
      2. once an hour (or straight away after "Check now") asks GitHub for the
         newest published release;
      3. if that release is newer and updates are allowed, switches this
         folder to the release and rebuilds Box Beacon with Docker Compose,
         on the newest Python and packages there are, so their security fixes
         arrive with it;
      4. checks the new version is answering. If it is not, it puts back the
         version that was running before, which was kept until now. If the
         Cloudflare tunnel that comes with Box Beacon is in use, that's
         brought up to date as well.
      5. tells the dashboard what it found and did, for the Settings window.

    It never touches .env, config/config.yaml or your data. If files that come
    with Box Beacon have been edited by hand, it stops and says which ones,
    rather than overwrite your changes.

What uses it:
    On Windows there's no Docker, so installer/windows/program.py uses the same
    run() with its own way of finding and installing a version.
    Everywhere else, a systemd timer, set up once with:
        sudo python3 updater/boxbeacon_update.py install
    You can also run it by hand:  python3 updater/boxbeacon_update.py run

What it needs:
    Python 3 (built into Raspberry Pi OS), git and Docker Compose, and the
    .env file next to docker-compose.yml (for AGENT_TOKEN and the port).
    Only the Python standard library is used, so there is nothing to install.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

# The Box Beacon folder: this file lives in <folder>/updater/.
FOLDER = Path(__file__).resolve().parent.parent
STATE_FILE = FOLDER / ".updater-state.json"
REPO = os.environ.get("BOXBEACON_UPDATE_REPO", "Demiwargod/BoxBeacon")
GITHUB_CHECK_EVERY_SECONDS = 60 * 60  # once an hour
TIMER_EVERY_MINUTES = 5
HEALTH_WAIT_SECONDS = 5 * 60  # how long a new version gets to start answering
BUILD_TIMEOUT_SECONDS = 45 * 60  # building on a Pi can be slow
SERVICE_NAME = "boxbeacon-updater"
IMAGE = "boxbeacon:latest"  # what docker-compose.yml calls the version that's running
KEPT_IMAGE = "boxbeacon:before"  # a second name for it during an update, so that it's still there to go back to
IMAGE_LABEL = "com.demiwargods.boxbeacon"
# The stages of an update, shown in Settings as "Step 2 of 4: Building".
UPDATE_STEPS = ("Downloading", "Building", "Restarting", "Checking")
FIRST_BUILD_GUESS_SECONDS = 8 * 60  # until we have timed a build on this machine


# ------------------------------------------------------------------ small helpers (tested)
def version_tuple(text: str) -> tuple[int, ...]:
    """Turn "v0.2.10" into (0, 2, 10) so versions compare as numbers, not text."""
    parts = str(text).strip().lstrip("vV").split(".")
    return tuple(int(p) if p.isdecimal() else 0 for p in parts)


def read_env(path: Path) -> dict[str, str]:
    """Read KEY=value lines from a .env file, ignoring comments and blank lines."""
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def time_to_check_github(last_check: float, now: float, check_now: bool) -> bool:
    """True when it is time to ask GitHub again: hourly, or straight away on request.

    Also when the last time is still to come: a Pi has no clock of its own, so
    after a power cut it can be wrong for a while, by years.
    """
    return check_now or not 0 <= now - last_check < GITHUB_CHECK_EVERY_SECONDS


def should_update(current: str, latest: str, auto_update: bool, update_now: bool, failed_before: str = "") -> bool:
    """True when a newer release exists and updating is allowed (automatic, or asked for).

    A release that already failed to install is not tried again automatically,
    or a broken release would be rebuilt every 5 minutes. "Update now" still tries.
    """
    if not latest or version_tuple(latest) <= version_tuple(current):
        return False
    if update_now:
        return True
    return auto_update and latest != failed_before


# ------------------------------------------------------------------ talking to things
def call_dashboard(port: str, token: str, method: str, path: str, body: dict | None = None) -> dict:
    """Send one request to the Box Beacon dashboard on this machine and return its JSON reply."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=15) as reply:
        return json.loads(reply.read() or b"{}")


def newest_release() -> tuple[str, str]:
    """Ask GitHub for the newest published release: returns (version, web page)."""
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "boxbeacon-updater"},
    )
    with urllib.request.urlopen(request, timeout=20) as reply:
        release = json.loads(reply.read())
    return str(release["tag_name"]), str(release.get("html_url", ""))


def run_command(*command: str, timeout: int = 300) -> str:
    """Run a command in the Box Beacon folder; raise an error with its output if it fails."""
    result = subprocess.run(command, cwd=FOLDER, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        output = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError(f"{' '.join(command[:3])} failed: {output[-1] if output else 'no output'}")
    return result.stdout.strip()


def version_inside(tag: str) -> str:
    """The version a release says it is, read from its app/__init__.py without switching to it."""
    text = run_command("git", "show", f"{tag}:app/__init__.py")
    for line in text.splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip("\"'")
    return ""


def edited_files() -> list[str]:
    """Files that come with Box Beacon but have been changed by hand (your own files don't count)."""
    output = run_command("git", "status", "--porcelain", "--untracked-files=no")
    # Each line is a two-letter code, a space, then the file name.
    return [line.split(maxsplit=1)[1] for line in output.splitlines() if line.strip()]


def wait_until_running(port: str, version: str) -> bool:
    """Wait for the dashboard to answer with the expected version (any version if none is given)."""
    deadline = time.time() + HEALTH_WAIT_SECONDS
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5) as reply:
                answer = json.loads(reply.read()).get("version", "")
                if not version or version_tuple(answer) == version_tuple(version):
                    return True
        except Exception:
            pass  # still starting
        time.sleep(10)
    return False


def check_out(commit: str) -> None:
    """Move this folder to a release, or to one exact commit."""
    run_command("git", "-c", "advice.detachedHead=false", "checkout", "--quiet", commit)


def build() -> None:
    """Build the version in this folder, on the newest Python there is.

    Without --pull, Docker carries on with the one from the day Box Beacon was
    first installed, and never gets its security fixes. If a newer one can't be
    fetched, the one that's here will do for now.
    """
    try:
        run_command("docker", "compose", "build", "--pull", timeout=BUILD_TIMEOUT_SECONDS)
    except RuntimeError as err:
        print(f"[updater] couldn't build it on the newest Python ({err}). Trying with the one that's here.")
        run_command("docker", "compose", "build", timeout=BUILD_TIMEOUT_SECONDS)


def start_it() -> None:
    """Restart Box Beacon with whatever was built last."""
    run_command("docker", "compose", "up", "-d", "--remove-orphans", timeout=600)


def switch_to(tag: str, progress=lambda step, note: None) -> float:
    """Move this folder to a release and rebuild Box Beacon from it.

    Building and restarting are done as two commands, so Settings can show
    which one is happening. Returns how many seconds the build took.
    """
    check_out(tag)
    progress(2, "Building the new version. This is the longest step on a Raspberry Pi.")
    started = time.time()
    build()
    build_seconds = time.time() - started
    progress(3, "Restarting Box Beacon with the new version. The dashboard drops out for a few seconds.")
    start_it()
    return build_seconds


def keep_this_version() -> None:
    """Give the version that's running a second name, so building a new one doesn't leave nothing to go back to."""
    try:
        run_command("docker", "image", "tag", IMAGE, KEPT_IMAGE)
    except RuntimeError as err:
        print(f"[updater] couldn't keep this version ({err}). If the new one doesn't work, this one is built again.")


def go_back(commit: str) -> None:
    """Put back the version that was running before. It was kept, so that takes seconds and needs no internet."""
    check_out(commit)
    try:
        run_command("docker", "image", "tag", KEPT_IMAGE, IMAGE)
    except RuntimeError:
        run_command("docker", "compose", "build", timeout=BUILD_TIMEOUT_SECONDS)
    start_it()


def clear_old_images() -> None:
    """Delete the versions of Box Beacon that aren't used any more: each is up to 200 MB, and an SD card fills up.

    Only images with Box Beacon's own label (see the Dockerfile) that nothing uses.
    """
    for command in (("docker", "image", "rm", KEPT_IMAGE), ("docker", "image", "prune", "--force", "--filter", f"label={IMAGE_LABEL}")):
        try:
            run_command(*command)
        except Exception as err:
            print(f"[updater] couldn't clear an old version away ({err})")  # untidy, but nothing's wrong


def update_tunnel() -> None:
    """Bring the Cloudflare tunnel that comes with Box Beacon up to date, if it's running.

    It faces the internet, and nothing else would ever update it. By now Box
    Beacon itself is updated and answering, so a problem here is only noted.
    """
    tunnel = ("docker", "compose", "--profile", "tunnel")

    def version_in_use() -> str:
        """Which image the tunnel is running, or "" when it isn't running."""
        container = run_command(*tunnel, "ps", "--quiet", "cloudflared")
        return run_command("docker", "inspect", "--format", "{{.Image}}", container) if container else ""

    try:
        old = version_in_use()
        if not old:
            return
        run_command(*tunnel, "pull", "--quiet", "cloudflared", timeout=600)
        run_command(*tunnel, "up", "-d", "--no-deps", "cloudflared", timeout=600)
        if version_in_use() != old:
            run_command("docker", "image", "rm", old)  # or each one stays on the SD card
    except Exception as err:
        print(f"[updater] couldn't update the Cloudflare tunnel ({err}). It carries on as it was.")


def update_to(tag: str, port: str, progress=lambda step, note: None, current: str = "") -> tuple[str, str, float]:
    """Install a release, telling `progress` about each step.

    `current` is the version running now, so after going back we can wait for
    it to answer again. Returns (state, message, build seconds) for Settings.
    """
    changed = edited_files()
    if changed:
        return "blocked", f"Not updated: these files were changed by hand: {', '.join(changed)}. Undo with: git checkout -- <file>", 0
    before = run_command("git", "rev-parse", "HEAD")
    progress(1, f"Downloading {tag} from GitHub.")
    run_command("git", "fetch", "--tags", "--force", "--quiet", "origin", timeout=600)
    inside = version_inside(tag)
    if version_tuple(inside) != version_tuple(tag):
        # A release made before its version change was merged: installing it would
        # look like a failure, so refuse it up front and change nothing.
        return "failed", (f"Release {tag} says it is version {inside or 'unknown'} inside, so it was published "
                          f"from the wrong point. Nothing was changed. Publish a corrected release."), 0
    print(f"[updater] installing {tag}")
    build_seconds = 0.0
    keep_this_version()
    try:
        build_seconds = switch_to(tag, progress)
        progress(4, "Checking the new version has started and is answering.")
        if wait_until_running(port, tag):
            clear_old_images()
            update_tunnel()
            return "updated", f"Updated to {tag}.", build_seconds
        problem = "it did not start answering in time"
    except Exception as err:
        problem = str(err)
    print(f"[updater] {tag} failed ({problem}); going back")
    progress(4, f"That did not work ({problem}). Going back to the version you had.")
    try:
        go_back(before)
        if wait_until_running(port, current):  # so Settings can be told what happened
            clear_old_images()
        return "failed", f"Update to {tag} failed ({problem}). Went back to the version that was running.", build_seconds
    except Exception as err:
        return "failed", f"Update to {tag} failed ({problem}), and going back also failed ({err}). Run: docker compose up -d --build", build_seconds


# ------------------------------------------------------------------ one visit
def run(env_file: Path | None = None, state_file: Path | None = None, newest=None, update=None, steps: tuple[str, ...] = UPDATE_STEPS,
        guess: float = FIRST_BUILD_GUESS_SECONDS) -> int:
    """Do one visit: ask, check, maybe update, report. Returns 0 if all went to plan.

    With nothing given, that's for Box Beacon in Docker, in this folder. The
    rest is for a computer that does it differently: where its files are, how
    it finds the newest version and installs it, what its steps are called and
    how many seconds the second one usually takes.
    """
    env = read_env(env_file or FOLDER / ".env")
    state_file, newest, update = state_file or STATE_FILE, newest or newest_release, update or update_to
    port = env.get("BOXBEACON_PORT", "8080") or "8080"
    token = env.get("AGENT_TOKEN", "")
    if not token:
        print("[updater] AGENT_TOKEN is not set in .env - cannot talk to the dashboard")
        return 1

    try:
        plan = call_dashboard(port, token, "GET", "/api/updater/instructions")
    except Exception as err:
        print(f"[updater] the dashboard did not answer ({err}); will try again next time")
        return 1

    state = read_state(state_file)
    now = time.time()
    report: dict = {}
    if time_to_check_github(state.get("last_check", 0), now, plan.get("check_now", False)):
        try:
            latest, url = newest()
            state.update(latest=latest, latest_url=url, last_check=now)
            state_file.write_text(json.dumps(state), encoding="utf-8")
            report.update(checked_at=now)
        except urllib.error.HTTPError as err:
            if err.code == 404:  # GitHub answers 404 until the first release is published
                state.update(last_check=now)
                state_file.write_text(json.dumps(state), encoding="utf-8")
                report.update(checked_at=now)
            else:
                report.update(state="error", message=f"GitHub said HTTP {err.code} when checking for updates.")
        except Exception as err:
            report.update(state="error", message=f"Could not reach GitHub to check for updates ({err}).")

    latest = state.get("latest", "")
    report.update(latest=latest, latest_url=state.get("latest_url", ""))
    current = plan.get("version", "")
    if should_update(current, latest, plan.get("auto_update", True), plan.get("update_now", False), state.get("failed", "")):
        started_at = time.time()
        estimate = state.get("last_build_seconds") or guess

        def progress(step: int, note: str) -> None:
            """Tell Settings which step the update is on (it may be restarting, so failures are fine)."""
            print(f"[updater] step {step} of {len(steps)}: {note}")
            note_for_settings = {
                **report, "state": "updating", "message": note, "step": step, "steps": len(steps),
                "step_name": steps[step - 1], "started_at": started_at, "step_started_at": time.time(),
                "build_estimate": estimate,
            }
            try:
                call_dashboard(port, token, "POST", "/api/updater/report", note_for_settings)
            except Exception:
                pass  # only a progress note; carry on with the update

        try:
            result, message, build_seconds = update(latest, port, progress, current)
        except Exception as err:
            # It never got as far as changing anything: no internet halfway through, usually. Not "failed",
            # because that version is fine and the next visit, in a few minutes, should have another go.
            result, message, build_seconds = "error", f"Couldn't get {latest} ({err}). Nothing was changed, and it tries again in a few minutes.", 0
        if result == "updated" and build_seconds:
            state["last_build_seconds"] = round(build_seconds)  # a better guess next time
        state["failed"] = latest if result == "failed" else ""
        state_file.write_text(json.dumps(state), encoding="utf-8")
        report.update(state=result, message=message)
    elif "state" not in report:
        if latest and version_tuple(latest) > version_tuple(current):
            why = " It failed to install last time; press Update now to try again." if latest == state.get("failed") else ""
            report.update(state="update_available", message=f"{latest} is available.{why}")
        else:
            report.update(state="up_to_date", message="You have the newest version.")

    print(f"[updater] {report.get('state')}: {report.get('message')}")
    tell_dashboard(port, token, report)
    return 0 if report.get("state") not in ("failed", "blocked", "error") else 1


def tell_dashboard(port: str, token: str, report: dict, attempts: int = 12, pause: float = 10) -> bool:
    """Send the final report, trying for up to 2 minutes.

    Just after an update Box Beacon may still be starting. If this report never
    arrived, Settings would show "Installing" for ever and a pressed Update now
    would never be cleared, so it is worth waiting for.
    """
    for attempt in range(attempts):
        try:
            call_dashboard(port, token, "POST", "/api/updater/report", report)
            return True
        except Exception as err:
            if attempt == attempts - 1:
                print(f"[updater] could not tell the dashboard ({err})")
            else:
                time.sleep(pause)
    return False


def read_state(state_file: Path | None = None) -> dict:
    """Read the updater's own small memory file (when it last checked, what it found)."""
    try:
        value = json.loads((state_file or STATE_FILE).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------ setting up the timer
def install() -> int:
    """Set up the systemd timer that runs this every 5 minutes. Needs sudo."""
    if os.geteuid() != 0:
        print("Please run with sudo:  sudo python3 updater/boxbeacon_update.py install")
        return 1
    owner = FOLDER.stat().st_uid
    user = __import__("pwd").getpwuid(owner).pw_name  # the person who owns the Box Beacon folder
    service = f"""[Unit]
Description=Box Beacon updater
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
User={user}
WorkingDirectory={FOLDER}
ExecStart={sys.executable} {Path(__file__).resolve()} run
"""
    timer = f"""[Unit]
Description=Run the Box Beacon updater every {TIMER_EVERY_MINUTES} minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec={TIMER_EVERY_MINUTES}min

[Install]
WantedBy=timers.target
"""
    Path(f"/etc/systemd/system/{SERVICE_NAME}.service").write_text(service, encoding="utf-8")
    Path(f"/etc/systemd/system/{SERVICE_NAME}.timer").write_text(timer, encoding="utf-8")
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", f"{SERVICE_NAME}.timer"], check=True)
    print(f"Done. The updater runs every {TIMER_EVERY_MINUTES} minutes as '{user}' and checks for new versions hourly.")
    print(f"See what it did with:  journalctl -u {SERVICE_NAME} -n 20")
    return 0


def uninstall() -> int:
    """Remove the systemd timer. Needs sudo."""
    if os.geteuid() != 0:
        print("Please run with sudo:  sudo python3 updater/boxbeacon_update.py uninstall")
        return 1
    subprocess.run(["systemctl", "disable", "--now", f"{SERVICE_NAME}.timer"], check=False)
    for suffix in ("service", "timer"):
        Path(f"/etc/systemd/system/{SERVICE_NAME}.{suffix}").unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"], check=False)
    print("The updater has been removed. Box Beacon itself is untouched.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)  # each line reaches the log as it happens, with its own time
    actions = {"run": run, "install": install, "uninstall": uninstall}
    choice = sys.argv[1] if len(sys.argv) > 1 else ""
    if choice not in actions:
        print("Use one of:  run | install | uninstall")
        sys.exit(2)
    sys.exit(actions[choice]())
