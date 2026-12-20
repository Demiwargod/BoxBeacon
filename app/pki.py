"""
The certificates that let Windows agents talk only to your Box Beacon.

What it does:
    * makes the recovery code, a random code shown once at set-up;
    * turns that code into the "agent key" (a private certificate authority).
      The same code always gives the same key, which is what makes a restore
      possible: type the code into a rebuilt Box Beacon and every PC trusts it again;
    * makes Box Beacon's own certificate for the encrypted agent connection;
    * signs a unique certificate for each PC from the request the PC sends.
      The PC's private key never leaves the PC.

What uses it: app/secure_agents.py.
What it needs: the `cryptography` package (already installed with PyJWT[crypto]).
"""

from __future__ import annotations

import datetime
import hashlib
import ipaddress
import secrets

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

# Letters and digits that can't be mistaken for each other when read aloud or
# copied by hand: no 0/O, 1/I/L or U/V. 30 symbols, so each one is worth ~4.9 bits.
ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
RANDOM_LENGTH = 20   # 20 random symbols: about 98 bits, far too many to guess
CHECK_LENGTH = 4     # 4 more symbols that catch typing mistakes
GROUP = 4            # shown in groups of 4: BB7Q-K4MX-...

# Slows down every attempt to work the key out from a guessed code: about a
# tenth of a second each time, which is nothing once but a lot a billion times.
SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}
KEY_SALT = b"Box Beacon agent key v1"

CA_NAME = "Box Beacon agent key"
SERVER_DAYS = 730
PC_DAYS = 365
RENEW_WITHIN_DAYS = 30


def _check_symbols(random_part: str) -> str:
    """The 4 check symbols for a code: taken from a hash of the random part."""
    digest = hashlib.sha256(b"check:" + random_part.encode()).digest()
    return "".join(ALPHABET[b % len(ALPHABET)] for b in digest[:CHECK_LENGTH])


def _grouped(symbols: str) -> str:
    """'ABCDEFGH' -> 'ABCD-EFGH'."""
    return "-".join(symbols[i:i + GROUP] for i in range(0, len(symbols), GROUP))


def new_recovery_code() -> str:
    """A fresh random recovery code, for example BB7Q-K4MX-92TD-WF3N-H8PZ-6RCL."""
    random_part = "".join(secrets.choice(ALPHABET) for _ in range(RANDOM_LENGTH))
    return _grouped(random_part + _check_symbols(random_part))


def normalise_code(text: str) -> str:
    """Tidy a recovery code someone typed, and check it, or raise ValueError saying what's wrong.

    Spaces, dashes and small letters are fine. Returns the code in its usual grouped form.
    """
    symbols = "".join(ch for ch in str(text).upper() if ch not in " -\t\r\n")
    wrong = sorted({ch for ch in symbols if ch not in ALPHABET})
    if wrong:
        raise ValueError(f"The recovery code can't contain {', '.join(wrong)}. Check you copied it exactly.")
    if len(symbols) != RANDOM_LENGTH + CHECK_LENGTH:
        raise ValueError(f"The recovery code has {RANDOM_LENGTH + CHECK_LENGTH} letters and numbers; this has {len(symbols)}.")
    if symbols[RANDOM_LENGTH:] != _check_symbols(symbols[:RANDOM_LENGTH]):
        raise ValueError("That recovery code has a typing mistake in it. Check each group carefully.")
    return _grouped(symbols)


def code_fingerprint(code: str) -> str:
    """A one-way fingerprint of the code: enough to recognise it later, useless for working it out."""
    return hashlib.sha256(b"fingerprint:" + normalise_code(code).encode()).hexdigest()


def agent_key_from_code(code: str) -> ec.EllipticCurvePrivateKey:
    """Work out the agent key from the recovery code. The same code always gives the same key."""
    random_part = normalise_code(code).replace("-", "")[:RANDOM_LENGTH]
    seed = hashlib.scrypt(random_part.encode(), salt=KEY_SALT, dklen=48, **SCRYPT)
    # A P-256 private key is just a number between 1 and the curve's order. 48 bytes of
    # seed, folded into that range, gives every number an almost exactly equal chance.
    order = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
    number = int.from_bytes(seed, "big") % (order - 1) + 1
    return ec.derive_private_key(number, ec.SECP256R1())


def key_fingerprint(public_key) -> str:
    """The fingerprint people compare: the first 16 bytes of SHA-256 of the raw public key, in groups.

    For the agent key that's the 65-byte uncompressed point, which Windows also
    gives as PublicKey.EncodedKeyValue.RawData, so the PC can work out the same text.
    """
    if isinstance(public_key, ec.EllipticCurvePublicKey):
        raw = public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    else:
        raw = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    digest = hashlib.sha256(raw).hexdigest().upper()[:32]
    return " ".join(digest[i:i + 4] for i in range(0, 32, 4))


def same_fingerprint(a: str, b: str) -> bool:
    """True when two fingerprints match, ignoring spaces and capitals."""
    tidy = lambda text: "".join(str(text).split()).upper()  # noqa: E731
    return bool(tidy(a)) and tidy(a) == tidy(b)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _name(common_name: str) -> x509.Name:
    return x509.Name([
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Box Beacon"),
        x509.NameAttribute(NameOID.COMMON_NAME, common_name),
    ])


def make_ca_certificate(agent_key: ec.EllipticCurvePrivateKey) -> x509.Certificate:
    """The agent key's own certificate. PCs keep a copy and only trust what it has signed.

    After a restore this certificate is made again. Its dates and signature differ,
    but its name and key are the same, so certificates the old one signed still check out.
    """
    public = agent_key.public_key()
    now = _now()
    return (
        x509.CertificateBuilder()
        .subject_name(_name(CA_NAME))
        .issuer_name(_name(CA_NAME))
        .public_key(public)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365 * 30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                     crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public), critical=False)
        .sign(agent_key, hashes.SHA256())
    )


def make_server_certificate(agent_key, ca_cert: x509.Certificate, addresses: list[str]) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate]:
    """A fresh key and certificate for Box Beacon's side of the encrypted agent connection."""
    key = ec.generate_private_key(ec.SECP256R1())
    names: list[x509.GeneralName] = [x509.DNSName("boxbeacon")]
    for address in addresses:
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(address)))
        except ValueError:
            if address:
                names.append(x509.DNSName(address))
    now = _now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name("Box Beacon"))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(hours=1))
        .not_valid_after(now + datetime.timedelta(days=SERVER_DAYS))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(agent_key.public_key()), critical=False)
        .sign(agent_key, hashes.SHA256())
    )
    return key, cert


def request_text(sent) -> str:
    """The certificate request as text, however the PC sent it.

    Windows PowerShell 5.1 agents from version 0.7.0 to 1.1.0 send it wrapped
    in an object, {"value": "-----BEGIN ...", "PSPath": ...}, because of how
    Get-Content and ConvertTo-Json work together there. Their renewals must
    still work, so the text is taken out of the wrapper.
    """
    if isinstance(sent, dict):
        sent = sent.get("value", "")
    return sent if isinstance(sent, str) else ""


def read_request(csr_pem) -> x509.CertificateSigningRequest:
    """Check a PC's certificate request, or raise ValueError saying what's wrong with it."""
    try:
        csr = x509.load_pem_x509_csr(request_text(csr_pem).strip().encode())
    except ValueError as problem:
        print(f"[agents] unreadable certificate request: {problem}")
        raise ValueError("The PC sent a certificate request Box Beacon can't read. Run the install line again.") from None
    if not csr.is_signature_valid:
        raise ValueError("The PC's certificate request isn't signed properly. Run the install line again.")
    key = csr.public_key()
    strong = (isinstance(key, rsa.RSAPublicKey) and key.key_size >= 2048) or (
        isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name in ("secp256r1", "secp384r1"))
    if not strong:
        raise ValueError("The PC's key is too weak. Box Beacon needs RSA 2048 or stronger, or ECDSA P-256.")
    return csr


def sign_pc_certificate(agent_key, ca_cert: x509.Certificate, csr: x509.CertificateSigningRequest, pc_id: str) -> x509.Certificate:
    """Sign a certificate for one PC. Box Beacon chooses its name; nothing in the request is copied but the key."""
    now = _now()
    return (
        x509.CertificateBuilder()
        .subject_name(_name(pc_id))
        .issuer_name(ca_cert.subject)
        .public_key(csr.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(hours=1))
        .not_valid_after(now + datetime.timedelta(days=PC_DAYS))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(agent_key.public_key()), critical=False)
        .sign(agent_key, hashes.SHA256())
    )


def pem(item) -> str:
    """A certificate or private key as PEM text (private keys unencrypted: they're kept in a locked file)."""
    if isinstance(item, x509.Certificate):
        return item.public_bytes(serialization.Encoding.PEM).decode()
    return item.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()).decode()


def load_key(text: str):
    """Read a private key saved by pem()."""
    return serialization.load_pem_private_key(text.encode(), password=None)


def load_cert(text: str) -> x509.Certificate:
    """Read a certificate saved by pem()."""
    return x509.load_pem_x509_certificate(text.encode())


def expires(cert: x509.Certificate) -> float:
    """When a certificate runs out, as seconds since 1970."""
    return cert.not_valid_after_utc.timestamp()
