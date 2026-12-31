"""
Whether to ask the person at a machine before its updates start, and what happens when they put it off.

What it does:
    Decides one of three things for a machine whose turn has come, or was
    missed: go, ask, or leave it for now. In short:
      * nobody signed in: it goes when its window opens, and nobody is asked;
      * in its window with somebody there: it asks, and starts by itself if
        nobody has answered in 15 minutes;
      * it missed its turn and it's working hours: it asks, and does nothing by
        itself until working hours are over;
      * they've put it off as often as they may: it has to happen as soon as
        working hours are over. It says so then, an hour before and ten
        minutes before.
    Only numbers are sent to the machine. The words are in its own helper.

What uses it: app/update_controller.py.
What it needs: nothing. The time is always given, so tests can use any.
"""

from __future__ import annotations

from dataclasses import dataclass

NO_ANSWER = 15 * 60        # in its window, how long a question waits before it starts by itself
HOUR, TEN = 3600, 600      # the last two warnings before it has to happen
STALE = 15 * 60            # not heard from for this long: whoever was asked may have gone, so it's asked afresh
KEEPS_MISSING = 3 * 86400  # put off, or switched off, for this long: the admins hear about it


@dataclass(frozen=True)
class Moment:
    """How things are now for one machine."""
    now: float
    there: bool             # somebody is signed in
    mine: bool              # its window is open
    next: float | None      # when it goes by itself, if nobody presses anything
    shuts: float | None     # when working hours end, if it's in them


def fresh(now: float) -> dict:
    """A machine that hasn't been asked yet."""
    return {"since": now, "used": 0, "until": 0, "shown": 0, "final": 0, "seen": now, "id": "", "told": False}


def decide(kept: dict | None, said: dict | None, m: Moment, delay: dict) -> tuple[dict, dict]:
    """What to do, and what to remember. The first is {"go": True}, {"ask": …} or {}.

    `said` is what the person pressed: {"id": which question, "answer": "start" or "later"}.
    `delay` is what the admins allow: {"hours", "times", "always_off"}.
    """
    kept = {**fresh(m.now), **(kept or {})}
    if m.now - kept["seen"] > STALE:
        kept.update(shown=0, final=0)
    kept["seen"] = m.now
    left = max(0, delay["times"] - kept["used"])
    answer = said.get("answer") if said and kept["id"] and said.get("id") == kept["id"] else None    # an answer to an older question doesn't count
    if answer == "start":
        return {"go": True, "pressed": True}, kept
    if answer == "later" and left:
        kept.update(used=kept["used"] + 1, until=m.now + delay["hours"] * 3600, shown=0, id="")
        return {}, kept
    if m.now < kept["until"]:
        return {}, kept
    if not left:
        return _must(kept, m, delay)
    if m.mine:
        if not m.there:
            return {"go": True}, kept
        kept["shown"] = kept["shown"] or m.now
        if m.now - kept["shown"] >= NO_ANSWER:
            return {"go": True}, kept
        return _ask(kept, "now", kept["shown"] + NO_ANSWER, left, delay), kept
    if not m.there:
        return {}, kept
    if not kept["shown"] or m.now - kept["shown"] >= delay["hours"] * 3600:
        kept["shown"] = m.now
    return _ask(kept, "waiting", m.next, left, delay), kept


def _must(kept: dict, m: Moment, delay: dict) -> tuple[dict, dict]:
    """It can't be put off any more."""
    if m.shuts and not (delay["always_off"] == "restart" and m.now - kept["since"] > KEEPS_MISSING):
        return (_ask(kept, "must", m.shuts, 0, delay), kept) if m.there else ({}, kept)
    if not m.there:
        return ({}, kept) if m.shuts else ({"go": True}, kept)     # nobody to warn: not in working hours, because somebody may only be at lunch
    kept["final"] = kept["final"] or m.now + (HOUR if m.shuts else TEN)
    if m.now >= kept["final"]:
        return {"go": True}, kept
    return _ask(kept, "must", kept["final"], 0, delay), kept


def _ask(kept: dict, kind: str, by: float | None, left: int, delay: dict) -> dict:
    """The question. It has a new name each time it should come up again, and the machine shows each name once."""
    away = (by or kept["seen"]) - kept["seen"]
    step = "" if kind != "must" else "-first" if away > HOUR else "-hour" if away > TEN else "-ten"
    kept["id"] = f"{kept['since']:.0f}-{kept['used']}-{kind}{step}-{(by if kind == 'must' else kept['shown']) or 0:.0f}"
    return {"ask": {"id": kept["id"], "kind": kind, "by": by, "left": left, "used": kept["used"], "hours": delay["hours"]}}


def keeps_missing(kept: dict, now: float) -> bool:
    """Whether it's time to tell the admins that a machine never gets round to it."""
    return not kept["told"] and now - kept["since"] > KEEPS_MISSING
