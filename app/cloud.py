"""
Cloud: how much is stored in Azure and AWS, and what it costs.

What it does:
    * asks for storage sizes every hour, and costs once a day at 2 in the
      morning, for each connection in Settings → Cloud;
    * keeps one size a day for each storage account or bucket, and one cost a
      day for each service, so the Cloud pages can show how both have changed;
    * works out where the month's cost is heading, and raises a problem when
      that passes the budget, or when a cloud hasn't answered for hours.

    The clouds have their own timing, whatever we ask. Azure works out blob
    sizes a few times a day, AWS once a day, and both take up to a day to add
    costs up. So once AWS has given a new day's sizes, it isn't asked again
    until the next ones could be ready.

What uses it: app/main.py, and app/api_cloud.py for the pages.
What it needs: app/cloud_azure.py and app/cloud_aws.py to do the asking, and
the database Box Beacon already has (boxbeacon.db).
"""

from __future__ import annotations

import json
import sqlite3
import time

import httpx

from .cloud_aws import Aws
from .cloud_azure import Azure
from .cloud_common import CloudProblem, Costs, Place, day_of, day_starts

DAY = 86400
KINDS = {"azure": Azure, "aws": Aws}
KIND_NAMES = {"azure": "Azure", "aws": "AWS"}
STORAGE_EVERY = 3600       # ask for sizes once an hour
AFTER_A_FAILURE = 900      # and a quarter of an hour after one that failed
COSTS_AFTER_A_FAILURE = 3600
BUSY_WAITS = (300, 600, 1200, 2400, 3600)  # when a cloud says it's asked too often: longer each time, the last is repeated
AWS_NEXT_DAY = 20 * 3600   # once AWS has given a new day's sizes, the next is at least this far off
COSTS_AT = 2               # the hour costs are read, by the clock where Box Beacon runs
TELL_AFTER = 3 * 3600      # how long a cloud may be silent before it's a problem worth an alert
MONTHS_BACK = 5            # costs before this month, for "Month by month"
STILL_ARRIVING = 1         # the last day or so of costs is still being added up by the cloud
# How warm each tier is, 0 to 3: the page colours them by this, so both clouds read the same way.
WARMTH = {"Hot": 0, "Premium": 0, "No tier": 0, "Standard": 0, "Express": 0, "Reduced redundancy": 0,
          "Cool": 1, "Infrequent access": 1, "Intelligent": 1, "Cold": 2, "Glacier instant": 2, "Archive": 3, "Glacier": 3, "Deep archive": 3}


def last_reading_time(now: float) -> float:
    """The most recent 2 in the morning. Costs last read before it are due again."""
    today = time.localtime(now)
    moment = time.mktime((today.tm_year, today.tm_mon, today.tm_mday, COSTS_AT, 0, 0, 0, 0, -1))
    return moment if moment <= now else time.mktime((today.tm_year, today.tm_mon, today.tm_mday - 1, COSTS_AT, 0, 0, 0, 0, -1))


def next_reading_time(now: float) -> float:
    """The next 2 in the morning."""
    today = time.localtime(last_reading_time(now))
    return time.mktime((today.tm_year, today.tm_mon, today.tm_mday + 1, COSTS_AT, 0, 0, 0, 0, -1))


def month_of(day: int) -> str:
    """20261223 -> "2026-12"."""
    return f"{day // 10000}-{day // 100 % 100:02d}"


def months_before(month: str, back: int) -> str:
    """The month some months earlier: ("2026-02", 3) -> "2025-11"."""
    year, number = (int(part) for part in month.split("-"))
    count = year * 12 + number - 1 - back
    return f"{count // 12}-{count % 12 + 1:02d}"


def days_in(month: str) -> int:
    """How many days a month has."""
    first = int(month.replace("-", "")) * 100 + 1
    after = int(months_before(month, -1).replace("-", "")) * 100 + 1
    return (day_starts(after) - day_starts(first)) // DAY


class Cloud:
    """What's known about every cloud connection, and when to ask again."""

    def __init__(self, db: sqlite3.Connection, connections, limits=lambda: {"daily_days": 365}, http=None):
        """`connections()` gives the list in Settings, `limits()` how long to keep things; tests pass their own `http`."""
        self.db, self.connections, self.limits, self.http = db, connections, limits, http
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS cloud_state (conn TEXT PRIMARY KEY, about TEXT);
            CREATE TABLE IF NOT EXISTS cloud_places (
                conn TEXT, key TEXT, name TEXT, place TEXT, note TEXT, measured REAL, PRIMARY KEY (conn, key)
            );
            CREATE TABLE IF NOT EXISTS cloud_sizes (
                conn TEXT, key TEXT, day INTEGER, bytes REAL, tiers TEXT, files INTEGER, PRIMARY KEY (conn, key, day)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS cloud_costs (
                conn TEXT, day INTEGER, service TEXT, amount REAL, PRIMARY KEY (conn, day, service)
            ) WITHOUT ROWID;
            """
        )
        self.busy: set[str] = set()  # connections being asked right now

    # ------------------------------------------------------------------ remembering how each one is going
    def about(self, conn_id: str) -> dict:
        """What's remembered about a connection: when each part was last read, and any problem."""
        row = self.db.execute("SELECT about FROM cloud_state WHERE conn = ?", (conn_id,)).fetchone()
        # After a failure, `again` is when to have another go, and `busy` how many times running the cloud said it was asked too often.
        blank = {"storage_new": 0, "currency": "", "place_costs": {}, **{f"{part}_{name}": nothing for part in ("storage", "costs") for name, nothing in
                 (("tried", 0), ("ok", 0), ("problem", ""), ("since", 0), ("note", ""), ("again", 0), ("busy", 0))}}
        return {**blank, **(json.loads(row[0]) if row else {})}

    def _remember(self, conn_id: str, about: dict) -> None:
        """Save it."""
        self.db.execute("INSERT OR REPLACE INTO cloud_state VALUES (?,?)", (conn_id, json.dumps(about)))
        self.db.commit()

    def forget(self, conn_id: str) -> None:
        """Delete everything kept about a connection that has been removed."""
        for table in ("cloud_state", "cloud_places", "cloud_sizes", "cloud_costs"):
            self.db.execute(f"DELETE FROM {table} WHERE conn = ?", (conn_id,))
        self.db.commit()

    # ------------------------------------------------------------------ asking
    def storage_due(self, conn: dict, now: float) -> bool:
        """Is it time to ask for sizes?"""
        if not conn["storage"]:
            return False
        about = self.about(conn["id"])
        if about["storage_problem"]:
            return now >= about["storage_again"]
        if conn["kind"] == "aws" and now - about["storage_new"] < AWS_NEXT_DAY:
            return False
        return now - about["storage_tried"] >= STORAGE_EVERY - 30  # the loop looks once a minute, so don't miss by seconds

    def costs_due(self, conn: dict, now: float) -> bool:
        """Is it time to ask for costs? Once a day, and if that failed, again an hour later, or sooner if the cloud was only busy."""
        about = self.about(conn["id"])
        return bool(conn["costs"]) and about["costs_ok"] < last_reading_time(now) and now >= about["costs_again"]

    def _must_wait(self, conn: dict, part: str, now: float) -> bool:
        """True while a cloud wants to be left alone. Asking anyway, because someone pressed a button, would only make it longer."""
        about = self.about(conn["id"])
        return bool(about[f"{part}_busy"]) and now < about[f"{part}_again"]

    @staticmethod
    def _failed(about: dict, part: str, words: str, now: float, wait: float = 0) -> None:
        """Note that sizes or costs couldn't be read, and when to have another go. `wait` is what a busy cloud asked for."""
        busy = about[f"{part}_busy"] + 1 if wait else 0
        pause = max(wait, BUSY_WAITS[min(busy, len(BUSY_WAITS)) - 1]) if wait else AFTER_A_FAILURE if part == "storage" else COSTS_AFTER_A_FAILURE
        about.update({f"{part}_problem": words, f"{part}_since": about[f"{part}_since"] or now, f"{part}_again": now + pause, f"{part}_busy": busy})

    async def check(self, now: float | None = None, only: str = "", storage_now: bool = False, costs_now: bool = False) -> None:
        """Ask every connection for whatever is due. `only` picks one; the last two ask whether it's due or not."""
        at = now or time.time()
        for conn in list(self.connections()):  # a copy: one may be added or removed while another is being asked
            if (only and conn["id"] != only) or conn["id"] in self.busy or not self._still_there(conn):
                continue
            storage = conn["storage"] and (storage_now and not self._must_wait(conn, "storage", at) or self.storage_due(conn, at))
            costs = conn["costs"] and (costs_now and not self._must_wait(conn, "costs", at) or self.costs_due(conn, at))
            if not storage and not costs:
                continue
            self.busy.add(conn["id"])
            http = self.http or httpx.AsyncClient(timeout=30, follow_redirects=False)
            try:
                reader = KINDS[conn["kind"]](conn, http)
                if storage:
                    await self._read_storage(conn, reader, at)
                if costs:
                    await self._read_costs(conn, reader, at)
            finally:
                self.busy.discard(conn["id"])
                if self.http is None:
                    await http.aclose()

    def _still_there(self, conn: dict) -> bool:
        """False once a connection has been removed or changed: an answer to the old one mustn't be kept."""
        return any(c is conn for c in self.connections())

    async def _read_storage(self, conn: dict, reader, now: float) -> None:
        """Ask for sizes, and keep the answer or the reason there wasn't one."""
        about = self.about(conn["id"])
        about["storage_tried"] = now
        try:
            newest = dict(self.db.execute("SELECT key, MAX(day) FROM cloud_sizes WHERE conn = ? GROUP BY key", (conn["id"],)))
            places, note = await reader.storage(newest, now)
            if not self._still_there(conn):
                return
        except CloudProblem as problem:
            self._failed(about, "storage", str(problem), now, problem.wait)
        except Exception as problem:  # an answer in a shape nobody expected mustn't stop the other connections
            print(f"[cloud] {conn['name']}: {type(problem).__name__}: {problem}")
            self._failed(about, "storage", f"{KIND_NAMES[conn['kind']]} gave an answer Box Beacon didn't understand.", now)
        else:
            if self._keep_places(conn["id"], places):
                about["storage_new"] = now
            about.update(storage_ok=now, storage_problem="", storage_since=0, storage_busy=0, storage_note=note)
        if self._still_there(conn):
            self._remember(conn["id"], about)

    def _keep_places(self, conn_id: str, places: list[Place]) -> bool:
        """Save the sizes, and drop any storage account that has gone. True if anything had been measured since last time."""
        before = dict(self.db.execute("SELECT key, measured FROM cloud_places WHERE conn = ?", (conn_id,)))
        self.db.execute("DELETE FROM cloud_places WHERE conn = ?", (conn_id,))
        for place in places:
            self.db.execute("INSERT OR REPLACE INTO cloud_places VALUES (?,?,?,?,?,?)",
                            (conn_id, place.key, place.name, place.where, place.note, place.measured or before.get(place.key, 0)))
            self.db.executemany("INSERT OR REPLACE INTO cloud_sizes VALUES (?,?,?,?,?,?)", [
                (conn_id, place.key, day, sum(size["tiers"].values()), json.dumps(size["tiers"]), size["files"]) for day, size in place.days.items()])
        self.db.execute("DELETE FROM cloud_sizes WHERE conn = ? AND key NOT IN (SELECT key FROM cloud_places WHERE conn = ?)", (conn_id, conn_id))
        self.db.commit()
        return any(place.measured > before.get(place.key, 0) for place in places)

    async def _read_costs(self, conn: dict, reader, now: float) -> None:
        """Ask for costs: six months the first time, then only the days that can still change."""
        about = self.about(conn["id"])
        about["costs_tried"] = now
        today = day_of(now)
        month, furthest = month_of(today), months_before(month_of(today), MONTHS_BACK)
        newest = self.db.execute("SELECT MAX(day) FROM cloud_costs WHERE conn = ?", (conn["id"],)).fetchone()[0]
        if today % 100 <= 6:  # last month's bill is still being finished in the first days of a new one
            month = months_before(month, 1)
        # After a gap, Box Beacon having been off or the key having run out, carry on from the last day there is.
        month = max(min(month, month_of(newest)), furthest) if newest else furthest
        try:
            costs = await reader.costs(f"{month}-01", f"{today // 10000}-{today // 100 % 100:02d}-{today % 100:02d}")
            if not self._still_there(conn):
                return
        except CloudProblem as problem:
            self._failed(about, "costs", str(problem), now, problem.wait)
        except Exception as problem:
            print(f"[cloud] {conn['name']}: {type(problem).__name__}: {problem}")
            self._failed(about, "costs", f"{KIND_NAMES[conn['kind']]} gave an answer Box Beacon didn't understand.", now)
        else:
            self._keep_costs(conn["id"], costs, int(month.replace("-", "")) * 100 + 1)
            about.update(costs_ok=now, costs_problem="", costs_since=0, costs_busy=0, costs_again=0, costs_note=costs.note, currency=costs.currency or about["currency"],
                         place_costs=costs.places)
        if self._still_there(conn):
            self._remember(conn["id"], about)

    def _keep_costs(self, conn_id: str, costs: Costs, since: int) -> None:
        """Replace everything from `since` on: clouds go back and correct recent days."""
        self.db.execute("DELETE FROM cloud_costs WHERE conn = ? AND day >= ?", (conn_id, since))
        self.db.executemany("INSERT OR REPLACE INTO cloud_costs VALUES (?,?,?,?)",
                            [(conn_id, day, service, round(amount, 6)) for (day, service), amount in costs.days.items() if day >= since])
        self.db.commit()

    def prune(self, now: float | None = None) -> None:
        """Keep sizes as long as daily averages, and costs for at least a year so months can be compared."""
        days = self.limits()["daily_days"]
        now = now or time.time()
        self.db.execute("DELETE FROM cloud_sizes WHERE day < ?", (day_of(now - max(days, 31) * DAY),))
        self.db.execute("DELETE FROM cloud_costs WHERE day < ?", (day_of(now - max(days, 400) * DAY),))
        self.db.commit()

    # ------------------------------------------------------------------ the Storage page
    def storage_view(self, now: float | None = None) -> dict:
        """Every storage account and bucket, biggest first, with a month of sizes, and how reading them is going."""
        now = now or time.time()
        rows, notes, asked, following = [], [], [], []
        for conn in self.connections():
            if not conn["storage"]:
                continue
            about = self.about(conn["id"])
            asked.append(about["storage_ok"])
            later = [about["storage_again"] if about["storage_problem"] else about["storage_tried"] + STORAGE_EVERY]
            if conn["kind"] == "aws" and not about["storage_problem"]:
                later.append(about["storage_new"] + AWS_NEXT_DAY)
            following.append(max(later))
            notes += self._notes(conn, about, "storage")
            history: dict[str, list] = {}
            for key, day, size, tiers, files in self.db.execute(
                    "SELECT key, day, bytes, tiers, files FROM cloud_sizes WHERE conn = ? AND day >= ? ORDER BY day", (conn["id"], day_of(now - 30 * DAY))):
                history.setdefault(key, []).append((day, size, tiers, files))
            for key, name, where, note, measured in self.db.execute(
                    "SELECT key, name, place, note, measured FROM cloud_places WHERE conn = ?", (conn["id"],)):
                days = history.get(key, [])
                _, size, tiers, files = days[-1] if days else (0, 0, "{}", 0)
                rows.append({
                    "id": f"{conn['id']}:{key}", "conn": conn["name"], "kind": conn["kind"], "name": name, "where": where, "note": note, "bytes": size,
                    "tiers": sorted(([tier, amount, WARMTH.get(tier, 1)] for tier, amount in json.loads(tiers).items()), key=lambda t: t[2]),
                    "files": files, "measured": measured, "grew": size - days[0][1] if len(days) > 1 else None,
                    "since": day_starts(days[0][0]) if days else None, "days": [[day_starts(day), total] for day, total, _, _ in days],
                    "cost": about["place_costs"].get(key) if conn["costs"] and conn["kind"] == "azure" else None, "currency": about["currency"]})
        rows.sort(key=lambda row: -row["bytes"])
        return {"connected": bool(asked), "rows": rows, "notes": notes, "checked": max(asked, default=0) or None,
                "next": min(following, default=0) or None, "busy": bool(self.busy)}

    # ------------------------------------------------------------------ the Costs page
    def _daily(self, conn_ids: list[str], first: int, last: int) -> dict[int, float]:
        """What each day cost, added up over some connections."""
        marks = ",".join("?" * len(conn_ids))
        return dict(self.db.execute(f"SELECT day, SUM(amount) FROM cloud_costs WHERE conn IN ({marks}) AND day BETWEEN ? AND ? GROUP BY day",
                                    (*conn_ids, first, last)))

    def outlook(self, conn_ids: list[str], now: float, read_at: float) -> dict:
        """This month so far, and where it's heading.

        Days the cloud has finished adding up count as they are. Each day
        still to come is taken to cost what the last 7 finished days did on
        average, which is a fair guess until something changes.
        """
        today = day_of(now)
        month, finished = month_of(today), day_of((read_at or now) - (STILL_ARRIVING + 1) * DAY)
        first = int(month.replace("-", "")) * 100 + 1
        so_far = self._daily(conn_ids, first, today)
        lately = self._daily(conn_ids, day_of(day_starts(finished) - 6 * DAY), finished)
        done = {day: amount for day, amount in so_far.items() if day <= finished}
        settled = max(0, finished - first + 1) if month_of(finished) == month else 0  # finished days of this month
        heading = None
        if len(lately) >= 3:  # fewer days than that are too few to go by
            a_day = sum(lately.values()) / ((day_starts(finished) - day_starts(min(lately))) // DAY + 1)
            heading = sum(done.values()) + a_day * (days_in(month) - settled)
        return {"month": month, "so_far": sum(so_far.values()), "heading": heading, "settled": settled, "finished": finished}

    def costs_view(self, which: str = "", month: str = "", now: float | None = None) -> dict:
        """The Costs page for one connection, or for all of them together when they're billed in the same currency."""
        now = now or time.time()
        with_costs = [(conn, self.about(conn["id"])) for conn in self.connections() if conn["costs"]]
        currencies = {about["currency"] for _, about in with_costs if about["currency"]}
        choices = [{"id": conn["id"], "name": conn["name"]} for conn, _ in with_costs]
        if len(with_costs) > 1 and len(currencies) == 1:
            choices.insert(0, {"id": "all", "name": "Everything"})
        chosen = which if which in [c["id"] for c in choices] else choices[0]["id"] if choices else ""
        used = [(conn, about) for conn, about in with_costs if chosen in ("all", conn["id"])]
        ids = [conn["id"] for conn, _ in used] or [""]
        read_at = min((about["costs_ok"] for _, about in used if about["costs_ok"]), default=0)
        ahead = self.outlook(ids, now, read_at)
        this_month = ahead["month"]
        totals = dict(self.db.execute(f"SELECT day / 100, SUM(amount) FROM cloud_costs WHERE conn IN ({','.join('?' * len(ids))}) GROUP BY 1", ids))
        months = [{"month": name, "total": totals.get(int(name.replace("-", "")), 0)} for name in
                  (months_before(this_month, back) for back in range(MONTHS_BACK, -1, -1)) if int(name.replace("-", "")) in totals or name == this_month]
        month = month if month in [m["month"] for m in months] else this_month
        first = int(month.replace("-", "")) * 100
        services = self.db.execute(f"SELECT service, SUM(amount) AS total FROM cloud_costs WHERE conn IN ({','.join('?' * len(ids))}) AND day BETWEEN ? AND ? "
                                   "GROUP BY service HAVING ABS(total) >= 0.005 ORDER BY total DESC", (*ids, first, first + 31)).fetchall()
        budgets = [conn["budget"] for conn, _ in used]
        return {
            "connected": bool(with_costs), "choices": choices, "chosen": chosen, "currency": next(iter({a["currency"] for _, a in used if a["currency"]}), ""),
            "mixed": len(currencies) > 1, "months": months, "month": month, "current": month == this_month, "length": days_in(month),
            "days": [[day % 100, amount] for day, amount in sorted(self._daily(ids, first, first + 31).items())],
            "finished": ahead["finished"] % 100 if month_of(ahead["finished"]) == month else 0,
            "total": totals.get(first // 100, 0), "heading": ahead["heading"] if month == this_month else None, "services": services,
            "budget": sum(budgets) if budgets and all(budgets) else None, "updated": read_at or None, "next": next_reading_time(now), "busy": bool(self.busy),
            "notes": [note for conn, about in used for note in self._notes(conn, about, "costs")]}

    @staticmethod
    def _waiting(about: dict, part: str) -> float:
        """When a cloud that was only busy is asked again. 0 if that isn't what's happening."""
        return about[f"{part}_again"] if about[f"{part}_problem"] and about[f"{part}_busy"] else 0

    def _notes(self, conn: dict, about: dict, part: str) -> list[dict]:
        """What people should know about how reading sizes or costs is going. A cloud that's only busy isn't bad news."""
        waiting = self._waiting(about, part)
        return [{"name": conn["name"], "text": about[f"{part}_{kind}"], "bad": kind == "problem" and not waiting, "again": waiting if kind == "problem" else 0}
                for kind in ("problem", "note") if about[f"{part}_{kind}"]]

    # ------------------------------------------------------------------ Settings, and problems
    def status(self, conn: dict) -> dict:
        """How one connection is doing, for Settings → Cloud."""
        about = self.about(conn["id"])
        places = self.db.execute("SELECT COUNT(*) FROM cloud_places WHERE conn = ?", (conn["id"],)).fetchone()[0]
        return {"places": places, "busy": conn["id"] in self.busy, "currency": about["currency"],
                "storage_waiting": self._waiting(about, "storage"), "costs_waiting": self._waiting(about, "costs"),
                **{name: about[name] for name in ("storage_ok", "storage_problem", "storage_note", "costs_ok", "costs_problem", "costs_note")}}

    def problems(self, now: float | None = None) -> tuple[list[tuple], set[str]]:
        """What's worth an issue: [(id, name, check, words, level)], and the ids that can't be judged now."""
        now = now or time.time()
        found, unsure = [], set()
        for conn in self.connections():
            about, device_id = self.about(conn["id"]), f"cloud:{conn['id']}"
            silent = [about[f"{part}_since"] for part in ("storage", "costs") if conn[part] and about[f"{part}_since"]]
            if silent and now - min(silent) >= TELL_AFTER:
                words = about["storage_problem"] or about["costs_problem"]
                found.append((device_id, conn["name"], "Connection", words, "warn"))
            if not conn["costs"] or not conn["budget"]:
                continue
            if not about["costs_ok"] or about["costs_problem"]:
                unsure.add((device_id, "Monthly budget"))
                continue
            ahead = self.outlook([conn["id"]], now, about["costs_ok"])
            say = lambda amount: money(amount, about["currency"])  # noqa: E731, B023
            if ahead["so_far"] > conn["budget"]:
                found.append((device_id, conn["name"], "Monthly budget", f"{say(ahead['so_far'])} spent, over the {say(conn['budget'])} budget", "crit"))
            elif ahead["settled"] >= 5 and (ahead["heading"] or 0) > conn["budget"]:  # the first days are too few to go by
                found.append((device_id, conn["name"], "Monthly budget",
                              f"Heading for about {say(ahead['heading'])}, over the {say(conn['budget'])} budget", "warn"))
        return found, unsure


def money(amount: float, currency: str) -> str:
    """An amount for an alert, e.g. "£212"."""
    sign = {"GBP": "£", "USD": "$", "EUR": "€"}.get(currency, "")
    return f"{sign}{amount:,.0f}" if sign else f"{amount:,.0f} {currency}".strip()
