"""
Tests for when each machine may be updated: weeks, repeats, working hours and waits.

What uses it: pytest.
What it needs: app/update_plan.py. Every date here is worked out, never "today".
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app import update_plan as plan

LONDON, MADRID = ZoneInfo("Europe/London"), ZoneInfo("Europe/Madrid")
TEN_YEARS = [(year, month) for year in range(2027, 2037) for month in range(1, 13)]
PLAN = {"groups": plan.START_GROUPS, "wait_days": 7}


def with_group(name, **changes):
    """The plan it starts with, and one group changed."""
    return {**PLAN, "groups": {**plan.START_GROUPS, name: {**plan.START_GROUPS[name], **changes}}}


def test_patch_tuesday_is_the_second_tuesday_and_always_in_the_second_week():
    for year, month in TEN_YEARS:
        day = plan.patch_tuesday(year, month)
        assert (day.weekday(), day.month) == (1, month) and 8 <= day.day <= 14
        assert plan.turn_day(year, month, {"week": 2, "day": 1}) == day


def test_the_groups_are_the_same_days_apart_and_in_the_right_order_every_month():
    """Counting Wednesdays would break this: the third Thursday is before the third Wednesday in 18 of these months."""
    for year, month in TEN_YEARS:
        days = [plan.turn_day(year, month, plan.START_GROUPS[name]) for name in plan.GROUPS]
        assert [(day - plan.patch_tuesday(year, month)).days for day in days] == [8, 9, 11, 12] == [plan.days_after_patch_tuesday(plan.START_GROUPS[n]) for n in plan.GROUPS]


def take(some, count):
    """The first few."""
    return [thing for thing, _ in zip(some, range(count))]


def test_once_a_month_and_the_repeat_two_weeks_later():
    bronze, start = plan.START_GROUPS["bronze"], date(2027, 1, 14)
    assert [d.isoformat() for d, _ in take(plan.turn_days(bronze, False, start), 3)] == ["2027-01-20", "2027-02-17", "2027-03-17"]
    twice = take(plan.turn_days(bronze, True, start), 8)
    assert [d.isoformat()[5:] for d, _ in twice] == ["01-20", "02-03", "02-17", "03-03", "03-17", "03-31", "04-14", "04-21"]
    assert [again for _, again in twice] == [False, True, False, True, False, True, True, False]  # March has five weeks


def test_a_machine_that_repeats_never_waits_longer_than_two_weeks():
    days = [d for d, _ in take(plan.turn_days(plan.START_GROUPS["gold"], True, date(2027, 1, 1)), 250)]
    assert {(b - a).days for a, b in zip(days, days[1:])} == {7, 14}, "and the third go in a long month is a week before the next month's"


@pytest.mark.parametrize("repeats,wait,security_waits", [(True, 7, False), (True, 7, True), (True, 3, True), (False, 7, False), (False, 0, True)])
def test_how_old_a_security_fix_can_be_is_what_the_screen_says(repeats, wait, security_waits):
    """Tried with one coming out on every day of three years."""
    group, worst = plan.START_GROUPS["bronze"], 0
    turns = [d for d, _ in take(plan.turn_days(group, repeats, date(2027, 1, 1)), 110)]
    for n in range(1100):
        out = datetime(2027, 1, 1, tzinfo=LONDON) + timedelta(n)
        ready = plan.ready_on(out, True, repeats, wait, security_waits)
        worst = max(worst, (next(t for t in turns if t >= ready.date()) - out.date()).days)
    assert worst == plan.oldest(group, repeats, wait, security_waits)
    assert (worst <= plan.AT_MOST) == (repeats and not security_waits)


def test_nothing_starts_in_working_hours():
    place = {**plan.START_PLACE, "shut": "20:00"}
    window = plan.first_window(plan.START_GROUPS["bronze"], place, False, datetime(2027, 1, 14, tzinfo=LONDON))
    assert (window.start.hour, window.end.hour) == (20, 23)
    open_all_night = {**plan.START_PLACE, "open": "00:00", "shut": "23:59", "days": list(range(7))}
    assert plan.first_window(plan.START_GROUPS["bronze"], open_all_night, True, datetime(2027, 1, 14, tzinfo=LONDON)) is None
    assert plan.next_night(plan.START_GROUPS["bronze"], open_all_night, datetime(2027, 1, 14, tzinfo=LONDON)) is None
    middle = plan.outside(place, datetime(2027, 1, 20, 7, tzinfo=LONDON), datetime(2027, 1, 20, 21, tzinfo=LONDON))
    assert [(a.hour, b.hour) for a, b in middle] == [(7, 8), (20, 21)]


def test_a_place_that_is_open_past_midnight():
    bar = {**plan.START_PLACE, "days": [4, 5], "open": "17:00", "shut": "02:00"}
    saturday_night = plan.outside(bar, datetime(2027, 1, 23, 16, tzinfo=LONDON), datetime(2027, 1, 24, 6, tzinfo=LONDON))
    assert [(a.day, a.hour, b.day, b.hour) for a, b in saturday_night] == [(23, 16, 23, 17), (24, 2, 24, 6)]


def test_seven_in_the_evening_is_seven_in_the_evening_in_madrid_too():
    now = datetime(2027, 1, 14, tzinfo=LONDON)
    leeds = plan.first_window(plan.START_GROUPS["silver"], plan.START_PLACE, False, now)
    madrid = plan.first_window(plan.START_GROUPS["silver"], {**plan.START_PLACE, "zone": "Europe/Madrid", "shut": "19:00"}, False, now)
    assert leeds.start.hour == madrid.start.hour == 19 and leeds.start - madrid.start == timedelta(hours=1)


def test_the_clocks_changing_does_not_move_a_window():
    summer = plan.first_window(plan.START_GROUPS["bronze"], plan.START_PLACE, False, datetime(2027, 6, 1, tzinfo=LONDON))
    assert (summer.start.hour, summer.start.utcoffset()) == (19, timedelta(hours=1))


def test_a_window_past_midnight_is_still_on_after_midnight():
    group = {"week": 3, "day": 2, "from": "22:00", "until": "02:00"}
    window = plan.first_window(group, plan.START_PLACE, False, datetime(2027, 1, 21, 1, tzinfo=LONDON))
    assert (window.start, window.end) == (datetime(2027, 1, 20, 22, tzinfo=LONDON), datetime(2027, 1, 21, 2, tzinfo=LONDON))
    assert plan.first_window(group, plan.START_PLACE, False, datetime(2027, 1, 21, 2, tzinfo=LONDON)).start.month == 2


def test_a_group_that_missed_its_turn_goes_the_next_night():
    silver = plan.START_GROUPS["silver"]
    decided = datetime(2027, 1, 22, 9, 12, tzinfo=LONDON)
    assert plan.next_night(silver, plan.START_PLACE, decided).start == datetime(2027, 1, 22, 19, tzinfo=LONDON)
    too_late = datetime(2027, 1, 22, 22, 40, tzinfo=LONDON)
    assert plan.next_night(silver, plan.START_PLACE, too_late).start.day == 23
    in_time = datetime(2027, 1, 22, 20, tzinfo=LONDON)
    assert plan.next_night(silver, plan.START_PLACE, in_time).start.day == 22


def test_what_the_screen_says_about_a_window():
    says = {name: plan.verdict(PLAN, name) for name in plan.GROUPS}
    assert {s["level"] for s in says.values()} == {"ok"} and says["bronze"]["text"] == "8 days after Patch Tuesday, every month"
    first_week = plan.verdict(with_group("bronze", week=1), "bronze")
    assert first_week["level"] == "warn" and "before Patch Tuesday" in first_week["text"] and "22 to 29 days old" in first_week["text"]
    assert "Only 1 day after" in plan.verdict(with_group("bronze", week=2), "bronze")["text"]
    assert plan.verdict(with_group("platinum", week=4), "platinum")["text"].startswith("19 days after")
    assert plan.verdict(with_group("bronze", week=4), "silver") == {"level": "bad", "text": "Bronze has to finish first. Pick a later day or time."}
    assert plan.verdict(with_group("silver", day=2, **{"from": "22:00"}), "silver")["level"] == "bad", "the same night, before Bronze ends"
    assert plan.verdict(with_group("silver", day=2, **{"from": "23:00", "until": "03:00"}), "silver")["level"] == "ok"


def test_which_windows_a_places_hours_overlap():
    assert plan.overlaps(PLAN, plan.START_PLACE) == []
    assert plan.overlaps(PLAN, {**plan.START_PLACE, "shut": "19:30"}) == ["Bronze", "Silver"]
    assert plan.overlaps(PLAN, {**plan.START_PLACE, "days": list(range(7))}) == ["Platinum"]


def test_the_calendar_has_every_day_once_and_the_repeats():
    march = plan.calendar(2027, 3, PLAN, {"bronze"})
    assert [week["name"] for week in march] == ["First week", "Second week", "Third week", "Fourth week", "Fifth week", "April, first week"]
    days = [day["date"] for week in march for day in week["days"]]
    assert days[0] == "2027-03-01" and days == [(date(2027, 3, 1) + timedelta(n)).isoformat() for n in range(42)]
    marks = {day["date"][5:]: [("+" if t["again"] else "") + t["group"] for t in day["turns"]] for week in march for day in week["days"] if day["turns"]}
    assert marks == {"03-03": ["+bronze"], "03-17": ["bronze"], "03-18": ["silver"], "03-20": ["gold"], "03-21": ["platinum"], "03-31": ["+bronze"]}
    assert [day["note"] for day in march[1]["days"]] == ["", "patch", "wait", "wait", "wait", "wait", "wait"]
    assert len(plan.calendar(2027, 1, PLAN, set())) == 5, "January 2027 has four weeks, and then February's first"


@pytest.mark.parametrize("bad", ["", "Mars/Base", "../etc/passwd", "europe/london"])
def test_a_time_zone_that_is_not_one(bad):
    with pytest.raises(ValueError):
        plan.zone(bad)
