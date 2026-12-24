"""
Website certificates: how long each one has left.

What it does:
    Connects to each website or device the way a browser would, reads the
    certificate it shows, and works out the days left, who issued it and
    whether a browser would trust it. Amber 14 days before it runs out and red
    3 days before, unless changed on the Certificates screen.

    It checks the websites you add, and by itself anything Box Beacon already
    reaches over https: UniFi, Home Assistant, QNAPs and web checks. Kit such
    as a NAS usually signs its own certificate, which browsers warn about; for
    those only the date counts. A website you add should be trusted, so there
    it's a problem.

    The certificate Box Beacon shows is read from the inside, straight from its
    own port. The machine it runs on may not know the name everybody else uses
    for it, and a warning that can't be given is no warning.

    Every certificate is checked four times a day, and at once when you add
    one or press Check now.

What uses it: app/main.py (the Certificates screen, and issues when one is
close to running out).
What it needs: the cryptography package, to read a certificate.
"""

from __future__ import annotations

import asyncio
import re
import secrets
import socket
import ssl
import time
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.x509.oid import NameOID

from .collectors.watched import device_id_of

CHECK_EVERY = 6 * 3600
TRY_AGAIN = 600  # one that couldn't be read is tried again sooner
MAX_SITES = 100
HOST = re.compile(r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$")
# Issuers whose certificates are nearly always renewed by a program, not by a person.
RENEW_THEMSELVES = ("let's encrypt", "google trust", "zerossl", "cloudflare", "buypass", "box beacon")


def check_site(text: str) -> tuple[str, int]:
    """Turn what someone typed (a name or a whole web address) into a host and port, or raise ValueError."""
    text = str(text or "").strip().lower()
    if text.startswith("http://"):
        raise ValueError("That address starts with http://, which has no certificate. Use the https:// one.")
    try:
        parts = urlsplit(text if "://" in text else f"https://{text}")
        host, port = parts.hostname or "", parts.port or 443
    except ValueError:  # a port that isn't a number, or brackets with no address in them
        host, port = "", 0
    if not HOST.match(host) or not 1 <= port <= 65535:
        raise ValueError(f"'{text}' isn't a website. Use its name, e.g. www.example.com, with a port if it needs one.")
    return host, port


def _handshake(host: str, port: int, trusting: bool, at: tuple[str, int] | None = None) -> bytes:
    """Make an encrypted connection and return the certificate shown.

    `trusting` accepts any certificate. `at` is where to connect, when that isn't the name being asked for.
    """
    context = ssl.create_default_context()
    if trusting:
        # Only to read the certificate's date. Nothing is sent, so nothing can be stolen.
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    with socket.create_connection(at or (host, port), timeout=8) as plain, context.wrap_socket(plain, server_hostname=host) as safe:
        return safe.getpeercert(binary_form=True)


def _name(names: x509.Name) -> str:
    """The readable part of who a certificate is from: the organisation, or failing that its common name."""
    for oid in (NameOID.ORGANIZATION_NAME, NameOID.COMMON_NAME):
        found = names.get_attributes_for_oid(oid)
        if found and str(found[0].value).strip():
            return str(found[0].value).strip()[:80]
    return "Unknown"


def look(host: str, port: int, now: float | None = None, at: tuple[str, int] | None = None) -> dict:
    """Read one certificate. Always returns a result: `problem` says what went wrong, if anything did."""
    now = now or time.time()
    found = {"checked": now, "expires": None, "issuer": "", "self_signed": False, "trusted": False, "renewal": "", "problem": ""}
    try:
        cert = x509.load_der_x509_certificate(_handshake(host, port, trusting=True, at=at))
    except socket.gaierror:
        return {**found, "problem": f"No website called {host} was found. Check the name."}
    except (TimeoutError, ConnectionRefusedError):
        return {**found, "problem": f"{host} isn't answering on port {port}."}
    except ssl.SSLError:
        return {**found, "problem": f"{host} answered on port {port}, but not with a certificate."}
    except (OSError, ValueError) as problem:
        return {**found, "problem": f"Couldn't read it ({type(problem).__name__})."}
    issuer = _name(cert.issuer)
    found.update(expires=cert.not_valid_after_utc.timestamp(), issuer=issuer, self_signed=cert.issuer == cert.subject)
    try:
        _handshake(host, port, trusting=False, at=at)
        found["trusted"] = True
    except ssl.SSLCertVerificationError as problem:
        reason = str(problem.verify_message or "").lower()
        found["why_not"] = ("It's for a different name" if "mismatch" in reason or "hostname" in reason else
                            "It has run out" if "expired" in reason else "It isn't from an authority browsers trust")
    except OSError:
        found["why_not"] = "It couldn't be checked"
    if found["self_signed"]:
        found["issuer"] = "Itself (self-signed)"
    renews = any(word in issuer.casefold() for word in RENEW_THEMSELVES)
    left = (found["expires"] - now) / 86400
    # These are replaced with about a third of their life left, so one this close has probably stopped renewing.
    found["renewal"] = ("Should have renewed itself by now" if renews and left < 15 else
                        "Renews itself" if renews else "Renew by hand")
    return found


def judge(site: dict, found: dict | None, amber: int, red: int, now: float) -> tuple[str, str]:
    """A certificate's level and what to say about it: ("ok" | "warn" | "crit" | "unknown", words)."""
    if not found:
        return "unknown", "Not checked yet"
    if found["expires"] is None:
        return ("crit" if site["added"] else "unknown"), found["problem"]
    left = int((found["expires"] - now) // 86400)
    if left < 0:
        gone = round((now - found["expires"]) / 86400) if left < -1 else 0
        return "crit", f"The certificate ran out {gone} day{'' if gone == 1 else 's'} ago" if gone else "The certificate has run out"
    words = f"The certificate runs out in {left} day{'' if left == 1 else 's'}" if left else "The certificate runs out today"
    if left <= red:
        return "crit", words
    if site["added"] and not found["trusted"]:
        return "warn", f"Browsers will warn about it: {found.get('why_not', 'it is not trusted').lower()}"
    return ("warn", words) if left <= amber else ("ok", words)


class Certificates:
    """The websites being checked, and what was found last time."""

    def __init__(self, get_settings, get_automatic, reader=look):
        """`get_settings()` gives the saved sites and limits; `get_automatic()` the https addresses already in use.

        One in use can say "at", where to connect instead of its name; "where", what to show in place of its address;
        and "problem", when it's known already that something is wrong with it.
        """
        self.get_settings, self.get_automatic, self.reader = get_settings, get_automatic, reader
        self.found: dict[str, dict] = {}  # "host:port" -> what look() said

    def sites(self) -> list[dict]:
        """Everything to check: the websites people added, then what's already watched over https."""
        in_use, out, seen = self.get_automatic(), [], set()
        inside = {(s["host"], s["port"]): {"at": s["at"]} for s in in_use if s.get("at")}  # Box Beacon's own, for when somebody adds it as well
        for site in [{**s, **inside.get((s["host"], s["port"]), {}), "added": True} for s in self.get_settings()["sites"]] + \
                    [{"id": "", **s, "added": False} for s in in_use]:
            where = site.get("where") or f"{site['host']}:{site['port']}"
            if where not in seen:
                seen.add(where)
                out.append({**site, "where": where})
        return out

    def forget(self, where: str) -> None:
        """Read this one again soon: it has just been replaced."""
        self.found.pop(where, None)

    async def check(self, only: str = "", now: float | None = None, everything: bool = False) -> None:
        """Check every certificate that's due, or just the one at `only`, or `everything`, straight away.

        What was found last time stays until there's something newer, so a device never looks unknown in between.
        """
        now = now or time.time()

        def is_due(where: str) -> bool:
            """True if this one hasn't been read for long enough."""
            last = self.found.get(where) or {}
            return now - last.get("checked", 0) >= (TRY_AGAIN if last.get("problem") else CHECK_EVERY)

        due = [s for s in self.sites() if not s.get("problem") and (s["where"] == only if only else everything or is_due(s["where"]))]
        # A few at a time: enough to be quick, not so many that a small machine notices.
        for start in range(0, len(due), 8):
            batch = due[start:start + 8]
            results = await asyncio.gather(*(asyncio.to_thread(self.reader, s["host"], s["port"], **({"at": s["at"]} if s.get("at") else {})) for s in batch))
            self.found.update({s["where"]: result for s, result in zip(batch, results)})

    def verdict(self, where: str, now: float | None = None) -> tuple[str, str]:
        """The level and words for one website that was added, for its card."""
        limits = self.get_settings()
        return judge({"added": True}, self.found.get(where), limits["amber"], limits["red"], now or time.time())

    def rows(self, now: float | None = None) -> list[dict]:
        """What the Certificates screen shows, soonest to run out first; ones that couldn't be read come first of all."""
        now, limits = now or time.time(), self.get_settings()
        out = []
        for site in self.sites():
            found = None if site.get("problem") else self.found.get(site["where"])
            level, words = ("crit", site["problem"]) if site.get("problem") else judge(site, found, limits["amber"], limits["red"], now)
            out.append({"id": site["id"], "where": site["where"], "name": site["name"], "added": site["added"], "level": level,
                        "words": words, "expires": (found or {}).get("expires"), "issuer": (found or {}).get("issuer", ""),
                        "renewal": (found or {}).get("renewal", ""), "checked": (found or {}).get("checked"),
                        "device_id": device_id_of(site["id"]) if site["added"] else f"cert:{site['where']}"})
        return sorted(out, key=lambda row: (row["expires"] is not None, row["expires"] or 0, row["name"].casefold()))


def new_site(name: str, address: str, sites: list[dict]) -> dict:
    """Check a website being added and return it ready to save, or raise ValueError."""
    host, port = check_site(address)
    if len(sites) >= MAX_SITES:
        raise ValueError(f"Box Beacon can check up to {MAX_SITES} websites. Remove one first.")
    if any(site["host"] == host and site["port"] == port for site in sites):
        raise ValueError(f"{host} is already on the list.")
    name = str(name or "").strip()[:60] or host
    return {"id": "c-" + secrets.token_hex(4), "name": name, "host": host, "port": port}
