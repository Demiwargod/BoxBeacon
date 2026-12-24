"""
Tests for app/mailer.py - what the emails say, who gets them, and that none is lost.

No email is ever sent: Microsoft and the SMTP server are stand-ins that write
down what they were given.
"""

import asyncio
import json
import smtplib
import socket
import sqlite3

import httpx
import pytest

from app.issues import Alert
from app.mailer import MailProblem, emails_for, send_microsoft, send_smtp, write
from app.outbox import Outbox

NOW = 1_800_000_000.0
M365 = {"enabled": True, "how": "m365", "from": "alerts@example.com", "tenant": "t", "client_id": "c", "secret": "s"}
SMTP = {"enabled": True, "how": "smtp", "from": "alerts@example.com", "host": "mail.example.com", "port": 587, "username": "u", "password": "p"}


def alert(name, level="down", kind="new", number=1):
    return Alert(kind, {"id": number, "device_id": name, "device_name": name, "level": level, "check_name": "Disk C:",
                        "detail": "84%", "opened": NOW - 1440, "closed": NOW})


def nobody(_device):
    return ""


# ------------------------------------------------------------------ what they say
def test_failure_and_recovery_say_what_and_when():
    subject, text, html = write([alert("Core switch")], nobody, "https://bb.example:8444", NOW)
    assert subject == "Down: Core switch"
    assert "Not answering since" in text and "https://bb.example:8444/#issues/1" in text and "#issues/1" in html
    subject, text, _ = write([alert("Core switch", kind="back")], nobody, "", NOW)
    assert subject == "Back: Core switch" and "after 24 minutes" in text and "http" not in text


@pytest.mark.parametrize("level, kind, subject", [
    ("warn", "new", "Warning: PC"), ("crit", "new", "Critical: PC"), ("crit", "worse", "Now critical: PC"),
    ("down", "worse", "Now down: PC"), ("crit", "returned", "Returned: PC"), ("warn", "unmuted", "Still wrong: PC")])
def test_every_kind_has_its_own_heading(level, kind, subject):
    assert write([alert("PC", level, kind)], nobody, "", NOW)[0] == subject


def test_a_failed_switch_is_one_email_with_everything_behind_it():
    behind = {"AP": "Switch", "NAS": "AP"}.get
    subject, text, _ = write([alert("AP"), alert("NAS"), alert("Switch"), alert("PC", "warn")], lambda d: behind(d, ""), "", NOW)
    assert subject == "Down: Switch and 3 more"
    assert "2 behind it can't be reached either: AP, NAS." in text and "Warning: PC" in text


def test_devices_set_as_behind_each_other_are_still_all_listed():
    _, text, _ = write([alert("A"), alert("B")], {"A": "B", "B": "A"}.get, "", NOW)
    assert "Down: A" in text and "Down: B" in text


def test_names_from_devices_cant_add_anything_to_the_page():
    _, _, html = write([alert('<img src=x onerror="alert(1)">')], nobody, "", NOW)
    assert "<img" not in html


def test_each_person_gets_what_they_asked_for():
    alerts = [alert("PC", "warn"), alert("NAS", "crit"), alert("AP", "down"), alert("Pi", "crit", "back")]
    people = [{"email": "all@x.co", "gets": "all"}, {"email": "crit@x.co", "gets": "critical"}, {"email": "down@x.co", "gets": "down"}]
    got = [(to, subject) for to, subject, _, _ in emails_for(alerts, people, nobody, "", NOW)]
    assert got == [("all@x.co", "Down: AP and 2 more"), ("all@x.co", "Back: Pi"), ("crit@x.co", "Down: AP and 1 more"),
                   ("crit@x.co", "Back: Pi"), ("down@x.co", "Down: AP")]


# ------------------------------------------------------------------ Microsoft 365
def graph(token_status=200, send_status=202, token=None, answer=None):
    """A stand-in for Microsoft, and a list of what it was sent."""
    seen = []

    def handle(request):
        seen.append(request)
        if "oauth2" in request.url.path:
            return httpx.Response(token_status, json=token or {"access_token": "pass"})
        return httpx.Response(send_status, json=answer or {})
    return httpx.AsyncClient(transport=httpx.MockTransport(handle)), seen


def test_microsoft_365_sends_from_the_mailbox():
    client, seen = graph()
    asyncio.run(send_microsoft(M365, "ops@example.com", "Down: AP", "<p>x</p>", client))
    assert str(seen[1].url) == "https://graph.microsoft.com/v1.0/users/alerts%40example.com/sendMail"
    assert seen[1].headers["authorization"] == "Bearer pass"
    sent = json.loads(seen[1].content)["message"]
    assert sent["subject"] == "Down: AP" and sent["toRecipients"][0]["emailAddress"]["address"] == "ops@example.com"


@pytest.mark.parametrize("answers, words, retry", [
    ({"token_status": 401, "token": {"error_description": "AADSTS7000222: expired"}}, "AADSTS7000222", False),
    ({"token_status": 503}, "busy", True),
    ({"send_status": 403, "answer": {"error": {"code": "ErrorAccessDenied"}}}, "Mail.Send", False),
    ({"send_status": 404, "answer": {"error": {"code": "ErrorInvalidUser"}}}, "can't find the mailbox", False),
    ({"send_status": 500}, "tried again", True)])
def test_microsofts_refusals_are_explained(answers, words, retry):
    client, _ = graph(**answers)
    with pytest.raises(MailProblem) as problem:
        asyncio.run(send_microsoft(M365, "ops@example.com", "x", "x", client))
    assert words in str(problem.value) and problem.value.worth_retrying is retry


# ------------------------------------------------------------------ SMTP
class FakeServer:
    """A stand-in for smtplib.SMTP that writes down what happened, in order."""

    def __init__(self, fail=None):
        self.did, self.fail = [], fail or {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def _do(self, what):
        self.did.append(what)
        if what in self.fail:
            raise self.fail[what]

    def starttls(self, context):
        self._do("starttls")

    def login(self, name, password):
        self._do("login")

    def send_message(self, message):
        self.message = message
        self._do("send")


def test_smtp_encrypts_before_the_password_goes():
    server = FakeServer()
    send_smtp(SMTP, "ops@example.com", "Down: AP", "plain", "<p>html</p>", lambda host, port: server)
    assert server.did == ["starttls", "login", "send"]
    assert server.message["To"] == "ops@example.com" and server.message["From"] == "Box Beacon <alerts@example.com>"


@pytest.mark.parametrize("fail, words, did", [
    ({"starttls": smtplib.SMTPNotSupportedError()}, "encryption", ["starttls"]),
    ({"login": smtplib.SMTPAuthenticationError(535, b"no")}, "username or password", ["starttls", "login"]),
    ({"send": smtplib.SMTPSenderRefused(550, b"no", "x")}, "won't send from", ["starttls", "login", "send"]),
    ({"send": smtplib.SMTPRecipientsRefused({"ops@example.com": (550, b"5.1.1 No such user.")})}, "It said: 550 5.1.1 No such user. Most",
     ["starttls", "login", "send"]),
    ({"send": smtplib.SMTPDataError(554, b"Message rejected:\n address is not verified")}, "It said: 554 Message rejected: address is not verified",
     ["starttls", "login", "send"]),
    ({"starttls": smtplib.SMTPServerDisconnected("Connection unexpectedly closed")}, "it hung up", ["starttls"])])
def test_smtp_refusals_are_explained_and_nothing_goes_unencrypted(fail, words, did):
    server = FakeServer(fail)
    with pytest.raises(MailProblem, match=words):
        send_smtp(SMTP, "ops@example.com", "x", "x", "x", lambda host, port: server)
    assert server.did == did


@pytest.mark.parametrize("problem, words", [
    (ConnectionRefusedError(111, "refused"), "it refused the connection"), (TimeoutError("timed out"), "it didn't answer in time"),
    (socket.gaierror(-2, "Name or service not known"), "no server has that name"), (OSError(101, "Network is unreachable"), "nothing answered")])
def test_a_mail_server_that_cant_be_reached_is_said_plainly(problem, words):
    def connect(host, port):
        raise problem
    with pytest.raises(MailProblem, match=f"mail.example.com on port 587: {words}. Check") as said:
        send_smtp(SMTP, "ops@example.com", "x", "x", "x", connect)
    assert said.value.worth_retrying


# ------------------------------------------------------------------ the outbox
class Post:
    """An outbox whose sender can be broken and mended."""

    def __init__(self):
        self.conf, self.broken, self.sent = dict(M365), False, []
        self.box = Outbox(sqlite3.connect(":memory:"), lambda: self.conf, self.send)

    async def send(self, _conf, to, subject, _text, _html):
        if self.broken:
            raise MailProblem("Couldn't reach Microsoft")
        self.sent.append((to, subject))

    def look(self, now):
        return asyncio.run(self.box.send_due(now))


def test_an_email_waits_for_the_internet_to_come_back():
    post = Post()
    post.broken = True
    post.box.add([("a@x.co", "Down: Router", "t", "h")], NOW)
    assert post.look(NOW) == 0 and post.box.status()["waiting"] == 1 and "Couldn't reach" in post.box.status()["problem"]
    assert post.look(NOW + 30) == 0  # not hammering: the next try is a minute later
    post.broken = False
    assert post.look(NOW + 61) == 1 and post.sent == [("a@x.co", "Down: Router")]
    assert post.look(NOW + 7200) == 0  # never twice
    assert post.box.status()["waiting"] == 0 and post.box.status()["problem"] == ""


def test_it_gives_up_after_a_day():
    post = Post()
    post.broken = True
    post.box.add([("a@x.co", "Down", "t", "h")], NOW)
    for minutes in range(0, 26 * 60, 5):
        post.look(NOW + minutes * 60)
    assert post.box.status()["waiting"] == 0
    assert "Couldn't reach" in post.box.status()["problem"]


def test_nothing_goes_while_switched_off():
    post = Post()
    post.conf["enabled"] = False
    post.box.add([("a@x.co", "Down", "t", "h")], NOW)
    assert post.look(NOW) == 0 and post.sent == []
