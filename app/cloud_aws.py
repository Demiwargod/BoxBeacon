"""
Reading AWS: how big each S3 bucket is, and what it all costs.

What it does:
    * lists the account's S3 buckets and which region each is in;
    * reads each bucket's size and number of files from CloudWatch, split by
      storage class. AWS measures every bucket once a day, free of charge. The
      files themselves are never opened or listed;
    * if costs are switched on, reads what each day cost, split by service.
      AWS charges one US cent for every cost question, so they're only asked
      once a day.

    Every request to AWS is signed: sign() mixes the request with the secret
    key, so the key itself is never sent. That's all Amazon's own (very large)
    library would be needed for, so it's done here instead.

What uses it: app/cloud.py, which decides when to ask and keeps the answers.
What it needs: httpx, and an access key saved in Settings → Cloud whose
permissions are the four in POLICY below. None of them can change anything.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import time
from datetime import datetime
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

import httpx

from .cloud_common import CloudProblem, Costs, Place, all_of, day_of, day_starts, json_of, some_of

AT_ONCE = 5
MAX_PLACES = 500
MAX_COST_PAGES = 20  # each page costs one cent, so there's a stop
REGION = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d$")  # e.g. eu-west-2; it becomes part of an address, so it's checked
# Exactly what the access key needs, shown in Settings to copy into AWS.
POLICY = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Resource": "*", "Action": [
    "s3:ListAllMyBuckets", "cloudwatch:ListMetrics", "cloudwatch:GetMetricStatistics", "ce:GetCostAndUsage"]}]}
# The start of CloudWatch's name for a storage class -> the name shown. The first that fits is used.
CLASSES = [("StandardIA", "Infrequent access"), ("OneZoneIA", "Infrequent access"), ("Standard", "Standard"),
           ("Intelligent", "Intelligent"), ("Int", "Intelligent"), ("GlacierInstant", "Glacier instant"), ("GlacierIR", "Glacier instant"),
           ("Glacier", "Glacier"), ("DeepArchive", "Deep archive"), ("ReducedRedundancy", "Reduced redundancy"), ("ExpressOneZone", "Express")]
WRONG_KEY = {"InvalidAccessKeyId", "SignatureDoesNotMatch", "InvalidClientTokenId", "UnrecognizedClientException",
             "InvalidSignatureException", "IncompleteSignature", "AuthFailure"}


def sign(method: str, url: str, headers: dict, body: bytes, access_key: str, secret_key: str, region: str, service: str,
         now: float | None = None) -> dict:
    """The headers for a request to AWS, with its signature (AWS calls this Signature Version 4).

    The request is boiled down to a fixed form, and that is signed with a key
    made from the secret, the day, the region and the service. AWS does the
    same sum at its end; if the answers match, the request is genuine and
    hasn't been changed on the way.
    """
    parts = urlsplit(url)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now or time.time()))
    fingerprint = hashlib.sha256(body).hexdigest()
    headers = {**{k.lower(): v for k, v in headers.items()}, "host": parts.netloc, "x-amz-date": stamp}
    if service == "s3":
        headers["x-amz-content-sha256"] = fingerprint
    names = ";".join(sorted(headers))
    tidy = "\n".join([method, parts.path or "/", "&".join(sorted(parts.query.split("&"))) if parts.query else "",
                      "".join(f"{name}:{headers[name].strip()}\n" for name in sorted(headers)), names, fingerprint])
    scope = f"{stamp[:8]}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(tidy.encode()).hexdigest()])
    key = f"AWS4{secret_key}".encode()
    for word in scope.split("/"):
        key = hmac.new(key, word.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={names}, Signature={signature}"
    return headers


def form(values: dict) -> str:
    """Names and values joined for an address or a form, written the exact way AWS signs them."""
    return "&".join(f"{quote(str(k), safe='-_.~')}={quote(str(v), safe='-_.~')}" for k, v in sorted(values.items()))


def read_xml(text: str) -> ElementTree.Element:
    """AWS's XML with the long namespace taken off every name, so things can be found by their short one."""
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return ElementTree.Element("nothing")
    for item in root.iter():
        item.tag = item.tag.rpartition("}")[2]
    return root


def class_name(storage_type: str) -> str:
    """CloudWatch's StandardIASizeOverhead and the like, as the storage class people know."""
    return next((name for start, name in CLASSES if storage_type.startswith(start)), storage_type)


class Aws:
    """One AWS connection from Settings."""

    def __init__(self, conf: dict, http: httpx.AsyncClient):
        """`conf` holds access_key and secret_key; tests pass their own `http`."""
        self.conf, self.http = conf, http
        self.gate = asyncio.Semaphore(AT_ONCE)

    async def ask(self, method: str, url: str, region: str, service: str, permission: str, body: bytes = b"", headers: dict | None = None) -> httpx.Response:
        """Send one signed request. `permission` is what to suggest if AWS says no."""
        signed = sign(method, url, headers or {}, body, self.conf["access_key"], self.conf["secret_key"], region, service)
        try:
            async with self.gate:
                answer = await self.http.request(method, url, content=body or None, headers=signed)
        except httpx.HTTPError as problem:
            raise CloudProblem(f"Couldn't reach AWS ({type(problem).__name__}). Is the internet working?") from None
        if answer.status_code == 200:
            return answer
        code = str(json_of(answer).get("__type") or read_xml(answer.text).findtext(".//Code") or answer.status_code).rpartition("#")[2][:60]
        if code in WRONG_KEY:
            raise CloudProblem(f"AWS doesn't accept that access key ({code}). Check both parts, or make a new key for the user in IAM.", refused=True)
        if code in ("RequestTimeTooSkewed", "RequestExpired"):
            raise CloudProblem("The clock on the Box Beacon machine is wrong, so AWS won't accept its requests. Set the clock, then try again.")
        if code == "DataUnavailableException":
            raise CloudProblem("AWS has no costs ready yet. Open Cost Explorer once in the AWS console to switch it on; the first figures take about a day.")
        if answer.status_code in (401, 403) or "AccessDenied" in code:
            extra = " Also check Account → IAM user and role access to Billing information is switched on." if service == "ce" else ""
            raise CloudProblem(f"AWS said no ({code}). Add {permission} to the user's policy in IAM.{extra}", refused=True)
        if answer.status_code == 429 or "Throttl" in code or code == "LimitExceededException":
            raise CloudProblem("AWS is asking us to slow down. It will be tried again.")
        raise CloudProblem(f"AWS couldn't answer ({code}). It will be tried again.")

    async def cloudwatch(self, region: str, action: str, values: dict) -> ElementTree.Element:
        """Ask CloudWatch, which keeps the bucket measurements for its own region."""
        body = form({"Action": action, "Version": "2010-08-01", **values}).encode()
        answer = await self.ask("POST", f"https://monitoring.{region}.amazonaws.com/", region, "monitoring", f"cloudwatch:{action}", body,
                                {"content-type": "application/x-www-form-urlencoded; charset=utf-8"})
        return read_xml(answer.text)

    # ------------------------------------------------------------------ storage
    async def buckets(self) -> list[Place]:
        """Every bucket and its region."""
        found, more = [], ""
        while len(found) < MAX_PLACES:
            url = "https://s3.us-east-1.amazonaws.com/?" + form({"max-buckets": 1000, **({"continuation-token": more} if more else {})})
            page = read_xml((await self.ask("GET", url, "us-east-1", "s3", "s3:ListAllMyBuckets")).text)
            for item in page.iter("Bucket"):
                name, region = item.findtext("Name") or "", item.findtext("BucketRegion") or "us-east-1"
                if name and REGION.match(region):
                    found.append(Place(key=name, name=name, where=region))
            more = page.findtext("ContinuationToken") or ""
            if not more:
                break
        return found[:MAX_PLACES]

    async def storage(self, newest: dict[str, int], now: float | None = None) -> tuple[list[Place], str]:
        """Every bucket and its size on each of the last 31 days. Returns (places, a note).

        One question brings back the whole month, so `newest`, which Azure needs, isn't used here.
        """
        now = now or time.time()
        places = await self.buckets()
        by_name = {place.key: place for place in places}
        kinds: list[tuple[Place, str, str]] = []  # (bucket, measurement, storage type)
        regions, closed, refused = sorted({place.where for place in places}), [], None

        async def look(region: str, measure: str) -> None:
            """Find what's measured about the buckets in one region."""
            more = ""
            while True:
                page = await self.cloudwatch(region, "ListMetrics", {"Namespace": "AWS/S3", "MetricName": measure, **({"NextToken": more} if more else {})})
                for metric in page.findall(".//Metrics/member"):
                    about = {d.findtext("Name"): d.findtext("Value") for d in metric.findall("./Dimensions/member")}
                    place = by_name.get(about.get("BucketName") or "")
                    if place and place.where == region and about.get("StorageType"):
                        kinds.append((place, measure, about["StorageType"]))
                more = page.findtext(".//NextToken") or ""
                if not more:
                    return

        for region in regions:
            try:
                for measure in ("BucketSizeBytes", "NumberOfObjects"):
                    await look(region, measure)
            except CloudProblem as problem:
                if not problem.refused:
                    raise
                closed.append(region)
                refused = problem
        # A company may close off some regions. That mustn't hide the buckets in the others.
        if refused and len(closed) == len(regions):
            raise refused
        stamp = lambda ts: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))  # noqa: E731

        async def fill(place: Place, measure: str, kind: str) -> None:
            """Add a month of one measurement to its bucket."""
            page = await self.cloudwatch(place.where, "GetMetricStatistics", {
                "Namespace": "AWS/S3", "MetricName": measure, "StartTime": stamp(now - 32 * 86400), "EndTime": stamp(now), "Period": 86400,
                "Statistics.member.1": "Average", "Dimensions.member.1.Name": "BucketName", "Dimensions.member.1.Value": place.key,
                "Dimensions.member.2.Name": "StorageType", "Dimensions.member.2.Value": kind})
            for point in page.findall(".//Datapoints/member"):
                ts = datetime.fromisoformat((point.findtext("Timestamp") or "").replace("Z", "+00:00")).timestamp()
                amount, day = float(point.findtext("Average") or 0), place.days.setdefault(day_of(ts), {"tiers": {}, "files": 0})
                place.measured = max(place.measured, ts)
                if measure == "NumberOfObjects":
                    day["files"] = round(amount)
                elif amount > 0:
                    day["tiers"][class_name(kind)] = day["tiers"].get(class_name(kind), 0) + amount

        await all_of(fill(*kind) for kind in kinds)
        waiting = [place.name for place in places if not place.days and place.where not in closed]
        notes = [f"No size yet for {some_of(waiting)}: AWS measures buckets once a day, and leaves out empty ones."] if waiting else []
        if closed:
            notes.append(f"The key isn't allowed to read sizes in {some_of(closed)}, so buckets there have none.")
        return places, " ".join(notes)

    # ------------------------------------------------------------------ costs
    async def costs(self, since: str, until: str) -> Costs:
        """What each day cost from `since` to `until` (dates like 2026-12-01), by service."""
        result, more = Costs(), ""
        after = time.strftime("%Y-%m-%d", time.gmtime(day_starts(int(until.replace("-", ""))) + 86400))  # AWS stops the day before the end date
        for _ in range(MAX_COST_PAGES):
            question = {"TimePeriod": {"Start": since, "End": after}, "Granularity": "DAILY", "Metrics": ["UnblendedCost"],
                        "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}], **({"NextPageToken": more} if more else {})}
            answer = json_of(await self.ask("POST", "https://ce.us-east-1.amazonaws.com/", "us-east-1", "ce", "ce:GetCostAndUsage",
                                            json.dumps(question).encode(), {"content-type": "application/x-amz-json-1.1",
                                                                            "x-amz-target": "AWSInsightsIndexService.GetCostAndUsage"}))
            for day in answer.get("ResultsByTime") or []:
                number = int(str((day.get("TimePeriod") or {}).get("Start") or "0").replace("-", ""))
                for group in day.get("Groups") or []:
                    cost = (group.get("Metrics") or {}).get("UnblendedCost") or {}
                    result.add(number, tidy_service((group.get("Keys") or ["Other"])[0]), float(cost.get("Amount") or 0), str(cost.get("Unit") or ""))
            more = answer.get("NextPageToken") or ""
            if not more:
                break
        return result


def tidy_service(name: str) -> str:
    """AWS's long service names, a little shorter: "Amazon Simple Storage Service" is S3 to everyone."""
    known = {"Amazon Simple Storage Service": "S3 storage", "Amazon Elastic Compute Cloud - Compute": "EC2 virtual machines", "EC2 - Other": "EC2 disks and other",
             "Amazon Relational Database Service": "RDS databases", "AmazonCloudWatch": "CloudWatch", "Amazon Virtual Private Cloud": "VPC networking"}
    return known.get(name) or re.sub(r"^(Amazon|AWS)\s+", "", name) or "Other"
