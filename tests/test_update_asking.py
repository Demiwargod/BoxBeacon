"""
Tests for asking the person at a machine before its updates start, and for what putting it off does
(app/update_asking.py, and the part of app/update_controller.py that uses it).

What uses it: pytest.
What it needs: the pretend office from tests/test_update_controller.py. The PC there is in Silver, whose
turn is Thursday 21 January 2027 at 19:00. Working hours are Monday to Friday, 08:00 to 18:00.
"""

import pytest

from tests.test_update_controller import NANO, SSL, Office, at


@pytest.fixture
def pc():
    """An office with one PC that has two updates waiting."""
    made = Office(deskpc="silver")
    made.waiting["deskpc"] = [SSL, NANO]
    made.ask("deskpc", at(8, 12))
    return made


def ask(office, now, there=True, said=None):
    """The PC asks, and says whether somebody's signed in and what they pressed."""
    return office.ask("deskpc", now, person={"there": there, **({"said": said} if said else {})})


def pressed(question, answer):
    """What the helper sends once a button has been pressed."""
    return {"id": question["ask"]["id"], "answer": answer}


def meanwhile(office, start, minutes, **more):
    """Everything it's told from then on, asking every five minutes. (A real one asks every minute.)"""
    return [ask(office, start + 60 * n, **more) for n in range(0, minutes, 5)]


def test_nobody_signed_in_means_nobody_to_ask(pc):
    assert "turn" not in ask(pc, at(21, 18, 59), there=False)
    assert ask(pc, at(21, 19), there=False)["turn"]["updates"]


def test_somebody_there_is_asked_and_it_starts_by_itself_after_15_minutes(pc):
    first = ask(pc, at(21, 19))
    assert first["ask"]["kind"] == "now" and first["ask"]["by"] == at(21, 19, 15) and first["ask"]["left"] == 3 and first["ask"]["count"] == 2
    told = meanwhile(pc, at(21, 19, 1), 14)
    assert {t["ask"]["id"] for t in told} == {first["ask"]["id"]}, "it's the same question, so it's shown once"
    assert "turn" in ask(pc, at(21, 19, 15))


def test_start_now_starts_it(pc):
    question = ask(pc, at(21, 19))
    assert ask(pc, at(21, 19, 2), said=pressed(question, "start"))["turn"]["updates"]


def test_not_for_8_hours_means_8_hours(pc):
    question = ask(pc, at(21, 19))
    assert set(ask(pc, at(21, 19, 1), said=pressed(question, "later"))) == {"ask_again"}
    quiet = meanwhile(pc, at(21, 19, 2), 235)
    assert all("ask" not in q and "turn" not in q for q in quiet), "not even when nobody's there any more"
    assert "turn" not in ask(pc, at(21, 22, 40), there=False)
    again = ask(pc, at(22, 8, 41))           # Friday morning, in working hours
    assert again["ask"]["kind"] == "waiting" and again["ask"]["used"] == 1 and again["ask"]["left"] == 2 and again["ask"]["by"] == at(22, 19)


def test_an_old_answer_does_not_count_twice(pc):
    question = ask(pc, at(21, 19))
    said = pressed(question, "later")
    ask(pc, at(21, 19, 1), said=said)
    ask(pc, at(21, 19, 2), said=said)
    assert pc.control.asking["deskpc"]["used"] == 1
    for nonsense in ({"id": "something-else", "answer": "start"}, {"id": question["ask"]["id"], "answer": "format c:"}, {"answer": "start"}, "start", ["start"]):
        assert "turn" not in ask(pc, at(21, 19, 3), said=nonsense), nonsense


def test_in_working_hours_it_only_asks_and_that_evening_it_goes(pc):
    ask(pc, at(22, 8, 41))                   # it was off on Thursday night
    day = meanwhile(pc, at(22, 8, 42), 550)
    assert not any("turn" in d for d in day) and len({d["ask"]["id"] for d in day if "ask" in d}) == 2, "asked once, and again 8 hours later"
    assert "turn" in ask(pc, at(22, 19), there=False)


def test_put_off_three_times_it_has_to_happen_when_working_hours_are_over(pc):
    now = at(21, 19)
    for used in range(3):
        question = ask(pc, now)
        assert question["ask"]["left"] == 3 - used
        ask(pc, now + 60, said=pressed(question, "later"))
        now = [at(22, 8, 41), at(22, 16, 45), None][used]
    must = ask(pc, at(25, 8, 50))            # Monday
    assert must["ask"]["kind"] == "must" and must["ask"]["left"] == 0 and must["ask"]["by"] == at(25, 18)
    refused = ask(pc, at(25, 8, 51), said=pressed(must, "later"))
    assert refused["ask"]["kind"] == "must", "no more putting it off"
    told = [m["ask"]["id"] for m in meanwhile(pc, at(25, 8, 52), 548)]
    assert len(set(told)) == 3, "when it's found out, an hour before, and ten minutes before"
    last = ask(pc, at(25, 18, 1))            # it's still in use, so ten more minutes
    assert last["ask"]["by"] == at(25, 18, 11)
    meanwhile(pc, at(25, 18, 2), 9)
    turn = ask(pc, at(25, 18, 11))["turn"]
    assert turn["updates"] and turn["until"] == at(25, 22, 11)


def test_with_no_delays_allowed_it_still_warns(pc):
    pc.plan(delay={"hours": 8, "times": 0, "always_off": "ask"})
    first = ask(pc, at(21, 19))
    assert first["ask"]["kind"] == "must" and first["ask"]["by"] == at(21, 19, 10)
    meanwhile(pc, at(21, 19, 1), 9)
    assert "turn" in ask(pc, at(21, 19, 10))


def test_one_that_is_always_off_is_told_to_the_admins_once(pc):
    for day in (22, 25, 26, 27, 28):
        meanwhile(pc, at(day, 9), 30)
        meanwhile(pc, at(day, 16), 30)
    assert [t[0] for t in pc.told] == ["Deskpc keeps missing its updates"]


def test_or_restarts_in_working_hours_with_an_hours_warning_if_the_admins_say_so(pc):
    pc.plan(delay={"hours": 8, "times": 1, "always_off": "restart"})
    ask(pc, at(22, 9), said=None)
    ask(pc, at(22, 9, 1), said=pressed({"ask": {"id": pc.control.asking["deskpc"]["id"]}}, "later"))
    assert ask(pc, at(25, 8, 30))["ask"]["by"] == at(25, 18), "not yet: it's only been three days"
    must = ask(pc, at(26, 9))
    assert must["ask"]["kind"] == "must" and must["ask"]["by"] == at(26, 10)
    assert not any("turn" in m for m in meanwhile(pc, at(26, 9, 1), 59))
    assert "turn" in ask(pc, at(26, 10))


def test_a_pc_that_was_put_off_does_not_hold_up_the_next_group():
    office = Office(deskpc="silver", files="gold")
    for name in office.waiting:
        office.waiting[name] = [SSL]
        office.ask(name, at(8, 12))
    question = ask(office, at(21, 19))
    ask(office, at(21, 19, 1), said=pressed(question, "later"))
    assert office.turn("files", at(23, 20))["updates"]


def test_while_everything_is_stopped_nobody_is_asked(pc):
    pc.plan(paused={"by": "Sam", "at": 1})
    assert set(ask(pc, at(21, 19))) == {"ask_again"}


def test_a_pi_never_asks(pc):
    assert pc.turn("deskpc", at(21, 19)), "a helper that can't show a question doesn't say who's there"
