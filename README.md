<p align="center"><img src="assets/logo-icon.svg" width="112" alt="Box Beacon logo: a lighthouse on a network switch"></p>

<h1 align="center">Box Beacon</h1>

<p align="center"><strong>See the health of every device on your network at a glance.</strong><br>
A traffic-light dashboard for homes and small businesses, running on a Raspberry Pi.</p>

<p align="center"><a href="https://github.com/Demiwargod/BoxBeacon/actions/workflows/tests.yml"><img src="https://github.com/Demiwargod/BoxBeacon/actions/workflows/tests.yml/badge.svg" alt="Tests"></a></p>

![Box Beacon overview: a heat map of every device, grouped by type](docs/overview.png)

Box Beacon watches your switches, access points, Raspberry Pis, QNAP storage, Home Assistant and Windows PCs, and shows each one as a green, amber or red tile. Click any tile for the detail, or open a device type's tab to see them all. It runs in Docker on a Pi, needs a login for every page, and can be reached securely from anywhere through Cloudflare.

| The Network tab | On a phone |
|---|---|
| ![Network tab showing switches and access points](docs/network.png) | <img src="docs/mobile.png" width="260" alt="Box Beacon on a phone"> |

## Contents

- [What it watches](#what-it-watches)
- [What you need](#what-you-need)
- [Install](#install)
- [Connect your devices](#connect-your-devices)
- [Using the dashboard](#using-the-dashboard)
- [Remote access](#remote-access)
- [Settings](#settings)
- [Updating](#updating)
- [Security](#security)
- [Licence](#licence)

## What it watches

| Tab | How it connects | What it checks |
|---|---|---|
| **Network** | UniFi Network (API key or local account) | Every gateway, switch and access point: online or offline, CPU, memory, firmware updates, clients, and internet health and latency |
| **Raspberry Pi** | Box Beacon agent | CPU, memory, temperature, disk space, under-voltage and throttling, reboot needed, failed services, unhealthy Docker containers |
| **QNAP** | QNAP's own web interface (nothing to install) | System health, CPU, memory, temperature, free space on each volume, disk health and temperature, fan alerts, firmware updates |
| **Home Assistant** | Home Assistant API | Errors in the log (with the messages), unavailable devices, waiting updates for Core, OS and add-ons |
| **Windows** | Secure Windows agent, added in Settings (encrypted, a certificate for each PC) | CPU load and temperature, memory, graphics card load, disk space, drive health, wear and temperature, battery health, network adapters, restart waiting |
| **Linux** | Box Beacon agent | The same as a Pi, without the Pi-only power checks |
| **Services** | Built in | Ping, port or web-page checks for anything else: printers, cameras, recorders, DNS, web apps |

Each device gets a list of checks, and its tile shows the worst one:

| Tile | Meaning |
|---|---|
| ✓ Green | Everything is fine |
| ! Amber | Worth a look soon |
| ✕ Red | Needs attention now |
| ? Grey | No data yet |

A device that stops reporting for 5 minutes turns red, and every colour change is listed under **Recent changes**.

## What you need

| | |
|---|---|
| **Hardware** | Raspberry Pi 4 or 5 (64-bit), or any computer that runs Docker |
| **Software** | Docker with the Docker Compose plugin |
| **Network** | The Pi needs to reach the devices you want to watch |
| **Optional** | A Cloudflare account and domain, for viewing it away from home |

## Install

```bash
git clone https://github.com/Demiwargod/BoxBeacon.git
cd BoxBeacon
cp .env.example .env
cp config/config.example.yaml config/config.yaml
```

1. **Set your passwords** in `.env`:
   - `UI_USERNAME` and `UI_PASSWORD` – your dashboard login. The password must be at least 12 characters; the dashboard will not open without it. Use letters and numbers, without quotes: Docker changes a `$` in this file, so avoid it.
   - `AGENT_TOKEN` – a long random string that agents use to prove who they are. Make one with `openssl rand -hex 32`.
   - `BOXBEACON_PORT` – only if another app already uses port 8080 on this machine: set another number, such as `8090`.
2. **Choose what to watch** in `config/config.yaml`. Fill in the sections for the devices you have and delete the rest.
3. **Start it:**

   ```bash
   docker compose up -d --build
   ```

4. Open `http://<your-pi's-address>:8080` (or your `BOXBEACON_PORT`) and sign in. The Pi itself appears within a minute.
5. **Keep it up to date by itself** (recommended): run this once, then Box Beacon checks for new versions every hour and installs them. See [Updating](#updating).

   ```bash
   sudo python3 updater/boxbeacon_update.py install
   ```

## Connect your devices

### UniFi network

**The easy way – in Settings:** open **Settings** (the cog, top right) and fill in **UniFi network**: the address you open UniFi with (for example `https://192.168.10.5:11443` for UniFi OS Server, or `https://192.168.10.5:8443` for an older self-hosted server), then an **API key** or a local **username and password**, and press **Save**. The key and password stay on your Box Beacon machine and are never shown again. If `config.yaml` already has a UniFi section, Settings offers **Manage it here instead**, which copies it across; from then on the Settings one is used.

**Or in `config.yaml`:** in the UniFi Network app, go to **Settings → Control Plane → Integrations → Create API key** (UniFi Network 9 or newer). Put the key in `.env` as `UNIFI_API_KEY`, then:

```yaml
unifi:
  - name: UniFi
    url: https://192.168.1.1          # UniFi console (UDM, UCG, Cloud Key)
    # url: https://192.168.1.5:8443   # self-hosted UniFi Network server
    api_key: ${UNIFI_API_KEY}
    verify_ssl: false
```

Prefer a username and password? Use a **local**, read-only UniFi account (not your Ubiquiti cloud login) with `username` and `password` instead of `api_key`. This also adds an **Internet** tile with your connection status and speed test results.

### Home Assistant

Sign in to Home Assistant as an **administrator** and click your name at the bottom of the sidebar to open your profile. Scroll to the bottom to **Long-lived access tokens** (on some versions it is on the **Security** tab) and choose **Create token**. Copy the token straight away; it is only shown once. Administrator access is needed to read the error log.

**The easy way – in Settings:** open **Settings**, fill in **Home Assistant** with its address (for example `http://192.168.10.101:8123`, or `http://192.168.10.101` if you open it without a port number) and the token, and press **Save**.

Under **What counts as a problem** you can set:

- **Unavailable entities: amber at / red at** – how many entities Home Assistant can't reach before the tile turns amber or red. The tile also says which types they are, biggest first (for example *420 unavailable: 180 sensor, 120 switch, 60 light*), and the card's Details list the first 15 by name.
- **Errors in its log (last hour): amber at / red at.**
- **Show pending updates as a warning** – untick to list updates without turning the tile amber.
- **Ignore these entities** – one pattern per line, where `*` matches anything: `sensor.*_battery`, `media_player.*`, or a single entity such as `switch.garden_lights`. Good for things that are often off on purpose. To clear out entities left behind by removed devices, see **Settings → Devices & services → Entities** in Home Assistant, filtered by status.

**Or in `config.yaml`:** put the token in `.env` as `HA_TOKEN`, then:

```yaml
homeassistant:
  - name: Home Assistant
    url: http://192.168.1.20:8123
    token: ${HA_TOKEN}
    ignore_entities:
      - "sensor.*_firmware"            # skip devices that are meant to be unavailable
```

### QNAP storage

Create a separate **administrator** user on each NAS for Box Beacon, with 2-step verification turned off for that user. Use the same username and password on every NAS.

**The easy way – in Settings:** open **Settings** (the cog, top right). Under **QNAP storage**, enter the username and password, then the IP address of each NAS; press **+ Add another NAS** for more. Press **Save QNAP settings**. They appear on the QNAP tab within a minute, with no restart needed. If a NAS's web page uses a port other than 443, add it after a colon, for example `192.168.10.20:8080`. The password is kept on your Box Beacon machine only and is never shown again; leave the box empty to keep it.

**Or in `config.yaml`**, which also lets each NAS have its own login: put the password in `.env` as `QNAP_PASSWORD`, then:

```yaml
qnap:
  - name: NAS1
    host: 192.168.1.30
    username: boxbeacon
    password: ${QNAP_PASSWORD}
```

### Raspberry Pis and Linux computers

The Pi running Box Beacon is watched automatically. For each other Pi or Linux computer, pick one:

- **With Docker:** copy the `agent:` section from `docker-compose.yml` to that machine and set `BOXBEACON_URL` to `http://<box-beacon-pi>:8080`.
- **Without Docker:**

  ```bash
  cd agents/python
  sudo ./install.sh http://<box-beacon-pi>:8080 YOUR_AGENT_TOKEN "Kitchen Pi"
  ```

To see exactly what the agent reports, without sending anything, run `python3 boxbeacon_agent.py --print`.

### Windows PCs

Windows PCs are added in **Settings → Windows agents**. Each PC gets its own certificate, and its reports travel encrypted, straight to your Box Beacon. Box Beacon only accepts reports from PCs you have added, and a PC only sends to your Box Beacon.

**Turn it on (once)**

1. Open **Settings** (the cog, top right) and find **Windows agents**. Press **Set up**.
2. Box Beacon shows a **recovery code**, such as `BB7Q-K4MX-92TD-WF3N-H8PZ-6RCL`. This is the only time it's shown. **Copy**, **Download** or **Print** it and keep it somewhere safe and offline. If Box Beacon is ever rebuilt, this code brings every PC back without visiting them.
3. Tick **I've saved the recovery code** and press **Continue**.
4. Under **Address PCs use to reach Box Beacon**, type the IP address of the machine Box Beacon runs on, with the dashboard's port, for example `192.168.10.117:8090`. Use the address on your network, not the Cloudflare one.

**Add a PC**

1. Type a name, such as `Office PC`, and press **Add PC**.
2. On that PC, open **PowerShell as administrator** (right-click the Start button, then **Terminal (Admin)**).
3. Press **Copy the line** in Settings, paste it into PowerShell and press Enter. The line works once, within an hour. If it runs out, press **New code** next to the PC.
4. The installer shows two fingerprints: the one from Settings and the one from the server. If they don't match, it stops and installs nothing.

The PC makes its own key, kept in its security chip (TPM) when it has one, and the key never leaves the PC. The PC then reports every minute and appears on the **Windows** tab.

**What the list shows**

| Column | Meaning |
|---|---|
| **Status** | ✓ Reporting, ✕ Not reporting (nothing for 5 minutes), ? Waiting for install, or ! Code ran out |
| **Connection** | 🔒 Encrypted, once the PC has its certificate |
| **Certificate** | When the PC's certificate runs out. Each PC renews its own a month before. |

**Remove** cancels that PC's certificate straight away, so it can't report again, even with its old files. To also take the agent off the PC, run this there in PowerShell as administrator:

```powershell
powershell -ExecutionPolicy Bypass -File "$env:ProgramData\BoxBeacon\SecureAgent\boxbeacon-secure-agent.ps1" -Uninstall
```

**Rebuilt Box Beacon?** In **Settings → Windows agents**, open **Restore from your recovery code** and type it in. PCs reconnect by themselves within a minute; rename them if you like. To check that a saved copy of the code is right, use **Recovery code and starting over → Check**. Lost the code? **Start over** makes a new one, but every PC must be added again.

**Good to know**

- PCs report to port **8443** on Box Beacon's address. If something else uses 8443, set `BOXBEACON_AGENT_PORT` in `.env` and run `docker compose up -d`.
- PCs report on your home network. A laptop away from home shows as Not reporting until it's back.
- Plain Windows doesn't report every temperature. If a PC's CPU temperature isn't available, its card says so instead of turning red. Graphics card temperatures and fan speeds aren't shown yet.
- To see what a PC would send, run the agent with `-Print` in PowerShell as administrator.

**The older Windows agent** (`agents/windows/install-task.ps1`, using `AGENT_TOKEN`) still works, and also checks stopped services, the event log and Microsoft Defender. Its reports aren't encrypted unless you use an https address.

### Anything else

```yaml
ping:
  targets:
    - { name: Printer, host: 192.168.1.60 }                                # ping
    - { name: DNS server, host: 192.168.1.40, port: 53 }                   # port check
    - { name: Recorder web page, url: "http://192.168.1.50", category: network }  # web check
```

`category` chooses the tab: `network`, `pi`, `qnap`, `homeassistant`, `windows`, `linux` or `service` (the default).

## Using the dashboard

Each type of device has its own tab along the top, shaped like a folder divider and in its own colour. The tab you open joins the panel below it, and the panel takes the same colour, so you can always see where you are.

- **Overview** shows every device as a tile, grouped by type. The coloured square beside each group's name matches that type's tab.
- **Name order:** devices, and each device's volumes and disks, are listed by name with numbers counted properly (NAS1, NAS2 … NAS10), so nothing moves around when a status changes. Problems are easy to spot by colour, and **Only show problems** hides the rest.
- **Filter by status:** press one of the four totals at the top of the Overview (Critical, Warning, OK, Unknown) to show only those devices and their recent changes. Press it again, or **Show all**, to see everything.
- **The issues badge** at the top right (for example **✕ 7 issues**) takes you to the Overview showing only the critical devices, or the warnings if nothing is critical.
- **The badge on a tab** shows how many devices of that type have problems, in the colour of the worst one: ✕ red for critical, ! amber for a warning. With no problems it shows how many devices there are. A grey tab with **0** has nothing set up yet; open it to see how to add one.
- **Tap a tile** to open its details in a window. Tap **Close**, tap outside the window or open another tab to close it.
- **Only show problems** on a type's tab hides everything that is green.
- **Keyboard:** Tab moves to the row of tabs, then the left and right arrow keys move between them.
- **Settings** – the cog in the top right corner. It shows the version you are running, lets you control updates (see [Updating](#updating)), and is where you connect your [UniFi network](#unifi-network), [Home Assistant](#home-assistant) and [QNAP storage](#qnap-storage). Changes there take effect straight away; no files to edit. Each part has **Save**, and **Clear** to forget what was saved there (password, key or token included) and start over.
- **Settings backup** – at the bottom of Settings, **Download settings backup** gives you a Markdown file with every setting: addresses, ports, usernames and choices. Passwords, API keys and tokens are never in it, so it is safe to email or print. To rebuild, type the settings back in and add the secrets from where you keep them.
- **On a phone** the tabs scroll sideways; swipe them to see the rest.

Colours always come with an icon and a word (✓ OK, ! Warning, ✕ Critical, ? Unknown), so nothing depends on colour alone. The dashboard updates itself every few seconds; there is no need to refresh the page.

## Remote access

View Box Beacon away from home without opening any ports on your router:

1. In Cloudflare, go to **Zero Trust → Networks → Tunnels → Create a tunnel** and choose **Cloudflared**. Copy the token into `.env` as `CLOUDFLARE_TUNNEL_TOKEN`.
2. Add a **public hostname**, for example `status.example.com`, pointing to `http://boxbeacon:8080`.
3. Start Box Beacon with the tunnel:

   ```bash
   docker compose --profile tunnel up -d
   ```

4. **Add a second lock:** in **Zero Trust → Access → Applications**, add a **Self-hosted** application for `status.example.com` that only allows your email address. Cloudflare then asks for a one-time code before the Box Beacon login.

Agents outside your home can report over the internet too: add a second Access application for the path `status.example.com/api/agent/report` with a **Bypass** policy. That path still needs your `AGENT_TOKEN`.

Already run a Cloudflare tunnel on the same machine or network? You can add Box Beacon to it instead of starting a new one: give that tunnel a public hostname pointing at `http://<pi-address>:8080`, and leave `CLOUDFLARE_TUNNEL_TOKEN` empty.

### Single sign-on (no Box Beacon password)

Once Box Beacon is behind a Cloudflare Access application, it can trust Cloudflare's sign-in, so you only sign in once. Box Beacon checks Cloudflare's signed pass on every visit, so it cannot be faked.

1. **Find your team domain.** In Zero Trust, go to **Settings**; it looks like `yourteam.cloudflareaccess.com`.
2. **Find the application's AUD tag.** In **Access → Applications**, choose **Configure** on your Box Beacon application and copy the **Application Audience (AUD) Tag**.
3. **Add both to `.env`:**

   ```
   CF_ACCESS_TEAM_DOMAIN=yourteam.cloudflareaccess.com
   CF_ACCESS_AUD=the-long-aud-tag
   ```

4. **Restart:** `docker compose up -d`. Box Beacon needs internet access to fetch Cloudflare's signing keys.

Open your Cloudflare address: after Cloudflare's sign-in, the dashboard opens with no second login, and the top right shows the email you signed in with (☁ means through Cloudflare).

**Signing in with your work or Microsoft account.** Cloudflare Access can use Microsoft Entra ID (or Google, GitHub and others) instead of email codes: in Zero Trust, go to **Settings → Authentication → Login methods → Add new** and follow the steps, then allow it in your Box Beacon Access application. Box Beacon needs no change: it trusts whoever Cloudflare lets in.

**Still asked for the Box Beacon password through Cloudflare?** Single sign-on is not set up yet, or the settings don't match. Check both lines are in `.env` and Box Beacon was restarted with `docker compose up -d`, then look for the reason with `docker compose logs boxbeacon | grep sso` (for example `InvalidAudienceError` means the AUD tag is wrong). At home, the local address (`http://<pi-address>:8080`) still asks for `UI_USERNAME` and `UI_PASSWORD`. To allow only Cloudflare sign-in, leave `UI_PASSWORD` empty; the local address then shows a page pointing you to the Cloudflare address.

## Settings

Warning levels are set as `[amber, red]` in `config/config.yaml` and apply to every device:

```yaml
thresholds:
  cpu_percent: [85, 95]
  mem_percent: [85, 95]
  disk_percent: [80, 90]
  temp_c: [70, 80]        # a Raspberry Pi 5 slows itself down at 85 °C
  disk_temp_c: [50, 60]   # NAS hard drives
  latency_ms: [100, 500]
  # Windows PCs with the secure agent
  cpu_temp_c: [85, 95]
  gpu_temp_c: [85, 95]
  drive_temp_c: [60, 70]
  disk_wear_percent: [80, 90]
  network_errors: [100, 1000]
  battery_health_percent: [60, 40]   # lower is worse: amber at 60% of the original charge
```

After changing settings, restart with `docker compose restart boxbeacon`.

## Updating

### Automatic updates

Run this once in the Box Beacon folder:

```bash
sudo python3 updater/boxbeacon_update.py install
```

From then on, the updater checks every hour for a newly published version of Box Beacon. When it finds one, it installs it and rebuilds Box Beacon, then checks the new version is answering. If it isn't, the updater goes back to the version you had and tries no more until you ask. Your `.env`, `config/config.yaml`, devices and history are never touched.

Open **Settings** (the cog, top right) to see what it found and did:

- **Install new versions automatically** – untick to only install when you press **Update now**.
- **Check now** – look for a new version straight away instead of waiting for the hour.
- **Update now** – install the newest version now.

While an update installs, Settings shows a progress bar with the step it is on (Downloading, Building, Restarting, Checking) and how long it has been running. Building takes longest on a Raspberry Pi, usually a few minutes; Box Beacon times each build so the next estimate is closer. The dashboard drops out for a few seconds while it restarts, then reloads by itself on the new version.

The updater picks up a button press within 5 minutes. To see its log: `journalctl -u boxbeacon-updater -n 20`. To remove it: `sudo python3 updater/boxbeacon_update.py uninstall`.

If you have changed any file that came with Box Beacon (for example `docker-compose.yml`), the updater stops and Settings lists the files, so your changes are never overwritten. Put settings in `.env` instead, then undo the edit with `git checkout -- <file>`.

### Updating by hand

```bash
cd BoxBeacon
git fetch --tags
git checkout v0.2.0        # the version you want
docker compose up -d --build
```

Your settings, devices and history are kept. See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

## Security

- **Every page needs a login.** Until a username and password are set, Box Beacon shows a setup page instead of the dashboard.
- **Read-only.** Box Beacon only reads from your devices and never sends them commands. Use read-only or dedicated accounts wherever you can.
- **Agents can only report.** They need your `AGENT_TOKEN`, and they cannot read anything back.
- **Windows agents use a certificate each.** Their reports are encrypted, and both ends check each other: Box Beacon only accepts PCs you added, and each PC only talks to your Box Beacon. Box Beacon never keeps your recovery code, only a fingerprint of it.
- **Host access is read-only.** The built-in agent can see the Pi's system information but cannot change it. It can also check your Docker containers' health; remove the `docker.sock` line from `docker-compose.yml` if you'd rather it didn't.
- **Your secrets stay in `.env`**, which is never uploaded anywhere.

Found a security problem? Please report it privately – see [SECURITY.md](SECURITY.md).

## Licence

Copyright © 2026 Demi War Gods Software.

Box Beacon is licensed under the [PolyForm Strict License 1.0.0](LICENSE). In short:

- ✓ You may **use** Box Beacon for personal and other noncommercial purposes, including charities, schools and public bodies.
- ✕ You may not **copy, share or redistribute** it, or **change** it or build other software from it.
- ✕ Commercial use needs a separate commercial licence from Demi War Gods Software.

The [full licence text](LICENSE) is what applies; this summary is only a guide.
