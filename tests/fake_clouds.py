"""
A pretend Azure and AWS, answering in the shapes the real ones document.

What it does: handle() answers the requests Box Beacon makes, with a small
made-up company behind it. AWS requests are only answered if their signature is
right, worked out again here from scratch.
What uses it: tests/test_cloud.py.
What it needs: httpx.
"""

import json
import time
from calendar import timegm
from urllib.parse import parse_qs, urlsplit

import httpx

from app.cloud_aws import sign

TENANT, APP, SECRET = "1a2b3c4d-1111-2222-3333-444455556666", "9a8b7c6d-1111-2222-3333-444455556666", "right-secret"
KEY, SECRET_KEY = "AKIAEXAMPLE123456789", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY"
GB = 1024 ** 3
SUB = "5e000000-0000-0000-0000-000000000001"
ACCOUNT = f"/subscriptions/{SUB}/resourceGroups/Backups/providers/Microsoft.Storage/storageAccounts/companybackups"


def iso(ts: float) -> str:
    """A time the way both clouds write it."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


class FakeClouds:
    """Both clouds. Change the switches to make them misbehave."""

    def __init__(self, now: float):
        """`now` is the time the pretend clouds think it is."""
        self.now, self.asked = now, []
        self.no_roles = self.no_costs = self.busy_once = self.pre_tax_only = self.offline = False
        self.costs_busy = False                           # Azure has been asked for costs too often
        self.locked_account = self.locked_sub = False     # a second Azure account, or a second subscription, that says no
        self.locked_region = ""                           # an AWS region the company has closed off
        self.gb = 1180.0          # how much is in the Azure account now
        self.aws_day = int(now // 86400 * 86400) - 86400  # the newest day AWS has measured
        self.daily_cost = 6.5

    def client(self) -> httpx.AsyncClient:
        """An httpx client that talks to this instead of the internet."""
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        """Answer one request."""
        if self.offline:
            raise httpx.ConnectError("no internet")
        host = request.url.host
        self.asked.append((host, request.url.path, request.content.decode()))
        if host == "login.microsoftonline.com":
            form = parse_qs(request.content.decode())
            good = form["client_secret"] == [SECRET] and form["scope"] == ["https://management.azure.com/.default"]
            return httpx.Response(200, json={"access_token": "pass"}) if good else httpx.Response(401, json={"error_description": "AADSTS7000215: Invalid client secret"})
        if host == "management.azure.com":
            return self.azure(request)
        return self.aws(request)

    # ------------------------------------------------------------------ Azure
    def azure(self, request: httpx.Request) -> httpx.Response:
        """Azure's management address."""
        assert request.headers["authorization"] == "Bearer pass"
        assert request.headers["clienttype"] == "BoxBeacon"  # without a name it would share everyone else's allowance
        path, query = request.url.path, dict(request.url.params)
        if self.busy_once:
            self.busy_once = False
            return httpx.Response(429, headers={"x-ms-ratelimit-microsoft.costmanagement-entity-retry-after": "0"}, json={})
        if path == "/subscriptions":
            more = [{"subscriptionId": SUB.replace("1", "2"), "displayName": "Payroll", "state": "Enabled"}] if self.locked_sub else []
            return httpx.Response(200, json={"value": [] if self.no_roles else [{"subscriptionId": SUB, "displayName": "Company", "state": "Enabled"}, *more]})
        if "000000000002/" in path or "/hr-files/" in path:
            return httpx.Response(403, json={"error": {"code": "AuthorizationFailed"}})
        if path.endswith("/providers/Microsoft.Storage/storageAccounts"):
            if "page" not in query:  # two pages, to check the second is fetched
                more = [{"id": ACCOUNT.replace("companybackups", "hr-files"), "name": "hr-files", "location": "uksouth", "kind": "StorageV2"}] if self.locked_account else []
                return httpx.Response(200, json={"value": [{"id": ACCOUNT, "name": "companybackups", "location": "uksouth", "kind": "StorageV2"}, *more],
                                                 "nextLink": f"https://management.azure.com{path}?page=2"})
            return httpx.Response(200, json={"value": [{"id": ACCOUNT.replace("companybackups", "shares"), "name": "shares", "location": "uksouth", "kind": "FileStorage"}]})
        if path.endswith("/providers/Microsoft.Insights/metrics"):
            assert query["$filter"] == "Tier eq '*'" and query["metricnames"] == "BlobCapacity,BlobCount" and int(query["top"]) > 10
            since, until = (timegm(time.strptime(t, "%Y-%m-%dT%H:%M:%SZ")) for t in query["timespan"].split("/"))
            step = {"P1D": 86400, "PT1H": 3600}[query["interval"]]
            times = [self.now - n * step for n in range(int((until - since) / step), -1, -1)]
            def series(tier, value):
                """One tier's line. The newest hour hasn't been measured yet, as really happens."""
                return {"metadatavalues": [{"name": {"value": "tier"}, "value": tier}],
                        "data": [{"timeStamp": iso(t), "average": value(t)} for t in times[:-1]] + [{"timeStamp": iso(times[-1])}]}
            grown = lambda t: (self.gb - (self.now - t) / 86400 * 7) * GB  # noqa: E731 - 7 GB more each day
            return httpx.Response(200, json={"value": [
                {"name": {"value": "BlobCapacity"}, "timeseries": [series("Cool", grown), series("Archive", lambda t: 1890 * GB), series("Hot", lambda t: 0)]},
                {"name": {"value": "BlobCount"}, "timeseries": [series("Cool", lambda t: 40000), series("Archive", lambda t: 1200)]}]})
        if path.endswith("/providers/Microsoft.CostManagement/query"):
            return self.azure_costs(json.loads(request.content))
        return httpx.Response(404, json={"error": {"code": "NotFound"}})

    def azure_costs(self, question: dict) -> httpx.Response:
        """Cost Management."""
        name = question["dataset"]["aggregation"]["totalCost"]["name"]
        if self.costs_busy:
            return httpx.Response(429, headers={"x-ms-ratelimit-microsoft.costmanagement-clienttype-retry-after": "0"}, json={})
        if self.no_costs:
            return httpx.Response(403, json={"error": {"code": "AuthorizationFailed"}})
        if self.pre_tax_only and name == "Cost":
            return httpx.Response(400, json={"error": {"code": "BadRequest"}})
        group = question["dataset"]["grouping"][0]["name"]
        if group == "ResourceId":
            return httpx.Response(200, json={"properties": {"columns": [{"name": name}, {"name": "ResourceId"}, {"name": "Currency"}], "rows": [[31.4, ACCOUNT.lower(), "GBP"]]}})
        start = timegm(time.strptime(question["timePeriod"]["from"], "%Y-%m-%dT%H:%M:%SZ"))
        rows, day = [], start + 43200
        while time.strftime("%Y%m%d", time.gmtime(day)) < time.strftime("%Y%m%d", time.gmtime(self.now)):
            number = int(time.strftime("%Y%m%d", time.gmtime(day)))
            rows += [[self.daily_cost * .8, number, "Virtual Machines", "GBP"], [self.daily_cost * .2, number, "Storage", "GBP"]]
            day += 86400
        return httpx.Response(200, json={"properties": {"columns": [{"name": name}, {"name": "UsageDate"}, {"name": "ServiceName"}, {"name": "Currency"}], "rows": rows}})

    # ------------------------------------------------------------------ AWS
    def aws(self, request: httpx.Request) -> httpx.Response:
        """S3, CloudWatch and Cost Explorer."""
        host, sent = request.url.host, dict(request.headers)
        region, service = sent["authorization"].split("/")[2:4]
        kept = {k: v for k, v in sent.items() if k in ("content-type", "x-amz-target")}
        now = timegm(time.strptime(sent["x-amz-date"], "%Y%m%dT%H%M%SZ"))
        right = sign(request.method, str(request.url), kept, request.content, KEY, SECRET_KEY, region, service, now=now)
        if sent["authorization"] != right["authorization"]:
            return httpx.Response(403, text="<Error><Code>SignatureDoesNotMatch</Code></Error>")
        if host == "s3.us-east-1.amazonaws.com":
            assert parse_qs(urlsplit(str(request.url)).query)["max-buckets"] == ["1000"]  # without a setting like this AWS leaves the region out
            return httpx.Response(200, text='<ListAllMyBucketsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Buckets>'
                                  '<Bucket><Name>site-media</Name><BucketRegion>eu-west-2</BucketRegion></Bucket>'
                                  '<Bucket><Name>empty-one</Name><BucketRegion>us-east-1</BucketRegion></Bucket></Buckets></ListAllMyBucketsResult>')
        if host == "ce.us-east-1.amazonaws.com":
            return self.aws_costs(json.loads(request.content))
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        assert host == f"monitoring.{region}.amazonaws.com" and form["Version"] == "2010-08-01" and form["Namespace"] == "AWS/S3"
        if region == self.locked_region:
            return httpx.Response(403, text="<ErrorResponse><Error><Code>AccessDenied</Code></Error></ErrorResponse>")
        if form["Action"] == "ListMetrics":
            kinds = {"BucketSizeBytes": ["StandardStorage", "StandardIAStorage", "StandardIASizeOverhead"], "NumberOfObjects": ["AllStorageTypes"]}[form["MetricName"]]
            members = "".join(f"<member><Dimensions><member><Name>StorageType</Name><Value>{k}</Value></member><member><Name>BucketName</Name>"
                              "<Value>site-media</Value></member></Dimensions></member>" for k in kinds) if region == "eu-west-2" else ""
            return httpx.Response(200, text=f'<ListMetricsResponse xmlns="http://monitoring.amazonaws.com/doc/2010-08-01/"><ListMetricsResult><Metrics>{members}</Metrics></ListMetricsResult></ListMetricsResponse>')
        value = {"StandardStorage": 38 * GB, "StandardIAStorage": 9 * GB, "StandardIASizeOverhead": GB, "AllStorageTypes": 9400}[form["Dimensions.member.2.Value"]]
        points = "".join(f"<member><Timestamp>{iso(self.aws_day - n * 86400)}</Timestamp><Average>{value - n * (value / 100)}</Average></member>" for n in range(30))
        return httpx.Response(200, text=f'<GetMetricStatisticsResponse xmlns="http://monitoring.amazonaws.com/doc/2010-08-01/"><GetMetricStatisticsResult><Datapoints>{points}</Datapoints></GetMetricStatisticsResult></GetMetricStatisticsResponse>')

    def aws_costs(self, question: dict) -> httpx.Response:
        """Cost Explorer, one day a page to check they're all fetched."""
        assert question["GroupBy"] == [{"Type": "DIMENSION", "Key": "SERVICE"}]
        if self.no_costs:
            return httpx.Response(400, json={"__type": "com.amazon.coral.service#AccessDeniedException"})
        page = int(question.get("NextPageToken") or 0)
        day = time.strftime("%Y-%m-", time.gmtime(self.now)) + f"{page + 1:02d}"
        return httpx.Response(200, json={"ResultsByTime": [{"TimePeriod": {"Start": day}, "Groups": [
            {"Keys": ["Amazon Simple Storage Service"], "Metrics": {"UnblendedCost": {"Amount": "1.25", "Unit": "USD"}}}]}], **({"NextPageToken": str(page + 1)} if page < 2 else {})})
