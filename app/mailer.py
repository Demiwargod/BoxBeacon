"""
Email alerts: one when something fails, one when it's back.

What it does:
    * writes the emails, in Box Beacon's colours, with a plain text copy;
    * sends them from a Microsoft 365 mailbox (through Microsoft Graph, using
      an app registration, so no mailbox password is needed) or through any
      SMTP relay;
    * keeps each email until it has really gone. If the internet is down,
      which is exactly when alerts matter, they wait and are tried again for
      up to a day.

    Each person chooses what they get: everything, critical and down, or down
    only. When several things fail together they arrive as one email, with
    anything that sits behind a failed switch or router listed under it.

What uses it: app/main.py. app/issues.py decides when an alert is due.
What it needs: httpx for Microsoft Graph; smtplib comes with Python.
"""

from __future__ import annotations

import asyncio
import re
import smtplib
import socket
import sqlite3
import ssl
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from html import escape
from urllib.parse import quote

import httpx

from .issues import LEVELS, Alert, spell

LOGIN = "https://login.microsoftonline.com"
GRAPH = "https://graph.microsoft.com/v1.0"
EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
MAX_RECIPIENTS = 50
# What each person can ask for, and the least serious level they then get.
GETS = {"all": 1, "critical": 2, "down": 3}
GIVE_UP_SECONDS = 24 * 3600
WAITS = (60, 120, 300, 600, 900, 1800)  # how long to wait after each failed try; the last is repeated
KEEP_SENT = 50  # how many sent emails to remember, for "last sent" in Settings

HEADINGS = {"new": {"warn": "Warning", "crit": "Critical", "down": "Down"}, "worse": {"crit": "Now critical", "down": "Now down"},
            "returned": "Returned", "unmuted": "Still wrong", "back": "Back"}
COLOURS = {"warn": ("#fdf3d9", "#7a5300"), "crit": ("#fbe9e8", "#a82722"), "down": ("#fbe9e8", "#a82722"), "back": ("#e3f2e9", "#1d6439")}


class MailProblem(Exception):
    """An email that couldn't be sent. The message says what to do next. `worth_retrying` is False for a wrong setting."""

    def __init__(self, message: str, worth_retrying: bool = True):
        super().__init__(message)
        self.worth_retrying = worth_retrying


# ------------------------------------------------------------------ writing the emails
def heading(alert: Alert) -> str:
    """The first word of the subject: Down, Critical, Warning, Returned, Still wrong or Back."""
    words = HEADINGS[alert.kind]
    return words if isinstance(words, str) else words.get(alert.issue["level"], "Problem")


def group_behind(alerts: list[Alert], behind) -> list[tuple[Alert, list[Alert]]]:
    """Put each device that sits behind another failed one underneath it.

    `behind(device_id)` gives the device it's connected through, or "". So when
    a switch fails, the email leads with the switch and lists the rest once.
    """
    down = {a.issue["device_id"]: a for a in alerts if a.issue["level"] == "down"}
    under: dict[int, list[Alert]] = {}
    tops: list[Alert] = []
    for alert in alerts:
        above, seen = alert, {alert.issue["device_id"]}
        while True:
            parent = down.get(behind(above.issue["device_id"]) or "")
            if parent is None:
                break  # reached the top
            if parent.issue["device_id"] in seen:
                above = alert  # devices wrongly set as behind each other, in a loop: list each on its own
                break
            above = parent
            seen.add(parent.issue["device_id"])
        if above is alert or alert.issue["level"] != "down":
            tops.append(alert)
        else:
            under.setdefault(id(above), []).append(alert)
    return [(alert, under.get(id(alert), [])) for alert in tops]


def write(alerts: list[Alert], behind, link: str, now: float) -> tuple[str, str, str]:
    """One email about some alerts of the same sort: (subject, plain text, HTML)."""
    groups = group_behind(sorted(alerts, key=lambda a: -LEVELS[a.issue["level"]]), behind)
    first = groups[0][0]
    others = len(alerts) - 1
    # A subject has to be one line, and a device's name can hold anything.
    subject = " ".join(f"{heading(first)}: {first.issue['device_name']}".split()) + (f" and {others} more" if others else "")
    text, blocks = [], []
    for alert, below in groups:
        issue, back = alert.issue, alert.kind == "back"
        clock = lambda ts: time.strftime("%H:%M" if now - ts < 20 * 3600 else "%d %b %H:%M", time.localtime(ts))  # noqa: E731
        if back:
            detail = f"Back to normal at {clock(issue['closed'])}, after {spell(issue['closed'] - issue['opened'])}."
        else:
            detail = (f"Not answering since {clock(issue['opened'])}." if issue["level"] == "down" else
                      f"{issue['check_name'].rstrip(':')}: {issue['detail']}. Since {clock(issue['opened'])}.")
            if alert.kind == "returned":
                detail += " This has happened before; the issue has its story so far."
            if alert.kind == "unmuted":
                detail += " The mute has ended and it's still wrong."
        if below:
            names = ", ".join(sorted(b.issue["device_name"] for b in below))
            detail += (f" {len(below)} behind it {'is' if len(below) == 1 else 'are'} back too: {names}." if back else
                       f" {len(below)} behind it can't be reached either: {names}.")
        where = f"{link}/#issues/{issue['id']}" if link else ""
        text += [f"{heading(alert)}: {issue['device_name']}", detail, *([f"Open the issue: {where}"] if where else [f"Issue {issue['id']}"]), ""]
        paper, ink = COLOURS["back" if back else issue["level"]]
        button = (f'<p style="margin:12px 0 0"><a href="{escape(where)}" style="color:#2458c6;font-weight:600">Open issue {issue["id"]}</a></p>'
                  if where else f'<p style="margin:12px 0 0;color:#56627a">Issue {issue["id"]}</p>')
        blocks.append(f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border:1px solid #dde3ea;border-radius:8px;margin:0 0 14px">'
                      f'<tr><td style="background:{paper};color:{ink};padding:12px 16px;font-weight:700;font-size:16px">{escape(heading(alert))}: '
                      f'{escape(issue["device_name"])}</td></tr><tr><td style="padding:14px 16px;font-size:15px;line-height:1.55">{escape(detail)}{button}</td></tr></table>')
    text += ["Box Beacon. Produced by Demi War Gods Software."]
    return subject, "\n".join(text), page("".join(blocks))


def page(inside: str) -> str:
    """The frame round every email: the name at the top, who makes it at the bottom. No pictures, so nothing is blocked."""
    return ('<!doctype html><html lang="en"><body style="margin:0;background:#f3f5f8;padding:20px 12px;font-family:Segoe UI,Arial,sans-serif;color:#14202f">'
            '<table role="presentation" align="center" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;margin:0 auto">'
            '<tr><td style="background:#0e1a2b;color:#ffffff;border-radius:8px 8px 0 0;padding:14px 18px;font-size:17px;font-weight:700;border-bottom:3px solid #f5b400">Box Beacon</td></tr>'
            f'<tr><td style="background:#ffffff;border-radius:0 0 8px 8px;padding:18px">{inside}'
            '<p style="margin:6px 0 0;color:#56627a;font-size:12.5px">Produced by Demi War Gods Software. Choose who gets these in Settings, Email alerts.</p>'
            "</td></tr></table></body></html>")


def emails_for(alerts: list[Alert], recipients: list[dict], behind, link: str, now: float) -> list[tuple[str, str, str, str]]:
    """Who gets what: a list of (address, subject, text, HTML). Failures and recoveries are separate emails."""
    out = []
    for person in recipients:
        least = GETS.get(person["gets"], 1)
        mine = [a for a in alerts if LEVELS[a.issue["level"]] >= least]
        for batch in ([a for a in mine if a.kind != "back"], [a for a in mine if a.kind == "back"]):
            if batch:
                out.append((person["email"], *write(batch, behind, link, now)))
    return out


# ------------------------------------------------------------------ sending
async def send_microsoft(conf: dict, to: str, subject: str, html: str, http: httpx.AsyncClient | None = None) -> None:
    """Send one email from a Microsoft 365 mailbox through Microsoft Graph."""
    client = http or httpx.AsyncClient(timeout=20)
    try:
        answer = await client.post(f"{LOGIN}/{conf['tenant']}/oauth2/v2.0/token", data={
            "client_id": conf["client_id"], "client_secret": conf["secret"], "grant_type": "client_credentials",
            "scope": "https://graph.microsoft.com/.default"})
        body = _json(answer)
        if answer.status_code != 200:
            code = str(body.get("error_description") or body.get("error") or answer.status_code).split(":")[0][:40]
            if answer.status_code >= 500 or answer.status_code == 429:
                raise MailProblem(f"Microsoft is busy ({code}). It will be tried again.")
            raise MailProblem(f"Microsoft refused the app ({code}). Check the tenant ID, application ID and client secret; "
                              "a secret runs out after a while and a new one is needed.", False)
        message = {"message": {"subject": subject, "body": {"contentType": "HTML", "content": html},
                               "toRecipients": [{"emailAddress": {"address": to}}]}, "saveToSentItems": False}
        answer = await client.post(f"{GRAPH}/users/{quote(conf['from'])}/sendMail", json=message,
                                   headers={"Authorization": f"Bearer {body.get('access_token', '')}"})
        if answer.status_code == 202:
            return
        code = str((_json(answer).get("error") or {}).get("code") or answer.status_code)[:60]
        if answer.status_code == 404 or code in ("ErrorInvalidUser", "MailboxNotEnabledForRESTAPI", "ResourceNotFound"):
            raise MailProblem(f"Microsoft can't find the mailbox {conf['from']}. Check the Send from address.", False)
        if answer.status_code in (401, 403):
            raise MailProblem(f"The app isn't allowed to send from {conf['from']} ({code}). In Entra, give it the Mail.Send "
                              "application permission and grant admin consent. If you limited it to one mailbox in "
                              "Exchange, check it's this one.", False)
        raise MailProblem(f"Microsoft didn't take the email ({code}). It will be tried again.")
    except httpx.HTTPError as problem:
        raise MailProblem(f"Couldn't reach Microsoft ({type(problem).__name__}). Is the internet working?") from None
    finally:
        if http is None:
            await client.aclose()


def _json(answer: httpx.Response) -> dict:
    """An answer's JSON, or nothing if it isn't JSON."""
    try:
        body = answer.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def send_smtp(conf: dict, to: str, subject: str, text: str, html: str, connect=None) -> None:
    """Send one email through an SMTP relay. Always encrypted: a password is never sent in the open."""
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = f"Box Beacon <{conf['from']}>", to, subject
    message["Date"], message["Message-ID"] = formatdate(localtime=True), make_msgid(domain=conf["from"].rpartition("@")[2])
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    port, safe = int(conf["port"]), ssl.create_default_context()
    try:
        if connect:
            server = connect(conf["host"], port)
        elif port == 465:  # this port is encrypted from the first byte; the others start plain and switch over
            server = smtplib.SMTP_SSL(conf["host"], port, timeout=20, context=safe)
        else:
            server = smtplib.SMTP(conf["host"], port, timeout=20)
        with server:
            if port != 465:
                server.starttls(context=safe)
            if conf["username"]:
                try:
                    server.login(conf["username"], conf["password"])
                except smtplib.SMTPNotSupportedError:
                    raise MailProblem(f"{conf['host']} doesn't take a username and password on port {port}. "
                                      "Leave both empty, or try another port.", False) from None
            server.send_message(message)
    except smtplib.SMTPNotSupportedError:
        raise MailProblem(f"{conf['host']} doesn't offer encryption on port {port}, so nothing was sent. "
                          "Try port 587 or 465.", False) from None
    except smtplib.SMTPAuthenticationError:
        raise MailProblem("The mail server refused the username or password. Check both with your mail provider.", False) from None
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused) as problem:
        code, words = (problem.smtp_code, problem.smtp_error) if isinstance(problem, smtplib.SMTPSenderRefused) else next(iter(problem.recipients.values()))
        raise MailProblem(f"The mail server won't send from {conf['from']} to {to}. {_said(code, words)}. "
                          "Most providers ask you to confirm the Send from address with them first.", False) from None
    except ssl.SSLError:
        raise MailProblem(f"Couldn't make a secure connection to {conf['host']}. Check the server name and port.", False) from None
    except smtplib.SMTPResponseException as problem:
        raise MailProblem(f"{conf['host']} didn't take the email. {_said(problem.smtp_code, problem.smtp_error)}") from None
    except (OSError, smtplib.SMTPException) as problem:
        raise MailProblem(f"Couldn't send through {conf['host']} on port {port}: {_why(problem)}. "
                          "Check the name and port, and that the internet is working.") from None


def _said(code: int, words: bytes | str) -> str:
    """What a mail server gave as its reason, on one line. It usually says exactly what to put right."""
    words = words.decode(errors="replace") if isinstance(words, bytes) else str(words)
    return f"It said: {code} {' '.join(words.split())[:200].rstrip('.')}"


def _why(problem: Exception) -> str:
    """Why a mail server couldn't be used, in a few plain words."""
    for kind, words in ((smtplib.SMTPServerDisconnected, "it hung up"), (TimeoutError, "it didn't answer in time"),
                        (ConnectionRefusedError, "it refused the connection"), (socket.gaierror, "no server has that name")):
        if isinstance(problem, kind):
            return words
    return "nothing answered"


async def send(conf: dict, to: str, subject: str, text: str, html: str) -> None:
    """Send one email the way chosen in Settings. Raises MailProblem if it didn't go."""
    if conf["how"] == "m365":
        await send_microsoft(conf, to, subject, html)
    else:
        await asyncio.to_thread(send_smtp, conf, to, subject, text, html)  # smtplib waits, so it gets its own thread


# ------------------------------------------------------------------ the outbox
class Outbox:
    """Emails waiting to go, kept in the database so a restart doesn't lose one."""

    def __init__(self, db: sqlite3.Connection, get_settings, sender=send):
        """`get_settings()` gives the email settings; tests swap in their own `sender`."""
        self.db, self.get_settings, self.sender = db, get_settings, sender
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT, made REAL, address TEXT, subject TEXT, body TEXT, html TEXT,
                tries INTEGER, next_try REAL, sent REAL, problem TEXT
            );
            """
        )

    def add(self, emails: list[tuple[str, str, str, str]], now: float | None = None) -> None:
        """Put emails in the outbox. They go at the next look, within seconds."""
        now = now or time.time()
        self.db.executemany("INSERT INTO outbox (made, address, subject, body, html, tries, next_try, sent, problem) "
                            "VALUES (?,?,?,?,?,0,?,NULL,'')", [(now, *email, now) for email in emails])
        self.db.commit()

    async def send_due(self, now: float | None = None) -> int:
        """Try every email that's due. Returns how many went."""
        now, went = now or time.time(), 0
        conf = self.get_settings()
        if not conf["enabled"]:
            return 0
        # Old news (alerts were switched off, or Box Beacon was) would only worry people about things long over.
        self.db.execute("UPDATE outbox SET next_try = NULL WHERE sent IS NULL AND next_try IS NOT NULL AND made < ?", (now - GIVE_UP_SECONDS,))
        self.db.commit()
        due = self.db.execute("SELECT id, made, address, subject, body, html, tries FROM outbox "
                              "WHERE sent IS NULL AND next_try IS NOT NULL AND next_try <= ? ORDER BY id LIMIT 50", (now,)).fetchall()
        for number, made, address, subject, body, html, tries in due:
            try:
                await self.sender(conf, address, subject, body, html)
            except Exception as problem:
                expected = isinstance(problem, MailProblem)
                words = str(problem) if expected else f"This email couldn't be sent ({type(problem).__name__})."
                again = now + WAITS[min(tries, len(WAITS) - 1)]
                # Give up after a day. A wrong setting is tried again too, in case someone puts it right.
                self.db.execute("UPDATE outbox SET tries = ?, next_try = ?, problem = ? WHERE id = ?",
                                (tries + 1, again if again - made < GIVE_UP_SECONDS else None, words, number))
                self.db.commit()
                if expected:
                    break  # the rest would fail the same way: leave them for the next look
                print(f"[email] {type(problem).__name__}: {problem}")
                continue  # something odd about this one email: it mustn't hold up the others
            self.db.execute("UPDATE outbox SET sent = ?, body = '', html = '', problem = '' WHERE id = ?", (now, number))
            self.db.commit()
            went += 1
        self.db.execute("DELETE FROM outbox WHERE sent IS NOT NULL AND id NOT IN "
                        "(SELECT id FROM outbox WHERE sent IS NOT NULL ORDER BY id DESC LIMIT ?)", (KEEP_SENT,))
        self.db.execute("DELETE FROM outbox WHERE next_try IS NULL AND made < ?", (now - 7 * 86400,))
        self.db.commit()
        return went

    def status(self) -> dict:
        """For Settings: the last email that went, how many are waiting, and what's stopping them (nothing, once a later one has gone)."""
        last = self.db.execute("SELECT sent, address, subject FROM outbox WHERE sent IS NOT NULL ORDER BY sent DESC LIMIT 1").fetchone()
        waiting = self.db.execute("SELECT COUNT(*) FROM outbox WHERE sent IS NULL AND next_try IS NOT NULL").fetchone()[0]
        stuck = self.db.execute("SELECT problem FROM outbox WHERE sent IS NULL AND problem != '' AND (next_try IS NOT NULL OR "
                                "id > (SELECT COALESCE(MAX(id), 0) FROM outbox WHERE sent IS NOT NULL)) ORDER BY id DESC LIMIT 1").fetchone()
        return {"last": dict(zip(("sent", "address", "subject"), last)) if last else None, "waiting": waiting,
                "problem": stuck[0] if stuck else ""}
