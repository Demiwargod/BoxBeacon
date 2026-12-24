"""
Tests for secure Windows agents: the recovery code, the agent key, adding a
PC with a one-time code, and the encrypted agent port.

The last group starts the real agent port and talks to it over real mutual
TLS, the way a PC does, including the attacks it must refuse: no certificate,
a certificate from somewhere else, a removed PC, and a replaced certificate.
"""

import hashlib
import ssl
import time
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app import pki
from app.secure_agents import AgentError, SecureAgents
from tests.conftest import AGENT_PORT


# ------------------------------------------------------------------ helpers: what a PC does
def pc_key_and_request(bits: int = 2048):
    """A PC makes its own key and a certificate request for it. The key never leaves the PC."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "anything the PC likes")]))
           .sign(key, hashes.SHA256()))
    return key, csr.public_bytes(serialization.Encoding.PEM).decode()


def fingerprint_like_windows(ca_pem: str) -> str:
    """Work out the fingerprint the way the PowerShell agent does: SHA-256 of PublicKey.EncodedKeyValue.RawData."""
    cert = x509.load_pem_x509_certificate(ca_pem.encode())
    raw = cert.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    digest = hashlib.sha256(raw).hexdigest().upper()[:32]
    return " ".join(digest[i:i + 4] for i in range(0, 32, 4))


def ready(tmp_path) -> SecureAgents:
    """Secure agents, set up, with an address saved."""
    agents = SecureAgents(tmp_path)
    agents.set_up()
    agents.set_address("192.168.1.117:8090")
    return agents


# ------------------------------------------------------------------ the recovery code
def test_recovery_code_looks_right_and_checks_itself():
    code = pki.new_recovery_code()
    assert len(code) == 29 and code.count("-") == 5
    assert pki.normalise_code(code.lower().replace("-", " ")) == code
    wrong = code[:-1] + ("A" if code[-1] != "A" else "B")
    with pytest.raises(ValueError, match="typing mistake"):
        pki.normalise_code(wrong)
    with pytest.raises(ValueError, match="can't contain"):
        pki.normalise_code("O" + code[1:])


def test_same_code_always_gives_same_agent_key():
    code = pki.new_recovery_code()
    one = pki.key_fingerprint(pki.agent_key_from_code(code).public_key())
    two = pki.key_fingerprint(pki.agent_key_from_code(code.replace("-", "")).public_key())
    other = pki.key_fingerprint(pki.agent_key_from_code(pki.new_recovery_code()).public_key())
    assert one == two and one != other


def test_set_up_shows_code_once_and_keeps_only_a_fingerprint(tmp_path):
    agents = SecureAgents(tmp_path)
    code = agents.set_up()
    saved = "".join(p.read_text() for p in (tmp_path / "secure-agents").iterdir())
    assert code not in saved and code.replace("-", "") not in saved
    assert agents.check_code(code) and not agents.check_code(pki.new_recovery_code())
    for path in (tmp_path / "secure-agents").iterdir():
        assert path.stat().st_mode & 0o077 == 0, f"{path.name} can be read by others"
    with pytest.raises(AgentError, match="already set up"):
        agents.set_up()


def test_restore_gives_back_the_same_key(tmp_path):
    first = SecureAgents(tmp_path / "old")
    code = first.set_up()
    rebuilt = SecureAgents(tmp_path / "new")
    rebuilt.restore(code)
    assert rebuilt.state["fingerprint"] == first.state["fingerprint"]
    rebuilt.restore(code)  # the same code again is harmless
    with pytest.raises(AgentError, match="different code"):
        rebuilt.restore(pki.new_recovery_code())


# ------------------------------------------------------------------ adding a PC
def test_one_time_code_works_once(tmp_path):
    agents = ready(tmp_path)
    pc, code = agents.add_pc("Office PC")
    _, csr = pc_key_and_request()
    answer = agents.enrol(code, csr, "OFFICE-PC")
    assert answer["name"] == "Office PC"
    assert answer["report_url"] == "https://192.168.1.117:8443"
    assert fingerprint_like_windows(answer["ca_certificate"]) == answer["fingerprint"] == agents.state["fingerprint"]
    cert = x509.load_pem_x509_certificate(answer["certificate"].encode())
    assert cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value == pc["id"]  # Box Beacon names it
    with pytest.raises(AgentError, match="already used"):
        agents.enrol(code, csr)


def test_one_time_code_runs_out_after_an_hour(tmp_path):
    agents = ready(tmp_path)
    _, code = agents.add_pc("Laptop")
    _, csr = pc_key_and_request()
    with pytest.raises(AgentError, match="ran out"):
        agents.enrol(code, csr, now=time.time() + 3601)


def test_guessing_codes_is_paused(tmp_path):
    agents = ready(tmp_path)
    _, code = agents.add_pc("Laptop")
    for guess in range(10):
        with pytest.raises(AgentError):
            agents.find_waiting(f"000-000-{guess:03d}")
    with pytest.raises(AgentError) as stopped:
        agents.find_waiting(code)  # even the right code waits now
    assert stopped.value.status == 429


def test_weak_or_broken_requests_are_refused(tmp_path):
    agents = ready(tmp_path)
    _, code = agents.add_pc("Old PC")
    with pytest.raises(AgentError, match="too weak"):
        agents.enrol(code, pc_key_and_request(bits=1024)[1])
    with pytest.raises(AgentError, match="can't read"):
        agents.enrol(code, "not a request")


def test_adding_a_pc_needs_set_up_and_an_address(tmp_path):
    agents = SecureAgents(tmp_path)
    with pytest.raises(AgentError, match="Set up"):
        agents.add_pc("PC")
    agents.set_up()
    with pytest.raises(AgentError, match="address"):
        agents.add_pc("PC")
    with pytest.raises(AgentError, match="isn't an address"):
        agents.set_address("http://bad address")
    agents.set_address("http://192.168.1.117:8090/")
    assert agents.state["address"] == "192.168.1.117:8090"
    agents.add_pc("PC")
    with pytest.raises(AgentError, match="already a PC called"):
        agents.add_pc("pc")


def test_install_line_has_everything_filled_in(tmp_path):
    agents = ready(tmp_path)
    _, code = agents.add_pc("Office PC")
    line = agents.install_line(code, "windows", "the agent")
    assert f"$c='{code}'" in line
    assert "http://192.168.1.117:8090/api/enrol/windows" in line
    assert f"-Fingerprint '{agents.state['fingerprint']}'" in line
    assert '"$env:TEMP\\boxbeacon-agent.ps1"' in line  # quoted: the temp folder can have spaces
    sent = hashlib.sha256(b"the agent").hexdigest()
    assert line.index("iwr ") < line.index(f"if ((Get-FileHash $f).Hash -eq '{sent}')") < line.index("powershell -ExecutionPolicy")  # looked at before it's run


# ------------------------------------------------------------------ which PC is reporting
def enrolled(agents: SecureAgents, name: str = "Office PC"):
    _, code = agents.add_pc(name)
    key, csr = pc_key_and_request()
    answer = agents.enrol(code, csr)
    cert = x509.load_pem_x509_certificate(answer["certificate"].encode())
    return answer["pc_id"], key, cert


def der(cert) -> bytes:
    return cert.public_bytes(serialization.Encoding.DER)


def windows_powershell_shape(csr: str) -> dict:
    """The request as Windows PowerShell 5.1 sends it after Get-Content -Raw and ConvertTo-Json:
    wrapped in an object with the file's details, and with Windows line endings."""
    return {"value": csr.replace("\n", "\r\n"), "PSPath": "Microsoft.PowerShell.Core\\FileSystem::C:\\ProgramData\\BoxBeacon\\request.csr",
            "PSParentPath": "Microsoft.PowerShell.Core\\FileSystem::C:\\ProgramData\\BoxBeacon", "PSChildName": "request.csr",
            "PSDrive": {"CurrentLocation": "", "Name": "C"}, "PSProvider": {"ImplementingType": "x", "Name": "FileSystem"},
            "ReadCount": 1}


def test_wrapped_request_from_older_windows_agents_still_works(tmp_path):
    # Installed agents keep their own copy of the script, so their renewals send the wrapped shape.
    agents = ready(tmp_path)
    _, code = agents.add_pc("Office PC")
    answer = agents.enrol(code, windows_powershell_shape(pc_key_and_request()[1]))
    cert = x509.load_pem_x509_certificate(answer["certificate"].encode())
    pc = agents.who_is(der(cert))
    renewed = agents.renew(pc, windows_powershell_shape(pc_key_and_request()[1]))
    assert agents.who_is(der(x509.load_pem_x509_certificate(renewed.encode())))["id"] == pc["id"]
    with pytest.raises(AgentError, match="can't read"):
        agents.renew(pc, {"value": 42})


def test_windows_agent_sends_the_request_as_plain_text():
    script = (Path(__file__).parent.parent / "agents" / "windows" / "boxbeacon-secure-agent.ps1").read_text()
    assert "[IO.File]::ReadAllText($csr)" in script
    assert "Get-Content $csr" not in script


def test_removed_pc_is_refused(tmp_path):
    agents = ready(tmp_path)
    pc_id, _, cert = enrolled(agents)
    assert agents.who_is(der(cert))["id"] == pc_id
    agents.remove(pc_id)
    with pytest.raises(AgentError, match="cancelled"):
        agents.who_is(der(cert))


def test_renewed_certificate_replaces_the_old_one(tmp_path):
    agents = ready(tmp_path)
    pc_id, _, old = enrolled(agents)
    pc = agents.who_is(der(old))
    new = x509.load_pem_x509_certificate(agents.renew(pc, pc_key_and_request()[1]).encode())
    assert agents.who_is(der(old))["id"] == pc_id  # still fine until the new one is used
    assert agents.who_is(der(new))["id"] == pc_id
    with pytest.raises(AgentError, match="cancelled"):
        agents.who_is(der(old))


def test_pcs_come_back_by_themselves_after_a_restore(tmp_path):
    old = SecureAgents(tmp_path / "old")
    code = old.set_up()
    old.set_address("192.168.1.117:8090")
    pc_id, _, cert = enrolled(old)
    rebuilt = SecureAgents(tmp_path / "new")
    rebuilt.restore(code)
    pc = rebuilt.who_is(der(cert))
    assert pc["id"] == pc_id and pc["came_back"]
    rebuilt.record_report(pc, {"hostname": "OFFICE-PC"}, time.time())
    assert pc["name"] == "OFFICE-PC"


def test_settings_view_never_contains_secrets(tmp_path):
    agents = ready(tmp_path)
    _, code = agents.add_pc("Office PC")
    view = str(agents.view())
    assert code not in view and "code_hash" not in view and "PRIVATE KEY" not in view


# ------------------------------------------------------------------ the API, behind the login
def test_agent_settings_need_the_login(client):
    assert client.get("/api/agents").status_code == 401
    assert client.post("/api/agents/setup").status_code == 401
    assert client.post("/api/agents/pcs", json={"name": "x"}).status_code == 401


def test_agent_script_needs_a_valid_one_time_code(client):
    assert client.get("/api/enrol/windows").status_code == 403
    assert client.get("/api/enrol/windows", headers={"X-Enrol-Code": "123-456-789"}).status_code == 403
    assert client.post("/api/enrol", json={"code": "123-456-789", "csr": "x"}).status_code in (403, 409)


# ------------------------------------------------------------------ the real encrypted agent port, end to end
def write_pc_files(tmp_path, key, certificate_pem: str, name: str = "pc"):
    key_file, cert_file = tmp_path / f"{name}.key", tmp_path / f"{name}.crt"
    key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    cert_file.write_text(certificate_pem)
    return str(cert_file), str(key_file)


def pc_connection(ca_pem: str, cert=None) -> httpx.Client:
    """A connection like the PC makes: it trusts only the agent key, and shows its own certificate."""
    context = ssl.create_default_context(cadata=ca_pem)
    if cert:
        context.load_cert_chain(*cert)
    return httpx.Client(verify=context, timeout=10)


REPORT = {
    "hostname": "OFFICE-PC", "os": "Windows 11 Pro", "agent_version": "1.0.0", "uptime_s": 3600,
    "cpu": {"load_percent": 12, "temp_c": 51}, "memory": {"used_percent": 40, "total_bytes": 34359738368},
    "volumes": [{"mount": "C:", "used_percent": 61, "total_bytes": 1e12}],
    "disks": [{"name": "Samsung SSD 980", "media": "SSD", "health": "Healthy", "wear_percent": 3, "temp_c": 41}],
    "network": [{"name": "Ethernet", "speed_mbps": 1000, "errors": 0}], "restart_pending": False,
}


def test_end_to_end_over_real_mutual_tls(client, auth, tmp_path):
    setup = client.post("/api/agents/setup", headers=auth)
    assert setup.status_code == 200, setup.text
    assert setup.json()["listener"]["running"], setup.json()["listener"]
    code = setup.json()["recovery_code"]
    assert "recovery_code" not in client.get("/api/agents", headers=auth).json()  # shown once only
    assert client.post("/api/agents/check-code", headers=auth, json={"code": code}).json()["matches"]

    client.put("/api/agents/address", headers=auth, json={"address": "127.0.0.1:8090"})
    added = client.post("/api/agents/pcs", headers=auth, json={"name": "Office PC"}).json()["added"]
    script = client.get("/api/enrol/windows", headers={"X-Enrol-Code": added["code"]})
    assert script.status_code == 200 and "function Install-BoxBeacon" in script.text

    key, csr = pc_key_and_request()
    # Sent the way Windows PowerShell 5.1 sent it before the fix, to prove the server copes.
    joined = client.post("/api/enrol", json={"code": added["code"], "csr": windows_powershell_shape(csr),
                                             "hostname": "OFFICE-PC"})
    assert joined.status_code == 200, joined.text
    bundle = joined.json()
    assert fingerprint_like_windows(bundle["ca_certificate"]) == bundle["fingerprint"]
    url = f"https://127.0.0.1:{AGENT_PORT}"
    pc_files = write_pc_files(tmp_path, key, bundle["certificate"])

    # The PC's report arrives, encrypted, and becomes a card on the Windows tab.
    with pc_connection(bundle["ca_certificate"], pc_files) as pc:
        assert pc.get(f"{url}/v1/hello").json()["name"] == "Office PC"
        answer = pc.post(f"{url}/v1/report", json=REPORT)
        assert answer.status_code == 200, answer.text
        assert answer.json()["status"] == "ok" and answer.json()["renew"] is False
    card = next(d for d in client.get("/api/state", headers=auth).json()["devices"] if d["id"] == f"pc:{bundle['pc_id']}")
    assert card["name"] == "Office PC" and card["category"] == "windows" and card["status"] == "ok"
    listed = client.get("/api/agents", headers=auth).json()["pcs"]
    assert [p["status"] for p in listed if p["id"] == bundle["pc_id"]] == ["active"]

    # No certificate: refused during the handshake, before any report is read.
    with pc_connection(bundle["ca_certificate"]) as stranger, pytest.raises(httpx.HTTPError):
        stranger.post(f"{url}/v1/report", json=REPORT)

    # A certificate signed by some other key: refused the same way.
    other = SecureAgents(tmp_path / "other")
    other.set_up()
    other.set_address("127.0.0.1")
    _, other_code = other.add_pc("Impostor")
    impostor_key, impostor_csr = pc_key_and_request()
    impostor = other.enrol(other_code, impostor_csr)
    impostor_files = write_pc_files(tmp_path, impostor_key, impostor["certificate"], "impostor")
    with pc_connection(bundle["ca_certificate"], impostor_files) as fake, pytest.raises(httpx.HTTPError):
        fake.post(f"{url}/v1/report", json=REPORT)

    # A fake Box Beacon: the PC trusts only its own agent key, so it won't talk to another server.
    with pc_connection(impostor["ca_certificate"], pc_files) as fooled, pytest.raises(httpx.HTTPError):
        fooled.get(f"{url}/v1/hello")

    # Renewing: the new certificate works, then the old one is cancelled.
    with pc_connection(bundle["ca_certificate"], pc_files) as pc:
        new_key, new_csr = pc_key_and_request()
        renewed = pc.post(f"{url}/v1/renew", json={"csr": new_csr})
        assert renewed.status_code == 200, renewed.text
    new_files = write_pc_files(tmp_path, new_key, renewed.json()["certificate"], "renewed")
    with pc_connection(bundle["ca_certificate"], new_files) as pc:
        assert pc.post(f"{url}/v1/report", json=REPORT).status_code == 200
    with pc_connection(bundle["ca_certificate"], pc_files) as pc:
        assert pc.post(f"{url}/v1/report", json=REPORT).status_code == 403

    # Remove: refused at once, and its card goes.
    assert client.delete(f"/api/agents/pcs/{bundle['pc_id']}", headers=auth).status_code == 200
    with pc_connection(bundle["ca_certificate"], new_files) as pc:
        refused = pc.post(f"{url}/v1/report", json=REPORT)
        assert refused.status_code == 403 and "add it again" in refused.json()["detail"]
    assert all(d["id"] != f"pc:{bundle['pc_id']}" for d in client.get("/api/state", headers=auth).json()["devices"])

    # Start over: the agent port closes and everything is forgotten.
    finished = client.delete("/api/agents", headers=auth).json()
    assert not finished["set_up"] and not finished["listener"]["running"] and not finished["pcs"]


def test_busy_agent_port_is_reported_not_fatal(tmp_path):
    """If another program has the port, Settings says so and the dashboard carries on."""
    import asyncio
    import socket

    from app.agent_listener import AgentListener, build_app

    agents = ready(tmp_path)
    with socket.socket() as squatter:
        squatter.bind(("127.0.0.1", 0))
        squatter.listen()
        listener = AgentListener(agents, build_app(agents, lambda *_: "ok"), host="127.0.0.1",
                                 port=squatter.getsockname()[1])
        asyncio.run(listener.start())
    assert not listener.running
    assert "couldn't be opened" in listener.status()["problem"] and "BOXBEACON_AGENT_PORT" in listener.status()["problem"]


def test_windows_agent_is_plain_ascii():
    """Windows PowerShell 5.1 reads a script without a BOM as the old Windows code page, so
    any accented letter or symbol would be garbled. Keep the agent to plain ASCII."""
    from app.main import WINDOWS_AGENT

    text = WINDOWS_AGENT.read_bytes()
    assert all(byte < 128 for byte in text), "use plain ASCII in the Windows agent"
    assert b"function Install-BoxBeacon" in text and b"GetNewClosure" in text
