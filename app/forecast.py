"""
Full in 12 days: works out when a disk will run out of space.

What it does:
    Looks at the last three weeks of each disk and volume, one average a day,
    and draws the line that fits best. If it's climbing steadily, the line says
    when it reaches the top. A disk that will be full within a month shows it on
    its device's page, and one that will be full within two weeks gets a warning,
    while there's still time to do something about it.

    Disks go up and down: a backup lands, a log is cleared. So the slope is the
    middle one of the slopes between every two days, which one odd day can't
    move, and nothing is said unless most days really did go up.

What uses it: app/main.py, every few hours, and the weekly report.
What it needs: app/history.py, for the readings.
"""

from __future__ import annotations

import math
import time

from .history import History

LOOK_BACK = 21          # days
LEAST_DAYS = 6          # with fewer, a line through them means nothing
SHOW_WITHIN = 31        # days
WARN_WITHIN = 14
DISKS = ("Disk ", "Volume ")


def days_until_full(points: list[tuple[float, float]], full: float = 100.0) -> float | None:
    """Days from the last point until it's full, or None if it isn't filling. `points` are (day, percent used), oldest first."""
    if len(points) < LEAST_DAYS:
        return None
    slopes = sorted((later - earlier) / (then - at) for n, (at, earlier) in enumerate(points) for then, later in points[n + 1:] if then > at)
    slope = slopes[len(slopes) // 2]
    steps = [later - earlier for (_, earlier), (_, later) in zip(points, points[1:])]
    rose = sum(points[n][1] > points[0][1] for n in range(1, len(points))) / (len(points) - 1)
    if slope < 0.02 or points[-1][1] - points[0][1] < 1 or rose < 0.7 or sum(step > 0 for step in steps) < len(steps) / 2:
        return None
    # Something that fills and is cleared again and again, such as a backup, isn't going to fill up. If it has passed its last peak, it might.
    values = [value for _, value in points]
    drop, after = max((earlier - later, n + 1) for n, (earlier, later) in enumerate(zip(values, values[1:])))
    if drop > 0.4 * (max(values) - min(values)) and values[-1] <= max(values[:after]) + 1:
        return None
    return max(0.0, (full - points[-1][1]) / slope)


class Forecasts:
    """When each disk will be full, worked out every few hours."""

    def __init__(self, history: History):
        """Nothing is known until the first look()."""
        self.history = history
        self.found: dict[str, dict[str, int]] = {}  # device id -> {"Disk C:": days}

    def look(self, now: float | None = None) -> None:
        """Work them all out again. It reads a lot, so app/main.py runs it in a helper thread."""
        now, found = now or time.time(), {}
        for device_id, label in [key for key in self.history.series if key[1].startswith(DISKS) and not key[1].endswith("temp")]:
            left = days_until_full(self.history.by_day(device_id, label, LOOK_BACK, now))
            if left is not None and left <= SHOW_WITHIN:
                found.setdefault(device_id, {})[label] = math.floor(left)
        self.found = found

    def of(self, device_id: str) -> dict[str, int]:
        """The disks of one device that will be full within a month: {"Disk C:": days}."""
        return self.found.get(device_id, {})


def in_words(days: int) -> str:
    """How long that is, without pretending to know the hour."""
    return "Full today at this rate" if days < 1 else f"Full in about {days} day{'' if days == 1 else 's'} at this rate"
