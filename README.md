<p align="center"><img src="assets/logo-icon.svg" width="96" alt="Box Beacon logo"></p>

# Box Beacon

**A traffic-light dashboard for your home lab.** One page shows every Pi, NAS, switch, access point, Home Assistant install and Windows PC as a green / amber / red heat map. Each kind of device also gets its own tab with the details.

It's built to run in Docker on a Raspberry Pi, and you can reach it from anywhere through a Cloudflare Tunnel.

![Overview heat map](docs/overview.png)

| Network tab | On a phone |
|---|---|
| ![Network tab](docs/network.png) | <img src="docs/mobile.png" width="260"> |

## What it watches

| Tab | How it gets the data | What it checks |
|---|---|---|
| **Network** | UniFi Network API (API key or local account) | Each gateway, switch and AP: online/offline, CPU, memory, firmware updates. Also how many devices are online, client counts, and WAN/internet health and latency (classic login only) |
| **Raspberry Pi** | Python agent | CPU, memory, temperature, disk space, **under-voltage and throttling**, reboot required, failed systemd units, **unhealthy or restart-looping Docker containers** |
| **QNAP** | QTS web API (nothing to install on the NAS) | System health, CPU, memory, temperature, volume space, **SMART status and temperature for each disk**, fan alerts, firmware updates |
| **Home Assistant** | REST API with a long-lived token | API up, **errors in the log** (grouped, with the messages), unavailable entities, pending updates for Core, OS and add-ons |
| **Windows** | PowerShell agent (nothing to install) | CPU, memory, disks, pending reboot, stopped automatic services, critical events and error floods in the event log, Defender real-time protection and signature age |
| **Linux** | Python agent | Same as the Pi tab, without the Pi-specific checks |
| **Services** | Built-in checks | Ping, TCP port, or HTTP check for anything else (DNS, web UIs, printers, cameras, the DVR) |

Every device ends up with a list of checks, and the tile takes the colour of its worst check:
**✓ green = OK · ! amber = warning · ✕ red = critical · ? grey = unknown**.
If an agent stops reporting for 5 minutes, its tile turns red.

## Quick start (Raspberry Pi)

You need a Pi 4 or 5 (or any Linux box) with Docker and the Docker Compose plugin installed.

```bash
git clone https://github.com/YOUR-NAME/boxbeacon.git
cd boxbeacon
cp .env.example .env
cp config/config.example.yaml config/config.yaml
```

1. In `.env`, set `AGENT_TOKEN` to a long random string (make one with `openssl rand -hex 32`), and set `UI_USERNAME` and a `UI_PASSWORD` of at least 12 characters. The dashboard will not open without them.
2. In `config/config.yaml`, fill in your UniFi, Home Assistant and QNAP details, or delete the sections you don't use.
3. Start it:

```bash
docker compose up -d --build
```

Then open `http://<pi-ip>:8080`. The Pi it runs on shows up straight away, because the compose file also starts an agent for the host.

> **Prebuilt image:** if you fork this repo, the included GitHub Action builds `ghcr.io/<you>/boxbeacon` for arm64 and amd64 on every push. To use it, replace `build: .` with that image in `docker-compose.yml`.

## Setting up each source

### UniFi
**Recommended: API key.** Requires UniFi Network 9 or newer. In the Network app go to *Settings → Control Plane → Integrations → Create API key*. Put the key in `.env` as `UNIFI_API_KEY`.

```yaml
unifi:
  - name: UniFi
    url: https://192.168.1.1          # UniFi OS console (UDM, UCG, Cloud Key Gen2+...)
    # url: https://192.168.1.5:8443   # self-hosted Network server
    api_key: ${UNIFI_API_KEY}
    verify_ssl: false
```

**Alternative: a local read-only admin.** Use `username` and `password` instead of `api_key`. This also adds an *Internet* tile with WAN status, latency and speed test results. Use a **local** account, not your Ubiquiti cloud login.

### Home Assistant
Sign in as an **admin** user, open *Profile → Security → Long-lived access tokens → Create token*, and put the token in `.env` as `HA_TOKEN`. Admin rights are needed to read the error log.

Noisy entities that are meant to be unavailable can be skipped with `ignore_entities` (wildcards work).

### QNAP
Create a dedicated **admin** user on each NAS, with 2-step verification turned off for that user. Then add one block per NAS:

```yaml
qnap:
  - name: NAS1
    host: 192.168.1.30
    username: boxbeacon
    password: ${QNAP_PASSWORD}
```

### Raspberry Pis and Linux machines: the Python agent
**Option A – Docker.** On each extra Pi, copy the `agent:` service from `docker-compose.yml` and change `BOXBEACON_URL` to `http://<boxbeacon-pi-ip>:8080`.

**Option B – systemd service (no Docker).**

```bash
cd agents/python
sudo ./install.sh http://<boxbeacon-pi-ip>:8080 YOUR_AGENT_TOKEN "Kitchen Pi"
```

To see what the agent would send without sending it, run `python3 boxbeacon_agent.py --print`.

### Windows PCs: the PowerShell agent
Copy the `agents/windows` folder to the PC. Then, from an **elevated** PowerShell window:

```powershell
powershell -ExecutionPolicy Bypass -File .\install-task.ps1 -Url http://<boxbeacon-pi-ip>:8080 -Token YOUR_AGENT_TOKEN -Name "Office PC"
```

This creates a Scheduled Task, *Box Beacon Agent*, that runs every minute as SYSTEM. The token is stored in `C:\ProgramData\BoxBeacon`, and only SYSTEM and Administrators can read that folder. To remove it, run `.\install-task.ps1 -Uninstall`.

If a service is meant to be stopped, add it to `IgnoreServices` in `C:\ProgramData\BoxBeacon\config.json`.

### Anything else
```yaml
ping:
  targets:
    - { name: DNS server, host: 192.168.1.40, port: 53 }
    - { name: Printer, host: 192.168.1.60 }
    - { name: Grafana, url: "http://192.168.1.50:3000", category: service }
```

## Remote access with Cloudflare

You don't need to open any ports on your router.

1. In Cloudflare go to **Zero Trust → Networks → Tunnels → Create a tunnel** (choose *Cloudflared*). Copy the token into `.env` as `CLOUDFLARE_TUNNEL_TOKEN`.
2. Add a **public hostname**, for example `status.example.com`, pointing to **`http://boxbeacon:8080`**.
3. Start the tunnel together with Box Beacon:
   ```bash
   docker compose --profile tunnel up -d
   ```
4. **Protect it.** Go to **Zero Trust → Access → Applications → Add → Self-hosted** for `status.example.com`, with a policy that allows only your email address. Cloudflare will then ask for a one-time code before anyone can see the dashboard.
5. *(Only if agents outside your home will report over the internet.)* Add a second self-hosted Access application for the path `status.example.com/api/agent/report` with a **Bypass** policy. That path is still protected by your `AGENT_TOKEN`. Agents inside your home should just use the Pi's LAN address.

Cloudflare Access is a second lock on the door. The Box Beacon login from `.env` is always required as well.

## Security notes
- Every page needs a login. Until `UI_USERNAME` and `UI_PASSWORD` are set, the dashboard shows a setup page instead.
- Agents can only *send* data, and only with the correct `AGENT_TOKEN`. Box Beacon never sends commands to anything.
- Collectors only read. Use read-only or dedicated accounts wherever the product allows it.
- The host agent mounts `/`, `/proc` and `/sys` **read-only**. Optionally it also mounts the Docker socket, so it can spot unhealthy containers. If you'd rather not allow that, delete the docker.sock line.
- Secrets belong in `.env`, which git ignores. Never commit it.

## Tuning
Thresholds are written as `[amber, red]` in `config.yaml` and apply to every device:

```yaml
thresholds:
  cpu_percent: [85, 95]
  disk_percent: [80, 90]
  temp_c: [70, 80]
```

## How this project is run
Box Beacon follows ten rules, set out in [CONTRIBUTING.md](CONTRIBUTING.md): nothing is committed until the owner says so, every change is tested twice, every change goes in the [changelog](CHANGELOG.md), Python wherever possible, every file explains itself, and help ships with every feature. New to the code? Start with the guide in [docs/learn](docs/learn/README.md).

## Development
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
UI_USERNAME=admin UI_PASSWORD=change-me-please BOXBEACON_CONFIG=config/config.yaml BOXBEACON_DATA_DIR=./data uvicorn app.main:app --reload --port 8080
```

```
app/
  main.py            web server + API + background loops
  models.py          Device / Check / Status - the shared data model
  agents.py          turns agent reports into devices (thresholds applied here)
  collectors/        one file per thing we pull from (unifi, homeassistant, qnap, ping)
  static/            the dashboard (plain HTML/CSS/JS, no build step)
agents/
  python/            Pi / Linux agent (+ systemd installer)
  windows/           PowerShell agent (+ scheduled task installer)
```

**Adding a new source:** create a file in `app/collectors/` with a class that inherits `Collector` and implements `async def collect(self) -> list[Device]`. Register it in `collectors/__init__.py`. Ideas: Proxmox, Synology, AdGuard Home, Pi-hole, UPS via NUT, Victron, certificate expiry.

## API
| Method | Path | |
|---|---|---|
| GET | `/api/state` | Everything the dashboard shows |
| GET | `/api/events?limit=50` | Recent colour changes |
| POST | `/api/agent/report` | Agent reports (`Authorization: Bearer <AGENT_TOKEN>`) |
| DELETE | `/api/devices/{id}` | Forget an agent |
| GET | `/healthz` | Health check |

## Licence
Copyright © 2026. All rights reserved while the free and paid edition licences are chosen.
