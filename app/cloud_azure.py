"""
Reading Azure: how big each storage account's blobs are, and what it all costs.

What it does:
    * signs in as an app registration (no person's password is used);
    * finds every subscription that app has been given a role on, and the
      storage accounts in them;
    * reads the size and number of blobs in each, split by tier (Hot, Cool,
      Cold, Archive), from Azure's own measurements. It never opens or lists
      the files themselves;
    * reads what each day cost, split by service.

    It only ever reads. The two roles it needs, Monitoring Reader and Cost
    Management Reader, can't change or delete anything.

What uses it: app/cloud.py, which decides when to ask and keeps the answers.
What it needs: httpx, and the tenant ID, application ID and client secret
saved in Settings → Cloud.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from urllib.parse import quote

import httpx

from .cloud_common import CloudProblem, Costs, Place, all_of, asked_too_often, day_of, json_of, some_of

LOGIN = "https://login.microsoftonline.com"
AZURE = "https://management.azure.com"
ALL_TIERS = "Tier eq '*'"  # split every measurement by tier
MAX_PLACES = 500          # storage accounts read for one connection
AT_ONCE = 5               # how many questions to have open together: quick, without annoying Azure
NO_BLOBS = {"FileStorage"}  # storage accounts that only hold file shares
# Azure's name for a tier -> the name shown. Old accounts and disks have no tier.
# Azure keeps an allowance of questions about costs for each program that gives its name.
# Those that don't all share one, with every other customer's, and it's often used up.
WHO = {"ClientType": "BoxBeacon", "x-ms-command-name": "BoxBeacon"}
TIERS = {"hot": "Hot", "cool": "Cool", "cold": "Cold", "archive": "Archive", "premium": "Premium",
         "standard": "No tier", "untiered": "No tier"}


class Azure:
    """One Azure connection from Settings, signed in for a short while."""

    def __init__(self, conf: dict, http: httpx.AsyncClient):
        """`conf` holds tenant, client_id and secret; tests pass their own `http`."""
        self.conf, self.http = conf, http
        self.token = ""
        self.gate = asyncio.Semaphore(AT_ONCE)

    async def sign_in(self) -> None:
        """Get a pass from Microsoft that lasts about an hour. Raises CloudProblem saying what to fix."""
        try:
            answer = await self.http.post(f"{LOGIN}/{self.conf['tenant']}/oauth2/v2.0/token", data={
                "client_id": self.conf["client_id"], "client_secret": self.conf["secret"],
                "grant_type": "client_credentials", "scope": f"{AZURE}/.default"})
        except httpx.HTTPError as problem:
            raise CloudProblem(f"Couldn't reach Microsoft ({type(problem).__name__}). Is the internet working?") from None
        body = json_of(answer)
        if answer.status_code != 200:
            code = str(body.get("error_description") or body.get("error") or answer.status_code).split(":")[0][:40]
            if answer.status_code >= 500 or answer.status_code == 429:
                raise CloudProblem(f"Microsoft is busy ({code}). It will be tried again.")
            raise CloudProblem(f"Microsoft refused the app ({code}). Check the tenant ID, application ID and client secret. "
                               "A secret runs out after a while, and then a new one is needed.")
        self.token = str(body.get("access_token") or "")

    # Azure's list of members starts without any apps in it, so people think theirs is missing.
    GIVE_A_ROLE = ("In the Azure portal, open the subscription, then Access control (IAM), and give the app {roles}. "
                   "Apps aren't listed there until you type their name. A new role can take 10 minutes to start working.")

    async def ask(self, method: str, url: str, role: str, body: dict | None = None) -> dict:
        """Ask Azure one thing. `role` is the role to suggest if it says no."""
        headers, waits = {"Authorization": f"Bearer {self.token}", **WHO}, []
        for again in (True, False):
            try:
                async with self.gate:
                    answer = await self.http.request(method, url, json=body, headers=headers)
            except httpx.HTTPError as problem:
                raise CloudProblem(f"Couldn't reach Azure ({type(problem).__name__}). It will be tried again.") from None
            if answer.status_code == 200:
                return json_of(answer)
            if answer.status_code == 429:  # asked too often: Azure says how many seconds to wait
                waits = [int(v) for k, v in answer.headers.items() if k.lower().endswith("retry-after") and v.isdigit()]
                if again:
                    await asyncio.sleep(min(max(waits, default=20), 60))
                    continue
            break
        error = json_of(answer).get("error")
        code = str((error or {}).get("code") if isinstance(error, dict) else error or answer.status_code)[:60]
        if answer.status_code in (401, 403):
            raise CloudProblem(f"Azure said no ({code}). {self.GIVE_A_ROLE.format(roles=f'the {role} role')}", refused=True)
        if answer.status_code == 429:
            raise asked_too_often("Azure", max(waits, default=0))
        raise CloudProblem(f"Azure couldn't answer ({code}). It will be tried again.", code=code)

    async def pages(self, url: str, role: str) -> list[dict]:
        """Every item of a list that Azure hands out a page at a time."""
        items: list[dict] = []
        while url and len(items) < 5000:
            body = await self.ask("GET", url, role)
            items += [item for item in body.get("value") or [] if isinstance(item, dict)]
            url = next_page(body.get("nextLink"))
        return items

    async def subscriptions(self) -> dict[str, str]:
        """The subscriptions this app may look at: id -> name."""
        found = await self.pages(f"{AZURE}/subscriptions?api-version=2022-12-01", "Monitoring Reader")
        names = {str(s.get("subscriptionId")): str(s.get("displayName") or s.get("subscriptionId"))
                 for s in found if s.get("subscriptionId") and s.get("state") != "Deleted"}
        if not names:
            roles = "two roles: Monitoring Reader for sizes, and Cost Management Reader for costs"
            raise CloudProblem(f"Signed in, but the app can't see any subscription yet. {self.GIVE_A_ROLE.format(roles=roles)}", refused=True)
        return names

    # ------------------------------------------------------------------ storage
    async def storage(self, newest: dict[str, int], now: float | None = None) -> tuple[list[Place], str]:
        """Every storage account and its size. Returns (places, a note about any that couldn't be read).

        `newest` is the last day already kept for each one. Where that isn't
        yesterday or today, the last 31 days are fetched too, so the graph is
        full from the start and has no gap after Box Beacon has been off.
        """
        now = now or time.time()
        await self.sign_in()
        accounts, closed, refused = [], [], None  # closed: the names that said no; refused: the last reason given
        subscriptions = await self.subscriptions()
        for sub, name in subscriptions.items():
            try:
                items = await self.pages(f"{AZURE}/subscriptions/{quote(sub)}/providers/Microsoft.Storage/storageAccounts"
                                         "?api-version=2023-05-01", "Monitoring Reader")
            except CloudProblem as problem:
                if not problem.refused:
                    raise
                closed.append(name)
                refused = problem
                continue
            for item in items:
                if item.get("id") and item.get("kind") not in NO_BLOBS:
                    group = str(item["id"]).split("/")[4] if str(item["id"]).count("/") >= 8 else ""
                    accounts.append(Place(key=str(item["id"]).lower(), name=str(item.get("name") or "?"),
                                          where=str(item.get("location") or ""), note=", ".join(filter(None, (group, name)))))
        accounts = accounts[:MAX_PLACES]

        async def fill(place: Place) -> CloudProblem | None:
            """Read one account's sizes into `place`, or say why they couldn't be read."""
            try:
                if newest.get(place.key, 0) < day_of(now - 86400):
                    place.days.update(await self._sizes(place.key, now - 31 * 86400, now, "P1D", place))
                place.days.update(await self._sizes(place.key, now - 2 * 86400, now, "PT1H", place))
                return None
            except CloudProblem as problem:
                return problem

        missed, open_subscriptions = [], len(subscriptions) - len(closed)
        answers = await all_of(fill(place) for place in accounts)
        for place, problem in zip(accounts, answers):
            if problem and problem.refused:
                closed.append(place.name)
                refused = problem
            elif problem:
                missed.append(place.name)
        # One that says no, a locked-down one say, mustn't hide the others. Only when nothing at all could be read is it a problem.
        if (accounts and all(answers)) or not open_subscriptions:
            raise refused or CloudProblem("Azure didn't give any sizes this time. It will be tried again.")
        notes = [f"Couldn't read {some_of(missed)} this time."] if missed else []
        if closed:
            notes.append(f"The app isn't allowed to read {some_of(closed)}: give it the Monitoring Reader role there too.")
        return accounts, " ".join(notes)

    async def _sizes(self, account: str, since: float, until: float, step: str, place: Place) -> dict[int, dict]:
        """An account's size on each day: {20261223: {"tiers": {"Hot": bytes}, "files": 1234}}. Later readings win."""
        stamp = lambda ts: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))  # noqa: E731
        body = await self.ask("GET", f"{AZURE}{quote(account)}/blobServices/default/providers/Microsoft.Insights/metrics"
                              f"?api-version=2023-10-01&metricnamespace=Microsoft.Storage/storageAccounts/blobServices"
                              f"&metricnames=BlobCapacity,BlobCount&aggregation=average&interval={step}&top=50"
                              f"&timespan={stamp(since)}/{stamp(until)}&$filter={quote(ALL_TIERS)}",
                              "Monitoring Reader")
        moments: dict[str, dict] = {}  # time -> what was measured then
        for metric in body.get("value") or []:
            size = ((metric.get("name") or {}).get("value")) == "BlobCapacity"
            for series in metric.get("timeseries") or []:
                tier = next((str(m.get("value")) for m in series.get("metadatavalues") or []), "")
                tier = "Premium" if tier.upper().startswith("P") and tier[1:].isdigit() else TIERS.get(tier.lower(), tier or "No tier")
                for point in series.get("data") or []:
                    if point.get("average") is None or not point.get("timeStamp"):
                        continue
                    at = moments.setdefault(point["timeStamp"], {"tiers": {}, "files": 0, "sized": False})
                    if size:
                        at["tiers"][tier] = at["tiers"].get(tier, 0) + point["average"]
                        at["sized"] = True
                    else:
                        at["files"] += round(point["average"])
        days = {}
        for stamp_text in sorted(moments):
            at = moments[stamp_text]
            if at["sized"]:
                ts = datetime.fromisoformat(stamp_text.replace("Z", "+00:00")).replace(tzinfo=timezone.utc).timestamp()
                days[day_of(ts)] = {"tiers": {t: b for t, b in at["tiers"].items() if b > 0}, "files": at["files"]}
                place.measured = max(place.measured, ts)
        return days

    # ------------------------------------------------------------------ costs
    async def costs(self, since: str, until: str) -> Costs:
        """What each day cost from `since` to `until` (dates like 2026-12-01), by service, and this month's cost of each storage account."""
        await self.sign_in()
        result, refused = Costs(), None
        subs = await self.subscriptions()
        for sub in subs:
            url = f"{AZURE}/subscriptions/{quote(sub)}/providers/Microsoft.CostManagement/query?api-version=2026-06-01"
            try:
                rows = await self._cost_rows(url, {
                    "type": "ActualCost", "timeframe": "Custom",
                    "timePeriod": {"from": f"{since}T00:00:00Z", "to": f"{until}T23:59:59Z"},
                    "dataset": {"granularity": "Daily", "grouping": [{"type": "Dimension", "name": "ServiceName"}]}})
            except CloudProblem as problem:
                if not problem.refused:
                    raise
                refused = problem
                result.note = "Some subscriptions don't let the app see costs, so they're left out."
                continue
            for row in rows:
                result.add(int(row.get("usagedate") or 0), str(row.get("servicename") or "Other"), row["cost"], str(row.get("currency") or ""))
            try:  # nice to have: the storage page shows it beside each account
                for row in await self._cost_rows(url, {
                        "type": "ActualCost", "timeframe": "MonthToDate", "dataset": {
                            "granularity": "None", "grouping": [{"type": "Dimension", "name": "ResourceId"}],
                            "filter": {"dimensions": {"name": "ResourceType", "operator": "In", "values": ["microsoft.storage/storageaccounts"]}}}}):
                    key = str(row.get("resourceid") or "").lower()
                    result.places[key] = round(result.places.get(key, 0) + row["cost"], 4)
            except CloudProblem:
                pass
        if refused and not result.days:
            raise refused
        return result

    async def _cost_rows(self, url: str, body: dict) -> list[dict]:
        """Ask Cost Management one question. Each row comes back as {"cost": 1.23, "usagedate": 20261201, ...}, names in lower case.

        Newer agreements call the figure Cost and some older ones PreTaxCost, so if the first is refused the second is tried.
        """
        rows: list[dict] = []
        for name in ("Cost", "PreTaxCost"):
            question = {**body, "dataset": {**body["dataset"], "aggregation": {"totalCost": {"name": name, "function": "Sum"}}}}
            try:
                page: str = url
                while page:
                    answer = (await self.ask("POST", page, "Cost Management Reader", question)).get("properties") or {}
                    heads = [str(c.get("name") or "").lower() for c in answer.get("columns") or []]
                    for values in answer.get("rows") or []:
                        row = dict(zip(heads, values))
                        row["cost"] = float(row.get(name.lower(), row.get("totalcost", 0)) or 0)
                        rows.append(row)
                    page = next_page(answer.get("nextLink"))
                return rows
            except CloudProblem as problem:
                if name == "PreTaxCost" or not problem.code or rows:
                    raise
        return rows


def next_page(link) -> str:
    """The address of the next page of a list, only if it really is Azure's: the sign-in pass goes with it."""
    return link if isinstance(link, str) and link.startswith(f"{AZURE}/") else ""
