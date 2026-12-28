"""
Tests for a certificate you bring yourself: app/own_certificate.py, and how
app/main.py uses it for the https ports.

A pretend certificate company makes the files here, and a "browser" that trusts
only that company opens the real ports. The rule that matters most: when your
certificate can't be used, Box Beacon never quietly shows its own instead.
"""

import asyncio
import datetime
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from app.local_tls import https_link
from app.own_certificate import NameInUse, OwnCertificate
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
    main.settings.values["wall"].update(name="", seen_as="")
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
    except (ConnectionRefusedError, TimeoutError):  # Windows asks a closed port three times before it takes no for an answer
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
    assert main.my_certificate()[0]["host"] == "beacon.example.com" and main.my_certificate()[0]["port"] == HTTPS_PORT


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


# ------------------------------------------------------------------ the names people use
def screen(main, name: str, path: str, port: int = 8445) -> int:
    """A screen on the network opens the wall screen by a name, over https. Gives the answer's number."""
    return TestClient(main.wall_app, base_url=f"https://{name}:{port}", client=("192.168.1.77", 5000)).get(path).status_code


def test_the_wall_screens_name_is_noticed_and_a_typed_one_wins(client, auth, given, company):
    from app import main

    company.write(given)
    path = restart(client, auth)["path"]
    client.put("/api/signin/https", json={"enabled": True, "addresses": "console.example.com"}, headers=auth)
    assert screen(main, "wall.example.com", "/wall/not-the-secret/") == 404 and not main.settings.wall_name()  # only screens that get in count
    assert screen(main, "wall.elsewhere.com", path) == 200 and not main.settings.wall_name()                  # and names the certificate is for
    assert screen(main, "wall.example.com", path + "state") == 200
    view = client.get("/api/wall", headers=auth).json()
    assert (view["use"], view["seen_as"], view["name"]) == ("wall.example.com", "wall.example.com", "")
    assert main.OfficeFacts.wall_link().startswith(f"https://wall.example.com:{WALL_HTTPS_PORT}/wall/")
    assert client.put("/api/wall/name", json={"name": "tv.example.com"}).status_code == 401
    view = client.put("/api/wall/name", json={"name": "https://TV.example.com/"}, headers=auth).json()
    assert view["use"] == view["name"] == "tv.example.com"
    refused = client.put("/api/wall/name", json={"name": "wall.lan"}, headers=auth)
    assert refused.status_code == 400 and "isn't for wall.lan" in refused.json()["detail"]
    assert client.put("/api/wall/name", json={"name": ""}, headers=auth).json()["use"] == "wall.example.com"


def test_nobody_is_sent_to_the_dashboard_by_the_wall_screens_name(client, auth, given, company):
    from app import main

    company.write(given)
    restart(client, auth)
    client.put("/api/wall/name", json={"name": "wall.example.com"}, headers=auth)
    view = client.put("/api/signin/https", json={"enabled": True, "addresses": "wall.example.com"}, headers=auth).json()
    assert view["https"]["links"] == [f"https://wall.example.com:{HTTPS_PORT}/"]  # the only name there is, so better than none
    # Somebody opens the dashboard by its own name: at once that's the one to use, everywhere.
    inside = TestClient(main.app, base_url="https://console.example.com", client=("192.168.1.9", 5000))
    assert inside.get("/api/state", headers=auth).status_code == 200
    outside = {**auth, "host": "away.example.com", "cf-connecting-ip": "203.0.113.9"}
    assert client.get("/api/state", headers=outside).status_code == 200
    view = client.get("/api/signin", headers=outside).json()
    assert view["https"]["links"] == [f"https://console.example.com:{HTTPS_PORT}/"] and view["https"]["wall_name"] == "wall.example.com"
    assert view["entra"]["redirects"] == [f"https://console.example.com:{HTTPS_PORT}/auth/entra/callback"]
    assert main.settings.link() == f"https://console.example.com:{HTTPS_PORT}"


def test_a_name_is_kept_while_its_used_and_replaced_after_a_day():
    kept = {"name": ""}
    names = NameInUse(lambda: kept["name"], lambda name: kept.update(name=name))
    names.saw("wall.example.com", 1000)
    names.saw("tv.example.com", 2000)
    names.saw("wall.example.com", 80_000)
    names.saw("tv.example.com", 90_000)
    assert kept["name"] == "wall.example.com"
    names.saw("tv.example.com", 80_000 + 86_401)
    assert kept["name"] == "tv.example.com"


def test_without_your_own_the_certificate_it_makes_covers_the_wall_screens_name(client, auth):
    from app import main

    try:
        client.put("/api/wall", json={"enabled": True}, headers=auth)
        client.put("/api/signin/https", json={"enabled": True, "addresses": "192.168.1.50"}, headers=auth)
        view = client.put("/api/wall/name", json={"name": "wall.local"}, headers=auth).json()
        trust = ssl.create_default_context(cadata=client.get("/api/signin/certificate", headers=auth).text)
        with socket.create_connection(("127.0.0.1", WALL_HTTPS_PORT), timeout=5) as line, trust.wrap_socket(line, server_hostname="wall.local"):
            pass
        assert view["use"] == "wall.local" and main.OfficeFacts.wall_link().startswith(f"https://wall.local:{WALL_HTTPS_PORT}/")
        assert main.settings.link() == f"https://192.168.1.50:{HTTPS_PORT}"
    finally:
        client.put("/api/wall/name", json={"name": ""}, headers=auth)
        client.put("/api/signin/https", json={"enabled": False}, headers=auth)
        client.put("/api/wall", json={"enabled": False}, headers=auth)
        main.settings.values["https"]["addresses"] = []


def test_port_443_is_left_out_of_an_address():
    assert https_link("console.example.com", "443") == "https://console.example.com"
    assert https_link("console.example.com", 8444) == "https://console.example.com:8444" and https_link("fd00::5", 8444) == "https://[fd00::5]:8444"


# ------------------------------------------------------------------ hearing about it in time
def my_row(main) -> dict:
    """What the Certificates page says about Box Beacon's own, read now."""
    where = main.my_certificate()[0].get("where", "")
    asyncio.run(main.site_certificates.check(only=where))
    return next(row for row in main.site_certificates.rows() if row["where"] == where)


def test_its_read_from_the_inside_so_the_name_neednt_be_known_here(client, auth, given, company):
    from app import main

    company.write(given)
    restart(client, auth)
    row = my_row(main)  # nothing anywhere answers to beacon.example.com
    assert row["level"] == "ok" and row["name"] == "Box Beacon" and row["where"] == str(given / "fullchain.pem") and row["issuer"] == "Pretend Certificates Ltd"


def test_one_that_isnt_renewed_opens_an_issue_and_a_new_one_clears_it(client, auth, given, company):
    from app import main

    company.write(given, days=2)
    restart(client, auth)
    assert my_row(main)["level"] == "crit"
    found = [p for p in main.problems_now(time.time())[0] if p.check == "Certificate"]
    assert [p.detail for p in found] == ["The certificate runs out in 1 day"]
    company.write(given)
    restart(client, auth)
    assert my_row(main)["level"] == "ok" and not [p for p in main.problems_now(time.time())[0] if p.check == "Certificate"]


def test_one_that_cant_be_read_opens_an_issue_that_names_the_file(client, auth, given, company):
    from app import main

    company.write(given)
    restart(client, auth)
    (given / "privkey.pem").unlink()
    restart(client, auth)
    found = [p for p in main.problems_now(time.time())[0] if p.check == "Certificate"]
    assert len(found) == 1 and "privkey.pem can't be read" in found[0].detail and "Box Beacon" in str(found[0])
    client.put("/api/wall", json={"enabled": False}, headers=auth)
    assert not main.my_certificate()  # nobody wants an https address, so there's nothing to say


def test_the_log_says_which_certificate_is_in_use(client, auth, given, company, capsys):
    company.write(given)
    restart(client, auth)
    log = capsys.readouterr().out
    assert f"[https] certificate: yours, {given / 'fullchain.pem'}, for example.com, *.example.com, until " in log


def test_a_nas_with_its_own_certificate_doesnt_fill_the_log():
    say = "import app.collectors.qnap, urllib3, warnings; warnings.warn('Unverified HTTPS request', urllib3.exceptions.InsecureRequestWarning)"
    done = subprocess.run([sys.executable, "-c", say], capture_output=True, text=True, cwd=Path(__file__).resolve().parent.parent)
    assert done.returncode == 0 and "InsecureRequestWarning" not in done.stderr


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
