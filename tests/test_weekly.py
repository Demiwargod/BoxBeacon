"""
Tests for the weekly report (app/weekly.py), and for lists as spreadsheets (app/spreadsheets.py, app/lists.py).

Run with: pytest tests/test_weekly.py
"""

import csv
import io
import time

import pytest

from app.spreadsheets import cell, sheet
from app.weekly import WEEK, and_list, due, email, write_week

NOW = time.mktime((2026, 12, 21, 8, 5, 0, 0, 0, -1))  # a Monday
HOUR, DAY = 3600, 86400
QUIET = {"issues": [], "watching": 12, "certificates": [], "filling": [], "arrivals": [], "updates": [], "too_old": [], "power": [], "internet": None, "internet_before": None}


def issue(name, level="down", ago=2.0, lasted=None, number=1, detail="No answer", check="Reachable"):
    """An issue that opened some days ago, and lasted so many hours or is still open."""
    opened = NOW - ago * DAY
    return {"id": number, "device_name": name, "check_name": check, "detail": detail, "level": level, "status": "resolved" if lasted else "open", "opened": opened,
            "closed": opened + lasted * HOUR if lasted else None, "owner": ""}


def week(**facts):
    """A report on a week with these things in it."""
    return write_week({**QUIET, **facts}, NOW)


def texts(report, which="lines"):
    """Just the words."""
    return [line["text"] for line in report[which]]


def test_a_quiet_week_is_short():
    report = week()
    assert texts(report) == ["Nothing went wrong."] and report["jobs"] == [] and report["subject"] == "Your week: all quiet"
    subject, text, html = email(report, "https://bb.example")
    assert subject == report["subject"] and "Nothing needs doing." in text and "https://bb.example/#reports/week" in html


def test_what_went_wrong_and_what_needs_somebody():
    report = week(issues=[issue("Main NAS", ago=5, lasted=.8), issue("Printer", "warn", 3, 2, 2, "Paper jam", "Printer"), issue("Yard AP", ago=1, number=3), issue("Old one", "warn", 20, number=4, detail="Update available", check="Firmware"),
                          issue("Yard AP", "warn", number=5, detail="91%", check="CPU")])
    assert texts(report)[0] == "4 things went wrong on 3 devices. 3 still need somebody: Yard AP and Old one. The longest was Main NAS, which didn't answer for 48 minutes on Wednesday."
    assert report["lines"][0]["kind"] == "crit" and report["subject"] == "Your week: 4 things went wrong, 2 to do"
    assert texts(report, "jobs") == ["Look at Yard AP. It hasn't answered since yesterday.", "Look at Old one. Firmware: Update available, for 20 days."]
    assert [i["id"] for i in report["issues"]] == [3, 4, 5, 1, 2], "open ones first, the worst at the top"


def test_jobs_come_most_pressing_first():
    update = lambda name, why, days: {"name": name, "why": why, "since": NOW - days * DAY, "skipped": False}  # noqa: E731
    report = week(updates=[update("Pi 5", "security", 20), update("Office PC", "security", 2), update("Bench PC", "restart", 1), {**update("Skipped", "security", 40), "skipped": True}],
                  certificates=[{"name": "shop.example.com", "expires": NOW + 12 * DAY}, {"name": "old.example.com", "expires": NOW - DAY}, {"name": "fine.example.com", "expires": NOW + 80 * DAY}],
                  filling=[("File server", "device/x", "Disk /data", 9)])
    assert texts(report, "jobs") == ["Renew the certificate for old.example.com: it ran out on 20 December.",
                                     "Install the security updates on Pi 5 and Office PC. Pi 5 has waited more than two weeks.",
                                     "Renew the certificate for shop.example.com: it runs out on 2 January.", "Make some room on File server: Disk /data is full in about 9 days.",
                                     "Restart Bench PC to finish its updates."]


def test_what_its_maker_has_stopped_fixing_is_a_job():
    old = {"devices": [{"name": "Workshop PC"}], "what": "Windows 10 Pro", "why": "Microsoft stopped fixing security holes in it on 14 October 2025.", "state": "ended", "ends": "2025-10-14", "days": 0}
    soon = {**old, "devices": [{"name": "Old server"}], "what": "Windows Server 2016 Standard", "why": "Microsoft stops fixing security holes in it on 12 January 2027.", "state": "soon", "ends": "2027-01-12", "days": 19}
    jobs = [job["text"] for job in write_week({**QUIET, "too_old": [old, soon, {**soon, "days": 300}, {**soon, "state": "ok"}]}, NOW)["jobs"]]
    assert jobs == ["Replace or upgrade Workshop PC (Windows 10 Pro). Microsoft stopped fixing security holes in it on 14 October 2025.", "Plan for Old server. Microsoft stops fixing security holes in it on 12 January 2027."]


def test_an_update_is_one_job_not_two():
    report = week(issues=[issue("Gateway", "warn", detail="Update available", check="Firmware")], updates=[{"name": "Gateway", "why": "security", "since": NOW, "skipped": False}])
    assert texts(report, "jobs") == ["Install the security updates on Gateway."]


def test_the_internet_the_power_and_strangers():
    totals = {"watched": WEEK, "count": 2, "seconds": 960, "down": 460.0, "up": 64.0}
    cut = {"went": NOW - 3 * DAY, "back": NOW - 3 * DAY + 1740, "gone": [{"name": "Printer"}]}
    report = week(internet=totals, internet_before={**totals, "seconds": 9000}, power=[cut], arrivals=[{"name": "Unnamed phone", "at": NOW - DAY, "unknown": True}])
    said = texts(report)
    assert said[1] == "The internet dropped twice, for 16 minutes in all. That's better than the week before. It's usually 460 Mb/s down and 64 up."
    assert said[2].startswith("The power was off on Friday from ") and said[2].endswith("Printer hasn't come back.") and said[3] == "1 new device joined that nobody recognises: Unnamed phone."
    assert texts(week(internet={**totals, "count": 0, "seconds": 0, "down": None}))[1] == "The internet didn't drop once."


def test_names_are_listed_the_way_people_say_them():
    assert and_list(["A"]) == "A" and and_list(["A", "B"]) == "A and B" and and_list(["A", "B", "C"]) == "A, B and C" and and_list(list("ABCDE")) == "A, B and 3 more" and and_list([]) == ""


def test_a_devices_name_cant_add_anything_to_the_email():
    _, _, html = email(week(issues=[issue('<img src=x onerror="alert(1)">')]), "https://bb.example")
    assert "<img" not in html and "&lt;img" in html


@pytest.mark.parametrize("day, hour, sent, expected", [(21, 8, "", "2026-W52"), (21, 7, "", ""), (21, 9, "2026-W52", ""), (22, 9, "", ""), (28, 8, "2026-W52", "2026-W53")])
def test_it_goes_once_on_monday_morning(day, hour, sent, expected):
    assert due(sent, time.mktime((2026, 12, day, hour, 1, 0, 0, 0, -1))) == expected


def test_monday_from_start_to_finish(client, auth):
    from app import main
    conf = main.settings.values["email"]
    conf.update(enabled=True, **{"from": "a@x.co"}, recipients=[{"email": "boss@x.co", "gets": "none", "weekly": True}, {"email": "ops@x.co", "gets": "all"}])
    main.settings.values["reports"]["weekly_sent"] = ""
    main.store.db.execute("DELETE FROM outbox")
    for minutes in (0, 1, 60):
        main.send_weekly_report(NOW + minutes * 60)
    assert main.store.db.execute("SELECT address, subject FROM outbox").fetchall() == [("boss@x.co", main.write_weekly_report(NOW)["subject"])]
    page = client.get("/api/reports/week", headers=auth).json()
    assert page["goes_to"] == ["boss@x.co"] and page["lines"] and client.post("/api/reports/week/send", headers=auth, json={"to": "nobody@x.co"}).status_code == 400
    main.store.db.execute("DELETE FROM outbox")
    main.settings.forget("email")


# ------------------------------------------------------------------ spreadsheets
def test_a_name_that_looks_like_a_formula_is_only_text():
    assert cell('=HYPERLINK("http://evil.example")').startswith("'=") and cell("@SUM(1)").startswith("'@") and cell("-1+1") == "'-1+1"
    assert (cell(-4.5), cell(None), cell(True), cell("plain"), cell("two\nlines")) == (-4.5, "", "Yes", "plain", "two lines")
    data = sheet(["Name"], [["Café"]])
    assert data.startswith(b"\xef\xbb\xbf") and data.decode("utf-8-sig") == "Name\r\nCafé\r\n"


@pytest.mark.parametrize("what", ["devices", "smart", "issues", "events", "updates", "ports", "internet", "readings?device=agent:printserver&label=CPU&span=day"])
def test_every_list_can_be_downloaded(client, auth, office, what):
    answer = client.get(f"/api/export/{what}", headers=auth)
    assert answer.status_code == 200 and answer.headers["content-type"].startswith("text/csv") and "attachment; filename=\"box-beacon-" in answer.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(answer.content.decode("utf-8-sig"))))
    assert len(rows[0]) >= 2 and all(len(row) == len(rows[0]) for row in rows)
    if what == "devices":
        assert any("Office switch" in row[0] for row in rows)
    if what == "ports":
        assert ["Office switch", "1", "Yes"] == rows[1][:3]


def test_only_the_lists_there_are(client, auth):
    assert client.get("/api/export/passwords", headers=auth).status_code == 404
