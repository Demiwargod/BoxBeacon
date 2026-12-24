"""
Alerts in words, and the emails: one when something fails, one when it's back.

What it does:
    * puts alerts into plain words with tell(), for emails here and for
      phones, Teams and Slack in app/messages.py, so they all say the same;
    * writes the emails, in Box Beacon's colours, with a plain text copy;
    * sends them from a Microsoft 365 mailbox (through Microsoft Graph, using
      an app registration, so no mailbox password is needed) or through any
      SMTP relay.

    Each person chooses what they get: everything, critical and down, down
    only, or only what nobody has responded to. When several things fail
    together they arrive as one email, with anything that sits behind a
    failed switch or router listed under it.

What uses it: app/main.py and app/messages.py. app/issues.py decides when an
alert is due, and app/outbox.py keeps each email until it has really gone.
What it needs: httpx for Microsoft Graph; smtplib comes with Python.
"""

from __future__ import annotations

import asyncio
import re
import smtplib
import socket
import ssl
import time
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from html import escape
from urllib.parse import quote

import httpx

from .issues import LEVELS, Alert, spell
from .outbox import NotSent

LOGIN = "https://login.microsoftonline.com"
GRAPH = "https://graph.microsoft.com/v1.0"
EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
MAX_RECIPIENTS = 50
# What each person or phone can ask for, and the least serious level they then get. "backup" is told only when
# nobody has responded to something critical (Issues.unanswered), and "none" is for someone who only wants the weekly report.
GETS = {"all": 1, "critical": 2, "down": 3, "backup": 2, "none": 9}

HEADINGS = {"new": {"warn": "Warning", "crit": "Critical", "down": "Down"}, "worse": {"crit": "Now critical", "down": "Now down"},
            "returned": "Returned", "unmuted": "Still wrong", "nobody": "Nobody has responded", "back": "Back"}
COLOURS = {"news": ("#e8effb", "#1d4aa8"), "warn": ("#fdf3d9", "#7a5300"), "crit": ("#fbe9e8", "#a82722"), "down": ("#fbe9e8", "#a82722"), "back": ("#e3f2e9", "#1d6439")}


class MailProblem(NotSent):
    """An email that couldn't be sent. The message says what to do next."""


@dataclass
class Story:
    """One thing to tell someone about, in plain words."""

    title: str          # "Down: Core switch"
    detail: str
    level: str          # "warn", "crit", "down" or "back", which chooses the colour
    link: str = ""      # where to see it in Box Beacon, or ""
    issue: dict | None = None


# ------------------------------------------------------------------ writing the emails
def heading(alert: Alert) -> str:
    """How the subject starts: Down, Critical, Warning, Returned, Still wrong, Nobody has responded or Back."""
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


def tell(alerts: list[Alert], behind, link: str, now: float) -> tuple[str, list[Story]]:
    """Some alerts of the same sort in plain words: a subject for all of them, and a story for each."""
    groups = group_behind(sorted(alerts, key=lambda a: -LEVELS[a.issue["level"]]), behind)
    first = groups[0][0]
    others = len(alerts) - 1
    # A subject has to be one line, and a device's name can hold anything.
    subject = " ".join(f"{heading(first)}: {first.issue['device_name']}".split()) + (f" and {others} more" if others else "")
    clock = lambda ts: time.strftime("%H:%M" if now - ts < 20 * 3600 else "%d %b %H:%M", time.localtime(ts))  # noqa: E731
    stories = []
    for alert, below in groups:
        issue, back = alert.issue, alert.kind == "back"
        if back:
            detail = f"Back to normal at {clock(issue['closed'])}, after {spell(issue['closed'] - issue['opened'])}."
        else:
            detail = (f"Not answering since {clock(issue['opened'])}." if issue["level"] == "down" else
                      f"{issue['check_name'].rstrip(':')}: {issue['detail']}. Since {clock(issue['opened'])}.")
            if alert.kind == "returned":
                detail += " This has happened before; the issue has its story so far."
            if alert.kind == "unmuted":
                detail += " The mute has ended and it's still wrong."
            if alert.kind == "nobody":
                detail += " Nobody has taken it or left a comment yet, so you're being told too."
        if below:
            names = ", ".join(sorted(b.issue["device_name"] for b in below))
            detail += (f" {len(below)} behind it {'is' if len(below) == 1 else 'are'} back too: {names}." if back else
                       f" {len(below)} behind it can't be reached either: {names}.")
        stories.append(Story(f"{heading(alert)}: {issue['device_name']}", detail, "back" if back else issue["level"],
                             f"{link}/#issues/{issue['id']}" if link else "", issue))
    return subject, stories


def write(alerts: list[Alert], behind, link: str, now: float) -> tuple[str, str, str]:
    """One email about some alerts of the same sort: (subject, plain text, HTML)."""
    subject, stories = tell(alerts, behind, link, now)
    return subject, *letter(stories)


def letter(stories: list[Story]) -> tuple[str, str]:
    """The inside of an email about these, a box for each: (plain text, HTML)."""
    text, blocks = [], []
    for story in stories:
        number = f"issue {story.issue['id']}" if story.issue else ""
        where = f"Open {number or 'it'}" if story.link else number.capitalize()
        text += [story.title, story.detail, *([f"Open {'the issue' if number else 'it'}: {story.link}"] if story.link else [where] if where else []), ""]
        paper, ink = COLOURS[story.level]
        button = (f'<p style="margin:12px 0 0"><a href="{escape(story.link)}" style="color:#2458c6;font-weight:600">{where}</a></p>' if story.link else
                  f'<p style="margin:12px 0 0;color:#56627a">{where}</p>' if where else "")
        blocks.append(f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border:1px solid #dde3ea;border-radius:8px;margin:0 0 14px">'
                      f'<tr><td style="background:{paper};color:{ink};padding:12px 16px;font-weight:700;font-size:16px">{escape(story.title)}</td></tr>'
                      f'<tr><td style="padding:14px 16px;font-size:15px;line-height:1.55">{escape(story.detail)}{button}</td></tr></table>')
    text += ["Box Beacon. Produced by Demi War Gods Software."]
    return "\n".join(text), page("".join(blocks))


def page(inside: str) -> str:
    """The frame round every email: the name at the top, who makes it at the bottom. No pictures, so nothing is blocked."""
    return ('<!doctype html><html lang="en"><body style="margin:0;background:#f3f5f8;padding:20px 12px;font-family:Segoe UI,Arial,sans-serif;color:#14202f">'
            '<table role="presentation" align="center" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;margin:0 auto">'
            '<tr><td style="background:#0e1a2b;color:#ffffff;border-radius:8px 8px 0 0;padding:14px 18px;font-size:17px;font-weight:700;border-bottom:3px solid #f5b400">Box Beacon</td></tr>'
            f'<tr><td style="background:#ffffff;border-radius:0 0 8px 8px;padding:18px">{inside}'
            '<p style="margin:6px 0 0;color:#56627a;font-size:12.5px">Produced by Demi War Gods Software. Choose who gets these in Settings, Alerts.</p>'
            "</td></tr></table></body></html>")


def batches_for(gets: str, alerts: list[Alert]) -> list[list[Alert]]:
    """The alerts someone has asked for, failures and recoveries apart, because they're told about them separately."""
    least = GETS.get(gets, 1)
    if gets == "backup":  # told late, and then told when it's back
        mine = [a for a in alerts if a.kind == "nobody" or (a.kind == "back" and a.issue["passed_on"])]
    else:
        mine = [a for a in alerts if a.kind != "nobody" and LEVELS[a.issue["level"]] >= least]
    return [batch for batch in ([a for a in mine if a.kind != "back"], [a for a in mine if a.kind == "back"]) if batch]


def emails_for(alerts: list[Alert], recipients: list[dict], behind, link: str, now: float) -> list[tuple[str, str, str, str]]:
    """Who gets what: a list of (address, subject, text, HTML)."""
    return [(person["email"], *write(batch, behind, link, now)) for person in recipients for batch in batches_for(person["gets"], alerts)]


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
