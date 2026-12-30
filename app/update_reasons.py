"""
Why an update didn't work, in plain words.

What it does:
    Reads what a machine sent back after its updates, finds the reason in it,
    and says it in words somebody can act on, with what to do. The machine's
    own code or line is always kept beside it.

    It never guesses. If the reason isn't one of these, it says that Box Beacon
    doesn't know this one, and the log entries are there to read.

What uses it: app/update_controller.py.
What it needs: nothing.
"""

from __future__ import annotations

import re

# What to look for in the log of a machine that uses apt: (a pattern, what happened, what to do). The first that fits is the one, so the causes come before what follows from them.
APT = (
    (r"No space left on device.*/boot|/boot.*No space left on device|free space.* in /boot", "the part of the disk it starts from is full", "Remove old kernels with *sudo apt autoremove*, then clear the block."),
    (r"No space left on device|don't have enough free space|not enough free space", "it ran out of space", "Free some space on it, then clear the block."),
    (r"Read-only file system", "its disk can't be written to", "This often means that a memory card is worn out. Copy anything you need from it first, then try another card."),
    (r"Hash Sum mismatch|File has unexpected size", "a download didn't arrive whole", "It usually works the next time. Clear the block to try again."),
    (r"NO_PUBKEY|EXPKEYSIG|is not signed|couldn't be verified", "it doesn't trust one of the places its updates come from", "The key for that place has changed or run out. The log entries name it. Get the new one from its makers."),
    (r"Temporary failure resolving|Could not resolve|Failed to fetch|Unable to connect|Connection (failed|timed out)", "it couldn't reach the place its updates come from", "Check that it can reach the internet, and that its DNS works. Then clear the block."),
    (r"Could not get lock|Unable to acquire the dpkg frontend lock", "something else on it was installing at the same time", "Wait for that to finish, then clear the block."),
    (r"unmet dependencies|held broken packages|pkgProblemResolver", "two of its programs want different versions of a third", "Run *sudo apt install -f* on it, and read what it suggests before you say yes."),
)
PACKAGE = re.compile(r"error processing (?:package|archive) (\S+)")

WINDOWS = {
    "0x80070070": ("it ran out of space", "Free some space on C:, then clear the block."),
    "0x800f0922": ("the small part of the disk that Windows starts from has no room, or Windows couldn't reach Microsoft", "Turn off any VPN on it and try again. If that doesn't do it, the system partition needs more room."),
    "0x80070020": ("another program was using one of the files", "This is often a virus checker. Restart it, then clear the block."),
    "0x80073712": ("some of Windows' own files are damaged", "Run *DISM /Online /Cleanup-Image /RestoreHealth* on it as an administrator, then clear the block."),
    "0x800f081f": ("some of Windows' own files are missing", "Run *DISM /Online /Cleanup-Image /RestoreHealth* on it as an administrator, then clear the block."),
    "0x80070643": ("the update's own installer stopped", "Restart it, then clear the block. If it happens again, install this one by hand to see what it says."),
    "0x80240022": ("every update it tried failed", "The log entries say more about each."),
    "0x8024402c": ("it couldn't reach Microsoft", "Check that it can reach the internet, and that its DNS works. Then clear the block."),
    "0x80072ee2": ("Microsoft didn't answer in time", "It usually works the next time. Clear the block to try again."),
    "0x800705b4": ("it took too long", "It usually works the next time. Clear the block to try again."),
    "0x80070002": ("a file it needed wasn't there", "Restart it, then clear the block."),
    "0x80070bc9": ("it has to restart before anything else can be installed", "Restart it, then clear the block."),
}


def words(problem: str, fix: str, code: str = "", known: bool = True) -> dict:
    """The answer, always in the same shape."""
    return {"problem": problem, "fix": fix, "code": code[:200], "known": known}


def not_known(code: str) -> dict:
    """Not one of ours, and it says so."""
    return words("Box Beacon doesn't know this reason", "The log entries below are all it said. Look the code or the first red line up on its makers' website.", code, known=False)


def why(system: str, result: dict) -> dict:
    """The reason a turn didn't pass, from what the machine sent back."""
    checks = result.get("checks") or {}
    lines = [str(line.get("text") or "") for line in result.get("log") or [] if isinstance(line, dict) and line.get("bad")]
    if result.get("silent"):
        return words("it hasn't been heard from since", "Look at the machine itself: is it on, and what does its screen say? If it's still starting, this clears up when it's back.")
    if not (checks.get("in") or {}).get("ok", True):
        if system == "windows":
            code = next((m[0].lower() for m in (re.search(r"0x[0-9a-fA-F]{8}", text) for text in [str(result.get("code") or ""), *lines]) if m), "")
            return words(*WINDOWS[code], code) if code in WINDOWS else not_known(code)
        text = "\n".join([*lines, str(result.get("whole") or "")])
        for pattern, problem, fix in APT:
            if found := re.search(pattern, text):
                line = next((one for one in text.splitlines() if re.search(pattern, one)), found[0])
                return words(problem, fix, line)
        if package := PACKAGE.search(text):
            return words(f"{package[1]} stopped while it was being set up", f"The log entries say why. Run *sudo dpkg --configure -a* on it to see it happen again.", package[0])
        if result.get("code") == -1:
            return words("it was cut off part way through", "A power cut does this. What was left half done has been finished. Clear the block to try again.")
        if "kernel" in str(checks["in"].get("why")):
            return words("it restarted, but not with the new kernel", "Restart it by hand. If that doesn't do it, look at what it's set to start from.", checks["in"]["why"])
        return not_known(lines[0] if lines else "")
    if not (checks.get("back") or {}).get("ok", True):
        return words(checks["back"].get("why", "it didn't come back properly")[:160].replace("It ", "it ", 1), "Restart it by hand, and look at what it says while it starts.")
    if not (checks.get("well") or {}).get("ok", True):
        return words("the updates went in, but something stopped working", "Look at what's missing below, and start it by hand. If it won't start, the log entries say why.", str(checks["well"].get("why") or ""))
    if not (checks.get("seen") or {}).get("ok", True):
        return words("the updates went in, but something on it can't be reached any more", "Look at what isn't answering, below, and start it by hand.", str(checks["seen"].get("why") or ""))
    return not_known("")
