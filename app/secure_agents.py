"""
Secure agents: the list of PCs and Macs allowed to report, and how one joins it.
In this file "PC" means a Windows PC or a Mac: both join and report the same way.

What it does:
    * sets up the agent key from a new recovery code (shown once), or restores
      it from a code typed in;
    * adds a PC: makes a one-time code that works once, for an hour;
    * enrols a PC: checks its one-time code and signs a unique certificate
      for the key the PC made itself;
    * checks the certificate on every report, so a removed PC is refused at once;
    * renews a PC's certificate before it runs out.

    Everything is kept in the "secure-agents" folder inside the data folder,
    readable only by Box Beacon. The recovery code itself is never kept, only a
    fingerprint of it, so nobody can view it again.

What uses it: app/main.py (the Settings API and enrolment) and app/agent_listener.py (reports).
What it needs: app/pki.py and app/files.py, and a data folder it can write to.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path

from cryptography import x509

from . import pki
from .files import read_json, write_private
from .pi_installer import NOT_OURS, checked_line, fingerprint_of

CODE_LIFETIME = 60 * 60          # a one-time code works for an hour
MAX_WRONG_CODES = 10             # after this many wrong codes in WRONG_CODE_WINDOW, enrolment pauses
WRONG_CODE_WINDOW = 10 * 60
MAX_PCS = 500
SAVE_EVERY = 10 * 60             # how often to write down when PCs last reported, if nothing else has changed
SYSTEMS = {"windows": "Windows PC", "mac": "Mac"}
NAME = re.compile(r"^[^\x00-\x1f<>]{1,60}$")
# Something PCs can reach Box Beacon at: an IP address or a name, optionally with the dashboard's port.
ADDRESS = re.compile(r"^([A-Za-z0-9][A-Za-z0-9.-]{0,252})(?::(\d{1,5}))?$")


class AgentError(Exception):
    """A problem to show to the person or the PC. `status` is the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _hash(code: str) -> str:
    """One-time codes are kept as a hash, so the file alone can't be used to enrol a PC."""
    return hashlib.sha256(b"enrol:" + code.encode()).hexdigest()


def tidy_one_time_code(text: str) -> str:
    """'418 207-935' -> '418-207-935'; anything else is returned unchanged and simply won't match."""
    digits = "".join(ch for ch in str(text) if ch.isdigit())
    return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}" if len(digits) == 9 else str(text)


class SecureAgents:
    """The agent key, Box Beacon's agent certificate, and the PCs that may report."""

    def __init__(self, data_dir: str | Path, agent_port: int = 8443):
        """Load what was saved before, if anything. `agent_port` is the port PCs connect to."""
        self.folder = Path(data_dir) / "secure-agents"
        self.state_file = self.folder / "agents.json"
        self.agent_port = agent_port
        self.wrong_codes: list[float] = []   # when wrong one-time codes were tried, to slow down guessing
        self.state = {"set_up_at": None, "code_fingerprint": "", "fingerprint": "", "address": "",
                      "restored_at": None, "pcs": {}, "revoked": {}}
        self.state.update(read_json(self.state_file)[0])
        self.saved_at = 0.0  # when the state was last written
        self._key = None   # the agent key, read from disk when first needed

    # ------------------------------------------------------------------ saving
    def _file(self, name: str) -> Path:
        return self.folder / name

    def _write(self, name: str, text: str) -> None:
        """Write one file so only Box Beacon can read it, in a folder only Box Beacon can open."""
        self.folder.mkdir(parents=True, exist_ok=True)
        os.chmod(self.folder, 0o700)
        write_private(self._file(name), text)

    def save(self) -> None:
        """Save the list of PCs and the rest of the state."""
        self._write("agents.json", json.dumps(self.state, indent=2))
        self.saved_at = time.time()

    # ------------------------------------------------------------------ the agent key
    @property
    def is_set_up(self) -> bool:
        return bool(self.state["set_up_at"]) and self._file("agent-key.pem").exists()

    def agent_key(self):
        if self._key is None:
            self._key = pki.load_key(self._file("agent-key.pem").read_text(encoding="utf-8"))
        return self._key

    def ca_cert(self) -> x509.Certificate:
        return pki.load_cert(self._file("agent-ca.pem").read_text(encoding="utf-8"))

    def _install_key(self, code: str) -> None:
        """Work out the agent key from a code, and make the certificates that go with it."""
        key = pki.agent_key_from_code(code)
        ca = pki.make_ca_certificate(key)
        self._key = key
        self._write("agent-key.pem", pki.pem(key))
        self._write("agent-ca.pem", pki.pem(ca))
        self.state["code_fingerprint"] = pki.code_fingerprint(code)
        self.state["fingerprint"] = pki.key_fingerprint(key.public_key())
        self.state["set_up_at"] = time.time()
        self.make_server_certificate()

    def set_up(self) -> str:
        """Turn on secure agents with a brand-new recovery code, and return the code. It is never kept."""
        if self.is_set_up:
            raise AgentError("Secure agents are already set up. To begin again with a new code, use Start over.", 409)
        code = pki.new_recovery_code()
        self._install_key(code)
        self.save()
        return code

    def restore(self, code: str) -> None:
        """Bring back the agent key from the recovery code, so PCs set up before trust this Box Beacon again."""
        try:
            code = pki.normalise_code(code)
        except ValueError as problem:
            raise AgentError(str(problem)) from None
        if self.is_set_up:
            if hmac.compare_digest(pki.code_fingerprint(code), self.state["code_fingerprint"]):
                return  # the same code: nothing to do
            raise AgentError("Secure agents are already set up with a different code. "
                             "Use Start over first if you really want to replace it.", 409)
        self._install_key(code)
        self.state["restored_at"] = time.time()
        self.save()

    def start_over(self) -> None:
        """Forget the agent key and every PC. PCs must be added again with a new code."""
        shutil.rmtree(self.folder, ignore_errors=True)
        address = self.state.get("address", "")
        self._key = None
        self.state = {"set_up_at": None, "code_fingerprint": "", "fingerprint": "", "address": address,
                      "restored_at": None, "pcs": {}, "revoked": {}}
        self.save()

    def check_code(self, code: str) -> bool:
        """True if this is the recovery code in use (for "check my saved copy")."""
        try:
            fingerprint = pki.code_fingerprint(code)
        except ValueError:
            return False
        return self.is_set_up and hmac.compare_digest(fingerprint, self.state["code_fingerprint"])

    # ------------------------------------------------------------------ Box Beacon's own certificate
    def make_server_certificate(self) -> None:
        """Make Box Beacon's certificate for the agent connection (at set-up, and before it runs out)."""
        host = self.address_parts()[0]
        key, cert = pki.make_server_certificate(self.agent_key(), self.ca_cert(), [host] if host else [])
        self._write("server-key.pem", pki.pem(key))
        # The agent key's certificate goes after Box Beacon's, so a PC gets the whole chain.
        self._write("server-cert.pem", pki.pem(cert) + pki.pem(self.ca_cert()))

    def certificate_due(self) -> bool:
        """True when Box Beacon's own certificate is missing, or runs out within 30 days."""
        try:
            cert = pki.load_cert(self._file("server-cert.pem").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True
        return pki.expires(cert) - time.time() < pki.RENEW_WITHIN_DAYS * 86400

    def server_certificate_files(self) -> tuple[Path, Path, Path]:
        """Box Beacon's certificate, its key and the agent key's certificate, renewed first if needed."""
        if self.certificate_due():
            self.make_server_certificate()
        return self._file("server-cert.pem"), self._file("server-key.pem"), self._file("agent-ca.pem")

    # ------------------------------------------------------------------ the address PCs use
    def address_parts(self) -> tuple[str, int | None]:
        """The saved address split into host and dashboard port, e.g. ('192.168.1.50', 8080)."""
        match = ADDRESS.match(self.state.get("address") or "")
        if not match:
            return "", None
        return match.group(1), int(match.group(2)) if match.group(2) else None

    def set_address(self, text: str) -> None:
        """Save the address PCs use to reach Box Beacon on your network, e.g. 192.168.1.50:8080."""
        text = str(text or "").strip().removeprefix("http://").removeprefix("https://").rstrip("/")
        match = ADDRESS.match(text)
        if not match or (match.group(2) and not 1 <= int(match.group(2)) <= 65535):
            raise AgentError(f"'{text}' isn't an address. Use the IP address of the machine Box Beacon runs on, "
                             "with the dashboard's port if it isn't 80, e.g. 192.168.1.50:8080.")
        self.state["address"] = text
        self.save()
        if self.is_set_up:
            self.make_server_certificate()  # so the certificate names the new address

    def dashboard_url(self) -> str:
        host, port = self.address_parts()
        return f"http://{host}" + (f":{port}" if port and port != 80 else "")

    def report_url(self) -> str:
        host, _ = self.address_parts()
        return f"https://{host}:{self.agent_port}"

    # ------------------------------------------------------------------ PCs
    def pcs(self) -> dict:
        return self.state["pcs"]

    def _need_set_up(self) -> None:
        if not self.is_set_up:
            raise AgentError("Turn on secure agents first: press Set up in Settings → Agents.", 409)

    def _check_name(self, name: str, except_id: str = "") -> str:
        name = str(name or "").strip()
        if not NAME.match(name):
            raise AgentError("Give it a name of 1 to 60 characters, e.g. Office PC.")
        for pc in self.pcs().values():
            if pc["name"].casefold() == name.casefold() and pc["id"] != except_id:
                raise AgentError(f"There is already a PC called {pc['name']}. Choose another name.")
        return name

    def _new_code(self, pc: dict) -> str:
        """Give a waiting PC a fresh one-time code, and return it. Only its hash is kept."""
        code = f"{secrets.randbelow(10**9):09d}"
        code = f"{code[:3]}-{code[3:6]}-{code[6:]}"
        pc["code_hash"] = _hash(code)
        pc["code_expires"] = time.time() + CODE_LIFETIME
        return code

    def add_pc(self, name: str, system: str = "windows") -> tuple[dict, str]:
        """Add a PC or Mac waiting to be installed. Returns it and its one-time code (shown once)."""
        self._need_set_up()
        if system not in SYSTEMS:
            raise AgentError("Choose a Windows PC or a Mac.")
        if not self.state.get("address"):
            raise AgentError("First save the address PCs use to reach Box Beacon, e.g. 192.168.1.50:8080.")
        if len(self.pcs()) >= MAX_PCS:
            raise AgentError(f"Box Beacon can watch up to {MAX_PCS} PCs. Remove one you no longer use first.")
        pc = {"id": "pc-" + secrets.token_hex(6), "name": self._check_name(name), "system": system, "status": "waiting",
              "added_at": time.time(), "serial": "", "new_serial": "", "cert_expires": None,
              "last_report": None, "hostname": "", "os": "", "ip": ""}
        code = self._new_code(pc)
        self.pcs()[pc["id"]] = pc
        self.save()
        return pc, code

    def new_code(self, pc_id: str) -> str:
        """A fresh one-time code for a PC that hasn't been installed yet (the old one stops working)."""
        pc = self._pc(pc_id)
        if pc["status"] != "waiting":
            raise AgentError(f"{pc['name']} is already installed. To install it again, remove it and add it again.", 409)
        code = self._new_code(pc)
        self.save()
        return code

    def rename(self, pc_id: str, name: str) -> dict:
        pc = self._pc(pc_id)
        pc["name"] = self._check_name(name, except_id=pc_id)
        self.save()
        return pc

    def remove(self, pc_id: str) -> dict:
        """Remove a PC. Its certificates are cancelled at once: it can't report again, even with its old files."""
        pc = self._pc(pc_id)
        until = (pc.get("cert_expires") or time.time()) + 86400
        for serial in (pc.get("serial"), pc.get("new_serial")):
            if serial:
                self.state["revoked"][serial] = until
        del self.pcs()[pc_id]
        self.save()
        return pc

    def _pc(self, pc_id: str) -> dict:
        pc = self.pcs().get(pc_id)
        if not pc:
            raise AgentError("That PC isn't in the list any more. Close Settings and open it again.", 404)
        return pc

    # ------------------------------------------------------------------ enrolment (the PC joining)
    def _slow_down_guessing(self, now: float) -> None:
        self.wrong_codes = [t for t in self.wrong_codes if now - t < WRONG_CODE_WINDOW]
        if len(self.wrong_codes) >= MAX_WRONG_CODES:
            raise AgentError("Too many wrong codes were tried, so adding PCs is paused for 10 minutes. "
                             "Wait, then try again with a new code from Settings.", 429)

    def find_waiting(self, code: str, now: float | None = None) -> dict:
        """The waiting PC this one-time code belongs to, or AgentError. Wrong codes are counted."""
        now = now or time.time()
        self._slow_down_guessing(now)
        wanted = _hash(tidy_one_time_code(code))
        for pc in self.pcs().values():
            # compare_digest takes the same time however much of the code is right.
            if pc["status"] == "waiting" and hmac.compare_digest(pc.get("code_hash", ""), wanted):
                if now > pc.get("code_expires", 0):
                    raise AgentError(f"The code for {pc['name']} ran out after an hour. "
                                     "Make a new one in Settings → Agents.", 403)
                return pc
        self.wrong_codes.append(now)
        raise AgentError("That code isn't right, or it was already used. Check it, or make a new one in Settings.", 403)

    def enrol(self, code: str, csr_pem: str | dict, hostname: str = "", now: float | None = None) -> dict:
        """A PC joins: check its one-time code, then sign a certificate for its own key.

        Returns everything the PC needs: its certificate, the agent key's
        certificate and fingerprint (to check Box Beacon by), and where to report.
        """
        self._need_set_up()
        now = now or time.time()
        pc = self.find_waiting(code, now)
        try:
            csr = pki.read_request(csr_pem)
        except ValueError as problem:
            raise AgentError(str(problem)) from None
        cert = pki.sign_pc_certificate(self.agent_key(), self.ca_cert(), csr, pc["id"])
        pc.update(status="active", serial=format(cert.serial_number, "x"), new_serial="",
                  cert_expires=pki.expires(cert), enrolled_at=now, code_hash="", code_expires=None,
                  hostname=str(hostname)[:64])
        self.save()
        return {"pc_id": pc["id"], "name": pc["name"], "certificate": pki.pem(cert),
                "ca_certificate": pki.pem(self.ca_cert()), "fingerprint": self.state["fingerprint"],
                "report_url": self.report_url()}

    # ------------------------------------------------------------------ reports
    def who_is(self, cert_der: bytes | None, now: float | None = None) -> dict:
        """The PC a certificate belongs to, or AgentError(403) if it may not report.

        The encrypted connection has already checked the certificate was signed by the
        agent key and hasn't run out. Here: has it been cancelled, or replaced?
        """
        if not cert_der:
            raise AgentError("No certificate was sent. Install the agent again from Settings.", 403)
        cert = x509.load_der_x509_certificate(cert_der)
        serial = format(cert.serial_number, "x")
        now = now or time.time()
        self.state["revoked"] = {s: until for s, until in self.state["revoked"].items() if until > now}
        if serial in self.state["revoked"]:
            raise AgentError("This certificate has been cancelled: the PC was removed from Box Beacon, or it now has "
                             "a newer certificate. To watch the PC again, add it again in Settings.", 403)
        common_names = cert.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)
        pc_id = str(common_names[0].value) if common_names else ""
        pc = self.pcs().get(pc_id)
        if pc is None:
            # Signed by our agent key but not in the list: Box Beacon was restored
            # from the recovery code, and this PC is coming back by itself.
            if len(self.pcs()) >= MAX_PCS or not pc_id.startswith("pc-"):
                raise AgentError("This PC isn't in Box Beacon's list. Add it again in Settings.", 403)
            pc = {"id": pc_id, "name": pc_id, "status": "active", "added_at": now, "serial": serial,
                  "new_serial": "", "cert_expires": pki.expires(cert), "last_report": None, "system": "",
                  "hostname": "", "os": "", "ip": "", "came_back": True}
            self.pcs()[pc_id] = pc
            self.save()
        elif serial == pc.get("new_serial"):
            # The PC has started using its renewed certificate: cancel the old one.
            if pc.get("serial"):
                self.state["revoked"][pc["serial"]] = (pc.get("cert_expires") or now) + 86400
            pc.update(serial=serial, new_serial="", cert_expires=pki.expires(cert))
            self.save()
        elif serial != pc.get("serial"):
            raise AgentError("This certificate has been replaced by a newer one. Install the agent again from Settings.", 403)
        return pc

    def record_report(self, pc: dict, payload: dict, received: float) -> None:
        """Remember when a PC last reported and what it is, for the list in Settings.

        Every PC says hello every minute or two, and writing wears an SD card out, so
        the file is only written when something else has changed or every 10 minutes.
        """
        about = {name: value for name, value in pc.items() if name != "last_report"}
        pc["last_report"] = received
        pc["hostname"] = str(payload.get("hostname") or pc.get("hostname") or "")[:64]
        pc["os"] = str(payload.get("os") or "")[:80]
        if not pc.get("system"):  # added before Macs could join, or back after a restore: go by what it says it runs
            pc["system"] = "mac" if pc["os"].startswith("macOS") else "windows"
        pc["ip"] = str(payload.get("ip") or "")[:45]
        if pc.get("came_back") and pc["name"] == pc["id"] and pc["hostname"]:
            pc["name"] = pc["hostname"]  # a PC back after a restore takes its computer name until renamed
        if about != {name: value for name, value in pc.items() if name != "last_report"} or time.time() - self.saved_at >= SAVE_EVERY:
            self.save()

    def renew_due(self, pc: dict, now: float | None = None) -> bool:
        """True when a PC's certificate runs out within 30 days, so it should ask for a new one."""
        expires = pc.get("cert_expires") or 0
        return expires - (now or time.time()) < pki.RENEW_WITHIN_DAYS * 86400

    def renew(self, pc: dict, csr_pem: str | dict) -> str:
        """Sign a new certificate for a PC that is already trusted. The old one stops working once the new one is used."""
        try:
            csr = pki.read_request(csr_pem)
        except ValueError as problem:
            raise AgentError(str(problem)) from None
        cert = pki.sign_pc_certificate(self.agent_key(), self.ca_cert(), csr, pc["id"])
        if pc.get("new_serial"):
            self.state["revoked"][pc["new_serial"]] = pki.expires(cert) + 86400  # an earlier renewal never used
        pc["new_serial"] = format(cert.serial_number, "x")
        self.save()
        return pki.pem(cert)

    # ------------------------------------------------------------------ what the Settings window shows
    def view(self, listener: dict | None = None, now: float | None = None) -> dict:
        """Everything the Settings window shows. No keys, codes or hashes."""
        now = now or time.time()
        pcs = []
        for pc in self.pcs().values():
            waiting = pc["status"] == "waiting"
            pcs.append({
                "id": pc["id"], "name": pc["name"], "status": pc["status"], "system": pc.get("system") or "windows",
                "code_expired": waiting and now > (pc.get("code_expires") or 0),
                "cert_expires": pc.get("cert_expires"), "renew_due": not waiting and self.renew_due(pc, now),
                "last_report": pc.get("last_report"), "hostname": pc.get("hostname", ""),
                "os": pc.get("os", ""), "ip": pc.get("ip", ""), "came_back": bool(pc.get("came_back")),
            })
        return {
            "set_up": self.is_set_up,
            "set_up_at": self.state["set_up_at"],
            "restored_at": self.state.get("restored_at"),
            "fingerprint": self.state["fingerprint"] if self.is_set_up else "",
            "address": self.state.get("address", ""),
            "agent_port": self.agent_port,
            "pcs": pcs,
            "listener": listener or {},
        }

    def install_line(self, code: str, system: str, program: str) -> str:
        """The one line to paste: into Terminal on a Mac, or PowerShell (as administrator) on a PC.

        `program` is the agent, as it will be sent. It's about to be trusted with the
        whole computer, and it comes over the network unencrypted, so its
        fingerprint is in the line: if anyone changed it on the way, it isn't run.
        The other fingerprint is Box Beacon's own, so that it only ever reports here.
        """
        server, own, sent = self.dashboard_url(), self.state["fingerprint"], fingerprint_of(program)
        if system == "mac":
            # Run straight from the network, never from a file in /tmp that someone else could swap.
            return checked_line(f"{server}/api/enrol/mac", code, sent) + f" install --server {server} --code {code} --fingerprint '{own}' --program {sent}"
        # The file name is in double quotes because the Windows temp folder can contain spaces.
        return (f"$c='{code}'; $f=\"$env:TEMP\\boxbeacon-agent.ps1\"; iwr {server}/api/enrol/windows -Headers @{{'X-Enrol-Code'=$c}} -UseBasicParsing "
                f"-OutFile $f; if ((Get-FileHash $f).Hash -eq '{sent}') {{ powershell -ExecutionPolicy Bypass -File $f "
                f"-Install -Server {server} -Code $c -Fingerprint '{own}' }} else {{ throw '{NOT_OURS}' }}")
