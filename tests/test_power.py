"""
Tests for noticing a power cut and telling its story (app/power.py).

Run with: pytest tests/test_power.py
"""

import sqlite3

from app.power import PowerCuts, Seen, news

NOW, HOUR = 1_800_000_000.0, 3600
OFFICE = {"gate": "firewall", "core": "switch", "nas": "storage", "ap": "wifi", "pc1": "computer", "pc2": "computer", "pc3": "computer", "cam": "camera", "printer": "printer"}


class Office:
    """A pretend office with a clock."""

    def __init__(self, db=None, since=NOW - 100 * HOUR):
        """Everything has been on for days. Printers and cameras don't say how long."""
        self.cuts, self.now = PowerCuts(db or sqlite3.connect(":memory:")), NOW
        self.boot = {one: since for one in OFFICE if one not in ("cam", "printer")}
        self.off, self.told = set(), []

    def look(self, minutes=1, battery=None):
        """Let some time pass, looking every minute."""
        for _ in range(minutes):
            self.now += 60
            behind = {"ap": "core", "cam": "core"}
            seen = [Seen(one, one.upper(), kind, one not in self.off, None if one in self.off else self.boot.get(one), behind.get(one, "")) for one, kind in OFFICE.items()]
            self.told += self.cuts.look(seen, self.now, battery)

    def power(self, on, *which):
        """Switch some things off, or on again."""
        for one in which or OFFICE:
            if on and one in self.off and one in self.boot:
                self.boot[one] = self.now + 20
            (self.off.discard if on else self.off.add)(one)


def names(cut, which):
    """The names in one of its lists."""
    return [d["name"] for d in cut[which]]


def test_a_power_cut_that_box_beacon_stayed_on_through():
    office = Office()
    office.look(5)
    office.power(False, "gate", "core", "ap", "nas", "cam", "printer", "pc1")
    office.look(12)
    office.power(True, "gate", "core", "ap", "nas", "cam", "pc1")
    office.look(9)
    assert office.told == [], "it waits for things to settle"
    office.look(4)
    (cut,) = office.told
    assert names(cut, "gone") == ["PRINTER"] and "NAS" in names(cut, "returned") and names(cut, "stayed") == ["PC2", "PC3"]
    assert abs(cut["went"] - (NOW + 5 * 60)) < 120 and abs(cut["back"] - (NOW + 17 * 60)) < 120
    # The printer comes back later that day, and the page notices.
    office.power(True, "printer")
    office.look(3)
    assert names(office.cuts.view()[0], "gone") == [] and len(office.cuts.view()) == 1 and len(office.told) == 1


def test_when_box_beacon_went_off_too():
    db = sqlite3.connect(":memory:")
    office = Office(db)
    office.look(5)
    went = office.now
    back = went + 1800
    after = Office(db)
    after.now = back + 120
    after.boot = {one: back + 10 for one in office.boot} | {"pc2": NOW - 100 * HOUR}
    after.off = {"nas"}
    after.boot.pop("nas")
    after.cuts.awake(back, after.now)
    after.look(12)
    (cut,) = after.told
    assert abs(cut["went"] - went) <= 60 and abs(cut["back"] - back) <= 60 and names(cut, "gone") == ["NAS"] and names(cut, "stayed") == ["PC2"]


def test_stopping_box_beacon_for_an_update_is_not_a_power_cut():
    db = sqlite3.connect(":memory:")
    office = Office(db)
    office.look(3)
    office.cuts.asleep(office.now)
    again = PowerCuts(db)
    again.awake(office.now + 100, office.now + 900)
    assert again.restarts == {}
    # Nor is Box Beacon crashing while its machine stayed on.
    office.cuts._note(office.now)
    crashed = PowerCuts(db)
    crashed.awake(NOW - 100 * HOUR, office.now + 900)
    assert crashed.restarts == {}


def test_pcs_updating_at_night_are_not_a_power_cut():
    office = Office()
    office.look(3)
    office.power(False, "pc1", "pc2", "pc3")
    office.look(4)
    office.power(True, "pc1", "pc2", "pc3")
    office.look(30)
    assert office.cuts.view() == []


def test_a_switch_restarting_takes_what_it_powers_with_it_and_that_is_all():
    office = Office()
    office.look(3)
    office.power(False, "core", "ap", "cam")
    office.look(3)
    office.power(True, "core", "ap", "cam")
    office.look(30)
    assert office.cuts.view() == []


def test_a_battery_backup_is_believed_at_once():
    office = Office()
    office.look(5, battery=False)
    office.power(False, "printer", "pc1")
    office.look(7, battery=True)
    office.look(9, battery=False)
    assert office.told == []
    office.look(3, battery=False)
    (cut,) = office.told
    assert cut["seconds"] == 7 * 60 and names(cut, "gone") == ["PC1", "PRINTER"] and "CORE" in names(cut, "stayed")


def test_what_people_are_told():
    cut = {"went": NOW, "back": NOW + 1740, "returned": [{"name": "Gateway"}], "gone": [{"name": "Main NAS"}], "stayed": [{"name": "Laptop"}]}
    story = news(cut, "https://bb.example")
    assert story.title.startswith("Power cut, ") and "1 thing hasn't come back: Main NAS." in story.detail and story.level == "warn" and story.link.endswith("#reports/power")
    story = news({**cut, "gone": [], "stayed": []}, "")
    assert "Everything that went off has come back." in story.detail and story.level == "news" and story.link == ""


def test_old_ones_are_forgotten():
    office = Office()
    office.look(5, battery=False)
    office.look(5, battery=True)
    office.look(2, battery=False)
    assert len(office.cuts.view()) == 1
    office.cuts.prune(30, office.now + 40 * 86400)
    assert office.cuts.view() == []
