"""
The weekly report: last week in a few plain sentences, and what needs doing this week.

What it does:
    Takes everything Box Beacon knows about the last seven days and says it
    the way a person would: what went wrong and for how long, how the internet
    and the power were, and what's new on the network. Then a short list of
    jobs, most pressing first: things still broken, updates that have waited
    too long, systems their makers have stopped fixing, certificates and disks
    about to run out.

    It goes by email on Monday at 8:00 to everyone ticked for it in Settings,
    Alerts, and it's always on the Reports page. Good weeks are short.

What uses it: app/main.py and app/api_reports.py.
What it needs: nothing but the facts it's given, and app/mailer.py for the
email's frame.
"""

from __future__ import annotations

import time
from html import escape

from .issues import LEVELS, spell
from .mailer import page

WEEK = 7 * 86400
SEND_AT = 8                 # o'clock, on Monday
OVERDUE = 14 * 86400        # a security update that has waited longer than this has waited too long
CERTIFICATE_SOON = 30       # days
PLAN_AHEAD = 60             # days before a maker stops fixing something
MOST_JOBS = 12
ABOUT_UPDATES = {"Firmware", "Updates", "Restart", "Reboot"}


def and_list(names: list[str], most: int = 3) -> str:
    """Names the way they're said: "A", "A and B", "A, B and 4 more"."""
    names = list(dict.fromkeys(names))
    if len(names) > most:
        return f"{', '.join(names[:most - 1])} and {len(names) - most + 1} more"
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1]))) if names else ""


def count(n: int, one: str, many: str = "") -> str:
    """"1 update" or "3 updates", with small numbers as words at the start of a sentence left to the caller."""
    return f"{n} {one if n == 1 else many or one + 's'}"


def day_name(ts: float) -> str:
    """The day something happened, e.g. "Tuesday"."""
    return time.strftime("%A", time.localtime(ts))


def since(ts: float, now: float) -> str:
    """How long something has been going on, e.g. "since yesterday" or "for 20 days"."""
    days = (time.mktime((*time.localtime(now)[:3], 12, 0, 0, 0, 0, -1)) - time.mktime((*time.localtime(ts)[:3], 12, 0, 0, 0, 0, -1))) / 86400
    return "since today" if days < .5 else "since yesterday" if days < 1.5 else f"since {day_name(ts)}" if days < 6.5 else f"for {spell(now - ts)}"


def a_date(ts: float) -> str:
    """A date in a sentence, e.g. "2 January"."""
    clock = time.localtime(ts)
    return f"{clock.tm_mday} {time.strftime('%B', clock)}"


def write_week(facts: dict, now: float) -> dict:
    """The report: {"from", "to", "subject", "lines": [{"kind", "text"}], "jobs": [{"kind", "text", "link"}], "issues": [...]}."""
    start = now - WEEK
    issues = [i for i in facts["issues"] if (i["closed"] or now) > start and i["opened"] < now]
    lines = [went_wrong(issues, now), *internet(facts["internet"], facts["internet_before"]), *power(facts["power"]), *joined(facts["arrivals"], start)]
    jobs = to_do(facts, issues, now)
    broke = sum(i["opened"] > start for i in issues)
    subject = "Your week: " + (f"{count(broke, 'thing')} went wrong" if broke else "all quiet") + (f", {len(jobs)} to do" if jobs else "")
    length = lambda i: (i["closed"] or now) - i["opened"]  # noqa: E731
    return {"from": start, "to": now, "subject": subject, "lines": lines, "jobs": jobs[:MOST_JOBS], "more_jobs": max(0, len(jobs) - MOST_JOBS), "watching": facts["watching"],
            "issues": sorted(({**{name: i[name] for name in ("id", "device_name", "check_name", "detail", "level", "status", "opened", "closed", "owner")}, "seconds": length(i)} for i in issues),
                             key=lambda i: (i["status"] != "open", -LEVELS[i["level"]], -i["seconds"]))[:60]}


def went_wrong(issues: list[dict], now: float) -> dict:
    """The first sentence or two: how much broke, whether it's over, and the worst of it."""
    fresh = [i for i in issues if i["opened"] > now - WEEK]
    still = [i for i in issues if i["status"] == "open"]
    if not issues:
        return {"kind": "ok", "text": "Nothing went wrong."}
    if not fresh:
        return {"kind": "warn", "text": f"Nothing new went wrong. {count(len(still), 'older problem')} {'is' if len(still) == 1 else 'are'} still open: {and_list([i['device_name'] for i in still])}."}
    devices = len({i["device_name"] for i in fresh})
    text = f"{count(len(fresh), 'thing')} went wrong" + (f" on {count(devices, 'device')}" if devices < len(fresh) else "") + "."
    text += " All of them are over." if not still and len(fresh) > 1 else " It's over." if not still else f" {len(still)} still {'needs' if len(still) == 1 else 'need'} somebody: {and_list([i['device_name'] for i in still])}."
    if down := [i for i in fresh if i["level"] == "down" and i["closed"]]:
        worst = max(down, key=lambda i: i["closed"] - i["opened"])
        text += f" The longest was {worst['device_name']}, which didn't answer for {spell(worst['closed'] - worst['opened'])} on {day_name(worst['opened'])}."
    return {"kind": "crit" if any(i["level"] != "warn" for i in still) else "warn" if still else "ok", "text": text}


def internet(this: dict | None, before: dict | None) -> list[dict]:
    """How the internet was, against the week before."""
    if not this or not this["watched"]:
        return []
    if not this["count"]:
        text = "The internet didn't drop once."
    else:
        text = f"The internet dropped {'once' if this['count'] == 1 else 'twice' if this['count'] == 2 else str(this['count']) + ' times'}, for {spell(max(60, this['seconds']))}{' in all' if this['count'] > 1 else ''}."
        if before and before["watched"] > WEEK * 0.9:
            text += " That's better than the week before." if this["seconds"] < before["seconds"] * 0.7 else " That's worse than the week before." if this["seconds"] > before["seconds"] * 1.3 + 60 else ""
    if this["down"]:
        text += f" It's usually {this['down']:.0f} Mb/s down and {this['up']:.0f} up."
    return [{"kind": "ok" if this["seconds"] < 300 else "warn", "text": text}]


def power(cuts: list[dict]) -> list[dict]:
    """Any power cuts, and what never came back."""
    lines = []
    for cut in cuts[:3]:
        clock = lambda ts: time.strftime("%H:%M", time.localtime(ts))  # noqa: E731
        gone = and_list([d["name"] for d in cut["gone"]])
        lines.append({"kind": "warn" if gone else "news", "text": f"The power was off on {day_name(cut['went'])} from {clock(cut['went'])} to {clock(cut['back'])}. " + (f"{gone} {'hasn' if len(cut['gone']) == 1 else 'haven'}'t come back." if gone else "Everything came back.")})
    return lines


def joined(arrivals: list[dict], start: float) -> list[dict]:
    """New things on the network, and whether anybody knows them."""
    fresh = [a for a in arrivals if a["at"] > start]
    if not fresh:
        return []
    strangers = [a["name"] for a in fresh if a["unknown"]]
    waiting = len(fresh) - len(strangers)
    text = f"{count(len(fresh), 'new device')} joined that nobody has claimed yet: {and_list([a['name'] for a in fresh])}." if waiting else f"{count(len(strangers), 'new device')} joined that nobody recognises: {and_list(strangers)}."
    return [{"kind": "warn" if strangers else "news", "text": text}]


def to_do(facts: dict, issues: list[dict], now: float) -> list[dict]:
    """The jobs for this week, most pressing first."""
    jobs = []
    add = lambda rank, kind, text, link: jobs.append((rank, {"kind": kind, "text": text, "link": link}))  # noqa: E731
    gone = {i["device_name"] for i in issues if i["status"] == "open" and i["level"] == "down"}
    waiting = {u["name"] for u in facts["updates"] if u["why"] in ("security", "restart", "update")}
    for i in issues:
        # Something that isn't answering has one job: get it back. And updates have a line of their own.
        if i["status"] != "open" or (i["level"] != "down" and i["device_name"] in gone) or (i["check_name"] in ABOUT_UPDATES and i["device_name"] in waiting):
            continue
        what = "It hasn't answered" if i["level"] == "down" else f"{i['check_name'].rstrip(':')}: {i['detail'].rstrip('.')},"
        add({"down": 0, "crit": 1, "warn": 4}[i["level"]], i["level"], f"Look at {i['device_name']}. {what} {since(i['opened'], now)}.", f"issues/{i['id']}")
    security = [u for u in facts["updates"] if u["why"] == "security" and not u["skipped"]]
    late = [u for u in security if u["since"] and now - u["since"] > OVERDUE]
    if security:
        text = f"Install the security updates on {and_list([u['name'] for u in security])}."
        add(2 if late else 3, "crit" if late else "warn", text + (f" {and_list([u['name'] for u in late])} {'has' if len({u['name'] for u in late}) == 1 else 'have'} waited more than two weeks." if late else ""), "maintenance/updates")
    for r in facts["too_old"]:
        if r["state"] == "ended":
            add(3, "warn", f"Replace or upgrade {and_list([d['name'] for d in r['devices']])}{f' ({plain})' if (plain := r['what']) else ''}. {r['why']}", "maintenance/old")
        elif r["state"] == "soon" and r["ends"] and r["days"] <= PLAN_AHEAD:
            add(5, "warn", f"Plan for {and_list([d['name'] for d in r['devices']])}. {r['why']}", "maintenance/old")
    if restart := [u["name"] for u in facts["updates"] if u["why"] == "restart" and not u["skipped"]]:
        add(5, "warn", f"Restart {and_list(restart)} to finish {'its' if len(set(restart)) == 1 else 'their'} updates.", "maintenance/updates")
    for c in facts["certificates"]:
        if c["expires"] and c["expires"] - now < CERTIFICATE_SOON * 86400:
            over = c["expires"] < now
            add(1 if over else 3, "crit" if over else "warn", f"Renew the certificate for {c['name']}: it {'ran' if over else 'runs'} out on {a_date(c['expires'])}.", "certificates")
    for name, link, disk, days in facts["filling"]:
        add(2 if days < 7 else 4, "warn", f"Make some room on {name}: {disk} is full in about {count(max(1, days), 'day')}.", link)
    return [job for _, job in sorted(jobs, key=lambda pair: pair[0])]


# ------------------------------------------------------------------ as an email
COLOURS = {"ok": "#28824c", "news": "#2458c6", "warn": "#b97f00", "crit": "#cf3a34", "down": "#cf3a34"}


def email(report: dict, link: str) -> tuple[str, str, str]:
    """The report as an email: (subject, plain text, HTML)."""
    line = lambda kind, words: (f'<tr><td style="vertical-align:top;padding:6px 10px 6px 0;color:{COLOURS[kind]};font-size:17px;line-height:1.4">&#9679;</td>'  # noqa: E731
                                f'<td style="padding:6px 0;font-size:15px;line-height:1.5">{words}</td></tr>')
    heading = lambda words: f'<p style="margin:16px 0 4px;font-size:16px;font-weight:700">{words}</p>'  # noqa: E731
    table = lambda rows: f'<table role="presentation" cellspacing="0" cellpadding="0" style="margin:0 0 6px">{"".join(rows)}</table>'  # noqa: E731
    dates = f"{a_date(report['from'])} to {a_date(report['to'])}"
    html = f'<p style="margin:0 0 4px;color:#56627a;font-size:13px">{dates}. Watching {count(report["watching"], "device")}.</p>' + heading("Last week") + table([line(entry["kind"], escape(entry["text"])) for entry in report["lines"]])
    text = [f"Last week, {dates}", "", *(f"- {entry['text']}" for entry in report["lines"]), ""]
    html += heading("This week")
    if report["jobs"]:
        html += table([line(job["kind"], (f'<a href="{escape(link)}/#{escape(job["link"])}" style="color:#14202f">{escape(job["text"])}</a>' if link else escape(job["text"]))) for job in report["jobs"]])
        text += ["This week", "", *(f"- {job['text']}" for job in report["jobs"])]
    else:
        html += table([line("ok", "Nothing needs doing.")])
        text += ["This week", "", "- Nothing needs doing."]
    if report["more_jobs"]:
        html += f'<p style="margin:0 0 8px;color:#56627a;font-size:13px">And {report["more_jobs"]} more, on the Reports page.</p>'
        text += [f"- And {report['more_jobs']} more, on the Reports page."]
    if link:
        html += f'<p style="margin:14px 0 6px"><a href="{escape(link)}/#reports/week" style="color:#2458c6;font-weight:600">See the whole report</a></p>'
        text += ["", f"See the whole report: {link}/#reports/week"]
    return report["subject"], "\n".join([*text, "", "Box Beacon. Produced by Demi War Gods Software."]), page(html)


def due(sent: str, now: float) -> str:
    """The name of this week, e.g. "2026-W52", if it's Monday after 8:00 and it hasn't gone yet. Otherwise "". """
    clock = time.localtime(now)
    this = time.strftime("%G-W%V", clock)
    return this if clock.tm_wday == 0 and clock.tm_hour >= SEND_AT and this != sent else ""
