"""
Tests for a certificate you bring yourself: app/own_certificate.py, and how
app/main.py uses it for the https ports.

A pretend certificate company makes the files here, and a "browser" that trusts
only that company opens the real ports. The rule that matters most: when your
certificate can't be used, Box Beacon never quietly shows its own instead.
"""

import datetime
import socket
import ssl

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.own_certificate import OwnCertificate
from app.wall import check_frame_hosts, headers_for
from tests.conftest import HTTPS_PORT, WALL_HTTPS_PORT

NOW = datetime.datetime.now(datetime.timezone.utc)


def named(text: str) -> x509.Name:
    """A certificate's name for somebody."""
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


class Company:
    """A pretend certificate company, which browsers are told to trust."""

    def __init__(self):
        """Its own key and certificate."""
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cert = self._sign("Pretend Certificates Ltd", self.key.public_key(), 365, x509.BasicConstraints(ca=True, path_length=0))

    def _sign(self, name, key, days, constraints, names=()):
        """One certificate, signed by this company."""
        made = (x509.CertificateBuilder().subject_name(named(name)).issuer_name(named("Pretend Certificates Ltd")).public_key(key)
                .serial_number(x509.random_serial_number()).not_valid_before(NOW - datetime.timedelta(days=60))
                .not_valid_after(NOW + datetime.timedelta(days=days)).add_extension(constraints, critical=True))
        made = (made.add_extension(x509.SubjectKeyIdentifier.from_public_key(key), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(self.key.public_key()), critical=False))
        if constraints.ca:
            uses = dict.fromkeys(("content_commitment", "key_encipherment", "data_encipherment", "key_agreement", "encipher_only", "decipher_only"), False)
            made = made.add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, **uses), critical=True)
        if names:
            made = made.add_extension(x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False)
        return made.sign(self.key, hashes.SHA256())

    def write(self, folder, names=("example.com", "*.example.com"), days=80, password=None) -> str:
        """Put a certificate and its key in a folder, the way certbot names them. Gives its serial number, to tell two apart."""
        folder.mkdir(exist_ok=True)
        key = ec.generate_private_key(ec.SECP256R1())
        cert = self._sign(names[0], key.public_key(), days, x509.BasicConstraints(ca=False, path_length=None), names)
        locked = serialization.BestAvailableEncryption(password) if password else serialization.NoEncryption()
        (folder / "privkey.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, locked))
        (folder / "fullchain.pem").write_bytes(b"".join(c.public_bytes(serialization.Encoding.PEM) for c in (cert, self.cert)))
        return f"{cert.serial_number:X}"

    def visit(self, port: int, name: str = "beacon.example.com") -> str:
        """Open a port as a browser would, trusting this company and nobody else. Gives the serial number it was shown."""
        trust = ssl.create_default_context(cadata=self.cert.public_bytes(serialization.Encoding.PEM).decode())
        with socket.create_connection(("127.0.0.1", port), timeout=5) as line, trust.wrap_socket(line, server_hostname=name) as secure:
            return f"{int(secure.getpeercert()['serialNumber'], 16):X}"


@pytest.fixture
def company():
    """The pretend certificate company."""
    return Company()


# ------------------------------------------------------------------ reading the files
def test_a_good_pair_is_read(tmp_path, company):
    company.write(tmp_path / "certs")
    mine = OwnCertificate(tmp_path / "certs")
    assert mine.given() and mine.changed()
    assert mine.load() and not mine.problem and mine.names == ["example.com", "*.example.com"] and not mine.changed()
    assert mine.covers("beacon.example.com") and mine.covers("Example.com") and not mine.covers("a.b.example.com")
    assert not mine.covers("192.168.1.50") and not mine.covers("beacon.lan") and not mine.covers("badexample.com")


def test_no_folder_means_nobody_gave_one(tmp_path):
    assert not OwnCertificate(tmp_path / "certs").given()
    assert OwnCertificate(tmp_path / "certs", cert_file="/elsewhere/cert.pem").given()  # naming a file is asking for it


@pytest.mark.parametrize("spoil, says", [
    (lambda f: (f / "fullchain.pem").unlink(), "fullchain.pem can't be read (No such file"),
    (lambda f: (f / "privkey.pem").unlink(), "privkey.pem can't be read (No such file"),
    (lambda f: (f / "fullchain.pem").write_text("not one"), "fullchain.pem isn't a certificate"),
    (lambda f: (f / "privkey.pem").write_text("not one"), "privkey.pem isn't the private key for"),
    (lambda f: Company().write(f, password=b"locked"), "or it has a password on it"),  # and nobody is asked to type one
])
def test_a_bad_file_is_named_in_the_log(tmp_path, company, capsys, spoil, says):
    company.write(tmp_path / "certs")
    spoil(tmp_path / "certs")
    mine = OwnCertificate(tmp_path / "certs")
    assert mine.load() is None and says in mine.problem and str(tmp_path / "certs") in mine.problem
    log = capsys.readouterr().out
    assert "[https] ERROR" in log and says in log and "has not been used in its place" in log


def test_two_halves_that_dont_match_are_refused(tmp_path, company):
    company.write(tmp_path / "certs")
    old_key = (tmp_path / "certs" / "privkey.pem").read_bytes()
    company.write(tmp_path / "certs")
    (tmp_path / "certs" / "privkey.pem").write_bytes(old_key)
    mine = OwnCertificate(tmp_path / "certs")
    assert mine.load() is None and "isn't the private key for" in mine.problem


def test_one_that_has_run_out_says_so(tmp_path, company, capsys):
    company.write(tmp_path / "certs", days=-3)
    mine = OwnCertificate(tmp_path / "certs")
    assert mine.load() and "ran out on" in mine.problem and "[https] ERROR" in capsys.readouterr().out


# ------------------------------------------------------------------ the real ports
@pytest.fixture
def given(client, auth, tmp_path, monkeypatch, company):
    """Box Beacon with the wall screen on, and somewhere to put a certificate. Gives the folder."""
    from app import main

    folder = tmp_path / "certs"
    monkeypatch.setattr(main, "own_certificate", OwnCertificate(folder))
    yield folder
    monkeypatch.setattr(main, "own_certificate", OwnCertificate(tmp_path / "nothing"))
    main.settings.set_own_certificate(False)
    main.settings.values["https"]["addresses"] = []
    client.put("/api/signin/https", json={"enabled": False}, headers=auth)
    client.put("/api/wall", json={"enabled": False}, headers=auth)
    main.settings.certificate_covers = lambda address: True


def restart(client, auth) -> dict:
    """Open the ports again, the way starting Box Beacon does. Gives what Settings then says about the wall screen."""
    return client.put("/api/wall", json={"enabled": True}, headers=auth).json()


def closed(port: int) -> bool:
    """True when nothing answers there."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
    except ConnectionRefusedError:
        return True
    return False


def test_the_wall_screen_uses_it_by_itself(client, auth, given, company):
    serial = company.write(given)
    view = restart(client, auth)
    assert view["https_running"] and view["own"]["names"] == ["example.com", "*.example.com"] and not view["https_problem"]
    assert company.visit(WALL_HTTPS_PORT) == serial
    assert closed(HTTPS_PORT)  # the dashboard's own address stays off until it's switched on


def test_the_dashboard_uses_it_too_and_only_offers_names_it_covers(client, auth, given, company):
    from app import main

    serial = company.write(given)
    restart(client, auth)
    view = client.put("/api/signin/https", json={"enabled": True, "addresses": "192.168.1.50\nbeacon.example.com"}, headers=auth).json()
    assert company.visit(HTTPS_PORT) == company.visit(WALL_HTTPS_PORT) == serial
    assert view["https"]["links"] == [f"https://beacon.example.com:{HTTPS_PORT}/"] and view["https"]["not_covered"] == ["192.168.1.50"]
    assert view["https"]["own"]["expires"] == view["https"]["expires"]
    assert client.get("/api/wall", headers=auth).json()["https_addresses"] == ["beacon.example.com"]
    assert main.OfficeFacts.wall_link().startswith(f"https://beacon.example.com:{WALL_HTTPS_PORT}/wall/")
    assert main.settings.link() == f"https://beacon.example.com:{HTTPS_PORT}"
    assert {"name": "Box Beacon", "host": "beacon.example.com", "port": HTTPS_PORT} in main.watched_over_https()


def test_the_name_in_use_is_noticed_unless_it_came_from_outside(client, auth, given, company):
    company.write(given)
    restart(client, auth)
    inside = client.get("/api/wall", headers={**auth, "host": "beacon.example.com:8444"}).json()
    outside = client.get("/api/wall", headers={**auth, "host": "console.example.com", "cf-connecting-ip": "203.0.113.9"}).json()
    assert inside["https_addresses"] == ["beacon.example.com"] and outside["https_addresses"] == []


def test_a_missing_file_closes_the_ports_and_nothing_takes_its_place(client, auth, given, company):
    company.write(given)
    restart(client, auth)
    client.put("/api/signin/https", json={"enabled": True, "addresses": "127.0.0.1"}, headers=auth)
    (given / "privkey.pem").unlink()
    view = restart(client, auth)
    assert closed(WALL_HTTPS_PORT) and closed(HTTPS_PORT)
    assert not view["https_running"] and "privkey.pem can't be read" in view["https_problem"]
    assert "privkey.pem can't be read" in client.get("/api/signin", headers=auth).json()["https"]["problem"]
    # Nor when the whole folder has gone: it was used once, so it's still the one to wait for.
    (given / "fullchain.pem").unlink()
    given.rmdir()
    view = restart(client, auth)
    assert closed(WALL_HTTPS_PORT) and "fullchain.pem can't be read" in view["https_problem"] and view["own"]["gone"]


def test_going_back_is_only_ever_on_purpose(client, auth, given, company):
    company.write(given)
    restart(client, auth)
    assert client.delete("/api/signin/own-certificate").status_code == 401
    refused = client.delete("/api/signin/own-certificate", headers=auth)
    assert refused.status_code == 400 and "would be used again" in refused.json()["detail"]
    for file in given.iterdir():
        file.unlink()
    given.rmdir()
    client.put("/api/signin/https", json={"enabled": True, "addresses": "127.0.0.1"}, headers=auth)
    assert closed(HTTPS_PORT)
    view = client.delete("/api/signin/own-certificate", headers=auth).json()
    assert view["https"]["own"] is None and view["https"]["running"] and not closed(HTTPS_PORT)


def test_a_new_one_is_used_after_a_restart_and_a_half_copied_one_waits(client, auth, given, company):
    from app import main

    first = company.write(given)
    restart(client, auth)
    assert company.visit(WALL_HTTPS_PORT) == first and not main.new_certificate_is_ready()
    key = (given / "privkey.pem").read_bytes()
    second = company.write(given)
    whole = (given / "privkey.pem").read_bytes()
    (given / "privkey.pem").write_bytes(key)
    assert not main.new_certificate_is_ready() and company.visit(WALL_HTTPS_PORT) == first  # still working
    (given / "privkey.pem").write_bytes(whole)
    assert main.new_certificate_is_ready()
    restart(client, auth)
    assert company.visit(WALL_HTTPS_PORT) == second


def test_the_settings_backup_says_which_certificate_but_never_holds_it(client, auth, given, company):
    company.write(given)
    restart(client, auth)
    backup = client.get("/api/settings/backup", headers=auth).text
    assert "Certificate: your own" in backup and "BEGIN" not in backup


# ------------------------------------------------------------------ the pages that may show the wall screen
LINE = ("frame-ancestors 'self' http://192.168.1.101:* https://192.168.1.101:* https://ha.example.com "
        "https://a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4.ui.nabu.casa")


def test_a_finished_line_comes_out_exactly_as_it_went_in():
    kept = check_frame_hosts([LINE])
    assert kept == ["192.168.1.101", "https://ha.example.com", "https://a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4.ui.nabu.casa"]
    assert headers_for(kept)["Content-Security-Policy"].endswith(LINE)
    assert check_frame_hosts(kept) == kept  # saving the page again changes nothing


def test_an_https_address_lets_in_only_itself():
    assert headers_for(check_frame_hosts(["https://ha.example.com/lovelace/0"]))["Content-Security-Policy"].endswith("frame-ancestors 'self' https://ha.example.com")
    assert check_frame_hosts(["https://ha.example.com:*", "https://ha.example.com:8123"]) == ["https://ha.example.com:*", "https://ha.example.com:8123"]
    for bad in ("https://*", "*:8123", "http://ha.example.com:**", "https://a;script-src", "https://"):
        with pytest.raises(ValueError):
            check_frame_hosts([bad.replace(";", "\x00")])
    with pytest.raises(ValueError):
        check_frame_hosts(["not an address"])
