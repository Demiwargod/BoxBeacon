"""
What the two cloud readers share: the shape of their answers, and how a problem is told.

What it does: Place is one storage account or bucket with its sizes, Costs is
what was spent, and CloudProblem is anything that went wrong, in words that say
what to do next. day_of() names a day by the clock the clouds use (UTC), and
all_of() asks several things at once.

What uses it: app/cloud_azure.py, app/cloud_aws.py and app/cloud.py.
What it needs: nothing beyond Python and httpx.
"""

from __future__ import annotations

import asyncio
import time
from calendar import timegm
from dataclasses import dataclass, field

import httpx


class CloudProblem(Exception):
    """Something a cloud wouldn't or couldn't do.

    `refused` means it needs a permission, and `code` is the cloud's own word
    for it. `wait` is for a cloud that has been asked too often: the seconds it
    wants to be left alone. Nothing is wrong then, and nobody has to do anything.
    """

    def __init__(self, message: str, refused: bool = False, code: str = "", wait: float = 0):
        super().__init__(message)
        self.refused, self.code, self.wait = refused, code, wait


def asked_too_often(cloud: str, wait: float = 0) -> CloudProblem:
    """The problem to raise when a cloud says to slow down."""
    return CloudProblem(f"{cloud} limits how often it can be asked, so this is waiting its turn. There's nothing for you to do.", wait=max(wait, 1))


@dataclass
class Place:
    """One storage account or bucket. `days` maps a day, e.g. 20261223, to {"tiers": {name: bytes}, "files": n}."""

    key: str
    name: str
    where: str = ""
    note: str = ""
    days: dict[int, dict] = field(default_factory=dict)
    measured: float = 0  # when the cloud last worked the size out


@dataclass
class Costs:
    """What was spent. `days` maps (day, service) to an amount; `places` maps a storage account to this month's cost."""

    currency: str = ""
    days: dict[tuple[int, str], float] = field(default_factory=dict)
    places: dict[str, float] = field(default_factory=dict)
    note: str = ""

    def add(self, day: int, service: str, amount: float, currency: str) -> None:
        """Add one figure. Amounts in different currencies can't be added up, so the first currency seen wins."""
        self.currency = self.currency or currency
        if currency and currency != self.currency:
            self.note = f"Some costs are in {currency} and are left out: only {self.currency} can be added up here."
        elif day:
            self.days[(day, service)] = self.days.get((day, service), 0) + amount


def day_of(ts: float) -> int:
    """A time as a whole number for its day by UTC, which both clouds use, e.g. 20261223."""
    return int(time.strftime("%Y%m%d", time.gmtime(ts)))


def day_starts(day: int) -> int:
    """The moment a day number begins, by UTC."""
    return timegm(time.strptime(str(day), "%Y%m%d"))


async def all_of(jobs) -> list:
    """Do several things at once and give their answers in order. If one fails the rest are stopped,
    so none is left asking a cloud things after the answer has been given up on."""
    tasks = [asyncio.ensure_future(job) for job in jobs]
    try:
        return await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


def some_of(names: list[str]) -> str:
    """The first few of some names, for a note: "a, b, c and more"."""
    return ", ".join(names[:3]) + (" and more" if len(names) > 3 else "")


def json_of(answer: httpx.Response) -> dict:
    """An answer's JSON, or nothing if it isn't JSON."""
    try:
        body = answer.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
