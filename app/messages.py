"""
Alerts on a phone, in Microsoft Teams, in Slack, or sent to another program.

What it does:
    Sends the same plain words as the emails (tell() in app/mailer.py) to
    channels set up in Settings, Alerts. There are four sorts:

      * phone    through ntfy, a free app for iPhone and Android with nothing
                 to sign up for. Each phone listens to a name that Box Beacon
                 makes up. Whoever knows the name can read the messages, so
                 it's long and random, like a password. An ntfy server of your
                 own works too.
      * teams    a Teams channel or chat, through an address made with Teams'
                 own Workflows app.
      * slack    a Slack channel, through an "incoming webhook" address.
      * webhook  any address that takes JSON: Home Assistant, Node-RED, a help
                 desk. The README says what's sent.

    A device chooses its own name, so names are only ever sent as plain text:
    nobody can put a link or a mention in a Teams or Slack message by calling
    their laptop something clever.

What uses it: app/main.py and app/api_alerts.py.
What it needs: httpx, app/outbox.py to keep messages until they've gone, and
app/mailer.py for the words.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import time
from html import escape
from urllib.parse import quote, urlsplit

import httpx

from .issues import Alert
from .mailer import GETS, Story, batches_for, tell
from .outbox import NotSent, Outbox

KINDS = {"phone": "Phone", "teams": "Microsoft Teams", "slack": "Slack", "webhook": "Webhook"}
MAX_CHANNELS = 20
NTFY = "https://ntfy.sh"
TOPIC = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
TOKEN = re.compile(r"^[!-~]{8,200}$")
MOST_WORDS = 3000   # a phone message can hold 4,096 bytes; Slack 3,000 letters in one piece of text
# How a phone shows each level: 4 pops up and makes a sound, 3 makes a sound, 2 arrives quietly. Good news shouldn't wake anyone.
URGENCY = {"down": 4, "crit": 4, "warn": 3, "news": 3, "back": 2}
DOTS = {"down": "red_circle", "crit": "red_circle", "warn": "yellow_circle", "news": "blue_circle", "back": "green_circle"}
CARD_COLOURS = {"down": "Attention", "crit": "Attention", "warn": "Warning", "news": "Accent", "back": "Good"}


def made_up_topic() -> str:
    """A name for a phone to listen to that nobody could guess."""
    return "boxbeacon-" + secrets.token_urlsafe(18).replace("_", "x").replace("-", "y")


# ------------------------------------------------------------------ what each sort is sent
def phone_message(channel: dict, subject: str, stories: list[Story]) -> dict:
    """What ntfy is sent: a title, the words, how urgent it is, and what opens when it's pressed."""
    worst = max(stories, key=lambda story: URGENCY[story.level])
    words = "\n\n".join(story.detail if len(stories) == 1 else f"{story.title}\n{story.detail}" for story in stories)
    message = {"topic": channel["topic"], "title": subject[:200], "message": shorter(words), "priority": URGENCY[worst.level], "tags": [DOTS[worst.level]]}
    return {**message, "click": worst.link} if worst.link else message


def teams_message(_channel: dict, _subject: str, stories: list[Story]) -> dict:
    """A card for Teams. The words go in "text runs", which Teams never reads as links or formatting."""
    body = []
    for number, story in enumerate(stories):
        body.append({"type": "RichTextBlock", "separator": bool(number), "spacing": "Medium", "inlines": [
            {"type": "TextRun", "text": story.title, "weight": "Bolder", "size": "Medium", "color": CARD_COLOURS[story.level]}]})
        body.append({"type": "RichTextBlock", "spacing": "Small", "inlines": [{"type": "TextRun", "text": shorter(story.detail)}]})
        if story.link:
            body.append({"type": "ActionSet", "actions": [{"type": "Action.OpenUrl", "title": "Open in Box Beacon", "url": story.link}]})
    card = {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4", "msteams": {"width": "Full"}, "body": body}
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}]}


def slack_message(_channel: dict, subject: str, stories: list[Story]) -> dict:
    """Blocks for Slack, all of them plain text. `text` is what a notification shows, and Slack does read that, so it's made safe."""
    blocks = []
    for story in stories[:15]:  # Slack takes 50 blocks at most
        blocks.append({"type": "header", "text": {"type": "plain_text", "text": story.title[:150]}})
        section = {"type": "section", "text": {"type": "plain_text", "text": shorter(story.detail)}}
        if story.link:
            section["accessory"] = {"type": "button", "text": {"type": "plain_text", "text": "Open"}, "url": story.link}
        blocks.append(section)
    return {"text": escape(subject, quote=False), "blocks": blocks}


def webhook_message(_channel: dict, subject: str, stories: list[Story]) -> dict:
    """What another program is sent. The README describes it, so nothing here can be renamed."""
    return {"from": "Box Beacon", "sent": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "subject": subject, "alerts": [
        {"title": story.title, "text": story.detail, "level": story.level, "link": story.link,
         **({"device": story.issue["device_name"], "device_id": story.issue["device_id"], "check": story.issue["check_name"], "issue": story.issue["id"]} if story.issue else {})}
        for story in stories]}


WRITERS = {"phone": phone_message, "teams": teams_message, "slack": slack_message, "webhook": webhook_message}


def shorter(words: str) -> str:
    """Words cut to what every service takes."""
    return words if len(words) <= MOST_WORDS else words[:MOST_WORDS - 1].rstrip() + "…"


def address_of(channel: dict) -> str:
    """Where a channel's messages are posted."""
    return channel["server"] + "/" if channel["kind"] == "phone" else channel["url"]


# ------------------------------------------------------------------ sending
async def send(channel: dict, _name: str, _subject: str, body: str, _html: str, http: httpx.AsyncClient | None = None) -> None:
    """Send one message that's already been written. Raises NotSent if it didn't go."""
    client = http or httpx.AsyncClient(timeout=20)
    headers = {"Content-Type": "application/json"}
    if channel.get("token"):
        headers["Authorization"] = f"Bearer {channel['token']}"
    host = urlsplit(address_of(channel)).hostname
    try:
        answer = await client.post(address_of(channel), content=body, headers=headers)
    except httpx.HTTPError as problem:
        raise NotSent(f"Couldn't reach {host} ({type(problem).__name__}). Is the internet working?") from None
    except (httpx.InvalidURL, ValueError):
        raise NotSent("That address can't be used. Change it to the one you were given.", False) from None
    finally:
        if http is None:
            await client.aclose()
    if not answer.is_success:
        raise what_went_wrong(channel["kind"], host, answer.status_code)


def what_went_wrong(kind: str, host: str, code: int) -> NotSent:
    """What a refusal means, and what to do about it."""
    if code == 429:
        limit = " The free service takes 250 messages a day." if kind == "phone" and host == "ntfy.sh" else ""
        return NotSent(f"{host} says that's too many messages for now.{limit} It will be tried again.")
    if code >= 500:
        return NotSent(f"{host} is having trouble ({code}). It will be tried again.")
    advice = {"phone": "Check the ntfy server and its access token.",
              "teams": "In Teams, open Workflows and check it's still there and switched on, or make a new one and paste its address here.",
              "slack": "In Slack, check the app and its channel are still there, or make a new webhook and paste its address here.",
              "webhook": "Check the address, and that whatever is there accepts a POST."}[kind]
    return NotSent(f"{host} refused the message ({code}). {advice}", False)


# ------------------------------------------------------------------ every channel
class Channels:
    """The phones, Teams and Slack channels and webhooks set up in Settings, each with its own queue."""

    def __init__(self, db: sqlite3.Connection, get_channels, sender=send, every_kind=lambda: True):
        """`get_channels()` gives them from Settings, and `every_kind()` is False in the free edition, which has one phone. Tests swap in their own `sender`."""
        self.db, self.get_channels, self.sender, self.every_kind = db, get_channels, sender, every_kind

    def allowed(self, channels: list[dict], everything: bool | None = None) -> list[dict]:
        """The channels that are used: all of them, or in the free edition the first phone that's switched on."""
        if self.every_kind() if everything is None else everything:
            return channels
        return [channel for channel in channels if channel["kind"] == "phone" and channel["on"]][:1]

    def queue(self, channel: dict) -> Outbox:
        """One channel's queue."""
        return Outbox(self.db, lambda: {**channel, "enabled": channel["on"]}, self.sender, channel["id"])

    def alert(self, alerts: list[Alert], behind, link: str, now: float) -> None:
        """Put some alerts in the queue of every channel that asked for them."""
        for channel in self.allowed(self.get_channels()):
            for batch in batches_for(channel["gets"], alerts):
                self._add(channel, *tell(batch, behind, link, now), now)

    def news(self, subject: str, stories: list[Story], now: float, everyone: bool = False) -> None:
        """Tell everyone who gets everything about something that isn't a fault. `everyone` leaves out nobody, whatever the edition."""
        for channel in self.get_channels() if everyone else self.allowed(self.get_channels()):
            if GETS.get(channel["gets"]) == GETS["all"]:
                self._add(channel, subject, stories, now)

    def _add(self, channel: dict, subject: str, stories: list[Story], now: float) -> None:
        """Write a message the way this channel wants it, and queue it."""
        if channel["on"]:
            self.queue(channel).add([(channel["name"], subject, json.dumps(WRITERS[channel["kind"]](channel, subject, stories)), "")], now)

    async def send_due(self, now: float | None = None) -> int:
        """Try everything that's due, on every channel. One that's stuck doesn't hold up the others."""
        went = 0
        for channel in self.get_channels():
            went += await self.queue(channel).send_due(now)
        return went

    async def test(self, channel: dict) -> None:
        """Send a test straight away. Raises NotSent, saying why, if it doesn't go."""
        story = Story("Test from Box Beacon", f"Alerts to {channel['name']} are working.", "news")
        await self.sender(channel, channel["name"], story.title, json.dumps(WRITERS[channel["kind"]](channel, story.title, [story])), "")

    def view(self) -> list[dict]:
        """The channels for Settings. The addresses for Teams, Slack and webhooks work like passwords, so only the site is shown."""
        shown, used = [], self.allowed(self.get_channels())
        for channel in self.get_channels():
            row = {**{name: channel[name] for name in ("id", "kind", "name", "gets", "on")}, "needs_licence": channel["on"] and channel not in used}
            if channel["kind"] == "phone":
                row.update(server=channel["server"], topic=channel["topic"], token_saved=bool(channel["token"]), link=phone_link(channel))
            else:
                row["site"] = urlsplit(channel["url"]).hostname
            shown.append({**row, "status": self.queue(channel).status()})
        return shown


def phone_link(channel: dict) -> str:
    """An address that opens the ntfy app on an Android phone, listening to this channel's name."""
    parts = urlsplit(channel["server"])
    return f"ntfy://{parts.netloc}/{channel['topic']}?display={quote('Box Beacon')}" + ("&secure=false" if parts.scheme == "http" else "")


def check_channel(given: dict, old: dict | None, check_web_address) -> dict:
    """Check what was typed about a channel, and make the entry for it. An empty address keeps the one that was saved."""
    text = lambda name: str(given.get(name) or "").strip()  # noqa: E731
    kind = old["kind"] if old else text("kind")
    if kind not in KINDS:
        raise ValueError("Choose a phone, Teams, Slack or a webhook.")
    name = " ".join(text("name").split()) or KINDS[kind]
    if len(name) > 40 or re.search(r"[\x00-\x1f<>]", name):
        raise ValueError("Give it a name of up to 40 characters, e.g. Sam's phone.")
    if given.get("gets") not in GETS or given["gets"] == "none":
        raise ValueError("Choose what it gets: everything, critical and down, down only, or only if nobody responds.")
    entry = {"id": old["id"] if old else "a-" + secrets.token_hex(4), "kind": kind, "name": name, "gets": given["gets"], "on": bool(given.get("on", True))}
    if kind == "phone":
        server = check_web_address(text("server") or (old["server"] if old else NTFY), "https://ntfy.sh")
        token = text("token") or (old["token"] if old and old["server"] == server else "")
        if token and not TOKEN.match(token):
            raise ValueError("That doesn't look like an ntfy access token. Copy the whole of it, with no spaces.")
        topic = text("topic") or (old["topic"] if old else made_up_topic())
        if not TOPIC.match(topic):
            raise ValueError("The name to listen to is 8 to 64 letters, numbers, dashes and underscores.")
        return {**entry, "server": server, "topic": topic, "token": token}
    url = text("url") or (old["url"] if old else "")
    return {**entry, "url": check_hook(kind, url)}


def check_hook(kind: str, url: str) -> str:
    """Check the address for Teams, Slack or a webhook."""
    example = {"teams": "the address Teams gave you when you made the workflow", "slack": "https://hooks.slack.com/services/...", "webhook": "http://192.168.1.101:8123/api/webhook/..."}[kind]
    try:
        parts = urlsplit(url)
        fine = parts.scheme in ("http", "https") and parts.hostname and "@" not in parts.netloc and (parts.port is None or parts.port > 0)
    except ValueError:
        fine = False
    if not fine or len(url) > 2000 or re.search(r"[\s<>\"]", url):
        raise ValueError(f"That isn't a web address. Paste {example}.")
    if kind != "webhook" and parts.scheme != "https":
        raise ValueError(f"The address starts with https://. Paste {example}.")
    if kind == "slack" and not parts.hostname.endswith((".slack.com", ".slack-gov.com")):
        raise ValueError(f"Slack's addresses look like {example}")
    if kind == "teams" and parts.hostname.endswith(".webhook.office.com"):
        raise ValueError("That's one of the old Teams connectors, which Microsoft switched off in May 2026. Make a new address with the Workflows app in Teams.")
    return url
