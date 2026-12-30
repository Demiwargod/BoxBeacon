"""
Tests for deciding whose turn it is to be updated, and stopping everything when one fails.

What uses it: pytest.
What it needs: app/update_controller.py. The machines here are pretend ones, and
so is the clock: a month goes by in a moment.
"""

import sqlite3
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.update_controller import Facts, UpdateController

LONDON = ZoneInfo("Europe/London")
SSL = {"name": "openssl", "new": "3.0.16", "now": "3.0.15", "security": True}
NANO = {"name": "nano", "new": "7.3", "now": "7.2", "security": False}
WELL = {"in": {"ok": True, "why": "All in"}, "back": {"ok": True, "why": "It restarted"}, "well": {"ok": True, "why": "All running"}}


def at(day: int, hour: int = 0, minute: int = 0, month: int = 1) -> float:
    """A moment in January 2027. Patch Tuesday is the 12th, and Bronze goes on the 20th."""
    return datetime(2027, month, day, hour, minute, tzinfo=LONDON).timestamp()


class Office:
    """A few machines that have said yes, and everybody the admins have been told by."""

    def __init__(self, **groups):
        """`groups` says who is in which: sign="bronze"."""
        self.db, self.told, self.gone = sqlite3.connect(":memory:"), [], {}
        self.settings = SimpleNamespace(values={"update_plan": {"machines": {name: {"group": group} for name, group in groups.items()}}})
        self.joined = {name: at(14) for name in groups}   # so nobody has missed a turn yet
        helpers = SimpleNamespace(allowed=lambda: set(self.joined), of=lambda d: {"joined": self.joined[d]} if d in self.joined else None)
        facts = Facts(name=lambda d: d.title(), system=lambda d: "windows" if d.endswith("pc") else "linux", first_seen=lambda d, name: None, not_answering=lambda d: self.gone.get(d, set()),
                      hosts_us=lambda d: d == "host", server=lambda d: d == "files")
        self.make = lambda: UpdateController(self.db, self.settings, helpers, facts, lambda subject, detail, link, level: self.told.append((subject, detail)))
        self.control, self.waiting = self.make(), {name: [] for name in groups}

    def plan(self, **changes):
        """Change what somebody chose."""
        self.settings.values["update_plan"].update(changes)

    def ask(self, name, now, **more):
        """A machine asks if it's its turn."""
        return self.control.asked({"device": name}, {"stage": "idle", "looked": now, "waiting": self.waiting[name], **more}, now)

    def turn(self, name, now):
        """The turn it's given, or None."""
        return self.ask(name, now).get("turn")

    def finish(self, name, turn, now, **checks):
        """It says how that went. What went in isn't waiting any more."""
        checks = {**WELL, **checks}
        if checks["in"]["ok"]:
            names = {u["name"] for u in turn["updates"]}
            self.waiting[name] = [u for u in self.waiting[name] if u["name"] not in names]
        return self.ask(name, now, stage="done", result={"turn": turn["id"], "ended": now, "code": 0, "checks": checks, "log": [{"at": now, "from": "apt", "text": "E: No space left on device", "bad": True}] if not checks["in"]["ok"] else []})


@pytest.fixture
def office():
    """A Pi in Bronze, a PC in Silver and a server in Gold, each with two updates found on the 8th."""
    made = Office(sign="bronze", deskpc="silver", files="gold")
    for name in made.waiting:
        made.waiting[name] = [SSL, NANO]
        made.ask(name, at(8, 12))
    return made


def names(turn):
    """What a turn is for."""
    return [u["name"] for u in turn["updates"]]


def test_nobody_goes_before_their_window(office):
    for moment in (at(12), at(19, 20), at(20, 18, 59)):
        assert office.turn("sign", moment) is None
    turn = office.turn("sign", at(20, 19))
    assert names(turn) == ["openssl", "nano"] and turn["until"] == at(20, 23) and turn["restart_by"] == at(21, 1)
    assert office.turn("deskpc", at(20, 19, 1)) is None, "Silver is tomorrow"


def test_one_that_turns_up_in_the_last_half_hour_goes_the_next_night(office):
    assert office.turn("sign", at(20, 22, 45)) is None and office.control.missed("sign", at(20, 22, 45))
    assert office.control.next_turn("sign", at(20, 22, 45)).start.timestamp() == at(21, 19), "and the page says so already"


def test_it_is_not_given_the_same_turn_twice(office):
    office.finish("sign", office.turn("sign", at(20, 19)), at(20, 19, 30))
    assert office.turn("sign", at(20, 19, 31)) is None
    office.waiting["sign"] = [{**NANO, "new": "7.4"}]
    assert office.turn("sign", at(20, 22)) is None, "that window is over for it"
    assert office.control.runs()[0]["status"] == "passed" and not office.told


def test_it_is_not_started_in_the_last_half_hour(office):
    assert office.turn("sign", at(20, 22, 31)) is None
    assert office.turn("sign", at(20, 22, 29))


def test_an_update_waits_seven_days_but_not_a_security_one_on_a_machine_that_repeats(office):
    late_ssl, late_nano = {**SSL, "new": "3.0.17"}, {**NANO, "new": "7.5"}
    for name in ("sign", "deskpc"):
        office.waiting[name] = [late_ssl, late_nano]
        office.ask(name, at(18, 12))
    assert names(office.turn("sign", at(20, 19))) == ["openssl"]
    assert office.turn("deskpc", at(21, 19)) is None, "a PC goes once a month, so both wait"
    office.plan(security_waits=True)
    assert office.control.ready("sign", at(20, 19)) == []


def test_a_pi_repeats_two_weeks_later_and_a_pc_does_not(office):
    for name, day in (("sign", 20), ("deskpc", 21)):
        office.finish(name, office.turn(name, at(day, 19)), at(day, 19, 30))
        office.waiting[name] = [{**NANO, "new": "7.4"}]
        office.ask(name, at(22, 12))
    again = office.turn("sign", at(3, 19, 5, month=2))
    assert again and office.control.run(again["id"])["again"], "Bronze again, on 3 February"
    office.finish("sign", again, at(3, 19, 30, month=2))
    assert office.turn("deskpc", at(4, 19, 5, month=2)) is None
    assert office.turn("deskpc", at(18, 19, 5, month=2)), "next month"


def test_a_failure_stops_everything_and_says_why(office):
    office.finish("sign", office.turn("sign", at(20, 19)), at(20, 20), **{"in": {"ok": False, "why": "2 of 2 didn't go in"}})
    subject, detail = office.told[0]
    assert subject == "All updates are paused: Sign didn't pass"
    assert "it ran out of space" in detail and "No space left on device" in detail and "on any machine" in detail
    for name, day in (("sign", 20), ("deskpc", 21), ("files", 23)):
        assert office.turn(name, at(day, 20, 30)) is None
    run = office.control.run(office.control.block["run"])
    assert run["reason"]["known"] and run["log"][0]["bad"] and run["status"] == "failed"


def fail(office, name="sign", when=None):
    """It doesn't go in."""
    when = when or at(20, 19)
    office.finish(name, office.turn(name, when), when + 1800, **{"in": {"ok": False, "why": "It didn't go in"}})


def test_clearing_the_block_lets_that_machine_go_first(office):
    fail(office)
    office.control.clear("Sam", at(21, 9))
    assert office.turn("deskpc", at(21, 19, 1)) is None, "not until Sign has passed"
    turn = office.turn("sign", at(21, 19, 2))
    assert names(turn) == ["openssl", "nano"]
    office.finish("sign", turn, at(21, 19, 40))
    assert office.turn("deskpc", at(21, 19, 41)), "and then Silver, the same evening"
    assert office.control.runs("status = 'failed'")[0]["decision"]["by"] == "Sam"


def test_if_it_fails_again_everything_stops_again(office):
    fail(office)
    office.control.clear("Sam", at(21, 9))
    fail(office, when=at(21, 19, 2))
    assert office.control.block and len([s for s, _ in office.told if s.startswith("All updates")]) == 2


def test_accepting_the_risk_carries_on_without_it(office):
    fail(office)
    with pytest.raises(ValueError, match="Say why"):
        office.control.accept("Sam", " ", at(21, 9))
    office.control.accept("Sam", "Only this one is short of space", at(21, 9))
    assert office.turn("sign", at(21, 19)) is None, "not until its next turn"
    assert office.turn("deskpc", at(21, 19))
    decision = office.control.runs("status = 'failed'")[0]["decision"]
    assert (decision["how"], decision["why"], decision["by"]) == ("accepted", "Only this one is short of space", "Sam")
    assert office.turn("sign", at(3, 19, 1, month=2)), "it tries again two weeks later"


def test_nothing_to_decide(office):
    for decide in (lambda: office.control.clear("Sam"), lambda: office.control.accept("Sam", "because")):
        with pytest.raises(ValueError, match="Nothing is stopping"):
            decide()


def test_a_group_that_misses_its_turn_goes_the_next_night(office):
    fail(office)
    assert office.turn("deskpc", at(21, 20)) is None
    office.control.accept("Sam", "One bad card", at(22, 9))
    assert office.turn("deskpc", at(22, 18)) is None, "still working hours"
    assert office.turn("deskpc", at(22, 19, 5)), "Friday evening, a day late"


def test_a_machine_that_was_off_has_not_failed(office):
    office.control.tick(at(21, 9))
    assert not office.control.block and not office.told
    assert office.turn("sign", at(21, 12)) is None
    assert office.turn("sign", at(21, 19, 1)), "it goes the next night it's on"


def test_a_machine_that_goes_quiet_half_way_stops_everything_until_it_is_back(office):
    turn = office.turn("sign", at(20, 19))
    office.control.tick(at(20, 19, 30))
    assert not office.control.block
    office.control.tick(at(20, 19, 50))
    assert "hasn't been heard from" in office.told[0][1]
    office.finish("sign", turn, at(20, 20, 30))
    assert not office.control.block and office.told[-1] == ("Updates carry on", "Sign is back, and passed its checks.")


def test_what_cannot_be_seen_from_inside_is_looked_at_from_outside(office):
    office.gone["sign"] = {"Web page on port 80"}   # it was like that before, so it isn't the update's doing
    office.finish("sign", office.turn("sign", at(20, 19)), at(20, 19, 20))
    office.gone["sign"].add("Printing on port 631")
    office.control.tick(at(20, 19, 25))
    assert not office.control.block, "it's given ten minutes"
    office.control.tick(at(20, 19, 31))
    assert "can't be reached any more" in office.told[0][1]
    assert "Printing on port 631" in office.told[0][1] and "Web page" not in office.told[0][1]


def test_it_is_looked_at_again_after_an_hour_and_the_next_working_morning(office):
    turn = office.turn("sign", at(20, 19))
    office.finish("sign", turn, at(20, 19, 20))
    assert "look" not in office.ask("sign", at(20, 20))
    for moment in (at(20, 20, 21), at(21, 9, 1)):
        assert office.ask("sign", moment)["look"] == turn["id"]
        assert office.ask("sign", moment + 5, stage="done", result={"turn": turn["id"] + "+", "checks": {"well": {"ok": True}}})["got"] == turn["id"] + "+"
        assert "look" not in office.ask("sign", moment + 60)
    office.finish("deskpc", office.turn("deskpc", at(21, 19)), at(21, 19, 20))
    office.ask("deskpc", at(22, 9, 2), stage="done", result={"turn": office.control.runs()[0]["id"] + "+", "checks": {"well": {"ok": False, "why": "A service that was running isn't now: cups"}}})
    assert "something stopped working" in office.told[0][1] and "cups" in office.told[0][1]


def test_pausing_and_holding(office):
    office.plan(paused={"by": "Sam", "at": 0})
    assert office.turn("sign", at(20, 19)) is None
    office.plan(paused=None, held={"nano": {"by": "Sam", "at": 0, "why": "Breaks the sign"}})
    assert names(office.turn("sign", at(20, 19, 1))) == ["openssl"]


def test_sending_one_early_goes_tonight_bronze_first(office):
    office.plan(early={"openssl": {"by": "Sam", "at": at(15, 9)}})
    tonight = at(15, 19, 5)
    office.ask("sign", at(15, 18))
    assert office.turn("deskpc", tonight) is None, "Bronze first"
    turn = office.turn("sign", tonight)
    assert names(turn) == ["openssl"], "and nothing else comes with it"
    office.finish("sign", turn, tonight + 600)
    assert names(office.turn("deskpc", tonight + 700)) == ["openssl"]
    assert office.turn("sign", at(20, 19)), "its own turn still comes"


def test_changing_the_times_does_not_set_anything_off(office):
    """Moving a group to a day that has gone by this month isn't the same as missing it."""
    office.plan(groups={**office.control.plan["groups"], "bronze": {"week": 2, "day": 0, "from": "19:00", "until": "23:00"}}, since=at(14, 11))
    assert office.turn("sign", at(14, 19, 5)) is None and office.turn("sign", at(20, 19)) is None
    assert office.control.next_turn("sign", at(14, 12)).start.timestamp() == at(25, 19), "two weeks after the 11th"


def test_a_platinum_machine_goes_by_itself():
    office = Office(host="platinum", nas="platinum")
    for name in ("host", "nas"):
        office.waiting[name] = [SSL]
        office.ask(name, at(8))
    assert office.control.machines() == ["nas", "host"], "the one Box Beacon is on goes last"
    turn = office.turn("nas", at(24, 6))
    assert office.turn("host", at(24, 6, 1)) is None
    office.finish("nas", turn, at(24, 6, 30))
    assert office.turn("host", at(24, 6, 31))


def test_a_machine_nobody_has_put_in_a_group():
    office = Office(host="", files="", sign="")
    assert {name: office.control.machine(name)["group"] for name in ("host", "files", "sign")} == {"host": "platinum", "files": "gold", "sign": "silver"}


def test_when_each_update_goes_in(office):
    office.waiting["sign"] = [SSL, NANO, {**NANO, "name": "vim"}]
    office.ask("sign", at(18, 12))
    found = office.control.waiting("sign")
    seen = dict(zip((u["name"] for u in found), office.control.goes_in("sign", found, at(18, 13))))
    assert seen["openssl"].start.timestamp() == seen["nano"].start.timestamp() == at(20, 19)
    assert (seen["vim"].start.timestamp(), seen["vim"].again) == (at(3, 19, month=2), True)
    office.plan(held={"nano": {"by": "Sam", "at": 0, "why": ""}})
    assert office.control.goes_in("sign", found, at(18, 13))[1] is None


def test_people_are_reminded_while_it_is_stopped(office):
    fail(office)
    for moment in (at(20, 23), at(21, 7), at(21, 8, 1), at(21, 8, 2), at(21, 18, 5), at(21, 18, 6), at(22, 8, 1)):
        office.control.tick(moment)
    assert [subject for subject, _ in office.told[1:]] == ["Updates are still paused", "Silver should go in an hour", "Updates are still paused"]


def test_it_remembers_after_a_restart(office):
    fail(office)
    again = office.make()
    assert again.block["device"] == "sign" and [u["name"] for u in again.waiting("deskpc")] == ["openssl", "nano"]


@pytest.mark.parametrize("junk", [{}, {"waiting": "x"}, {"waiting": [1, None, {"name": "x"}]}, {"stage": [], "looked": "soon"}, {"result": {"turn": None}}, {"result": {"turn": "nobody's", "checks": 5}}, {"zone": "../../etc"}, {"waiting": [{"name": "a" * 9999, "new": 5}]}])
def test_nonsense_from_a_machine_is_survived(office, junk):
    office.control.asked({"device": "sign"}, junk, at(20, 19))
    office.control.tick(at(20, 19, 1))


def test_a_result_from_another_machine_is_not_believed(office):
    turn = office.turn("sign", at(20, 19))
    office.ask("deskpc", at(20, 19, 5), stage="done", result={"turn": turn["id"], "checks": {"in": {"ok": False}}})
    assert not office.control.block and office.control.run(turn["id"])["status"] == "going"


def test_taking_a_machine_back_while_it_is_the_reason(office):
    fail(office)
    del office.joined["sign"]
    office.control.forget("sign")
    assert not office.control.block and office.turn("deskpc", at(21, 19))


def test_the_time_zone_is_worked_out_from_the_machines(office):
    office.ask("sign", at(18), zone="Europe/Madrid")
    assert office.control.plan["places"]["main"]["zone"] == "Europe/Madrid"
