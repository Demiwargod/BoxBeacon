"""
UniFi collector - reads your UniFi Network application (UniFi OS console,
Cloud Key, UDM/UCG, or the self-hosted Network server).

Two ways to log in (set one in config.yaml):

  api_key:  (recommended) Network 9.0+: Settings -> Control Plane -> Integrations
            -> create API key. Read-only, nothing else needed.
  username / password:  a *local* read-only admin account. Gives a bit more
            detail (WAN status, internet latency) via the older API.

Every UniFi device (gateway, switch, access point) becomes its own tile. UniFi
also knows which switch or access point everything on the network is connected
to, so when a switch fails, one email can say what went with it. And it knows
which networks there are, so New devices can offer to look at them all.
"""

from __future__ import annotations

import asyncio
import time

import httpx

from ..models import Check, Device, Status
from ..thresholds import human_uptime, metric, number, started_at
from .base import Collector

# Integration API (api_key) device states
INT_STATE = {
    "ONLINE": ("Online", Status.OK),
    "OFFLINE": ("Offline", Status.CRIT),
    "CONNECTION_INTERRUPTED": ("Connection interrupted", Status.CRIT),
    "ISOLATED": ("Isolated", Status.CRIT),
    "PENDING_ADOPTION": ("Pending adoption", Status.WARN),
    "ADOPTING": ("Adopting", Status.WARN),
    "UPDATING": ("Updating", Status.WARN),
    "GETTING_READY": ("Getting ready", Status.WARN),
    "DELETING": ("Being removed", Status.WARN),
}

# Classic API (username/password) device states
LEGACY_STATE = {
    0: ("Disconnected", Status.CRIT),
    1: ("Connected", Status.OK),
    2: ("Pending adoption", Status.WARN),
    4: ("Upgrading", Status.WARN),
    5: ("Provisioning", Status.WARN),
    6: ("Heartbeat missed", Status.WARN),
    7: ("Adopting", Status.WARN),
    9: ("Adoption error", Status.CRIT),
    10: ("Adoption failed", Status.CRIT),
    11: ("Isolated", Status.CRIT),
}
LEGACY_TYPE = {"ugw": "Gateway", "uxg": "Gateway", "udm": "Gateway", "usw": "Switch", "uap": "Access point"}
LINKS_EVERY_SECONDS = 600  # how often to ask what's connected to what
MAX_CLIENTS = 2000
MAX_NETWORKS = 64
NOT_YOURS = ("wan", "vpn")  # networks of UniFi's that lead somewhere else
HEALTH = {"ok": Status.OK, "warning": Status.WARN, "error": Status.CRIT}


def a_port(number, up: bool, speed=None, power: bool = False, fibre: bool = False, note: str = "") -> dict:
    """One port of a UniFi switch, in the form the Switches page uses."""
    return {"number": str(number), "up": bool(up), "speed": int(speed or 0) if up else 0, "power": bool(power), "fibre": bool(fibre), "note": note}


def ports_from_api(detail: dict) -> list[dict]:
    """The ports in the newer API's answer about one device."""
    ports = (detail.get("interfaces") or {}).get("ports") or []
    return [a_port(p.get("idx"), p.get("state") == "UP", p.get("speedMbps"), (p.get("poe") or {}).get("state") == "UP", "SFP" in str(p.get("connector")).upper()) for p in ports if isinstance(p, dict)]


def ports_from_table(table) -> list[dict]:
    """The ports in the older API's answer."""
    def named(p: dict) -> str:
        """A name someone gave the port, rather than "Port 5"."""
        name = str(p.get("name") or "")
        return "" if name.lower().replace(" ", "") in ("", f"port{p.get('port_idx')}", f"sfp{p.get('port_idx')}") else name[:60]
    return [a_port(p.get("port_idx"), p.get("up"), p.get("speed"), number(p.get("poe_power")), "SFP" in str(p.get("media")).upper(), named(p)) for p in table or [] if isinstance(p, dict) and p.get("port_idx")]


class UniFiCollector(Collector):
    kind = "unifi"
    category = "network"

    def __init__(self, conf: dict, cfg: dict):
        super().__init__(conf, cfg)
        self.url = conf["url"].rstrip("/")
        self.api_key = conf.get("api_key") or ""
        self.username = conf.get("username") or ""
        self.password = conf.get("password") or ""
        self.site = conf.get("site", "default")
        self.unifi_os = conf.get("unifi_os", "auto")  # true / false / auto
        self.warn_on_updates = conf.get("warn_on_firmware_updates", True)
        self.client = httpx.AsyncClient(verify=bool(conf.get("verify_ssl", False)), timeout=15)
        self.prefix: str | None = None
        self.logged_in = False
        self.links: dict[str, str] = {}  # UniFi's id of a device -> UniFi's id of the one it's plugged into
        self.links_at = 0.0              # when they were last read

    async def close(self) -> None:
        await self.client.aclose()

    async def collect(self) -> list[Device]:
        if self.api_key:
            return await self._collect_integration()
        if self.username:
            return await self._collect_legacy()
        raise RuntimeError("set api_key, or username + password, for UniFi")

    # ------------------------------------------------------------------ helpers
    def _device_checks(self, dev: Device, state_text, state_status, cpu, mem, updatable, version):
        th = self.cfg["thresholds"]
        dev.checks.append(Check("Connection", state_status, state_text))
        for label, value, limits in (("CPU", cpu, th["cpu_percent"]), ("Memory", mem, th["mem_percent"])):
            if value is not None:
                gauge, check = metric(label, value, limits)
                dev.gauges.append(gauge)
                dev.checks.append(check)
        if updatable:
            status = Status.WARN if self.warn_on_updates else Status.OK
            dev.checks.append(Check("Firmware", status, f"Update available (running {version or '?'})"))
        elif version:
            dev.checks.append(Check("Firmware", Status.OK, version))
        if version:  # UniFi says that there's a newer version, but not its number
            dev.updates = [{"name": "Firmware", "new": "", "now": version}] if updatable else []

    # ------------------------------------------------- Integration API (api key)
    async def _int_get(self, path: str, params: dict | None = None) -> dict:
        headers = {"X-API-KEY": self.api_key, "Accept": "application/json"}
        if self.prefix is None:
            candidates = {True: ["/proxy/network/integration"], False: ["/integration"]}.get(
                self.unifi_os, ["/proxy/network/integration", "/integration"]
            )
            for candidate in candidates:
                resp = await self.client.get(f"{self.url}{candidate}/v1/sites", headers=headers)
                if resp.status_code in (401, 403):
                    raise RuntimeError(f"API key rejected (HTTP {resp.status_code})")
                if resp.status_code == 200:
                    self.prefix = candidate
                    break
            else:
                raise RuntimeError("UniFi Integration API not found - check the url / version (needs Network 9+)")
        resp = await self.client.get(f"{self.url}{self.prefix}{path}", headers=headers, params=params)
        resp.raise_for_status()
        return resp.json()

    async def _read_links(self, sid: str, devices: list[dict]) -> None:
        """Ask what's connected to what, and which devices are on the network. Every 10 minutes: cables rarely move.

        If a version of UniFi doesn't answer this, everything else still works, just without the links.
        """
        if time.time() - self.links_at < LINKS_EVERY_SECONDS:
            return
        self.links_at = time.time()
        ids = {d["id"]: self.dev_id(d.get("macAddress") or d["id"]) for d in devices}

        async def uplink(d: dict) -> tuple[str, str]:
            """What one device is plugged into."""
            try:
                detail = await self._int_get(f"/v1/sites/{sid}/devices/{d['id']}")
                if ports := ports_from_api(detail):
                    self.fronts[ids[d["id"]]] = ports
                # A device that has gone offline may have no link any more: remember where it was.
                return d["id"], str((detail.get("uplink") or {}).get("deviceId") or self.links.get(d["id"], ""))
            except Exception:
                return d["id"], self.links.get(d["id"], "")

        self.links = dict(await asyncio.gather(*(uplink(d) for d in devices)))
        found: list[dict] = []
        try:
            while len(found) < MAX_CLIENTS:
                page = await self._int_get(f"/v1/sites/{sid}/clients", {"limit": 200, "offset": len(found)})
                found += page.get("data") or []
                if not page.get("data") or len(found) >= int(page.get("totalCount") or 0):
                    break
        except (httpx.HTTPError, ValueError):
            pass
        self.neighbours = [{"ip": c.get("ipAddress"), "mac": c.get("macAddress"), "name": c.get("name"),
                            "behind": ids.get(c.get("uplinkDeviceId"), "")} for c in found]
        await self._read_networks(sid)

    async def _read_networks(self, sid: str) -> None:
        """Ask which networks there are. An older version of UniFi can't say, and nothing else depends on it."""
        try:
            listed = (await self._int_get(f"/v1/sites/{sid}/networks", {"limit": MAX_NETWORKS})).get("data") or []
            about = await asyncio.gather(*(self._int_get(f"/v1/sites/{sid}/networks/{n['id']}") for n in listed[:MAX_NETWORKS] if n.get("enabled", True)))
        except (httpx.HTTPError, ValueError, KeyError, AttributeError):
            return
        settings = [(one.get("name"), one.get("ipv4Configuration") or {}) for one in about]
        self.networks = [{"network": f"{v4['hostIpAddress']}/{v4['prefixLength']}", "name": name} for name, v4 in settings if v4.get("hostIpAddress") and v4.get("prefixLength")]

    async def _collect_integration(self) -> list[Device]:
        sites = (await self._int_get("/v1/sites", {"limit": 50})).get("data", [])
        if not sites:
            raise RuntimeError("no UniFi sites visible to this API key")
        site = next(
            (s for s in sites if self.site in (s.get("internalReference"), s.get("name"), s.get("id"))),
            sites[0],
        )
        sid = site["id"]
        devices = (await self._int_get(f"/v1/sites/{sid}/devices", {"limit": 200})).get("data", [])

        async def stats(d):
            try:
                return await self._int_get(f"/v1/sites/{sid}/devices/{d['id']}/statistics/latest")
            except Exception:
                return {}

        all_stats = await asyncio.gather(*(stats(d) for d in devices))
        await self._read_links(sid, devices)
        ids = {d["id"]: self.dev_id(d.get("macAddress") or d["id"]) for d in devices}

        out: list[Device] = []
        online = 0
        for d, st in zip(devices, all_stats):
            state_text, state_status = INT_STATE.get(d.get("state", ""), (d.get("state", "Unknown"), Status.UNKNOWN))
            online += state_status == Status.OK
            dev = Device(
                id=self.dev_id(d.get("macAddress") or d["id"]),
                name=d.get("name") or d.get("model") or "UniFi device",
                category="network",
                source=self.source,
                behind=ids.get(self.links.get(d["id"], ""), ""),
            )
            self._device_checks(
                dev, state_text, state_status,
                number(st.get("cpuUtilizationPct")), number(st.get("memoryUtilizationPct")),
                d.get("firmwareUpdatable"), d.get("firmwareVersion"),
            )
            dev.booted = started_at(time.time(), st.get("uptimeSec"))
            dev.info = {
                k: str(v) for k, v in {
                    "Model": d.get("model"),
                    "IP": d.get("ipAddress"),
                    "MAC": d.get("macAddress"),
                    "Firmware": d.get("firmwareVersion"),
                    "Uptime": human_uptime(number(st.get("uptimeSec"))),
                    "Load (1m)": st.get("loadAverage1Min"),
                }.items() if v not in (None, "", "-")
            }
            out.append(dev)

        clients = await self._int_get(f"/v1/sites/{sid}/clients", {"limit": 1})
        summary = Device(id=self.dev_id("site"), name=f"{self.name} site", category="network", source=self.source)
        summary.checks.append(Check("Controller", Status.OK, "Reachable"))
        offline = len(devices) - online
        summary.checks.append(
            Check("Devices online", Status.WARN if offline else Status.OK, f"{online} of {len(devices)}")
        )
        summary.info = {
            "Site": site.get("name", self.site),
            "Clients": str(clients.get("totalCount", "?")),
            "Devices": str(len(devices)),
            "API": "Integration (API key)",
        }
        return [summary, *out]

    # -------------------------------------------- Classic API (username/password)
    async def _login(self) -> None:
        body = {"username": self.username, "password": self.password, "remember": True}
        attempts = []
        if self.unifi_os in (True, "auto"):
            attempts.append(("/api/auth/login", "/proxy/network"))
        if self.unifi_os in (False, "auto"):
            attempts.append(("/api/login", ""))
        last = None
        for login_path, prefix in attempts:
            try:
                resp = await self.client.post(f"{self.url}{login_path}", json=body)
            except httpx.HTTPError as exc:
                last = str(exc)
                continue
            if resp.status_code == 200:
                self.prefix = prefix
                self.logged_in = True
                return
            last = f"HTTP {resp.status_code}"
            if resp.status_code == 429:
                raise RuntimeError("UniFi says too many login attempts - wait a few minutes")
        raise RuntimeError(f"UniFi login failed ({last})")

    async def _legacy_get(self, path: str) -> list:
        if not self.logged_in:
            await self._login()
        url = f"{self.url}{self.prefix}/api/s/{self.site}/{path}"
        resp = await self.client.get(url)
        if resp.status_code == 401:
            self.logged_in = False
            await self._login()
            resp = await self.client.get(f"{self.url}{self.prefix}/api/s/{self.site}/{path}")
        resp.raise_for_status()
        return resp.json().get("data", [])

    async def _collect_legacy(self) -> list[Device]:
        th = self.cfg["thresholds"]
        devices = await self._legacy_get("stat/device")
        health = {h.get("subsystem"): h for h in await self._legacy_get("stat/health")}

        by_mac = {str(d.get("mac")).lower(): self.dev_id(d["mac"]) for d in devices if d.get("mac")}
        if time.time() - self.links_at >= LINKS_EVERY_SECONDS:
            self.links_at = time.time()
            try:
                clients = (await self._legacy_get("stat/sta"))[:MAX_CLIENTS]
            except (httpx.HTTPError, ValueError):
                clients = []
            self.neighbours = [{"ip": c.get("ip"), "mac": c.get("mac"), "name": c.get("name") or c.get("hostname"), "port": str(c.get("sw_port") or "") if c.get("is_wired") else "",
                                "behind": by_mac.get(str(c.get("sw_mac") if c.get("is_wired") else c.get("ap_mac")).lower(), "")} for c in clients]
            try:
                networks = (await self._legacy_get("rest/networkconf"))[:MAX_NETWORKS]
            except (httpx.HTTPError, ValueError):
                networks = []  # this account may not be allowed to see them
            self.networks = [{"network": n["ip_subnet"], "name": n.get("name")} for n in networks
                             if n.get("ip_subnet") and n.get("enabled", True) and not any(word in str(n.get("purpose")) for word in NOT_YOURS)]

        out: list[Device] = []
        for d in devices:
            state_text, state_status = LEGACY_STATE.get(d.get("state"), ("Unknown", Status.UNKNOWN))
            sysstats = d.get("system-stats") or {}
            dev = Device(
                id=self.dev_id(d.get("mac", d.get("_id", "x"))),
                name=d.get("name") or d.get("model") or "UniFi device",
                category="network",
                source=self.source,
                behind=by_mac.get(str((d.get("uplink") or {}).get("uplink_mac")).lower(), ""),
                behind_port=str((d.get("uplink") or {}).get("uplink_remote_port") or ""),
            )
            if ports := ports_from_table(d.get("port_table")):
                self.fronts[dev.id] = ports
            self._device_checks(
                dev, state_text, state_status,
                number(sysstats.get("cpu")), number(sysstats.get("mem")),
                d.get("upgradable"), d.get("version"),
            )
            temps = [number(t.get("value")) for t in d.get("temperatures") or [] if number(t.get("value"))]
            if temps:
                gauge, check = metric("Temperature", max(temps), th["temp_c"], "°C")
                dev.gauges.append(gauge)
                dev.checks.append(check)
            dev.booted = started_at(time.time(), d.get("uptime"))
            dev.info = {
                k: str(v) for k, v in {
                    "Type": LEGACY_TYPE.get(d.get("type"), d.get("type")),
                    "Model": d.get("model"),
                    "IP": d.get("ip"),
                    "MAC": d.get("mac"),
                    "Firmware": d.get("version"),
                    "Clients": d.get("num_sta"),
                    "Uptime": human_uptime(number(d.get("uptime"))),
                }.items() if v not in (None, "", "-")
            }
            out.append(dev)

        # Internet / WAN tile
        wan, www = health.get("wan", {}), health.get("www", {})
        inet = Device(id=self.dev_id("internet"), name="Internet", category="network", source=self.source)
        inet.checks.append(Check("WAN", HEALTH.get(wan.get("status"), Status.UNKNOWN), wan.get("status", "unknown")))
        inet.checks.append(Check("Internet", HEALTH.get(www.get("status"), Status.UNKNOWN), www.get("status", "unknown")))
        latency = number(www.get("latency"))
        if latency is not None:
            gauge, check = metric("Latency", latency, th["latency_ms"], " ms", 500)
            inet.gauges.append(gauge)
            inet.checks.append(check)
        inet.info = {
            k: str(v) for k, v in {
                "WAN IP": wan.get("wan_ip"),
                "ISP": wan.get("isp_name") or wan.get("isp_organization"),
                "Speed test down": f"{www['xput_down']:.0f} Mbps" if www.get("xput_down") else None,
                "Speed test up": f"{www['xput_up']:.0f} Mbps" if www.get("xput_up") else None,
                "Internet uptime": human_uptime(number(www.get("uptime"))),
            }.items() if v not in (None, "", "-")
        }

        # Site summary tile (LAN + Wi-Fi health, client counts)
        lan, wlan = health.get("lan", {}), health.get("wlan", {})
        site = Device(id=self.dev_id("site"), name=f"{self.name} site", category="network", source=self.source)
        site.checks.append(Check("Controller", Status.OK, "Reachable"))
        site.checks.append(Check("LAN", HEALTH.get(lan.get("status"), Status.UNKNOWN), lan.get("status", "unknown")))
        site.checks.append(Check("Wi-Fi", HEALTH.get(wlan.get("status"), Status.UNKNOWN), wlan.get("status", "unknown")))
        site.info = {
            "Wired clients": str(lan.get("num_user", "?")),
            "Wi-Fi clients": str(wlan.get("num_user", "?")),
            "Devices": str(len(devices)),
            "API": "Classic (username/password)",
        }
        return [site, inet, *out]
