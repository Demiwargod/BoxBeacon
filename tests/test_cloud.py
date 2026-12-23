"""
Tests for the Cloud pages: app/cloud.py, app/cloud_azure.py, app/cloud_aws.py and app/api_cloud.py.

Nothing here touches the internet: tests/fake_clouds.py stands in for Azure and AWS.
"""

import asyncio
import sqlite3
from calendar import timegm

import pytest

from app import cloud as cloud_module
from app.cloud import Cloud, days_in, last_reading_time, money, months_before, next_reading_time
from app.cloud_aws import class_name, sign, tidy_service
from app.cloud_common import day_of
from app.settings import Settings
from tests.fake_clouds import APP, GB, KEY, SECRET, SECRET_KEY, TENANT, FakeClouds

NOW = float(timegm((2026, 12, 23, 10, 0, 0)))
HOUR = 3600
AZURE = {"kind": "azure", "name": "Company Azure", "tenant": TENANT, "client_id": APP, "secret": SECRET, "storage": True, "costs": True, "budget": 200}
AWS = {"kind": "aws", "name": "Website AWS", "access_key": KEY, "secret_key": SECRET_KEY, "storage": True, "costs": True}


@pytest.fixture
def setup(tmp_path):
    """Settings with both clouds connected, a Cloud that reads them, and the pretend clouds themselves."""
    fake, settings = FakeClouds(NOW), Settings(tmp_path)
    cloud = Cloud(sqlite3.connect(":memory:"), lambda: settings.values["cloud"]["connections"], http=fake.client())
    return fake, settings, cloud


def check(cloud, now=NOW, **how):
    """Ask the clouds for whatever is due."""
    asyncio.run(cloud.check(now, **how))


# ------------------------------------------------------------------ signing requests to AWS
def test_the_signature_matches_the_example_amazon_publishes():
    when = timegm((2015, 8, 30, 12, 36, 0))
    headers = sign("GET", "https://example.amazonaws.com/", {}, b"", "AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY", "us-east-1", "service", now=when)
    assert headers["authorization"] == ("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20150830/us-east-1/service/aws4_request, SignedHeaders=host;x-amz-date, "
                                        "Signature=5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31")


def test_names_people_know():
    assert [class_name(n) for n in ("StandardStorage", "StandardIASizeOverhead", "GlacierInstantRetrievalStorage", "GlacierS3ObjectOverhead", "DeepArchiveStorage", "IntelligentTieringFAStorage")] == \
        ["Standard", "Infrequent access", "Glacier instant", "Glacier", "Deep archive", "Intelligent"]
    assert tidy_service("Amazon Simple Storage Service") == "S3 storage" and tidy_service("AWS Backup") == "Backup"
    assert money(212.4, "GBP") == "£212" and money(1212, "SEK") == "1,212 SEK"


# ------------------------------------------------------------------ Azure
def test_azure_sizes_and_costs(setup):
    fake, settings, cloud = setup
    settings.save_cloud(AZURE)
    check(cloud)
    view = cloud.storage_view(NOW)
    (row,) = view["rows"]  # the account that only holds file shares is left out
    assert row["name"] == "companybackups" and row["note"] == "Backups, Company" and row["files"] == 41200
    assert [tier for tier, _, _ in row["tiers"]] == ["Cool", "Archive"]  # an empty tier isn't shown
    assert row["bytes"] == pytest.approx((1180 + 1890) * GB, rel=0.001) and row["cost"] == 31.4
    assert len(row["days"]) >= 30 and row["grew"] == pytest.approx(7 * 30 * GB, rel=0.05)  # the graph is full from the first day
    costs = cloud.costs_view("", "", NOW)
    assert costs["currency"] == "GBP" and costs["month"] == "2026-12" and [name for name, _ in costs["services"]] == ["Virtual Machines", "Storage"]
    assert costs["total"] == pytest.approx(22 * 6.5) and costs["heading"] == pytest.approx(31 * 6.5)
    assert [m["month"] for m in costs["months"]] == ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]
    assert cloud.costs_view("", "2026-11", NOW)["total"] == pytest.approx(30 * 6.5) and cloud.costs_view("", "2026-11", NOW)["heading"] is None


def test_the_pass_is_never_sent_to_another_address(setup):
    from app.cloud_azure import next_page
    assert next_page("https://management.azure.com/x?page=2") and not next_page("https://management.azure.com.example.com/x") and not next_page(None)


def test_sizes_every_hour_and_costs_once_a_day_at_two(setup):
    fake, settings, cloud = setup
    settings.save_cloud(AZURE)
    check(cloud)
    asks = lambda word: sum(word in path for _, path, _ in fake.asked)  # noqa: E731
    first = asks("metrics")
    check(cloud, NOW + 30 * 60)
    assert asks("metrics") == first  # half an hour later: not yet
    fake.gb = 1300
    fake.now = NOW + HOUR
    check(cloud, NOW + HOUR)
    assert asks("metrics") == first + 1  # only the newest hours this time, not the whole month again
    assert cloud.storage_view(NOW + HOUR)["rows"][0]["tiers"][0][1] == pytest.approx(1300 * GB, rel=0.01)
    read = asks("CostManagement")
    before, after = next_reading_time(NOW) - 60, next_reading_time(NOW) + 60
    check(cloud, before)
    assert asks("CostManagement") == read
    check(cloud, after)
    assert asks("CostManagement") > read
    # The daily question only covers this month, not all six again.
    assert '"from": "2026-12-01T00:00:00Z"' in [body for _, path, body in fake.asked if "CostManagement" in path and "Custom" in body][-1].replace('":"', '": "')


def test_two_in_the_morning():
    import time
    now = time.mktime((2026, 12, 23, 1, 30, 0, 0, 0, -1))
    assert time.localtime(last_reading_time(now))[2:4] == (22, 2) and time.localtime(next_reading_time(now))[2:4] == (23, 2)
    assert time.localtime(last_reading_time(now + HOUR))[2:4] == (23, 2) and time.localtime(next_reading_time(now + HOUR))[2:4] == (24, 2)
    assert months_before("2026-02", 3) == "2025-11" and days_in("2028-02") == 29 and days_in("2026-12") == 31


def test_what_azure_needs_is_said_plainly(setup):
    fake, settings, cloud = setup
    settings.save_cloud({**AZURE, "secret": "wrong"})
    check(cloud)
    assert "Microsoft refused the app (AADSTS7000215)" in cloud.storage_view(NOW)["notes"][0]["text"]
    conn = settings.save_cloud({**AZURE, "id": settings.values["cloud"]["connections"][0]["id"]})
    fake.no_roles = True
    check(cloud, NOW + HOUR)
    assert "Monitoring Reader" in cloud.status(conn)["storage_problem"] and "type their name" in cloud.status(conn)["storage_problem"]
    assert "Cost Management Reader" in cloud.status(conn)["costs_problem"]  # both are needed, so both are said at once
    fake.no_roles, fake.no_costs = False, True
    check(cloud, NOW + 2 * HOUR)
    assert cloud.status(conn)["storage_problem"] == "" and "Cost Management Reader" in cloud.status(conn)["costs_problem"]


def test_older_agreements_and_a_busy_azure(setup):
    fake, settings, cloud = setup
    settings.save_cloud(AZURE)
    fake.pre_tax_only = fake.busy_once = True
    check(cloud)
    assert cloud.costs_view("", "", NOW)["total"] == pytest.approx(22 * 6.5)


def test_an_azure_that_is_asked_too_often_is_left_alone(setup):
    fake, settings, cloud = setup
    conn = settings.save_cloud(AZURE)
    asked = lambda: sum("CostManagement" in path for _, path, _ in fake.asked)  # noqa: E731
    fake.costs_busy = True
    check(cloud)
    note, = cloud.costs_view("", "", NOW)["notes"]
    assert "nothing for you to do" in note["text"] and not note["bad"] and note["again"] == NOW + 300
    assert cloud.status(conn)["costs_waiting"] == NOW + 300 and cloud.storage_view(NOW)["rows"], "the sizes came all the same"
    # Pressing the button again doesn't ask again: that would only make it worse.
    so_far = asked()
    check(cloud, NOW + 60, costs_now=True)
    check(cloud, NOW + 299)
    assert asked() == so_far
    check(cloud, NOW + 300)
    assert asked() > so_far and cloud.status(conn)["costs_waiting"] == NOW + 300 + 600  # longer each time
    # Three hours of it is worth telling someone about.
    assert cloud.problems(NOW + HOUR)[0] == [] and "limits how often" in cloud.problems(NOW + 3 * HOUR)[0][0][3]
    fake.costs_busy = False
    check(cloud, NOW + 900)
    assert cloud.status(conn)["costs_waiting"] == 0 and cloud.costs_view("", "", NOW + 900)["notes"] == []
    assert cloud.costs_view("", "", NOW + 900)["total"] == pytest.approx(22 * 6.5)


def test_a_failure_kept_by_an_older_version_is_tried_again_at_once(setup):
    fake, settings, cloud = setup
    conn = settings.save_cloud({**AZURE, "storage": False})
    cloud._remember(conn["id"], {"costs_tried": NOW - 60, "costs_problem": "Azure is asking us to slow down. It will be tried again.", "costs_since": NOW - 60})
    check(cloud)
    assert cloud.status(conn)["costs_problem"] == "" and cloud.status(conn)["costs_ok"] == NOW


# ------------------------------------------------------------------ AWS
def test_aws_sizes_and_costs(setup):
    fake, settings, cloud = setup
    settings.save_cloud(AWS)
    check(cloud)
    view = cloud.storage_view(NOW)
    media, empty = view["rows"]
    assert media["name"] == "site-media" and media["where"] == "eu-west-2" and media["files"] == 9400
    assert {tier: round(size / GB) for tier, size, _ in media["tiers"]} == {"Standard": 38, "Infrequent access": 10}
    assert empty["bytes"] == 0 and "No size yet for empty-one" in view["notes"][0]["text"] and not view["notes"][0]["bad"]
    costs = cloud.costs_view("", "", NOW)
    assert costs["currency"] == "USD" and costs["total"] == pytest.approx(3 * 1.25) and costs["services"] == [("S3 storage", 3.75)]


def test_aws_is_left_alone_until_the_next_day_of_sizes(setup):
    fake, settings, cloud = setup
    settings.save_cloud(AWS)
    check(cloud)
    count = len(fake.asked)
    check(cloud, NOW + 5 * HOUR)
    assert len(fake.asked) == count  # it only measures once a day, and today's is in
    check(cloud, NOW + 5 * HOUR, storage_now=True)
    assert len(fake.asked) > count  # "Check now" asks anyway
    count = len(fake.asked)
    check(cloud, NOW + 21 * HOUR)
    check(cloud, NOW + 22 * HOUR)
    assert len(fake.asked) > count + 5  # and once the next could be ready, it's asked every hour until it is


def test_aws_problems(setup):
    fake, settings, cloud = setup
    conn = settings.save_cloud({**AWS, "secret_key": "x" * 40})
    check(cloud)
    assert "doesn't accept that access key" in cloud.status(conn)["storage_problem"]
    settings.save_cloud({**AWS, "id": conn["id"]})
    fake.no_costs = True
    check(cloud, NOW + HOUR)
    assert "ce:GetCostAndUsage" in cloud.status(conn)["costs_problem"] and not cloud.status(conn)["storage_problem"]


# ------------------------------------------------------------------ both together
def test_two_currencies_are_never_added_up(setup):
    fake, settings, cloud = setup
    azure, aws = settings.save_cloud(AZURE), settings.save_cloud(AWS)
    check(cloud)
    view = cloud.costs_view("", "", NOW)
    assert view["mixed"] and [c["id"] for c in view["choices"]] == [azure["id"], aws["id"]] and view["currency"] == "GBP"
    assert cloud.costs_view(aws["id"], "", NOW)["currency"] == "USD" and cloud.costs_view("all", "", NOW)["chosen"] == azure["id"]


def test_the_budget_and_a_silent_cloud_become_problems(setup):
    fake, settings, cloud = setup
    conn = settings.save_cloud(AZURE)
    check(cloud)
    ((device, name, what, words, level),), unsure = cloud.problems(NOW)
    assert (device, name, what, level) == (f"cloud:{conn['id']}", "Company Azure", "Monthly budget", "warn") and words == "Heading for about £202, over the £200 budget"
    settings.set_cloud_budget(conn["id"], "100")
    assert cloud.problems(NOW)[0][0][3:] == ("£143 spent, over the £100 budget", "crit")
    settings.set_cloud_budget(conn["id"], "")
    assert cloud.problems(NOW) == ([], set())
    fake.offline = True
    for hours in range(1, 6):
        check(cloud, NOW + hours * HOUR)
        assert bool(cloud.problems(NOW + hours * HOUR)[0]) == (hours >= 4)  # one bad hour is nothing; three hours of it is
    assert "Couldn't reach Microsoft" in cloud.problems(NOW + 5 * HOUR)[0][0][3]
    assert cloud.storage_view(NOW + 5 * HOUR)["rows"][0]["bytes"] > 0  # the last sizes stay on the page
    fake.offline = False
    check(cloud, NOW + 6 * HOUR)
    assert cloud.problems(NOW + 6 * HOUR) == ([], set())


def test_an_answer_nobody_expected_does_not_stop_the_other_cloud(setup, monkeypatch, capsys):
    fake, settings, cloud = setup
    azure = settings.save_cloud(AZURE)
    settings.save_cloud(AWS)

    async def broken(self, *args):
        raise KeyError("surprise")
    monkeypatch.setattr(cloud_module.KINDS["azure"], "storage", broken)
    check(cloud)
    assert "didn't understand" in cloud.status(azure)["storage_problem"] and len(cloud.storage_view(NOW)["rows"]) == 2


def test_forgetting_and_pruning(setup):
    fake, settings, cloud = setup
    conn = settings.save_cloud(AZURE)
    check(cloud)
    cloud.prune(NOW + 500 * 86400)
    assert cloud.db.execute("SELECT COUNT(*) FROM cloud_sizes").fetchone()[0] == 0
    cloud.forget(conn["id"])
    assert cloud.db.execute("SELECT COUNT(*) FROM cloud_costs").fetchone()[0] == 0 and cloud.about(conn["id"])["storage_ok"] == 0
    assert day_of(NOW) == 20261223


# ------------------------------------------------------------------ Settings
@pytest.mark.parametrize("change, words", [
    ({"kind": "other"}, "Choose Azure or AWS"), ({"storage": False, "costs": False}, "Tick storage"), ({"tenant": "contoso"}, "tenant ID"),
    ({"secret": ""}, "client secret"), ({"budget": "lots"}, "budget as a number"), ({"budget": "nan"}, "budget as a number"), ({"name": "<b>"}, "name"),
    ({"id": "c-gone"}, "isn't there")])
def test_azure_settings_that_are_refused(tmp_path, change, words):
    with pytest.raises(ValueError, match=words):
        Settings(tmp_path).save_cloud({**AZURE, **change})


@pytest.mark.parametrize("change, words", [({"access_key": "ASIAEXAMPLE123456789"}, "temporary key"), ({"access_key": "nope"}, "starts with AKIA"),
                                           ({"secret_key": "short"}, "whole secret access key")])
def test_aws_settings_that_are_refused(tmp_path, change, words):
    with pytest.raises(ValueError, match=words):
        Settings(tmp_path).save_cloud({**AWS, **change})


def test_secrets_are_kept_but_never_shown(tmp_path):
    settings = Settings(tmp_path)
    azure, aws = settings.save_cloud(AZURE), settings.save_cloud(AWS)
    again = settings.save_cloud({**AZURE, "id": azure["id"], "secret": "", "name": "Renamed"})  # an empty box keeps the saved one
    assert again["secret"] == SECRET and settings.save_cloud({**AWS, "id": aws["id"], "secret_key": ""})["secret_key"] == SECRET_KEY
    with pytest.raises(ValueError, match="already a connection"):
        settings.save_cloud({**AWS, "name": "renamed"})
    shown = str(settings.cloud_view()) + settings.backup_markdown("1.0", NOW, {})
    assert SECRET not in shown and SECRET_KEY not in shown and "Renamed" in shown and "'secret_saved': True" in shown


def test_the_app_used_for_signing_in_can_be_used_here_too(tmp_path):
    settings = Settings(tmp_path)
    settings.values["entra"].update(client_id=APP, secret=SECRET)
    assert settings.save_cloud({**AZURE, "secret": ""})["secret"] == SECRET


def test_the_whole_way_through_the_web_server(client, auth, monkeypatch):
    import time

    from app import main
    fake = FakeClouds(time.time())
    monkeypatch.setattr(main.cloud, "http", fake.client())
    answer = client.put("/api/settings/cloud", json=AZURE, headers=auth).json()
    status = answer["connections"][0]["status"]
    assert status["places"] == 1 and status["storage_problem"] == "" and status["costs_ok"] and "secret" not in answer["connections"][0]
    assert client.get("/api/cloud/storage", headers=auth).json()["rows"][0]["name"] == "companybackups"
    assert client.post("/api/cloud/check", headers=auth).status_code == 200
    menu = client.get("/api/state", headers=auth).json()["menu"]
    assert menu["cloud_on"]
    assert client.put(f"/api/cloud/budget/{answer['saved']}", json={"budget": 1}, headers=auth).json()["budget"] == 1
    # Spending over the budget opens an issue like any other problem, and removing the connection closes it.
    if time.gmtime().tm_mday > 2:
        main.look_for_issues(time.time())
        main.look_for_issues(time.time() + 130)
        assert "Monthly budget" in [i["check_name"] for i in client.get("/api/issues", headers=auth).json()["issues"] if i["status"] == "open"]
    asked = sum("CostManagement" in path for _, path, _ in fake.asked)
    client.put("/api/settings/cloud", json={**AZURE, "id": answer["saved"], "secret": ""}, headers=auth)
    assert sum("CostManagement" in path for _, path, _ in fake.asked) == asked  # already read today: saving again costs nothing
    assert client.delete(f"/api/settings/cloud/{answer['saved']}", headers=auth).json()["connections"] == []
    main.look_for_issues(time.time() + 300)
    assert not [i for i in client.get("/api/issues", headers=auth).json()["issues"] if i["status"] == "open" and i["device_id"].startswith("cloud:")]
    assert client.get("/api/cloud/storage", headers=auth).json()["connected"] is False


# ------------------------------------------------------------------ one that says no mustn't spoil the rest
@pytest.mark.parametrize("switch, name", [("locked_account", "hr-files"), ("locked_sub", "Payroll")])
def test_one_locked_door_in_azure_does_not_hide_the_rest(setup, switch, name):
    fake, settings, cloud = setup
    setattr(fake, switch, True)
    settings.save_cloud(AZURE)
    check(cloud)
    seen = cloud.storage_view(NOW)
    assert next(row for row in seen["rows"] if row["name"] == "companybackups")["bytes"] > 1000 * GB
    assert [n["bad"] for n in seen["notes"]] == [False] and f"isn't allowed to read {name}" in seen["notes"][0]["text"]


def test_one_closed_region_in_aws_does_not_hide_the_rest(setup):
    fake, settings, cloud = setup
    fake.locked_region = "us-east-1"
    settings.save_cloud(AWS)
    check(cloud)
    seen = cloud.storage_view(NOW)
    assert seen["rows"][0]["name"] == "site-media" and seen["rows"][0]["bytes"] > 40 * GB
    assert "us-east-1" in seen["notes"][0]["text"] and "empty-one" not in seen["notes"][0]["text"]
    fake.locked_region = "eu-west-2"  # now the one with the bucket in it, and the other has only an empty one
    settings.values["cloud"]["connections"][0] = dict(settings.values["cloud"]["connections"][0])
    check(cloud, NOW + 1, storage_now=True)
    assert "eu-west-2" in cloud.storage_view(NOW)["notes"][0]["text"]


def test_an_answer_that_comes_too_late_is_not_kept(setup):
    """Someone removes or changes a connection while it's being asked."""
    fake, settings, cloud = setup
    saved = settings.save_cloud(AZURE)
    straight = fake.handle

    def slow(request):
        """The connection goes while the question is on its way."""
        if request.url.path.endswith("/metrics") and settings.values["cloud"]["connections"]:
            settings.remove_cloud(saved["id"])
            cloud.forget(saved["id"])
        return straight(request)

    fake.handle = slow
    cloud.http = fake.client()
    check(cloud)
    assert [cloud.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("cloud_state", "cloud_places", "cloud_sizes", "cloud_costs")] == [0] * 4


def test_costs_missed_while_the_key_had_run_out_are_filled_in(setup):
    fake, settings, cloud = setup
    settings.save_cloud(AZURE)
    check(cloud)
    cloud.db.execute("DELETE FROM cloud_costs WHERE day > 20261010")  # nothing since the middle of October
    check(cloud, NOW + 1, costs_now=True)
    days = {day for day, in cloud.db.execute("SELECT DISTINCT day FROM cloud_costs")}
    assert {20261011, 20261101, 20261222} <= days


def test_another_account_in_the_same_connection_starts_afresh(client, auth, monkeypatch):
    """Changing the tenant used to mix the new company's sizes in with the old one's."""
    from app import main
    asked = []

    async def pretend(**how):
        """Don't ask anyone."""
        asked.append(how)

    monkeypatch.setattr(main.cloud, "check", pretend)
    saved = client.put("/api/settings/cloud", headers=auth, json=AZURE).json()["saved"]
    main.cloud.db.execute("INSERT INTO cloud_costs VALUES (?,?,?,?)", (saved, 20261201, "Storage", 5.0))
    count = lambda: main.cloud.db.execute("SELECT COUNT(*) FROM cloud_costs WHERE conn = ?", (saved,)).fetchone()[0]  # noqa: E731
    client.put("/api/settings/cloud", headers=auth, json={**AZURE, "id": saved, "name": "Renamed"})
    assert count() == 1
    client.put("/api/settings/cloud", headers=auth, json={**AZURE, "id": saved, "tenant": TENANT.replace("1a", "1b")})
    assert count() == 0 and len(asked) == 3
    client.delete(f"/api/settings/cloud/{saved}", headers=auth)


def test_a_slow_cloud_does_not_keep_the_page_waiting(client, auth, monkeypatch):
    from app import api_cloud, main
    done = []

    async def slow(**_):
        """Takes a while."""
        await asyncio.sleep(0.5)
        done.append(1)

    monkeypatch.setattr(api_cloud, "PATIENCE", 0.05)
    monkeypatch.setattr(main.cloud, "check", slow)
    assert client.post("/api/cloud/check", headers=auth).status_code == 200 and not done
    for _ in range(20):  # and it still gets there
        client.get("/healthz")
        if done:
            break
        import time
        time.sleep(0.1)
    assert done
