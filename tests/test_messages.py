"""
Tests for alerts on phones, in Teams and Slack, and sent to other programs (app/messages.py, app/outbox.py),
and for telling the backup when nobody responds.

Run with: pytest tests/test_messages.py
"""

import asyncio
import json
import sqlite3

import httpx
import pytest

from app.issues import Alert, Issues, Problem
from app.messages import Channels, made_up_topic, phone_link, send, slack_message, teams_message
from app.outbox import NotSent, Outbox

NOW = 1_800_000_000.0
PHONE = {"id": "a-1", "kind": "phone", "name": "Sam's phone", "gets": "all", "on": True, "server": "https://ntfy.sh", "topic": "boxbeacon-abcdefgh", "token": ""}
TEAMS = {"id": "a-2", "kind": "teams", "name": "Office Teams", "gets": "critical", "on": True, "url": "https://prod-01.uksouth.logic.azure.com/workflows/secret"}
SLACK = {"id": "a-3", "kind": "slack", "name": "Slack", "gets": "down", "on": True, "url": "https://hooks.slack.com/services/T0/B0/secret"}
HOOK = {"id": "a-4", "kind": "webhook", "name": "Node-RED", "gets": "backup", "on": True, "url": "http://192.168.1.101:1880/alerts"}


def alert(name="Core switch", level="down", kind="new", number=7, passed_on=0):
    """One alert that's due."""
    return Alert(kind, {"id": number, "device_id": f"d:{name}", "device_name": name, "area": "network", "check_name": "Ping", "detail": "No answer", "level": level,
                        "opened": NOW - 120, "closed": NOW, "passed_on": passed_on})


def nobody(_):
    """Nothing is behind anything."""
    return ""


class Post:
    """Collects what would have been sent, or refuses it."""

    def __init__(self, channels):
        self.sent, self.refuse = [], set()
        self.channels = Channels(sqlite3.connect(":memory:"), lambda: channels, self.send)

    async def send(self, channel, name, subject, body, html):
        """Stands in for app.messages.send."""
        if channel["id"] in self.refuse:
            raise NotSent("Slack is having trouble.")
        self.sent.append((channel["id"], subject, json.loads(body)))

    def go(self, now=NOW):
        """One look at the queues."""
        return asyncio.run(self.channels.send_due(now))


# ------------------------------------------------------------------ who gets what, and how it looks
def test_each_channel_gets_what_it_asked_for():
    post = Post([PHONE, TEAMS, SLACK, HOOK])
    post.channels.alert([alert("AP", "warn"), alert("NAS", "crit"), alert("Switch", "down")], nobody, "https://bb.example", NOW)
    assert post.go() == 3
    assert [(channel, subject) for channel, subject, _ in post.sent] == [("a-1", "Down: Switch and 2 more"), ("a-2", "Down: Switch and 1 more"), ("a-3", "Down: Switch")]
    # Recoveries arrive on their own, and quietly.
    post.channels.alert([alert("Switch", "down", "back")], nobody, "", NOW)
    post.go()
    assert post.sent[-3][2]["priority"] == 2 and post.sent[-3][2]["title"] == "Back: Switch" and post.sent[-1][1] == "Back: Switch"


def test_a_phone_message_says_enough_to_act_on():
    post = Post([PHONE])
    post.channels.alert([alert()], nobody, "https://bb.example", NOW)
    post.go()
    message = post.sent[0][2]
    assert message["topic"] == PHONE["topic"] and message["title"] == "Down: Core switch" and message["priority"] == 4 and message["click"] == "https://bb.example/#issues/7"
    assert message["message"].startswith("Not answering since") and "https" not in message["message"]
    post.channels.alert([alert("Lots", "warn", number=n) for n in range(300)], nobody, "", NOW)
    post.go()
    assert len(post.sent[1][2]["message"].encode()) < 4096 and post.sent[1][2]["message"].endswith("…") and "click" not in post.sent[1][2]


def test_a_devices_name_cant_put_a_link_or_a_mention_in_a_message():
    nasty = alert("[Free](https://evil.example) <!channel> *x*")
    post = Post([TEAMS, SLACK])
    post.channels.alert([nasty], nobody, "", NOW)
    post.go()
    card, slack = post.sent[0][2]["attachments"][0], post.sent[1][2]
    assert card["contentType"] == "application/vnd.microsoft.card.adaptive" and all(block["type"] == "RichTextBlock" for block in card["content"]["body"]), "text runs are never read as links"
    assert "<!channel>" not in slack["text"] and "&lt;!channel&gt;" in slack["text"]
    assert {block["text"]["type"] for block in slack["blocks"]} == {"plain_text"}


def test_buttons_only_when_there_is_somewhere_to_go():
    from app.mailer import tell
    _, stories = tell([alert()], nobody, "https://bb.example", NOW)
    assert teams_message(TEAMS, "", stories)["attachments"][0]["content"]["body"][-1]["actions"][0]["url"] == "https://bb.example/#issues/7"
    assert slack_message(SLACK, "", stories)["blocks"][1]["accessory"]["url"] == "https://bb.example/#issues/7"
    _, stories = tell([alert()], nobody, "", NOW)
    assert "ActionSet" not in json.dumps(teams_message(TEAMS, "", stories)) and "accessory" not in json.dumps(slack_message(SLACK, "", stories))


def test_what_another_program_is_sent():
    post = Post([{**HOOK, "gets": "all"}])
    post.channels.alert([alert("NAS", "crit")], nobody, "", NOW)
    post.go()
    body = post.sent[0][2]
    assert body["from"] == "Box Beacon" and body["alerts"][0] == {"title": "Critical: NAS", "text": body["alerts"][0]["text"], "level": "crit", "link": "", "device": "NAS",
                                                                 "device_id": "d:NAS", "check": "Ping", "issue": 7}


# ------------------------------------------------------------------ the queues
def test_one_that_is_stuck_does_not_hold_up_the_others():
    post = Post([SLACK, PHONE])
    post.refuse.add("a-3")
    post.channels.alert([alert()], nobody, "", NOW)
    assert post.go() == 1 and post.sent[0][0] == "a-1"
    shown = {row["id"]: row["status"] for row in post.channels.view()}
    assert shown["a-3"]["waiting"] == 1 and "trouble" in shown["a-3"]["problem"] and shown["a-1"]["last"]["subject"] == "Down: Core switch"
    assert post.go(NOW + 30) == 0, "not tried again straight away"
    post.refuse.clear()
    assert post.go(NOW + 61) == 1 and post.sent[-1][0] == "a-3"


def test_switched_off_means_quiet():
    post = Post([{**PHONE, "on": False}])
    post.channels.alert([alert()], nobody, "", NOW)
    assert post.go() == 0 and post.channels.view()[0]["status"]["waiting"] == 0


def test_a_table_from_an_older_version_still_works():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, made REAL, address TEXT, subject TEXT, body TEXT, html TEXT, tries INTEGER, next_try REAL, sent REAL, problem TEXT)")
    db.execute("INSERT INTO outbox (made, address, subject, body, html, tries, next_try, problem) VALUES (?, 'ops@x.co', 'Down: NAS', '', '', 0, ?, '')", (NOW, NOW))
    went = []

    async def sender(conf, address, *rest):
        went.append(address)

    assert asyncio.run(Outbox(db, lambda: {"enabled": True}, sender).send_due(NOW)) == 1 and went == ["ops@x.co"]


@pytest.mark.parametrize("code, words, again", [(429, "too many", True), (503, "trouble", True), (404, "refused", False), (302, "refused", False)])
def test_what_a_refusal_means(code, words, again):
    async def go():
        """Post to a pretend service that gives this answer."""
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(code, headers={"location": "http://10.0.0.1"}))) as http:
            await send(TEAMS, "", "", "{}", "", http)

    with pytest.raises(NotSent) as why:
        asyncio.run(go())
    assert words in str(why.value) and why.value.worth_retrying is again and "secret" not in str(why.value)


def test_an_access_token_goes_with_it():
    seen = []

    async def go():
        """Send to a pretend ntfy server that wants a token."""
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: seen.append(request) or httpx.Response(200))) as http:
            await send({**PHONE, "token": "tk_abcdefgh"}, "", "", '{"topic": "x"}', "", http)

    asyncio.run(go())
    assert seen[0].headers["authorization"] == "Bearer tk_abcdefgh" and str(seen[0].url) == "https://ntfy.sh/"


# ------------------------------------------------------------------ when nobody responds
def watched(issues, now, level="crit"):
    """One look, with one thing wrong."""
    return issues.sync([Problem("d:nas", "NAS", "hardware", "Disk 1", "Failed", level)], set(), {"d:nas"}, now)


def test_the_backup_is_told_once_when_nobody_responds():
    issues = Issues(sqlite3.connect(":memory:"))
    watched(issues, NOW)
    (first,) = watched(issues, NOW + 120)
    assert first.kind == "new" and issues.unanswered(1800, NOW + 200) == []
    (late,) = issues.unanswered(1800, NOW + 120 + 1800)
    assert late.kind == "nobody" and issues.unanswered(1800, NOW + 9000) == [], "once is enough"
    assert "backup has been told" in issues.one(1)["story"][-1]["text"]
    # Only the backup gets that one, and only the backup's "back" is held until it was told.
    post = Post([PHONE, HOOK])
    post.channels.alert([late], nobody, "", NOW)
    post.go()
    assert [channel for channel, _, _ in post.sent] == ["a-4"] and post.sent[0][1] == "Nobody has responded: NAS"
    issues.sync([], set(), {"d:nas"}, NOW + 9000)
    (back,) = issues.sync([], set(), {"d:nas"}, NOW + 9200)
    post.channels.alert([back], nobody, "", NOW)
    post.go()
    assert [channel for channel, _, _ in post.sent[1:]] == ["a-1", "a-4"]


@pytest.mark.parametrize("respond", [lambda i: i.give_to(1, "Sam", "Sam", NOW + 300), lambda i: i.comment(1, "Sam", "On it", NOW + 300),
                                     lambda i: i.mute("issue", "1", "", 2, "Sam", now=NOW + 300), lambda i: i.resolve(1, "Sam", NOW + 300)])
def test_responding_in_any_way_stops_that(respond):
    issues = Issues(sqlite3.connect(":memory:"))
    watched(issues, NOW), watched(issues, NOW + 120)
    respond(issues)
    assert issues.unanswered(1800, NOW + 120 + 1800) == []


def test_a_warning_never_goes_to_the_backup():
    issues = Issues(sqlite3.connect(":memory:"))
    watched(issues, NOW, "warn"), watched(issues, NOW + 120, "warn")
    assert issues.unanswered(1800, NOW + 9000) == []


def test_issues_from_an_older_version_still_open():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE issues (id INTEGER PRIMARY KEY AUTOINCREMENT, device_id TEXT, device_name TEXT, area TEXT, check_name TEXT, detail TEXT, level TEXT, status TEXT, "
               "opened REAL, crit_since REAL, closed REAL, closed_by TEXT, owner TEXT, returned INTEGER, alerted INTEGER, why TEXT, cleared INTEGER)")
    db.execute("INSERT INTO issues VALUES (1, 'd:nas', 'NAS', 'hardware', 'Disk 1', 'Failed', 'crit', 'open', ?, ?, NULL, '', '', 0, 2, 'new', 1)", (NOW, NOW))
    issues = Issues(db)
    assert issues.unanswered(1800, NOW + 9000) == [], "nobody knows when people were told, so nobody is chased"
    assert issues.listing(NOW)[0]["device_name"] == "NAS"


# ------------------------------------------------------------------ through the web server
@pytest.fixture
def alerts(client, auth):
    """The addresses for Settings, Alerts, with everything put back afterwards."""
    from app import main
    yield lambda method, path="", **body: client.request(method, f"/api/settings/alerts{path}", headers=auth, json=body)
    main.settings.values["alerts"].update(channels=[], link="", new_devices=True, nobody_after=30)


def test_adding_a_phone_needs_nothing_typed(alerts):
    view = alerts("POST", "/channels", kind="phone", gets="all").json()
    (phone,) = view["channels"]
    assert phone["name"] == "Phone" and phone["topic"].startswith("boxbeacon-") and len(phone["topic"]) > 30 and phone["code"].startswith("<svg")
    assert phone["link"] == f"ntfy://ntfy.sh/{phone['topic']}?display=Box%20Beacon" and made_up_topic() != made_up_topic()
    assert phone_link({**PHONE, "server": "http://192.168.1.5:8090"}).endswith("&secure=false")
    # Changing its name keeps what it listens to.
    changed = alerts("PUT", f"/channels/{phone['id']}", name="Sam's phone", gets="down").json()["channels"][0]
    assert (changed["name"], changed["topic"], changed["gets"]) == ("Sam's phone", phone["topic"], "down")
    assert alerts("DELETE", f"/channels/{phone['id']}").json()["channels"] == [] and alerts("DELETE", "/channels/a-none").status_code == 404


def test_addresses_that_work_like_passwords_never_come_back(alerts, client, auth):
    for channel in (TEAMS, SLACK, HOOK):
        answer = alerts("POST", "/channels", **{part: channel[part] for part in ("kind", "name", "gets", "url")})
        assert answer.status_code == 200 and "secret" not in answer.text and "/alerts" not in json.dumps([c.get("site") for c in answer.json()["channels"]])
    assert [c["site"] for c in alerts("GET").json()["channels"]] == ["prod-01.uksouth.logic.azure.com", "hooks.slack.com", "192.168.1.101"]
    backup = client.get("/api/settings/backup", headers=auth).text
    assert "Office Teams: Microsoft Teams, critical and down" in backup and "workflows/secret" not in backup
    ident = alerts("GET").json()["channels"][0]["id"]
    from app.main import settings
    alerts("PUT", f"/channels/{ident}", name="Teams", gets="all")
    assert settings.channel(ident)["url"] == TEAMS["url"], "an empty address keeps the saved one"


@pytest.mark.parametrize("wrong", [{"kind": "pigeon"}, {"kind": "phone", "gets": "none"}, {"kind": "phone", "gets": "all", "name": "<b>"}, {"kind": "teams", "gets": "all"},
                                   {"kind": "teams", "gets": "all", "url": "http://x.example/a"}, {"kind": "teams", "gets": "all", "url": "https://co.webhook.office.com/webhookb2/x"},
                                   {"kind": "slack", "gets": "all", "url": "https://hooks.slack.com.evil.example/x"}, {"kind": "webhook", "gets": "all", "url": "file:///etc/passwd"},
                                   {"kind": "webhook", "gets": "all", "url": "http://user:pass@x.example/"}, {"kind": "phone", "gets": "all", "topic": "short"},
                                   {"kind": "phone", "gets": "all", "server": "https://x.example/path"}, {"kind": "webhook", "gets": "all", "url": "http://["}])
def test_odd_channels_are_refused(alerts, wrong):
    assert alerts("POST", "/channels", **wrong).status_code == 400


def test_when_to_tell_people(alerts):
    assert alerts("PUT", link="https://bb.example.com", nobody_after=45, new_devices=False).json()["link"] == "https://bb.example.com"
    assert alerts("GET").json()["nobody_after"] == 45 and alerts("GET").json()["new_devices"] is False
    for wrong in ({"nobody_after": 1}, {"nobody_after": "soon"}, {"link": "nonsense"}):
        assert alerts("PUT", **wrong).status_code == 400
    assert alerts("GET").json()["has_backup"] is False
    alerts("POST", "/channels", kind="phone", gets="backup")
    assert alerts("GET").json()["has_backup"] is True


def test_a_test_says_what_happened(alerts, monkeypatch):
    from app import main

    async def refuses(*_):
        raise NotSent("ntfy.sh refused the message (403).", False)

    ident = alerts("POST", "/channels", kind="phone", gets="all").json()["added"]
    monkeypatch.setattr(main.channels, "sender", refuses)
    assert "refused" in alerts("POST", f"/channels/{ident}/test").json()["detail"]

    async def takes_it(*_):
        return None

    monkeypatch.setattr(main.channels, "sender", takes_it)
    assert alerts("POST", f"/channels/{ident}/test").json() == {"sent": "Phone"}


def test_only_admins_see_or_change_where_alerts_go():
    from app.users import may
    for role in ("power", "reader"):
        assert not may(role, "GET", "/api/settings/alerts") and not may(role, "POST", "/api/settings/alerts/channels")
    assert may("power", "POST", "/api/arrivals") and not may("reader", "POST", "/api/arrivals")


def test_the_link_from_an_older_version_is_kept(tmp_path):
    from app.settings import Settings
    (tmp_path / "settings.json").write_text(json.dumps({"email": {"enabled": True, "link": "https://192.168.1.50:8444"}}))
    settings = Settings(tmp_path)
    assert settings.link() == "https://192.168.1.50:8444" and "link" not in settings.values["email"]
    settings.values["alerts"]["link"] = ""
    settings.values["https"].update(enabled=True, addresses=["192.168.1.9"])
    assert settings.link() == "https://192.168.1.9:" + settings.link().rpartition(":")[2], "its own https address, when none is saved"
