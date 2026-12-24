"""
Box Beacon's own HTTPS certificate for the local network.

What it does:
    Microsoft only sends people back from its sign-in page to https://
    addresses, so signing in with Microsoft Entra on the office network needs
    Box Beacon to answer over HTTPS there too. Public certificate companies
    won't issue a certificate for an address like 192.168.1.50, so Box Beacon
    makes its own:

      - a small certificate authority ("Box Beacon local CA"), made once and
        kept in the data folder. Installing its certificate on a PC or phone
        once tells that device to trust Box Beacon, so the browser stops
        warning. MSPs can push it to PCs with Intune or group policy.
      - a certificate for the addresses typed in Settings (IP addresses and
        names such as boxbeacon.local), signed by that authority. It lasts 397
        days, the most Apple devices accept, and is replaced by itself 30 days
        before it runs out, or straight away when the addresses change.

What uses it: app/main.py, to open the local HTTPS port (8444) and the wall
screen's HTTPS port (8445).
What it needs: the cryptography library (installed with PyJWT[crypto]).
"""

from __future__ import annotations

import datetime
import ipaddress
import os
import re
import ssl
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CA_YEARS = 10
SERVER_DAYS = 397  # Apple devices refuse longer-lived server certificates
RENEW_DAYS = 30  # replace the certificate this long before it runs out
MAX_ADDRESSES = 10
NAME = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")


def check_addresses(given) -> list[str]:
    """Check the addresses typed in Settings: IP addresses or names, one per line or comma.

    Returns them tidied (lower case, no spaces, no repeats). Raises ValueError
    with a message that says what to type instead.
    """
    text = given if isinstance(given, str) else "\n".join(map(str, given)) if isinstance(given, list) else ""
    found: list[str] = []
    for part in re.split(r"[\s,]+", text.strip()):
        part = part.strip().lower().removeprefix("https://").removeprefix("http://").rstrip("/")
        if not part:
            continue
        if ":" in part and not part.count(":") > 1:
            raise ValueError(f"'{part}': leave the port out, just the address, e.g. 192.168.1.50.")
        try:
            part = str(ipaddress.ip_address(part))
        except ValueError:
            if not NAME.match(part):
                raise ValueError(f"'{part}' is not an address. Use an IP address such as 192.168.1.50 "
                                 "or a name such as boxbeacon.local.") from None
        if part not in found:
            found.append(part)
    if not found:
        raise ValueError("Type at least one address people use to reach Box Beacon, e.g. 192.168.1.50.")
    if len(found) > MAX_ADDRESSES:
        raise ValueError(f"Use up to {MAX_ADDRESSES} addresses.")
    return found


def https_link(address: str, port: int | str) -> str:
    """An https address the way people type it: numbers with colons in them get brackets, and 443 is the port nobody types."""
    return f"https://{f'[{address}]' if ':' in address else address}{'' if int(port) == 443 else f':{port}'}"


def _write_private(path: Path, data: bytes) -> None:
    """Write a file only Box Beacon can read: it holds a private key."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(data)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class LocalCertificates:
    """The local certificate authority and the certificate for this Box Beacon's addresses."""

    def __init__(self, data_dir: str | Path):
        """Files live in <data>/tls/: ca.key and server.key are private, the .pem files are certificates."""
        self.folder = Path(data_dir) / "tls"
        self.ca_key_file, self.ca_file = self.folder / "ca.key", self.folder / "ca.pem"
        self.key_file, self.cert_file = self.folder / "server.key", self.folder / "server.pem"

    # ------------------------------------------------------------ the authority
    def _authority(self):
        """Load the local CA, making it the first time it's needed."""
        if self.ca_key_file.exists() and self.ca_file.exists():
            key = serialization.load_pem_private_key(self.ca_key_file.read_bytes(), password=None)
            return key, x509.load_pem_x509_certificate(self.ca_file.read_bytes())
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Box Beacon local CA"),
                          x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Demi War Gods Software")])
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(_now() - datetime.timedelta(minutes=5))
                .not_valid_after(_now() + datetime.timedelta(days=365 * CA_YEARS))
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                             content_commitment=False, key_encipherment=False,
                                             data_encipherment=False, key_agreement=False,
                                             encipher_only=False, decipher_only=False), critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .sign(key, hashes.SHA256()))
        _write_private(self.ca_key_file, key.private_bytes(serialization.Encoding.PEM,
                                                           serialization.PrivateFormat.PKCS8,
                                                           serialization.NoEncryption()))
        self.ca_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        return key, cert

    def ca_pem(self) -> bytes:
        """The CA certificate (public), for people to install on their devices."""
        return self._authority()[1].public_bytes(serialization.Encoding.PEM)

    def ca_fingerprint(self) -> str:
        """The CA certificate's SHA-256 fingerprint, to check the download wasn't swapped."""
        digest = self._authority()[1].fingerprint(hashes.SHA256()).hex().upper()
        return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))

    # ------------------------------------------------------------ the server certificate
    def _current(self):
        """The server certificate on disk, or None."""
        if not (self.cert_file.exists() and self.key_file.exists()):
            return None
        return x509.load_pem_x509_certificate(self.cert_file.read_bytes())

    @staticmethod
    def _names(cert) -> list[str]:
        """The addresses a certificate covers."""
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        return [str(n) for n in san.get_values_for_type(x509.IPAddress)] + san.get_values_for_type(x509.DNSName)

    def needs_new(self, addresses: list[str]) -> bool:
        """True when there's no certificate, it's running out, or it covers different addresses."""
        cert = self._current()
        if cert is None:
            return True
        if cert.not_valid_after_utc - _now() < datetime.timedelta(days=RENEW_DAYS):
            return True
        return sorted(self._names(cert)) != sorted(set(addresses) | {"localhost"})

    def ensure(self, addresses: list[str]) -> None:
        """Make a new server certificate if needed (see needs_new)."""
        if not self.needs_new(addresses):
            return
        ca_key, ca_cert = self._authority()
        key = ec.generate_private_key(ec.SECP256R1())
        names: list[x509.GeneralName] = []
        for address in sorted(set(addresses) | {"localhost"}):
            try:
                names.append(x509.IPAddress(ipaddress.ip_address(address)))
            except ValueError:
                names.append(x509.DNSName(address))
        cert = (x509.CertificateBuilder()
                .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, addresses[0][:64])]))  # 64 letters is the most a certificate allows here
                .issuer_name(ca_cert.subject).public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(_now() - datetime.timedelta(minutes=5))
                .not_valid_after(_now() + datetime.timedelta(days=SERVER_DAYS))
                .add_extension(x509.SubjectAlternativeName(names), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                               critical=False)
                .sign(ca_key, hashes.SHA256()))
        _write_private(self.key_file, key.private_bytes(serialization.Encoding.PEM,
                                                        serialization.PrivateFormat.PKCS8,
                                                        serialization.NoEncryption()))
        # The browser needs the whole chain: this certificate, then the authority's.
        self.cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + self.ca_pem())
        print(f"[https] new certificate for {', '.join(addresses)}")

    def expires(self) -> float | None:
        """When the current server certificate runs out (seconds since 1970), or None."""
        cert = self._current()
        return cert.not_valid_after_utc.timestamp() if cert else None

    def context(self, addresses: list[str]) -> ssl.SSLContext:
        """An HTTPS setup for the local port, with a fresh certificate if one is needed."""
        self.ensure(addresses)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(self.cert_file, self.key_file)
        return tls
