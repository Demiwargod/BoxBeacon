"""
How fast is the internet? One test: some data down, then some up.

What it does:
    Fetches data from Cloudflare's public speed test for a few seconds over
    several connections at once, then sends some back, and works out the speed
    of each. It stops after 8 seconds each way, or at a limit, so even a very
    fast line uses no more than about 300 MB in all.

    The first second doesn't count: a connection takes a moment to get up to
    speed. For sending, only what has arrived counts, because a computer will
    happily hold several megabytes that haven't left yet.

What uses it: app/internet.py, when someone presses Test now or a test is due.
What it needs: httpx. It works in threads of its own, because it's busy every
moment it runs, and the dashboard shouldn't have to wait for it.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

DOWN_FROM, UP_TO = "https://speed.cloudflare.com/__down", "https://speed.cloudflare.com/__up"
SECONDS = 8            # each way
SETTLING = 1           # seconds at the start that don't count
AT_ONCE = 4            # connections. One alone can't fill a fast line
DOWN_PIECE = 25_000_000
MOST_DOWN, MOST_UP = 220_000_000, 80_000_000  # bytes, so a fast line doesn't use a fortune in data
FIRST_UP, BIGGEST_UP = 200_000, 10_000_000


class NoSpeed(Exception):
    """The test couldn't be done. The message says why."""


class Counted:
    """Bytes that have arrived, and when, added to by several threads at once."""

    def __init__(self):
        """Start the clock."""
        self.lock, self.started, self.total, self.marks = threading.Lock(), time.monotonic(), 0, []

    def add(self, size: int) -> None:
        """Some more arrived."""
        with self.lock:
            self.total += size
            self.marks.append((time.monotonic() - self.started, self.total))

    def megabits(self) -> float:
        """The speed in Mb/s, leaving out the first second if there's enough after it."""
        if not self.marks:
            raise NoSpeed("Nothing came back from the speed test.")
        end, total = self.marks[-1]
        early = next(((at, so_far) for at, so_far in self.marks if at >= SETTLING), (0, 0))
        since, before = early if end - early[0] >= 2 and total > early[1] else (0, 0)
        return (total - before) * 8 / 1_000_000 / max(end - since, 0.001)


def fetch(client: httpx.Client, counted: Counted, until: float) -> None:
    """One connection fetching data until time's up, or there's been enough."""
    while time.monotonic() < until and counted.total < MOST_DOWN:
        with client.stream("GET", DOWN_FROM, params={"bytes": DOWN_PIECE}) as answer:
            check(answer)
            for piece in answer.iter_raw(262_144):
                counted.add(len(piece))
                if time.monotonic() >= until or counted.total >= MOST_DOWN:
                    return


def push(client: httpx.Client, counted: Counted, until: float) -> None:
    """One connection sending data until time's up. Each piece is bigger than the last for as long as they go quickly."""
    size = FIRST_UP
    while time.monotonic() < until and counted.total < MOST_UP:
        began = time.monotonic()
        check(client.post(UP_TO, content=bytes(size), headers={"Content-Type": "application/octet-stream"}))
        counted.add(size)
        if time.monotonic() - began < 0.8:
            size = min(size * 2, BIGGEST_UP)


def check(answer: httpx.Response) -> None:
    """Stop if the test server says no."""
    if answer.status_code == 429:
        raise NoSpeed("The speed test service says that's enough tests for now. The next one will be tried when it's due.")
    if not answer.is_success:
        raise NoSpeed(f"The speed test service answered with error {answer.status_code}.")


def one_way(work, client: httpx.Client) -> float:
    """Run one direction over several connections, and give the speed in Mb/s."""
    counted, until = Counted(), time.monotonic() + SECONDS
    with ThreadPoolExecutor(AT_ONCE, thread_name_prefix="speed") as helpers:
        running = [helpers.submit(work, client, counted, until) for _ in range(AT_ONCE)]
        problems = [problem for one in running if (problem := one.exception())]
    if len(problems) == AT_ONCE:
        problem = problems[0]
        raise problem if isinstance(problem, NoSpeed) else NoSpeed(f"The speed test couldn't be reached ({type(problem).__name__}).")
    return round(counted.megabits(), 1)


def run_test(client: httpx.Client | None = None, told=lambda words: None) -> tuple[float, float]:
    """(down, up) in Mb/s. `told` hears what it's doing, for the page. Raises NoSpeed if it can't be done. Takes about 16 seconds."""
    with client or httpx.Client(timeout=15, limits=httpx.Limits(max_connections=AT_ONCE)) as http:
        told("Testing the download speed…")
        down = one_way(fetch, http)
        told("Testing the upload speed…")
        return down, one_way(push, http)
