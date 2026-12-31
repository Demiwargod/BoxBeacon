"""
The machines that let Box Beacon update them, and how one says yes.

What it does:
    A machine is only ever updated if somebody has said yes on the machine
    itself, by pasting a line there. That puts a small helper on it
    (agents/updates/), which joins with a one-time code and is given a
    certificate of its own, as a secure agent is (app/secure_agents.py).

    No password for the machine is ever asked for or kept. The helper asks Box
    Beacon whether it's its turn; Box Beacon can't reach into the machine. Its
    certificate opens one door on the agent port, /v1/updates, and nothing else.

    Saying "take it back" cancels the certificate. The next time the helper
    asks, it's told, and it hands the machine its own updates back and stops.

    The list is kept in the "secure-agents" folder, beside the key that signed
    the certificates. Starting that over forgets both.

What uses it: app/main.py, app/agent_listener.py and app/api_update_controller.py.
What it needs: app/secure_agents.py for the key, and app/pki.py.
"""

from __future__ import annotations

import hmac
import json
import secrets
import time
from pathlib import Path

from cryptography import x509

from . import pki
from .files import read_json
from .pi_installer import NOT_OURS, checked_line, fingerprint_of
from .secure_agents import CODE_LIFETIME, MAX_WRONG_CODES, WRONG_CODE_WINDOW, AgentError, SecureAgents, _hash, tidy_one_time_code

FOLDER = Path(__file__).parent.parent / "agents" / "updates"
PROGRAMS = {"linux": FOLDER / "boxbeacon_updates.py", "windows": FOLDER / "boxbeacon-updates.ps1"}
MOST = 500


class TakenBack(AgentError):
    """The machine may no longer be updated. The helper hands its updates back when it hears this."""

    def __init__(self):
        """410 means "gone for good", which nothing else on this port answers."""
        super().__init__("Box Beacon doesn't update this machine any more.", 410)


class UpdateHelpers:
    """Which machines have said yes."""

    def __init__(self, secure: SecureAgents):
        """`secure` has the key that signs the certificates, and the address machines use."""
        self.secure = secure
        self.wrong_codes: list[float] = []
        self.kept: dict = read_json(secure.folder / "update-helpers.json")[0]

    # ------------------------------------------------------------------ the list
    @property
    def all(self) -> dict[str, dict]:
        """Every machine that has said yes, or has a line waiting to be pasted. Forgotten if the key was started over."""
        key = self.secure.state["fingerprint"] if self.secure.is_set_up else ""
        if self.kept.get("key") != key:
            self.kept = {"key": key, "helpers": {}, "gone": {}}
        return self.kept["helpers"]

    def _save(self) -> None:
        """Write it down."""
        self.secure._write("update-helpers.json", json.dumps(self.kept, indent=2))

    def of(self, device_id: str) -> dict | None:
        """The helper on one machine, if it has said yes."""
        return next((h for h in self.all.values() if h["device"] == device_id and h["status"] == "active"), None)

    def allowed(self) -> set[str]:
        """The machines that have said yes, by the names Box Beacon has for them."""
        return {h["device"] for h in self.all.values() if h["status"] == "active"}

    # ------------------------------------------------------------------ saying yes
    def ask(self, device_id: str, name: str, system: str, now: float | None = None) -> str:
        """Make a one-time code for a machine. An older one for the same machine stops working."""
        now = now or time.time()
        if not self.secure.is_set_up:
            raise AgentError("Turn on secure agents first: press Set up in Settings, Agents. It takes a minute, and gives you a recovery code to keep.", 409)
        if not self.secure.state.get("address"):
            raise AgentError("First save the address machines use to reach Box Beacon, in Settings, Agents.", 409)
        if system not in PROGRAMS:
            raise AgentError("Box Beacon can't update this kind of machine yet. It can update a Windows PC, a Raspberry Pi, and Linux machines that use apt, such as Debian and Ubuntu.", 409)
        if self.of(device_id):
            raise AgentError(f"{name} has already said yes.", 409)
        if len(self.all) >= MOST:
            raise AgentError(f"Box Beacon can update up to {MOST} machines.", 409)
        for ident in [h["id"] for h in self.all.values() if h["device"] == device_id]:
            del self.all[ident]
        code = f"{secrets.randbelow(10**9):09d}"
        code = f"{code[:3]}-{code[3:6]}-{code[6:]}"
        helper = {"id": "up-" + secrets.token_hex(6), "device": device_id, "name": name, "system": system, "status": "waiting", "code_hash": _hash(code), "code_expires": now + CODE_LIFETIME,
                  "serial": "", "new_serial": "", "cert_expires": None, "joined": None}
        self.all[helper["id"]] = helper
        self._save()
        return code

    def line(self, code: str, system: str) -> str:
        """The line to paste on the machine. It holds the program's fingerprint, and Box Beacon's own, so it can't be fooled into joining something else."""
        server, own, sent = self.secure.dashboard_url(), self.secure.state["fingerprint"], fingerprint_of(self.program(system))
        if system == "windows":   # the file name is in double quotes because the Windows temp folder can contain spaces
            return (f"$c='{code}'; $f=\"$env:TEMP\\boxbeacon-updates.ps1\"; iwr {server}/api/enrol/updates/windows -Headers @{{'X-Enrol-Code'=$c}} -UseBasicParsing "
                    f"-OutFile $f; if ((Get-FileHash $f).Hash -eq '{sent}') {{ powershell -ExecutionPolicy Bypass -File $f "
                    f"-Install -Server {server} -Code $c -Fingerprint '{own}' }} else {{ throw '{NOT_OURS}' }}")
        return checked_line(f"{server}/api/enrol/updates/{system}", code, sent) + f" install --server {server} --code {code} --fingerprint '{own}' --program {sent}"

    @staticmethod
    def program(system: str) -> str:
        """The helper itself, as it's sent."""
        return PROGRAMS[system].read_text(encoding="utf-8")

    def find_waiting(self, code: str, now: float | None = None) -> dict:
        """The machine a code was made for, or a refusal. Wrong ones are counted, so nobody can try them all."""
        now = now or time.time()
        self.wrong_codes = [t for t in self.wrong_codes if now - t < WRONG_CODE_WINDOW]
        if len(self.wrong_codes) >= MAX_WRONG_CODES:
            raise AgentError("Too many wrong codes were tried. Wait 10 minutes, then make a new line.", 429)
        wanted = _hash(tidy_one_time_code(code))
        for helper in self.all.values():
            if helper["status"] == "waiting" and hmac.compare_digest(helper["code_hash"], wanted):
                if now > helper["code_expires"]:
                    raise AgentError(f"The line for {helper['name']} only works for an hour. Make a new one in Box Beacon.", 403)
                return helper
        self.wrong_codes.append(now)
        raise AgentError("That code isn't right, or it was already used. Make a new line in Box Beacon.", 403)

    def join(self, code: str, csr_pem: str | dict, now: float | None = None) -> dict:
        """The helper swaps its code for a certificate, made for a key that never leaves the machine."""
        now = now or time.time()
        helper = self.find_waiting(code, now)
        try:
            cert = pki.sign_pc_certificate(self.secure.agent_key(), self.secure.ca_cert(), pki.read_request(csr_pem), helper["id"])
        except ValueError as problem:
            raise AgentError(str(problem)) from None
        helper.update(status="active", serial=format(cert.serial_number, "x"), new_serial="", cert_expires=pki.expires(cert), joined=now, code_hash="", code_expires=None)
        self._save()
        return {"name": helper["name"], "certificate": pki.pem(cert), "ca_certificate": pki.pem(self.secure.ca_cert()), "report_url": self.secure.report_url()}

    # ------------------------------------------------------------------ after that
    def take_back(self, device_id: str) -> None:
        """Stop updating a machine. Its certificate is cancelled, but it's still told so when it next asks."""
        for helper in [h for h in self.all.values() if h["device"] == device_id]:
            for serial in filter(None, (helper["serial"], helper["new_serial"])):
                self.kept["gone"][serial] = (helper["cert_expires"] or time.time()) + 86400
            del self.all[helper["id"]]
        self._save()

    def who_is(self, cert_der: bytes | None, now: float | None = None) -> dict:
        """The machine a certificate belongs to. The connection has already checked that our key signed it, and that it hasn't run out."""
        if not cert_der:
            raise AgentError("No certificate was sent.", 403)
        cert, now = x509.load_der_x509_certificate(cert_der), now or time.time()
        serial, names = format(cert.serial_number, "x"), cert.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)
        helper = self.all.get(str(names[0].value) if names else "")
        self.kept["gone"] = {s: until for s, until in self.kept["gone"].items() if until > now}
        if serial in self.kept["gone"] and not helper:
            raise TakenBack
        if not helper or helper["status"] != "active":
            raise AgentError("This certificate isn't for updates.", 403)
        if serial == helper["new_serial"]:   # it has started using its renewed one
            helper.update(serial=serial, new_serial="", cert_expires=pki.expires(cert))
            self._save()
        elif serial != helper["serial"]:
            raise AgentError("This certificate has been replaced by a newer one. Make a new line in Box Beacon.", 403)
        return helper

    def renew_due(self, helper: dict, now: float | None = None) -> bool:
        """True when its certificate runs out within 30 days."""
        return (helper["cert_expires"] or 0) - (now or time.time()) < pki.RENEW_WITHIN_DAYS * 86400

    def renew(self, helper: dict, csr_pem: str | dict) -> str:
        """A new certificate. The old one stops working once the new one is used."""
        try:
            cert = pki.sign_pc_certificate(self.secure.agent_key(), self.secure.ca_cert(), pki.read_request(csr_pem), helper["id"])
        except ValueError as problem:
            raise AgentError(str(problem)) from None
        helper["new_serial"] = format(cert.serial_number, "x")
        self._save()
        return pki.pem(cert)
