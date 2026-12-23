"""
Fitting what an agent says has changed into its last full report.

What it does:
    An agent sends everything once, and then only speaks when something has
    changed, or every couple of minutes to say it's still there. Whatever it
    doesn't mention is as it was, so its last full report stays the truth and
    only the changes are put into it. That keeps the network quiet.

    Each answer to an agent carries a receipt: a few random letters that stand
    for the report as Box Beacon now has it. The agent shows the receipt with
    its next changes. If it isn't the one expected, one side has missed
    something, and the agent is asked to send everything again.

What uses it: app/main.py, for every report, and app/agent_listener.py to say
when a full one is needed.
What it needs: app/thresholds.py.
"""

from __future__ import annotations

import secrets

from .thresholds import number

RECEIPT = "_receipt"  # kept inside the report itself, so it's saved and brought back with it


def is_changes(message: dict) -> bool:
    """True for a message that only says what has changed, False for a full report."""
    return "since" in message


def with_receipt(report: dict) -> dict:
    """The report with a new receipt, ready to keep."""
    return {**report, RECEIPT: secrets.token_hex(4)}


def fit_in(kept: tuple[dict, float] | None, message: dict, received: float) -> dict | None:
    """The kept report brought up to date with the changes, or None when a full one is needed instead."""
    if not kept or not message.get("since") or message["since"] != kept[0].get(RECEIPT):
        return None
    report, before = kept
    changes = message.get("changes") if isinstance(message.get("changes"), dict) else {}
    updated = {**report, **changes}
    running = number(report.get("uptime_s"))
    if running is not None and "uptime_s" not in changes:  # the one number that changes by itself
        updated["uptime_s"] = int(running + max(0, received - before))
    return updated


def may_be_quiet_for(cfg: dict) -> int:
    """How many seconds an agent with nothing new to say may stay silent.

    Two in five of the time after which it would count as gone (stale_minutes
    in config.yaml), so two messages in a row can be lost without it looking
    switched off. With the usual 5 minutes that's 2 minutes. It's never more
    than 10, or the last day's graph would have holes in it.
    """
    return min(600, max(60, int(float(cfg["agents"].get("stale_minutes", 5)) * 60 * 0.4)))
