"""
What it means: every kind of problem Box Beacon can show, in plain words.

What it does:
    A line like "Connection – Getting ready" is right, but it doesn't say much.
    This turns it into what was going on and what to do about it, worded for
    the sort of device it happened to: an access point, a switch, a printer.

    Each entry has what the check's name looks like, what its detail looks
    like, what it means, and what to do. The first one that fits is used, so
    the exact ones come before the general ones. {it} is what the device is.

What uses it: app/episodes.py (pressing an event) and app/api_help_desk.py (an issue).
What it needs: nothing but Python. When a new check is added to Box Beacon, add
what it means here: tests/test_episodes.py looks for any that are missing.
"""

from __future__ import annotations

import re

# What to call a device, by its type (app/device_types.py). Anything else is "device".
WHAT = {"wifi": "access point", "switch": "switch", "firewall": "gateway", "router": "router", "storage": "NAS", "computer": "computer", "server": "machine",
        "printer": "printer", "printer3d": "3D printer", "ups": "UPS", "mobile": "phone", "tablet": "tablet", "phone": "phone", "camera": "camera", "recorder": "recorder",
        "plug": "plug", "smartswitch": "switch", "light": "light", "doorbell": "doorbell", "alarm": "alarm", "speaker": "speaker", "tv": "screen", "hub": "hub",
        "website": "website", "app": "program", "connection": "connection"}

MEANINGS = [
    # ---- UniFi's own words for its gateways, switches and access points
    ("Connection", r"getting ready|provisioning|^adopting", "UniFi was loading this {it}'s settings again. That happens after it restarts, and whenever someone changes a setting in UniFi. Anything joined to it can drop off for a moment.",
     "Nothing, if someone had just changed something in UniFi. If nobody had, the {it} is restarting by itself: check its power, then its cable."),
    ("Connection", r"updating|upgrading", "The {it} was installing new firmware. It restarts at the end, so anything joined to it drops off for a few minutes.",
     "Nothing, unless it lasts more than half an hour."),
    ("Connection", r"interrupted|heartbeat missed", "UniFi had stopped hearing from this {it}, but hadn't given up on it yet. It may have been restarting, or its link was poor.",
     "If it keeps happening, check its cable, or how strong its link is if it's joined to another access point by Wi-Fi."),
    ("Connection", r"isolated", "The {it} was on, but couldn't reach the gateway, so nothing joined to it could reach the network.", "Check the cable, or the access point it's joined through."),
    ("Connection", r"pending adoption", "UniFi has found this {it}, but nobody has set it up yet.", "If it's yours, press Adopt in UniFi."),
    ("Connection", r"adoption (error|failed)", "UniFi tried to take this {it} on, and couldn't.", "Forget it in UniFi, reset it with the small button on its case, then adopt it again."),
    ("Connection", r"being removed", "Someone was removing this {it} from UniFi.", "Nothing."),
    ("Connection", r"^(offline|disconnected)", "UniFi lost touch with this {it}. It had restarted, lost its power or been unplugged, or something between it and UniFi had stopped.",
     "If it keeps happening, check its power and its cable, then whatever it's plugged into."),
    # ---- the internet
    ("Connection", r"^nothing outside answers", "Nothing on the internet answered, though Box Beacon asked three different companies. The line was down, the provider had a fault, or your own router had stopped.",
     "Look at the Internet page: it says whether your router was still there. If it was, tell your provider, and send them that page."),
    ("Response", r"", "The internet answered, but slowly. That's usually a busy line: a big download, a backup or a video call.", "Nothing, unless it lasts. The Internet page shows whether it's worse in the evenings."),
    # ---- battery backups
    ("Mains", r"", "The mains was off at the UPS, so everything plugged into it was running on its battery.", "Check whether the power is off everywhere, or only at that socket. If it won't be back soon, shut down whatever is plugged into the UPS properly."),
    ("Battery health", r"", "The UPS has tested its battery and says it's worn out.", "Fit a new battery. They usually last three to five years."),
    ("Battery", r"not charging", "The battery was low and wasn't filling up again.", "Check the UPS is switched on at the wall. If it is, the battery or its charger may have failed."),
    ("Load", r"", "A lot was plugged into the UPS, close to the most it can take.", "Move something that can do without a battery, such as a printer, to an ordinary socket."),
    # ---- things people told us
    ("Unknown device", r"", "Something joined your network, and nobody recognised it.", "Go to where it's connected and see what's there. If nobody owns it, change your Wi-Fi password, or unplug it."),
    ("Reported", r"", "Someone reported this by hand, so no reading can say when it's over.", "Deal with it, then press Resolve."),
    # ---- switches
    ("Connection", r"has nothing on it", "The port this switch is plugged into had no link. The switch was off, or its cable was out.", "Check its power, then the cable between the two."),
    ("Connection", r"^everything behind it", "This switch can't be asked anything, but everything plugged into it went quiet at once, so it's most likely the switch itself.", "Check its power, then its cable."),
    ("Connection", r"^not answering", "The {it} didn't answer when Box Beacon asked. It was off, restarting or unplugged, or answering questions (SNMP) had been switched off on it.",
     "Check its power and its cable. If it's on, look at its SNMP settings."),
    ("Ports", r"", "Data was getting damaged on the way through a port. That's nearly always a bad cable or a loose plug.", "Swap the cable on that port for a new one."),
    # ---- not getting an answer from something Box Beacon signs in to
    ("Connection|API", r"rejected|login failed|HTTP 40[13]", "It was there, but wouldn't accept Box Beacon's key or password. It may have been changed.", "Put the new one in Settings, Connections."),
    ("Connection|API", r"no answer in time", "It was asked, but didn't answer in time. It may have been busy or restarting.", "Nothing, unless it lasts or keeps happening."),
    ("Connection|API", r"refused", "The machine was there, but the program on it wasn't listening. It was stopped, or still starting.", "If it lasts, check that the program is running, and that the port is right in Settings."),
    ("Connection|API|Reachable", r"name not found", "Its name couldn't be looked up. That's a fault with your name server (DNS), not with the {it}.", "Check whatever looks up names on your network, such as your router or AdGuard."),
    ("Connection|API|Reachable", r"can't connect", "Nothing answered at its address. It was off, restarting or off the network.", "Check it's on. If it is, check its address hasn't changed."),
    ("Connection|API|Reachable", r"TLS|certificate", "It answered, but its security certificate wasn't one that Box Beacon trusts.", "For something on your own network, turn off certificate checking for it. For a website, renew the certificate."),
    ("Connection|API|Reachable", r"hung up", "It answered, then cut the connection short. It was probably restarting.", "Nothing, unless it keeps happening."),
    ("Data", r"", "Box Beacon couldn't reach whatever tells it about this {it}, so it didn't know how it was. The {it} itself may have been fine.", "Look at what else happened at the same time: that's where the fault is."),
    ("Connection|API", r"", "Box Beacon couldn't get a proper answer from it.", "If it lasts, check it's on, and that its settings in Box Beacon are right."),
    # ---- simple checks
    ("Reachable", r"^no reply", "It didn't answer when Box Beacon called it. It was off, asleep, restarting or off the network.", "Check it's on. On Wi-Fi, a weak signal does this too."),
    ("Reachable", r"can't look names up", "The DNS server was on, but couldn't look names up, so anything that uses it couldn't open websites or find other machines. It had stopped working properly, or couldn't reach the servers it asks.",
     "Check the internet is working first. If it is, restart the program on it, such as AdGuard or Pi-hole, then look at the upstream servers in its settings."),
    ("Reachable", r"won't look names up", "The DNS server answered, but refused the question. It isn't set to answer this part of your network, or it has no other server to ask.",
     "Look in its settings for who may use it, and for its upstream servers. If it only knows names of your own, see 'ask' in config.example.yaml."),
    ("Reachable", r"only answers over TCP", "The DNS server answered, but not the usual way. PCs and phones ask over UDP, so most of them would have got nothing.",
     "Check that UDP port 53 is open on it, as well as TCP. In Docker the two are listed separately, and it's easy to miss one."),
    ("Lost questions", r"", "Some questions to this DNS server got lost on the way, and had to be asked again. Each one makes a website slow to open. That's nearly always the connection to it, not the server.",
     "If it's on Wi-Fi, give it a cable. If it has one, try another cable, then another port on the switch."),
    ("Reachable", r"^port \d+", "Nothing answered on that port. The program behind it had stopped or was restarting, or the whole {it} was off.", "Check the {it} is on, then that the program is running."),
    ("Reachable", r"HTTP 5\d\d", "The {it} answered with an error of its own: something behind the page wasn't working.", "Look at the log of whatever runs the page."),
    ("Reachable", r"HTTP 4\d\d", "The server answered, but said the page wasn't there, or wasn't allowed.", "Check the address is right. If it needs a login, watch its port instead of its page."),
    ("Reachable", r"no answer in time", "It didn't answer in time. It was very busy, restarting, or its connection was poor.", "Nothing, unless it lasts or keeps happening."),
    ("Reachable", r"", "It couldn't be reached.", "Check it's on, and that its address is right."),
    ("Latency", r"", "It answered, but slowly. A busy connection, a weak Wi-Fi signal or a busy machine does this.", "Nothing, unless it lasts. Then check how strong its Wi-Fi is, or what else is using the connection."),
    # ---- agents
    ("Agent|Reports", r"", "The Box Beacon agent on it stopped reporting. The {it} was off, asleep, restarting or off the network.", "If it's on and online, restart it, or check that the agent is running."),
    (r".* filling up", r"", "Box Beacon has watched this disk for a few weeks. It fills a little every day, and at this rate it will be full soon. A full disk stops things working.",
     "Clear something out, move something off it, or get a bigger one, while there's still time."),
    ("CPU", r"", "Its processor was very busy.", "A few minutes is normal. If it goes on, look at what's running on it."),
    ("Memory", r"", "It was nearly out of memory, which makes everything on it slow.", "If it goes on, close or restart whatever is using the most, or give it more."),
    (r".*temp(erature)?|Throttling", r"", "It was hotter than it should be, so it may have slowed itself down.", "Check nothing is blocking its vents, and clean out any dust."),
    ("Power", r"right now|now -", "It wasn't getting enough power at that moment. That can damage what's on its card or drive.", "Use the power supply that was made for it, and a short, thick cable."),
    ("Power", r"", "At some point since it was switched on, it didn't get enough power.", "Use the power supply that was made for it. This clears the next time it restarts."),
    ("Reboot|Restart", r"", "Updates are in place, but only take effect once it restarts.", "Restart it when it suits you."),
    ("Services", r"", "Something that should run in the background had stopped.", "Restart that service, or the whole {it}, and look in its log for why."),
    ("Docker", r"restarting", "A container kept stopping and starting again, so whatever it does wasn't working.", "Look at its log: docker logs, then its name."),
    ("Docker health", r"", "A container was running, but its own test of itself was failing.", "Restart it. If that doesn't help, look at its log: docker logs, then its name."),
    ("Docker", r"", "Something was wrong with Docker on it.", "See the containers on its own page."),
    ("Critical events|System errors|Event log", r"", "Windows wrote more errors in its log than usual.", "Open Event Viewer, then Windows Logs, System, and look at that time."),
    ("Defender", r"off", "Windows wasn't checking for viruses.", "Turn on real-time protection in Windows Security."),
    ("Defender", r"", "Its list of known viruses was out of date.", "Run Windows Update."),
    ("Battery", r"", "The battery holds much less than when it was new.", "Plan to replace it."),
    ("Network", r"", "Its network connection was making errors: a damaged cable, or a weak Wi-Fi signal.", "Try another cable or port, or move it nearer the access point."),
    # ---- storage
    (r"Disk \d+ SMART|Drive .*", r"", "The drive says it isn't healthy, or it's nearly worn out.", "Make sure there's a backup today, and replace the drive soon."),
    (r"(Disk|Volume|Pool) .*", r"", "It's nearly full. Once it is, programs stop working and backups fail.", "Delete or move something you don't need."),
    ("System health", r"", "The NAS says that something about itself needs a look.", "Sign in to the NAS: its own notices say what."),
    (r"Fan .*", r"", "A fan had stopped, or was about to fail.", "Replace it before the drives get too hot."),
    ("Firmware", r"", "There's a newer version of the software inside it.", "Install it when a short restart suits you."),
    # ---- Home Assistant and UniFi as a whole
    ("Unavailable entities", r"", "Home Assistant couldn't reach some of the things it looks after.", "Open Home Assistant and see which. A flat battery is the usual reason."),
    ("Log errors", r"", "Home Assistant wrote more errors in its log than usual.", "In Home Assistant, open Settings, System, Logs."),
    ("Updates", r"", "There are updates waiting in Home Assistant.", "Install them when it suits you."),
    ("Devices online", r"", "One or more of UniFi's own devices was offline.", "Look at what else happened at the same time: the one that's offline is there."),
    ("WAN|Internet", r"", "UniFi says the internet connection wasn't working properly.", "If it lasts, restart the router from your provider, then ring them."),
    ("LAN|Wi-Fi", r"", "UniFi says that part of the network wasn't right. Usually one of its devices was offline.", "Look at what else happened at the same time."),
    # ---- printers, certificates
    ("Printer", r"jam|out of|needs paper|open|full|missing|too (hot|cold)|drum", "The printer had stopped until someone went to it.", "It says what's wrong in the line above. Its own screen says how to put it right."),
    ("Printer", r"", "The printer wanted someone to look at it.", "Its own screen says why."),
    (r".* (toner|ink|drum)|Toner|Ink|Drum", r"", "It's nearly used up.", "Order a new one now, so it's there when this one runs out."),
    ("Certificate", r"", "The security certificate runs out soon, has run out, or isn't trusted. Once it has, browsers show a warning instead of the site.", "Renew it, or find out why it hasn't renewed itself."),
]
READY = [(re.compile(check, re.IGNORECASE), re.compile(detail, re.IGNORECASE), means, do) for check, detail, means, do in MEANINGS]


def split(summary: str) -> tuple[str, str]:
    """The check and its detail from a line such as "Connection – Offline (+2 more)": ("Connection", "Offline")."""
    check, _, detail = re.sub(r" \(\+\d+ more\)$", "", str(summary or "")).partition(" – ")
    return check, detail


def explain(check: str, detail: str, type_key: str) -> dict:
    """What a problem means and what to do about it, {"means", "do"}, for this sort of device. Both are "" if it isn't one we know."""
    what = WHAT.get(type_key, "device")
    for name, about, means, do in READY:
        if name.fullmatch(check.strip()) and about.search(detail):
            return {"means": means.format(it=what), "do": do.format(it=what)}
    return {"means": "", "do": ""}
