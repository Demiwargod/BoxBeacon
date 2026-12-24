"""
What's too old to trust: anything whose maker has stopped fixing security holes.

What it does:
    Makes the list behind Maintenance, Too old.

    Computers and servers say which system they run. The makers publish the day
    each version gets its last security fix, and those dates are written out
    here, copied from the makers' own pages. A version that isn't here is shown
    as "Can't tell", never as fine. One that's newer than all of these is fine.

    Switches, cameras, printers and the like can't be worked out: their makers
    don't publish dates in one place. Those are listed once for each model, with
    a search for the answer, and a person says what they found. An answer
    without a date wears off after a year.

    The dates are brought up to date with each release of Box Beacon, and the
    page says when that was.

What uses it: app/api_office.py, app/cyber.py, app/weekly.py, and the menu.
What it needs: what a person has answered, from app/settings.py.
"""

from __future__ import annotations

import calendar
import re
import time
from dataclasses import dataclass

CHECKED_ON = "24 Dec 2026"
WARN_DAYS = 365            # before the end of something that takes planning to replace
WARN_DAYS_SMALL = 60       # before the end of something an ordinary update puts right
ASK_AGAIN = 365 * 86400
ORDER = ("ended", "soon", "unknown", "ok")

MICROSOFT = "https://learn.microsoft.com/en-us/lifecycle/products/"
# Windows 11, by the build it reports -> (its name, the last day for Home and Pro, the last day for Enterprise and Education).
WINDOWS_11 = {22000: ("21H2", "2023-10-10", "2024-10-08"), 22621: ("22H2", "2024-10-08", "2025-10-14"), 22631: ("23H2", "2025-11-11", "2026-11-10"), 26100: ("24H2", "2026-10-13", "2027-10-12"),
              26200: ("25H2", "2027-10-12", "2028-10-10"), 26300: ("26H2", "2028-10-10", "2029-10-09"), 28000: ("26H1", "2028-03-14", "2029-03-13")}
# The long-term editions of Windows 10 and 11, by build -> (the last day, the last day for the IoT edition).
LONG_TERM = {14393: ("2026-10-13", "2026-10-13"), 17763: ("2029-01-09", "2029-01-09"), 19044: ("2027-01-12", "2032-01-13"), 26100: ("2029-10-09", "2034-10-10")}
WINDOWS_10 = "2025-10-14"
SERVERS = {"2008": "2020-01-14", "2012": "2023-10-10", "2016": "2027-01-12", "2019": "2029-01-09", "2022": "2031-10-14", "2025": "2034-11-14"}
DEBIAN = {"9": "2022-06-30", "10": "2024-06-30", "11": "2026-08-31", "12": "2028-06-30", "13": "2030-06-30"}
# Canonical gives the month. Ubuntu Pro makes the April ones of even years last longer.
UBUNTU = {"16.04": "2021-04", "18.04": "2023-05", "20.04": "2025-05", "22.04": "2027-05", "24.04": "2029-05", "24.10": "2025-07", "25.04": "2026-01", "25.10": "2026-07", "26.04": "2031-05", "26.10": "2027-07"}
MACOS = {"14": "soon", "15": "ok", "26": "ok", "27": "ok"}  # Apple gives no dates: this is which ones it was still fixing on the day above

# Equipment that guards the network or keeps things on it, so an old one matters, and what one of each is called.
EQUIPMENT = {"router": "router", "firewall": "firewall", "switch": "switch", "wifi": "access point", "storage": "storage", "server": "server", "camera": "camera", "recorder": "recorder",
             "printer": "printer", "phone": "desk phone", "doorbell": "doorbell", "alarm": "alarm"}
HOW_WINDOWS = ("On the PC, open *Settings*, then *Windows Update*.", "Press *Check for updates*, then install the newest version it offers.")


@dataclass
class End:
    """When a system stops being looked after."""

    name: str                   # e.g. "Windows 11 Pro, version 24H2"
    maker: str
    date: str = ""              # "2026-10-13", or "2027-05" when only the month is given
    state: str = ""             # for one without a date: "ended", "soon" or "ok"
    why: str = ""               # and why
    how: tuple = ()             # what to do about it
    link: str = ""              # the maker's own page
    small: bool = False         # an ordinary update puts it right


def last_moment(date: str) -> float:
    """The end of the last day, as a time. A month on its own means the end of that month."""
    year, month, *day = map(int, date.split("-"))
    return time.mktime((year, month, day[0] if day else calendar.monthrange(year, month)[1], 23, 59, 59, 0, 0, -1))


def in_words(date: str) -> str:
    """A date the way it's said, e.g. "13 October 2026" or "May 2027"."""
    year, month, *day = map(int, date.split("-"))
    return f"{f'{day[0]} ' if day else ''}{calendar.month_name[month]} {year}"


def newer(version: str, known: dict) -> bool:
    """True for a version that came out after everything on a list."""
    return tuple(map(int, version.split("."))) > max(tuple(map(int, one.split("."))) for one in known)


def end_of(system: str) -> End | None:
    """What's known about a system from what it calls itself, or None if it isn't one of these."""
    text = " ".join(str(system or "").split())
    build = int(found[1]) if (found := re.search(r"\(10\.0\.(\d+)", text)) else 0
    name = re.sub(r"^Microsoft ", "", text.split(" (")[0])
    if match := re.search(r"Windows Server (?:Standard |Datacenter )?(\d{4})", name):
        year = match[1]
        end = SERVERS.get(year)
        return End(name, "Microsoft", end or "", "" if end else "ok", "" if end else "It's newer than Box Beacon's list.",
                   ("Plan a move to a newer Windows Server. It means a new installation, not an update.", "Until then, Microsoft sells *Extended Security Updates*."), f"{MICROSOFT}windows-server-{year}" if end else "")
    if "Windows 1" in name:
        return _windows(name, build)
    if match := re.match(r"macOS (\d+)", text):
        return _macos(match[1])
    if match := re.match(r"(Debian|Raspbian|Raspberry Pi OS)\D*(\d+)", text):
        pi = match[1] != "Debian"
        how = ("On a Raspberry Pi, start again on a new card with *Raspberry Pi Imager*, then copy your files back.", "On anything else, follow Debian's own upgrade notes for the next version.")
        return _by_version(f"{'Raspberry Pi OS' if pi else 'Debian'} {match[2]}", "Debian", match[2], DEBIAN, how, "https://www.debian.org/releases/")
    if match := re.match(r"Ubuntu (\d+\.\d+)", text):
        long_term = match[1].endswith(".04") and int(match[1][:2]) % 2 == 0
        how = ("Sign in to the machine and run *sudo do-release-upgrade*. Make a backup first.", *(("*Ubuntu Pro* gives this version five more years. If you have it, press *Still looked after*.",) if long_term else ()))
        return _by_version(f"Ubuntu {match[1]}", "Canonical", match[1], UBUNTU, how, "https://ubuntu.com/about/release-cycle")
    return None


def _by_version(name: str, maker: str, version: str, dates: dict, how: tuple, link: str) -> End:
    """A system on a list by its version. A version that isn't there is either newer than the list, or one that ended before the list began.
    Ubuntu's in-between versions only last nine months, so the old ones aren't listed either."""
    if version in dates:
        return End(name, maker, dates[version], how=how, link=link)
    if newer(version, dates):
        return End(name, maker, state="ok", why="It's newer than Box Beacon's list.", link=link)
    return End(name, maker, state="ended", why=f"{maker} stopped fixing it years ago.", how=how, link=link)


def _windows(name: str, build: int) -> End | None:
    """Windows 10 or 11, by its edition and build."""
    if "LTSC" in name or "LTSB" in name:
        dates = LONG_TERM.get(build)
        return End(name, "Microsoft", dates["IoT" in name], how=("Plan a move to a newer long-term edition. It means a new installation, not an update.",), link=MICROSOFT) if dates else None
    if "Windows 10" in name:
        how = ("Open *Settings*, then *Windows Update*. If it can run Windows 11, the update is offered there.", "If it can't, plan to replace it. If you pay for *Extended Security Updates*, press *Still looked after*.")
        return End(name, "Microsoft", WINDOWS_10, how=how, link=f"{MICROSOFT}windows-10-home-and-pro")
    business = re.search(r"Enterprise|Education", name) and "Pro Education" not in name
    link = f"{MICROSOFT}windows-11-{'enterprise-and-education' if business else 'home-and-pro'}"
    if build in WINDOWS_11:
        version, usual, longer = WINDOWS_11[build]
        return End(f"{name}, version {version}", "Microsoft", longer if business else usual, how=HOW_WINDOWS, link=link, small=True)
    return End(name, "Microsoft", state="ok", why="It's newer than Box Beacon's list.", link=link) if build > max(WINDOWS_11) else None


def _macos(version: str) -> End:
    """Apple fixes its newest few versions, and doesn't say when it'll stop."""
    state = MACOS.get(version) or ("ok" if newer(version, MACOS) else "ended")
    why = {"ok": "Apple doesn't give dates, but it's still fixing this version.", "soon": "Apple fixes everything in its newest three versions. This one only gets some of the fixes now.",
           "ended": "Apple fixes its newest three versions, and this isn't one of them."}[state]
    return End(f"macOS {version}", "Apple", state=state, why=why, link="https://support.apple.com/100100", small=True,
               how=("On the Mac, open *System Settings*, *General*, then *Software Update*.", "If no newer version is offered, that Mac is too old for one. Plan to replace it."))


def system_of(device) -> str:
    """What a device says it runs, or ""."""
    return str(device.info.get("OS") or device.info.get("Windows") or device.info.get("System") or "")


class TooOld:
    """The list, with what people have said about it."""

    def __init__(self, settings):
        """Their answers are in settings.values["too_old"]: key -> {"says": "ok" or "old", "until", "by", "at"}."""
        self.settings = settings

    @property
    def said(self) -> dict:
        """Every answer."""
        return self.settings.values["too_old"]

    def rows(self, devices: list[tuple], made_by, now: float | None = None) -> list[dict]:
        """Every line, worst first. `devices` are app/main.py's (device, type, ...) rows, and `made_by(device, type)` gives make and model."""
        now, rows, models = now or time.time(), [], {}
        for device, kind, *_ in devices:
            end = end_of(system_of(device))
            here = {"id": device.id, "name": device.name}
            if end or (system_of(device) and kind.type in ("computer", "server")):
                rows.append(self._row(device.id, device.name, end, [here], system_of(device), now))
            elif kind.type in EQUIPMENT and not device.id.endswith((":internet", ":site", ":collector")):
                made = made_by(device, kind.type)
                called = " ".join(filter(None, (made["maker"], made["model"].removeprefix(made["maker"]).strip() or EQUIPMENT[kind.type]))) if made["maker"] else ""
                key = called or device.id  # with no make or model it's a line of its own
                models.setdefault(key, (called or device.name, []))[1].append(here)
        rows += [self._row(key, name, None, group, "", now) for key, (name, group) in models.items()]
        return sorted(rows, key=lambda r: (ORDER.index(r["state"]), r["ends"] or "9999", r["name"].casefold()))

    def _row(self, key: str, name: str, end: End | None, devices: list[dict], system: str, now: float) -> dict:
        """One line. What a person has said comes before what's written here."""
        said = self.said.get(key)
        row = {"key": key, "name": name, "what": end.name if end else system, "devices": devices, "state": "unknown", "ends": "", "why": "", "how": list(end.how) if end else [],
               "link": end.link if end else "", "maker": end.maker if end else "", "said": said}
        if said and (said["until"] or said["says"] == "old" or now - said["at"] < ASK_AGAIN):
            if said["until"]:
                row.update(self._until(said["until"], now, WARN_DAYS), why=f"{said['by']} said it's looked after until {in_words(said['until'])}.")
            else:
                row.update(state="ended" if said["says"] == "old" else "ok", why=f"{said['by']} said its maker has stopped fixing it." if said["says"] == "old" else f"{said['by']} said it's still looked after.")
        elif end and end.date:
            until = self._until(end.date, now, WARN_DAYS_SMALL if end.small else WARN_DAYS)
            row.update(until, why=f"{end.maker} {'stopped' if until['state'] == 'ended' else 'stops'} fixing security holes in it {'in' if len(end.date) == 7 else 'on'} {in_words(end.date)}.")
        elif end:
            row.update(state=end.state, why=end.why)
        else:
            row["why"] = "Box Beacon has no date for this system. Look it up once, and it remembers." if system else "Its maker doesn't publish this in a way Box Beacon can read. Look it up once, and it remembers."
        return row

    @staticmethod
    def _until(date: str, now: float, warn: int) -> dict:
        """The state that goes with a last day."""
        left = last_moment(date) - now
        return {"ends": date, "days": max(0, round(left / 86400)), "state": "ended" if left < 0 else "soon" if left < warn * 86400 else "ok"}

    def answer(self, key: str, says: str, until: str, by: str) -> None:
        """What a person found out: "ok" (perhaps until a month), "old", or "" to take an answer back."""
        until = str(until or "").strip()
        if says not in ("ok", "old", ""):
            raise ValueError("Say whether it's still looked after or too old.")
        if until and (says != "ok" or not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", until)):
            raise ValueError("Choose the month its updates end, or leave it empty.")
        self.said.pop(key, None)
        if says:
            self.said[key] = {"says": says, "until": until, "by": by, "at": time.time()}
        self.settings.values["too_old"] = dict(list(self.said.items())[-500:])
        self.settings.save()

    @staticmethod
    def count(rows: list[dict]) -> int:
        """How many devices are past their end, for the menu."""
        return sum(len(r["devices"]) for r in rows if r["state"] == "ended")
