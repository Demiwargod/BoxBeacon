#!/usr/bin/env python3
"""
Box Beacon's update helper for Raspberry Pi and Linux.

What it does:
    Lets your Box Beacon decide when this machine installs its updates. It asks
    "is it my turn?" once a minute, over an encrypted connection. When it is:
      1. it takes a picture of how things are: which services and containers
         are running, which doors are open, how much room there is;
      2. it installs the updates, with the machine's own apt, from the places
         this machine already gets them;
      3. it restarts the machine if the updates need it;
      4. it looks again, and says whether each update really went in, whether
         the machine came back, and whether everything that was running still is.

    What it can't do:
      * It can't be given a command or a program. All Box Beacon can say is
        "your turn, for these", and only updates this machine has found for
        itself count. A name that isn't on that list is ignored.
      * It holds no password, and Box Beacon has none for this machine. It has a
        certificate, and Box Beacon can't reach in: this asks, and is answered.

    While it's here, the machine doesn't update itself at other times. If it
    hasn't heard from Box Beacon for 14 days it hands that back, so a Box
    Beacon that's gone can never leave a machine without updates.

    Commands, all run with sudo:
      install     say yes (use the line from Box Beacon)
      show        what would be sent, and send nothing
      uninstall   take it back: the machine looks after its own updates again
    systemd uses two more: "run", all the time, and "apply", for one turn.

What uses it: systemd. app/update_controller.py decides what it's told.
What it needs: Python 3.7 or later, systemd, apt and openssl. Nothing else is
fetched, apart from newer versions of this file, and those only from Box
Beacon's official releases.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

VERSION = "1.0.0"
FOLDER = Path("/opt/boxbeacon-updates")
SERVICE = Path("/etc/systemd/system/boxbeacon-updates.service")
NOT_BY_ITSELF = Path("/etc/apt/apt.conf.d/99boxbeacon-updates")
OFFICIAL = "https://raw.githubusercontent.com/Demiwargod/BoxBeacon/refs/tags"
LOOK_EVERY = 3600               # how often apt is asked to look for updates
ALONE_FOR = 14 * 86400          # without a word from Box Beacon for this long, the machine updates itself again
SETTLE = 120                    # after a restart, how long things are given to start
TRY_AGAIN = 86400               # a newer version of this program that didn't work is left alone for a day
GIVE_UP = 900                   # and how long before one that hasn't started counts as a problem
MOST_SENT = 400                 # updates listed
NAME = re.compile(r"^[a-z0-9][a-z0-9.+-]{1,120}(:[a-z0-9-]{2,20})?$")   # what a package may be called
QUIET = {"DEBIAN_FRONTEND": "noninteractive", "APT_LISTCHANGES_FRONTEND": "none", "NEEDRESTART_MODE": "a", "NEEDRESTART_SUSPEND": "", "LC_ALL": "C"}
# After one of these, programs already running keep using the old one until they start again.
NEEDS_RESTART = re.compile(r"^(linux-|raspi-firmware|firmware-|libc6|libssl|openssl|systemd|dbus|libpam|libgnutls)")


class Problem(Exception):
    """Something to tell the person, in words that say what to do next. `code` is Box Beacon's answer, if it gave one."""

    def __init__(self, message: str, code: int = 0):
        """What went wrong."""
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------ asking the machine
def run(*command: str, timeout: int = 60, **more) -> str:
    """What a command prints, or "" if it isn't there or didn't work."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, errors="replace", env={**os.environ, **QUIET}, **more)
        return done.stdout.strip() if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def with_systemd() -> bool:
    """Whether systemd looks after this machine."""
    return Path("/run/systemd/system").exists()


def boot_id() -> str:
    """A number that's different every time the machine starts."""
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def refresh() -> bool:
    """Ask apt to look for updates. False if it couldn't reach anywhere."""
    try:
        return subprocess.run(["apt-get", "-o", "DPkg::Lock::Timeout=300", "-qq", "update"], capture_output=True, timeout=900, env={**os.environ, **QUIET}).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def upgradable(listing: str, held: set[str]) -> list[dict]:
    """apt's own list: "openssl/stable-security 3.0.15-1 arm64 [upgradable from: 3.0.14-1]". Not those somebody has told apt to leave alone."""
    out = []
    for line in listing.splitlines():
        m = re.match(r"([^/\s]+)/(\S+) (\S+) (\S+) \[upgradable from: ([^\]]+)\]", line)
        if m and m[1] not in held and NAME.match(m[1]):
            # Raspberry Pi's own packages come from one place that doesn't say which are for security, so they all count.
            security = "security" in m[2] or (m[1].startswith(("linux-image", "raspi-firmware")) and "rpt" in m[3])
            out.append({"name": m[1], "new": m[3], "now": m[5], "security": security})
    return sorted(out, key=lambda u: (not u["security"], u["name"]))[:MOST_SENT]


def waiting() -> list[dict]:
    """The updates this machine has found and not installed."""
    return upgradable(run("apt", "list", "--upgradable", timeout=180), set(run("apt-mark", "showhold").split()))


def kernel_parts(release: str) -> tuple[tuple[int, ...], str]:
    """"6.12.62+rpt-rpi-v8" as its version, (6, 12, 62), and its kind, "+rpt-rpi-v8"."""
    m = re.match(r"(\d+(?:\.\d+)*(?:-\d+)?)(.*)", release)
    return (tuple(int(n) for n in re.findall(r"\d+", m[1])), m[2]) if m else ((), release)


def newest_kernel(installed: list[str], running: str) -> str:
    """The newest one installed, of the same kind as the one running."""
    kind = kernel_parts(running)[1]
    return max((k for k in installed if kernel_parts(k)[1] == kind), key=lambda k: kernel_parts(k)[0], default=running)


def kernels() -> tuple[str, str]:
    """The kernel that's running, and the newest one installed."""
    running, folder = os.uname().release, Path("/lib/modules")
    installed = [p.name for p in folder.iterdir() if (p / "modules.dep").exists()] if folder.is_dir() else []
    return running, newest_kernel(installed, running)


def time_zone() -> str:
    """Where this machine's clock thinks it is: "Europe/London"."""
    try:
        return os.path.realpath("/etc/localtime").split("/zoneinfo/", 1)[1]
    except IndexError:
        return ""


def restart_wanted() -> bool:
    """Whether something that's been installed is waiting for a restart."""
    running, newest = kernels()
    return running != newest or any(Path(p).exists() for p in ("/run/reboot-required", "/var/run/reboot-required"))


def picture() -> dict:
    """How things are now, to compare with afterwards. Only what ought to be the same."""
    disk = shutil.disk_usage("/")
    # Services that start with the machine. Others come and go by themselves, and that isn't news.
    starts = {line.split()[0] for line in run("systemctl", "list-unit-files", "--type=service", "--state=enabled", "--no-legend", "--no-pager").splitlines() if line.strip()}
    on = {line.split()[0] for line in run("systemctl", "list-units", "--type=service", "--state=running", "--plain", "--no-legend", "--no-pager").splitlines() if line.strip()}
    failed = {line.split()[0] for line in run("systemctl", "--failed", "--plain", "--no-legend", "--no-pager").splitlines() if line.strip()}
    doors = {int(m[1]) for m in re.finditer(r"^\S+\s+\d+\s+\d+\s+(?!127\.|\[::1\])\S*:(\d+)\s", run("ss", "-ltnH"), re.M)}
    return {"services": sorted(on & starts), "failed": sorted(failed), "containers": sorted(run("docker", "ps", "--format", "{{.Names}}").split()), "doors": sorted(d for d in doors if d < 32768),
            "free": disk.free, "kernel": os.uname().release, "boot": boot_id()}


def versions(names: list[str]) -> dict[str, tuple[str, str]]:
    """Each package's version now, and whether it's properly installed ("ii")."""
    out = {}
    for name in names:
        for line in run("dpkg-query", "-W", "-f=${db:Status-Abbrev} ${Version}\n", name).splitlines():
            out[name] = (line.split()[-1], line.split()[0])
    return out


def at_least(has: str, wanted: str) -> bool:
    """Whether one version is as new as another. dpkg decides: it has rules of its own."""
    try:
        return subprocess.run(["dpkg", "--compare-versions", has, "ge", wanted], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ------------------------------------------------------------------ the three checks
def went_in(turn: dict, now: dict[str, tuple[str, str]], restart_left: bool = False) -> dict:
    """1. Did it go in? Each update's version, from the machine's own list, and never from what the installer said."""
    items = []
    for update in turn["updates"]:
        version, status = now.get(update["name"], ("", ""))
        items.append({"name": update["name"], "before": update.get("now", ""), "wanted": update["new"], "after": version, "ok": status.startswith("ii") and at_least(version, update["new"])})
    missing, (running, newest), many = [i["name"] for i in items if not i["ok"]], kernels(), len(items)
    gone = turn.get("gone") or []
    also = f"{len(gone)} {'was' if len(gone) == 1 else 'were'}n't offered any more by the time its turn came" if gone else ""
    items += [{"name": name, "before": "", "wanted": "", "after": "Not offered any more", "ok": True} for name in gone]
    if missing:
        return {"ok": False, "why": f"{len(missing)} of {many} didn't go in: {', '.join(missing[:5])}", "items": items}
    if running != newest and not restart_left:
        return {"ok": False, "why": f"The new kernel, {newest}, is installed, but it's still running {running}", "items": items}
    if not many:
        return {"ok": True, "why": f"Nothing went in. {also or 'It only had to restart'}", "items": items}
    return {"ok": True, "why": f"{'It is' if many == 1 else f'All {many} are'} the new version" + (f", and it's running the newest kernel, {running}" if any(i["name"].startswith("linux-image") for i in items) else "") + (f". {also}" if also else ""), "items": items}


def came_back(state: dict) -> dict:
    """2. Did it come back? If it didn't need to restart, it never went away."""
    if not state.get("restarted_at"):
        return {"ok": True, "why": "It still has to restart. There wasn't time" if state.get("restart_left") else "It didn't need to restart", "restarted_at": None, "back_at": None}
    if state["before"]["boot"] == boot_id():
        return {"ok": False, "why": "It was told to restart, and it didn't", "restarted_at": state["restarted_at"], "back_at": None}
    if restart_wanted():
        return {"ok": False, "why": "It restarted, but it still wants to restart", "restarted_at": state["restarted_at"], "back_at": state.get("back_at")}
    return {"ok": True, "why": "It restarted", "restarted_at": state["restarted_at"], "back_at": state.get("back_at")}


def still_well(before: dict, after: dict) -> dict:
    """3. Is it still well? What was running before, and isn't now."""
    compare, wrong = [], []
    for key, word, one in (("services", "Services running", "service"), ("containers", "Containers running", "container"), ("doors", "Ports open", "port")):
        gone = [str(x) for x in before[key] if x not in after[key]]
        if before[key] or after[key]:
            compare.append({"what": word, "before": str(len(before[key])), "after": f"{len(after[key])}" + (f", without {', '.join(gone[:5])}" if gone else ""), "ok": not gone})
        if gone:
            wrong.append(f"{'A' if len(gone) == 1 else len(gone)} {one}{'' if len(gone) == 1 else 's'} that {'was' if len(gone) == 1 else 'were'} {'open' if key == 'doors' else 'running'} {'is' if len(gone) == 1 else 'are'}n't now: {', '.join(gone[:5])}")
    new = [f for f in after["failed"] if f not in before["failed"]]
    compare.append({"what": "Services that have failed", "before": str(len(before["failed"])), "after": f"{len(after['failed'])}" + (f", with {', '.join(new[:5])}" if new else ""), "ok": not new})
    if new:
        wrong.append(f"{', '.join(new[:5])} failed to start")
    compare.append({"what": "Free space", "before": f"{before['free'] / 1e9:.1f} GB", "after": f"{after['free'] / 1e9:.1f} GB", "ok": after["free"] > 5e8})
    if after["free"] <= 5e8:
        wrong.append(f"Only {after['free'] / 1e6:.0f} MB of space is left")
    compare.append({"what": "Kernel", "before": before["kernel"], "after": after["kernel"], "ok": True})
    return {"ok": not wrong, "why": ". ".join(wrong) or "Everything that was running still is", "compare": compare}


SECRET = re.compile(r"(?i)((?:pass(?:word|wd|phrase)?|secret|token|api[-_ ]?key|authorization|bearer)[\"']?\s*[:=\s]\s*[\"']?(?:(?:bearer|basic)\s+)?)[^\s\"',;]{3,}")


def clean(text: str) -> str:
    """A log line without anything that looks like a password, and never too long."""
    return SECRET.sub(r"\1(taken out)", "".join(ch if ch.isprintable() else " " for ch in text)).strip()[:300]


def log_entries(state: dict) -> tuple[list[dict], str]:
    """What the logs say about it, the lines that matter marked, and the end of what the installer printed."""
    try:
        printed = (FOLDER / "apply.log").read_text(encoding="utf-8", errors="replace")
    except OSError:
        printed = ""
    began, lines = state.get("installing_at") or time.time(), []
    ended = (state.get("applied") or {}).get("ended") or began
    for text in printed.splitlines():
        bad = bool(re.match(r"(E: |W: .*fail|dpkg: error|Error|Failed)|.*(error processing|No space left|Hash Sum mismatch|unmet dependencies)", text))
        if bad or re.match(r"(Setting up|Removing|The following packages|\d+ upgraded)", text):
            lines.append({"at": ended if bad else began, "from": "apt", "text": clean(text), "bad": bad})
    for back in ("-1", "0") if state.get("restarted_at") else ("0",):
        for row in run("journalctl", "-b", back, "-p", "err", "--since", f"@{int(began)}", "-o", "json", "--no-pager", "-n", "60", timeout=90).splitlines():
            try:
                entry = json.loads(row)
                lines.append({"at": int(entry["__REALTIME_TIMESTAMP"]) / 1e6, "from": str(entry.get("_SYSTEMD_UNIT") or entry.get("SYSLOG_IDENTIFIER") or "system")[:60],
                              "text": clean(str(entry.get("MESSAGE"))), "bad": True})
            except (ValueError, KeyError, TypeError):
                continue
    lines.sort(key=lambda line: line["at"])
    return [*(line for line in lines if line["bad"])][-60:] + [line for line in lines if not line["bad"]][:40], "\n".join(clean(text) for text in printed.splitlines())[-60_000:]


# ------------------------------------------------------------------ one turn, a step at a time
def private_file(path: Path, text: str) -> None:
    """Write a file only root can read, all in one go, so a power cut can't leave half of one."""
    working = path.with_name(path.name + ".new")
    working.touch(mode=0o600)
    with open(working, "w", encoding="utf-8") as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    working.replace(path)


def load(name: str) -> dict:
    """One of this program's own files, or {} if it isn't there or can't be read."""
    try:
        found = json.loads((FOLDER / name).read_text(encoding="utf-8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def save(state: dict) -> None:
    """Remember where it's got to. It has to know after a restart."""
    private_file(FOLDER / "state.json", json.dumps(state))


def begin(state: dict, turn: dict, found: list[dict]) -> None:
    """Its turn has come. Only updates this machine found for itself count, whatever Box Beacon named."""
    mine = {u["name"]: u for u in found}
    wanted = [mine[u["name"]] for u in turn.get("updates", []) if isinstance(u, dict) and u.get("name") in mine]
    # One that isn't on its list any more went in some other way, or a newer one has taken its place.
    gone = [u["name"] for u in turn.get("updates", []) if isinstance(u, dict) and NAME.match(str(u.get("name"))) and u["name"] not in mine]
    state.update(turn={"id": str(turn["id"])[:60], "updates": wanted, "gone": gone, "restart_by": float(turn.get("restart_by") or 0)}, stage="installing", before=picture(), installing_at=time.time(),
                 restarted_at=None, back_at=None, applied=None, result=None, restart_left=False)
    for old in ("applied.json", "apply.log"):
        (FOLDER / old).unlink(missing_ok=True) if sys.version_info >= (3, 8) else (FOLDER / old).exists() and (FOLDER / old).unlink()
    save(state)
    if with_systemd():
        # In a service of its own: an update to Python or systemd restarts this one, and that mustn't stop apt half way.
        subprocess.run(["systemctl", "reset-failed", "boxbeacon-apply"], capture_output=True, check=False)
        subprocess.run(["systemd-run", "--unit=boxbeacon-apply", "--collect", "--quiet", sys.executable, str(FOLDER / "updates.py"), "apply"], check=False)
    else:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "apply"], start_new_session=True)


def apply() -> None:
    """Install this turn's updates. What apt prints goes in apply.log, and how it ended in applied.json."""
    names = [u["name"] for u in (load("state.json").get("turn") or {}).get("updates", []) if NAME.match(str(u.get("name")))]
    code = 0
    (FOLDER / "apply.log").touch(mode=0o600)
    with open(FOLDER / "apply.log", "w", encoding="utf-8") as log:
        if names:
            # Settings somebody has changed are kept. New packages come along only if one of these needs them.
            code = subprocess.run(["apt-get", "-y", "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold", "-o", "DPkg::Lock::Timeout=900", "install", "--only-upgrade", "--", *names],
                                  stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env={**os.environ, **QUIET}).returncode
        if code:  # finish anything that was left half done, so the machine isn't worse off than before
            subprocess.run(["dpkg", "--force-confold", "--configure", "-a"], stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env={**os.environ, **QUIET})
    private_file(FOLDER / "applied.json", json.dumps({"code": code, "ended": time.time()}))


def applying() -> bool:
    """Whether the installing is still going on."""
    return run("systemctl", "is-active", "boxbeacon-apply") in ("active", "activating") if with_systemd() else not (FOLDER / "applied.json").exists()


def carry_on(state: dict, now: float) -> None:
    """Take the turn one step further, if it's ready for one."""
    if state["stage"] == "installing" and not (now - state["installing_at"] > 20 and not applying()):
        return
    if state["stage"] == "installing":
        state["applied"] = load("applied.json")
        if not state["applied"]:  # it was cut off, by a power cut perhaps: finish what was left half done
            with open(FOLDER / "apply.log", "a", encoding="utf-8") as log:
                subprocess.run(["dpkg", "--force-confold", "--configure", "-a"], stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env={**os.environ, **QUIET}, check=False)
            state["applied"] = {"code": -1, "ended": now}
        names = [u["name"] for u in state["turn"]["updates"]]
        wants = restart_wanted() or any(NEEDS_RESTART.match(n) for n in names)
        # If it didn't go in, a restart wouldn't help, and might not come back.
        if state["applied"]["code"] == 0 and wants and now < state["turn"]["restart_by"]:
            state.update(stage="restarting", restarted_at=now)
            save(state)
            subprocess.run(["systemctl", "reboot"] if with_systemd() else ["true"], check=False)
            return
        state.update(stage="checking", back_at=now, restart_left=state["applied"]["code"] == 0 and wants)  # there wasn't time for one: it's done at the next turn
    elif state["stage"] == "restarting":
        if state["before"]["boot"] == boot_id() and now - state["restarted_at"] < 600:
            return  # it's on its way down
        state["stage"], state["back_at"] = "checking", now
        save(state)
        return
    elif state["stage"] == "checking" and (not state.get("restarted_at") or now - state["back_at"] >= SETTLE):
        after = picture()
        if state.get("restarted_at") and now - state["back_at"] < GIVE_UP and not still_well(state["before"], after)["ok"]:
            return  # some things take their time after a restart
        lines, whole = log_entries(state)
        state["result"] = {"turn": state["turn"]["id"], "started": state["installing_at"], "ended": now, "code": state["applied"]["code"], "log": lines, "whole": whole,
                           "restart_left": bool(state.get("restart_left")),
                           "checks": {"in": went_in(state["turn"], versions([u["name"] for u in state["turn"]["updates"]]), bool(state.get("restart_left"))), "back": came_back(state), "well": still_well(state["before"], after)}}
        state["stage"] = "done"
    save(state)


# ------------------------------------------------------------------ the machine's own updates
def take_over() -> None:
    """Stop the machine updating itself, so nothing goes in outside its turns. One file, which is easy to take away again."""
    words = "// Box Beacon says when this machine updates. Take this file away and it looks after itself again.\nAPT::Periodic::Unattended-Upgrade \"0\";\n"
    if NOT_BY_ITSELF.parent.is_dir() and (not NOT_BY_ITSELF.exists() or NOT_BY_ITSELF.read_text() != words):
        NOT_BY_ITSELF.write_text(words)


def hand_back() -> None:
    """The machine looks after its own updates again, as it did before."""
    if NOT_BY_ITSELF.exists():
        NOT_BY_ITSELF.unlink()


# ------------------------------------------------------------------ keys and certificates
def openssl(*arguments: str) -> bytes:
    """Run openssl, or stop with what it said."""
    done = subprocess.run(["openssl", *arguments], capture_output=True, timeout=60)
    if done.returncode:
        raise Problem(f"This machine couldn't make its key or certificate: {done.stderr.decode(errors='ignore').strip()[-200:]}")
    return done.stdout


def make_key_and_request(folder: Path, key: str) -> str:
    """Make a private key only root can read, and the request that asks Box Beacon to sign it."""
    (folder / key).touch(mode=0o600)
    openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(folder / key))
    os.chmod(folder / key, 0o600)
    # Box Beacon ignores the name in the request and chooses its own.
    return openssl("req", "-new", "-key", str(folder / key), "-subj", "/CN=linux", "-sha256").decode()


def fingerprint_of(certificate: Path) -> str:
    """The fingerprint people compare: the first 16 bytes of SHA-256 of the raw public key."""
    text = openssl("x509", "-in", str(certificate), "-noout", "-pubkey").decode()
    der = base64.b64decode("".join(line for line in text.splitlines() if "-----" not in line))
    return hashlib.sha256(der[-65:]).hexdigest().upper()[:32]  # the key itself is the last 65 bytes


# ------------------------------------------------------------------ talking to Box Beacon
def ask(url: str, body: dict | None = None, context: ssl.SSLContext | None = None, headers: dict | None = None) -> bytes:
    """Send some JSON (or just fetch, with no body) and return the answer, or stop with Box Beacon's own words about what's wrong."""
    request = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "User-Agent": f"boxbeacon-updates/{VERSION}", **(headers or {})})
    # Never through a proxy: Box Beacon is on this network, and a proxy couldn't pass on the certificate.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
    try:
        with opener.open(request, timeout=30) as answer:
            return answer.read()
    except urllib.error.HTTPError as problem:
        try:
            detail = json.loads(problem.read()).get("detail", "")
        except (ValueError, AttributeError):
            detail = ""
        raise Problem(str(detail) or f"Box Beacon answered with error {problem.code}.", problem.code) from None
    except (OSError, ValueError) as problem:
        raise Problem(f"Couldn't reach Box Beacon at {url.split('/api')[0].split('/v1')[0]} ({problem}). Check this machine is on the same network, and that the address is right.") from None


def secure_connection(folder: Path) -> ssl.SSLContext:
    """An encrypted connection that trusts only your Box Beacon, and shows it this machine's certificate.

    The name in Box Beacon's certificate isn't checked, because its address may
    change. What's checked is stronger: it must be signed by the very key whose
    fingerprint was compared at install.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_REQUIRED
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_verify_locations(cafile=str(folder / "box-beacon.pem"))
    context.load_cert_chain(str(folder / "certificate.pem"), str(folder / "key.pem"))
    return context


def tell(folder: Path, message: dict, where: str = "") -> dict:
    """Say how things are, and hear whether it's this machine's turn."""
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    answer = json.loads(ask(f"{config['report_url']}/v1/updates{where}", message, secure_connection(folder)))
    return answer if isinstance(answer, dict) else {}


def message(state: dict, found: list[dict], looked: float, only_hello: bool = False) -> dict:
    """Everything that's sent, and nothing else is. A hello is never answered with a turn."""
    return {"helper": f"linux {VERSION}", "hello": only_hello, "boot": boot_id(), "stage": state.get("stage") or "idle", "turn": (state.get("turn") or {}).get("id"), "looked": looked, "waiting": found,
            "restart_wanted": restart_wanted(), "kernel": os.uname().release, "zone": time_zone(), "own_updates": not NOT_BY_ITSELF.exists(), "result": state.get("result"),
            "update_problem": load("update-problem.json") or None}


def swap_certificate() -> None:
    """The certificate has nearly run out: ask for a new one, for a new key."""
    request = make_key_and_request(FOLDER, "new-key.pem")
    private_file(FOLDER / "new-certificate.pem", tell(FOLDER, {"csr": request}, "/renew")["certificate"])
    # Both are ready before either is swapped, so a power cut can't leave a key without its certificate for long.
    (FOLDER / "new-key.pem").replace(FOLDER / "key.pem")
    (FOLDER / "new-certificate.pem").replace(FOLDER / "certificate.pem")


# ------------------------------------------------------------------ keeping itself up to date
def parts_of(version) -> tuple[int, ...]:
    """"1.0.10" as (1, 0, 10), so versions compare as numbers. () if it isn't a version."""
    return tuple(int(part) for part in version.split(".")) if re.fullmatch(r"\d{1,4}(\.\d{1,4}){2}", str(version)) else ()


def newer_helper(update) -> bool:
    """Put a newer version of this file in place, if there is one. True if there's now a new one to start.

    Box Beacon gives a version number and a fingerprint. The file comes from
    the official releases, so not even someone who had taken over your Box
    Beacon could make this machine run a program of their own.
    """
    if not isinstance(update, dict) or parts_of(update.get("version")) <= parts_of(VERSION) or not parts_of(update.get("release")) or not re.fullmatch(r"[0-9a-f]{64}", str(update.get("sha256"))):
        return False
    before = load("update-problem.json")
    if before.get("version") == update["version"] and time.time() - float(before.get("at") or 0) < TRY_AGAIN and update.get("again") is not True:
        return False
    new, step = FOLDER / "new-updates.py", "fetch"
    try:
        with urllib.request.urlopen(f"{OFFICIAL}/v{update['release']}/agents/updates/boxbeacon_updates.py", timeout=30) as answer:
            data = answer.read(2_000_000)
        step = "check"
        if hashlib.sha256(data).hexdigest() != update["sha256"]:
            raise ValueError("The newer version on GitHub isn't the one Box Beacon expects, so it wasn't used.")
        step = "try"
        new.touch(mode=0o600)
        new.write_bytes(data)
        if subprocess.run([sys.executable, str(new), "hello"], capture_output=True, timeout=60).returncode != 0:
            raise ValueError("The newer version didn't work here, so this one was kept.")
        new.replace(FOLDER / "updates.py")
        return True
    except (OSError, subprocess.SubprocessError, ValueError) as problem:
        why = f"Couldn't fetch the newer version ({problem})." if step == "fetch" else str(problem)
        print(why)
        private_file(FOLDER / "update-problem.json", json.dumps({"version": update["version"], "step": step, "why": why[:300], "at": time.time()}))
        return False


# ------------------------------------------------------------------ round and round
def once(state: dict, seen: dict) -> int:
    """One go: carry on with a turn, ask Box Beacon, and do what it says. Returns how many seconds to wait. `seen` is what apt last said."""
    now = time.time()
    if state.get("stage") in ("installing", "restarting", "checking"):
        carry_on(state, now)
    busy = state.get("stage") in ("installing", "restarting")
    if not busy and now - seen.get("looked", 0) >= LOOK_EVERY:
        seen["looked"] = now if refresh() else seen.get("looked", 0) or now - LOOK_EVERY + 300
        seen["found"] = waiting()
    answer = tell(FOLDER, message(state, seen.get("found", []), seen.get("looked", 0)))
    state["heard"] = now
    if state.get("result") and answer.get("got") == state["result"]["turn"]:
        # The picture is kept: it may be asked to look again tomorrow, when people are using it.
        state.update(stage="idle", result=None, last=state["turn"]["id"])
        seen["looked"] = 0
    take_over()
    save(state)
    if state.get("stage") in (None, "idle"):
        if answer.get("renew"):
            swap_certificate()
        if answer.get("look") and answer["look"] == state.get("last") and state.get("before"):
            state["result"] = {"turn": f"{state['last']}+", "again": True, "ended": now, "checks": {"well": still_well(state["before"], picture())}}
            save(state)
            return 1
        turn = answer.get("turn")
        if isinstance(turn, dict) and turn.get("id"):
            refresh()
            seen.update(looked=time.time(), found=waiting())
            begin(state, turn, seen["found"])
            return 20
        if newer_helper(answer.get("helper")):
            raise SystemExit(3)  # systemd starts it again, and that's the new one
    return max(5, min(600, int(answer.get("ask_again") or 60)))


def run_for_ever() -> None:
    """What the service does."""
    state, seen = load("state.json"), {}
    state.setdefault("heard", time.time())
    while True:
        try:
            pause = once(state, seen)
        except Problem as problem:
            print(f"{time.strftime('%d %b %H:%M')}  {problem}", flush=True)
            if problem.code == 410:
                uninstall()
                return
            if time.time() - state["heard"] > ALONE_FOR:
                hand_back()
            pause = 60
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as problem:
            print(f"{time.strftime('%d %b %H:%M')}  {type(problem).__name__}: {problem}", flush=True)
            pause = 60
        time.sleep(pause)


# ------------------------------------------------------------------ saying yes, and taking it back
UNIT = """[Unit]
Description=Box Beacon update helper
After=network-online.target
Wants=network-online.target

[Service]
ExecStart={python} {program} run
Restart=on-failure
RestartSec=15
# Never closed half way through a turn to make room: it's what brings the machine back.
OOMScoreAdjust=-500

[Install]
WantedBy=multi-user.target
"""


def install(server: str, code: str, fingerprint: str, program: str = "") -> None:
    """Say yes. Nothing is kept unless every step works.

    `fingerprint` is Box Beacon's own and `program` is this program's, as SHA-256. Both come from the pasted line.
    """
    server, wanted = server.rstrip("/"), "".join(fingerprint.split()).upper()
    if os.geteuid() != 0:
        raise Problem("Put sudo in front of the line and try again.")
    if len(wanted) != 32:
        raise Problem("Paste the whole line from Box Beacon: it holds the address, the code and the fingerprint.")
    if not shutil.which("apt-get"):
        raise Problem("This machine doesn't use apt, so Box Beacon can't update it yet. Nothing was installed.")
    if not with_systemd():
        raise Problem("This machine doesn't use systemd, so Box Beacon can't update it. Nothing was installed.")
    if not shutil.which("openssl"):
        subprocess.run(["apt-get", "install", "-y", "-qq", "openssl"], env={**os.environ, **QUIET}, stdout=subprocess.DEVNULL, check=False)
    working = FOLDER.with_name(FOLDER.name + ".new")
    shutil.rmtree(working, ignore_errors=True)
    working.mkdir(parents=True, mode=0o700)
    try:
        print("1 of 4  Making this machine's own key")
        # The line runs this program straight from the network, so fetch a copy to keep before the code is used up.
        copy = ask(f"{server}/api/enrol/updates/linux", headers={"X-Enrol-Code": code})
        if program and hashlib.sha256(copy).hexdigest() != program.lower():
            raise Problem("The program that arrived isn't the one your Box Beacon made, so nothing was installed. Make a new line in Box Beacon and try again.")
        (working / "updates.py").write_bytes(copy)
        request = make_key_and_request(working, "key.pem")
        print("2 of 4  Joining Box Beacon with the one-time code")
        joined = json.loads(ask(f"{server}/api/enrol/updates", {"code": code, "csr": request}))
        (working / "certificate.pem").write_text(joined["certificate"], encoding="utf-8")
        (working / "box-beacon.pem").write_text(joined["ca_certificate"], encoding="utf-8")
        print("3 of 4  Checking it really is your Box Beacon")
        if fingerprint_of(working / "box-beacon.pem") != wanted:
            raise Problem("The fingerprints don't match, so this isn't your Box Beacon. Nothing was installed. Check the address in the line, and take this machine back in Update controller, Machines.")
        (working / "config.json").write_text(json.dumps({"report_url": joined["report_url"]}), encoding="utf-8")
        tell(working, message({}, [], 0, only_hello=True))
        # Only root may read or change any of it. Said outright, because a folder can have rules of its own for new files.
        os.chmod(working, 0o700)
        for file in working.iterdir():
            os.chmod(file, 0o600)
        shutil.rmtree(FOLDER, ignore_errors=True)
        working.replace(FOLDER)
    except BaseException:
        shutil.rmtree(working, ignore_errors=True)
        raise
    print("4 of 4  Starting it, now and whenever this machine starts")
    take_over()
    SERVICE.write_text(UNIT.format(python=sys.executable, program=FOLDER / "updates.py"), encoding="utf-8")
    subprocess.run(["systemctl", "daemon-reload"], check=False)
    subprocess.run(["systemctl", "enable", "-q", "--now", "boxbeacon-updates"], check=False)
    subprocess.run(["systemctl", "restart", "boxbeacon-updates"], check=False)
    print(f"Done. Box Beacon now says when {joined['name']} is updated. To take it back: sudo python3 {FOLDER}/updates.py uninstall")


def uninstall() -> None:
    """Remove everything install() added, and give the machine its own updates back."""
    hand_back()
    subprocess.run(["systemctl", "disable", "-q", "boxbeacon-updates"], capture_output=True, check=False)
    if SERVICE.exists():
        SERVICE.unlink()
    shutil.rmtree(FOLDER, ignore_errors=True)
    print("Box Beacon doesn't update this machine any more. It looks after its own updates again.", flush=True)
    subprocess.run(["systemctl", "daemon-reload"], capture_output=True, check=False)
    subprocess.run(["systemctl", "stop", "--no-block", "boxbeacon-updates"], capture_output=True, check=False)


def main() -> None:
    """The command line."""
    parser = argparse.ArgumentParser(description="Lets your Box Beacon decide when this machine is updated.")
    parser.add_argument("command", choices=["install", "run", "apply", "hello", "show", "uninstall"])
    for name in ("server", "code", "fingerprint", "program"):
        parser.add_argument(f"--{name}", default="")
    given = parser.parse_args()
    try:
        if given.command == "install":
            install(given.server, given.code, given.fingerprint, given.program)
        elif given.command == "show":
            print(json.dumps({**message(load("state.json"), waiting(), 0), "picture": picture()}, indent=2))
        elif given.command == "hello":
            tell(FOLDER, message(load("state.json"), [], 0, only_hello=True))
        else:
            {"run": run_for_ever, "apply": apply, "uninstall": uninstall}[given.command]()
    except (Problem, PermissionError) as problem:
        sys.exit(str(problem) if isinstance(problem, Problem) else "Put sudo in front of it and try again.")


if __name__ == "__main__":
    main()
