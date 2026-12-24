"""
A certificate you bring yourself, for the https addresses people open.

What it does:
    Box Beacon can make its own certificate (see app/local_tls.py), but every
    device then has to be told to trust it. If you have a domain name, you can
    get a certificate that browsers trust already, from Let's Encrypt for
    example. Put its two files where Box Beacon can read them and it uses them
    for every https address a browser opens: the dashboard's and the wall
    screen's.

        <config folder>/certs/fullchain.pem   the certificate, and who signed it
        <config folder>/certs/privkey.pem     its private key

    BOXBEACON_CERT_FILE and BOXBEACON_KEY_FILE in .env name other files.

    Box Beacon only reads them. It never asks for a certificate or renews one:
    whatever keeps yours up to date copies the new files in and restarts Box
    Beacon.

    If a certificate was given and can't be used, the https addresses stay
    closed and the log and Settings say which file and why. Box Beacon's own
    certificate is never put in its place without anyone knowing.

    A certificate for *.example.com doesn't say which name people use. Box Beacon
    notices that by itself, from the screens and browsers that open it (NameInUse).

What uses it: app/main.py, when it opens the https ports.
What it needs: the cryptography library (installed with PyJWT[crypto]).
"""

from __future__ import annotations

import ssl
import time
from pathlib import Path

from cryptography import x509

DAY = 86400


class OwnCertificate:
    """The certificate somebody has given Box Beacon, if they have."""

    def __init__(self, folder: str | Path, cert_file: str = "", key_file: str = ""):
        """`folder` is where the two files are looked for, unless they're named one by one."""
        self.folder = Path(folder)
        self.named = bool(cert_file or key_file)
        self.cert_file = Path(cert_file or self.folder / "fullchain.pem")
        self.key_file = Path(key_file or self.folder / "privkey.pem")
        self.problem = ""          # why it can't be used, in words
        self.names: list[str] = []  # what it covers, such as *.example.com
        self.expires: float | None = None
        self._read_at: tuple | None = None  # which files were read last, to notice new ones

    def given(self) -> bool:
        """True when somebody has set one up: by naming the files, or by making the folder for them."""
        return self.named or self.folder.is_dir()

    def _files_now(self) -> tuple:
        """What the two files look like at this moment: when each was changed, and how big it is."""
        found = []
        for file in (self.cert_file, self.key_file):
            try:
                about = file.stat()
                found.append((about.st_mtime_ns, about.st_size))
            except OSError:
                found.append(None)
        return tuple(found)

    def changed(self) -> bool:
        """True when the files aren't the ones that were read last."""
        return self._files_now() != self._read_at

    def load(self) -> ssl.SSLContext | None:
        """Read the two files. Gives an https setup ready to use, or None with `problem` saying what's wrong."""
        self.problem, self.names, self.expires, self._read_at = "", [], None, self._files_now()
        for file in (self.cert_file, self.key_file):
            try:
                file.read_bytes()
            except OSError as why:
                return self._cannot(f"{file} can't be read ({why.strerror or why}).")
        try:
            cert = x509.load_pem_x509_certificate(self.cert_file.read_bytes())
            self.names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        except (ValueError, x509.ExtensionNotFound):
            return self._cannot(f"{self.cert_file} isn't a certificate with names in it.")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            # The empty password matters: without one, a locked key would stop everything and wait for somebody to type.
            tls.load_cert_chain(self.cert_file, self.key_file, password="")
        except (ssl.SSLError, OSError, ValueError):
            return self._cannot(f"{self.key_file} isn't the private key for {self.cert_file}, or it has a password on it.")
        self.expires = cert.not_valid_after_utc.timestamp()
        if self.expires < time.time():
            self.problem = f"{self.cert_file} ran out on {cert.not_valid_after_utc:%d %b %Y}, so browsers will refuse it."
            print(f"[https] ERROR: {self.problem}")
        return tls

    def _cannot(self, why: str) -> None:
        """Say why it can't be used, in the log and for Settings."""
        self.problem = f"{why} The https addresses are closed until it's put right."
        print(f"[https] ERROR: {self.problem} Box Beacon's own certificate has not been used in its place.")

    def describe(self) -> str:
        """One line for the log: which certificate it is, what it's for and until when."""
        return f"yours, {self.cert_file}, for {', '.join(self.names)}, until {time.strftime('%d %b %Y', time.localtime(self.expires))}"

    def covers(self, address: str) -> bool:
        """True when a browser would accept this certificate at an address. A star stands for one part of a name, never two."""
        address = str(address).lower().rstrip(".")
        return any(address == name.lower() or (name.startswith("*.") and address.partition(".")[2] == name[2:].lower())
                   for name in self.names)


class NameInUse:
    """The name people open something by, noticed from what they open.

    The first one noticed is kept for as long as anybody uses it, so two people
    with two names don't keep changing it. A new one takes over once the old one
    hasn't been used for a day.
    """

    def __init__(self, get, save):
        """`get()` gives the name kept now, or "", and `save(name)` keeps another one."""
        self.get, self.save, self.last_used = get, save, time.time()

    def saw(self, name: str, now: float | None = None) -> None:
        """Somebody opened it by this name just now."""
        now = now or time.time()
        kept = self.get()
        if kept and kept != name and now - self.last_used < DAY:
            return
        if kept != name:
            self.save(name)
        self.last_used = now
