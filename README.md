<p align="center"><img src="assets/logo-icon.svg" width="112" alt="Box Beacon logo: a lighthouse on a network switch"></p>

<h1 align="center">Box Beacon</h1>

<p align="center"><strong>See the health of every device on your network at a glance.</strong><br>
A traffic-light dashboard for home offices, small offices and small MSPs, running on a Raspberry Pi.<br>
Produced by Demi War Gods Software.</p>

<p align="center"><a href="https://github.com/Demiwargod/BoxBeacon/actions/workflows/tests.yml"><img src="https://github.com/Demiwargod/BoxBeacon/actions/workflows/tests.yml/badge.svg" alt="Tests"></a></p>

![Box Beacon overview: what needs attention, a circle of every device, and the last 24 hours for each area](docs/overview.png)

Box Beacon watches your switches, access points, Raspberry Pis, QNAP storage, Home Assistant, Windows PCs, Macs, and what you keep in Azure and AWS. Every device is sorted into an area (Network, Hardware, Internet, Software, Other) and a type (switches, storage, cameras…). The Overview shows what needs attention first, with a circle of every device that grows the longer a problem lasts. Press anything for its graphs and details. Problems become issues you can comment on, mute or resolve, and email tells you once when something fails and once when it's back. It runs in Docker on a Pi, needs a login for every page, and can be reached securely from anywhere through Cloudflare.

| One device, with its graph | On a phone |
|---|---|
| ![A server's page: its readings, a graph of the fullest disk, its checks and recent errors](docs/device.png) | <img src="docs/mobile.png" width="260" alt="Box Beacon on a phone"> |

## Contents

- [What it watches](#what-it-watches)
- [What you need](#what-you-need)
- [Install](#install)
- [Connect your devices](#connect-your-devices)
- [Using the dashboard](#using-the-dashboard)
- [The Map and your switches](#the-map-and-your-switches)
- [Issues and mutes](#issues-and-mutes)
- [Updates and downtime](#updates-and-downtime)
- [Email alerts](#email-alerts)
- [Certificates](#certificates)
- [Cloud storage and costs](#cloud-storage-and-costs)
- [Users and roles](#users-and-roles)
- [History](#history)
- [Wall screen](#wall-screen)
- [Remote access](#remote-access)
- [Settings](#settings)
- [Updating](#updating)
- [Security](#security)
- [Licence](#licence)

## What it watches

| What | How it connects | What it checks |
|---|---|---|
| **Network** | UniFi Network (API key or local account) | Every gateway, switch and access point: online or offline, CPU, memory, firmware updates, clients, and internet health and latency |
| **Switches** of nearly any make | SNMP, for looking only. Box Beacon finds them | Every port: what's plugged in, speed, traffic, errors and power (PoE). CPU, memory, and whether there's newer firmware for the models it knows |
| **Raspberry Pi** | Box Beacon agent | CPU, memory, temperature, disk space, under-voltage and throttling, reboot needed, updates waiting, failed services, unhealthy Docker containers |
| **QNAP** | QNAP's own web interface (nothing to install) | System health, CPU, memory, temperature, free space on each volume, disk health and temperature, fan alerts, firmware updates |
| **Home Assistant** | Home Assistant API | Errors in the log (with the messages), unavailable devices, waiting updates for Core, OS and add-ons |
| **Windows** | Secure Windows agent, added in Settings (encrypted, a certificate for each PC) | CPU load and temperature, memory, graphics card load, disk space, drive health, wear and temperature, battery health, network adapters, updates and restarts waiting |
| **Mac** | Mac agent, added in New devices (encrypted, a certificate for each Mac) | CPU, memory, disk space and health, battery health, network, updates waiting, time since start-up |
| **Linux** | Box Beacon agent | The same as a Pi, without the Pi-only power checks |
| **Anything else** | Built in | Ping, port or web-page checks: printers, cameras, recorders, iPads, DNS, web apps |
| **Websites** | Built in | When each website's certificate runs out |
| **Azure and AWS** | Read-only keys, added in Settings | How much is in each storage account and S3 bucket, and what the account costs |

Each device gets a list of checks, and shows the worst one:

| Status | Meaning |
|---|---|
| ✓ Green | Everything is fine |
| ! Amber | Worth a look soon |
| ✕ Red | Needs attention now |
| ? Grey | No data yet |
| ○ Light grey | Offline: a PC, laptop, phone or tablet that's switched off or away |

When something stops answering, or stops reporting for 5 minutes, what happens depends on what it is. Servers, Pis, storage, network kit and everything else that should always be on flash red. PCs, laptops, phones and tablets just go grey, because people switch them off. Every change is listed under **Recent changes**.

## What you need

| | |
|---|---|
| **Hardware** | Raspberry Pi 4 or 5 (64-bit), or any computer that runs Docker |
| **Software** | Docker with the Docker Compose plugin |
| **Network** | The Pi needs to reach the devices you want to watch |
| **Optional** | A Cloudflare account and domain, for viewing it from anywhere |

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

**The easy way – in Settings:** open **Settings → Connections** and fill in **UniFi network**: the address you open UniFi with (for example `https://192.168.1.5:11443` for UniFi OS Server, or `https://192.168.1.5:8443` for an older self-hosted server), then an **API key** or a local **username and password**, and press **Save**. The key and password stay on your Box Beacon machine and are never shown again. If `config.yaml` already has a UniFi section, Settings offers **Manage it here instead**, which copies it across; from then on the Settings one is used.

**Or in `config.yaml`:** in the UniFi Network app, go to **Settings → Control Plane → Integrations → Create API key** (UniFi Network 9 or newer). Put the key in `.env` as `UNIFI_API_KEY`, then:

```yaml
unifi:
  - name: UniFi
    url: https://192.168.1.1          # UniFi console (UDM, UCG, Cloud Key)
    # url: https://192.168.1.5:8443   # self-hosted UniFi Network server
    api_key: ${UNIFI_API_KEY}
    verify_ssl: false
```

Prefer a username and password? Use a **local**, read-only UniFi account (not your Ubiquiti cloud login) with `username` and `password` instead of `api_key`. This also adds **Internet**, with your connection status and speed test results.

UniFi also tells Box Beacon which switch or access point everything is connected to. Together with your [switches](#switches), that makes the [Map](#the-map-and-your-switches). The link is shown as **Connected through** on each device's page, where you can choose another.

### Switches

Box Beacon can show every port on your switches: what's plugged in, how fast it's running, how much is going through it, and whether it's getting errors. It works with nearly every managed switch, whatever the make, because they all answer the same questions, over something called SNMP.

1. Open **Network → Switches** and press **Find switches**. At the top is a **read-only name** Box Beacon has made up for you. It works like a password, for looking only.
2. Press **Look for switches**. Box Beacon asks every address it knows about. Any switch that answers sets itself up.
3. Under **Need one thing from you** are switches that are there but say nothing. Press one for the steps: usually you switch SNMP on, paste your read-only name and choose *read-only*. Then press **I've done it, look again**.

**Already have a read-only name on your switches?** Press **Change** and add it under *Others to try*.

**Does a switch answer to "public"?** Many do when they're new. Box Beacon will use it, and tells you, because anyone on your network can guess it. Paste your own name in, then remove `public`.

**Not listed?** Type its address at the bottom of the list. Box Beacon learns addresses from UniFi, from your agents and from [New devices](#finding-whats-on-your-network), so it may not know about it yet.

**Simple switches** have no way to answer, and some have only a web page. Press **Add one by hand** and say what it is and what it's plugged into. Everything seen on that port then goes under it by itself.

**UniFi switches** come with your UniFi connection, so there's nothing to do. Signing in to UniFi with a username and password also shows what's on each port; an API key shows only which ports are in use.

Box Beacon asks each switch about its ports once a minute, and what's plugged in every five. It can only look: there's nothing in it that can change a switch. The switch needs to be reachable from Box Beacon on UDP port 161.

Switches are part of the free edition.

### Home Assistant

Sign in to Home Assistant as an **administrator** and click your name at the bottom of the sidebar to open your profile. Scroll to the bottom to **Long-lived access tokens** (on some versions it is on the **Security** tab) and choose **Create token**. Copy the token straight away; it is only shown once. Administrator access is needed to read the error log.

**The easy way – in Settings:** open **Settings → Connections**, fill in **Home Assistant** with its address (for example `http://192.168.1.101:8123`, or `http://192.168.1.101` if you open it without a port number) and the token, and press **Save**.

Under **What counts as a problem** you can set:

- **Unavailable entities: amber at / red at** – how many entities Home Assistant can't reach before it turns amber or red. It also says which types they are, biggest first (for example *420 unavailable: 180 sensor, 120 switch, 60 light*), and its page lists the first 15 by name.
- **Errors in its log (last hour): amber at / red at.**
- **Show pending updates as a warning** – untick to list updates without turning it amber.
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

**The easy way – in Settings:** open **Settings → Connections**. Under **QNAP storage**, enter the username and password, then the IP address of each NAS; press **+ Add another NAS** for more. Press **Save QNAP settings**. They appear under **Hardware → Storage** within a minute, with no restart needed. If a NAS's web page uses a port other than 443, add it after a colon, for example `192.168.1.20:8080`. The password is kept on your Box Beacon machine only and is never shown again; leave the box empty to keep it.

**Or in `config.yaml`**, which also lets each NAS have its own login: put the password in `.env` as `QNAP_PASSWORD`, then:

```yaml
qnap:
  - name: NAS1
    host: 192.168.1.30
    username: boxbeacon
    password: ${QNAP_PASSWORD}
```

### Raspberry Pis and Linux computers

The Pi running Box Beacon is watched automatically. For each other Pi, Debian or Ubuntu machine:

1. Open **New devices**, press **Raspberry Pi or Linux machine** and give it a name.
2. Copy the line it shows, paste it on that machine (over SSH, for example) and press Enter. The line works once, within an hour.

It appears under **Hardware → Servers** within a minute.

<details><summary>Other ways to install it</summary>

- **With Docker:** copy the `agent:` section from `docker-compose.yml` to that machine and set `BOXBEACON_URL` to `http://<box-beacon-pi>:8080`.
- **By hand:**

  ```bash
  cd agents/python
  sudo ./install.sh http://<box-beacon-pi>:8080 YOUR_AGENT_TOKEN "Office Pi"
  ```

</details>

To see exactly what the agent reports, without sending anything:

```bash
sudo /opt/boxbeacon-agent/venv/bin/python /opt/boxbeacon-agent/boxbeacon_agent.py --print
```

### Windows PCs

Windows PCs are added in **Settings → Agents**, or from **New devices**. Each PC gets its own certificate, and its reports travel encrypted, straight to your Box Beacon. Box Beacon only accepts reports from PCs you have added, and a PC only sends to your Box Beacon.

**Turn it on (once)**

1. Open **Settings → Agents** and press **Set up**.
2. Box Beacon shows a **recovery code**, such as `BB7Q-K4MX-92TD-WF3N-H8PZ-6RCL`. This is the only time it's shown. **Copy**, **Download** or **Print** it and keep it somewhere safe and offline. If Box Beacon is ever rebuilt, this code brings every PC back without visiting them.
3. Tick **I've saved the recovery code** and press **Continue**.
4. Under **Address computers use to reach Box Beacon**, type the IP address of the machine Box Beacon runs on, with the dashboard's port, for example `192.168.1.50:8080`. Use the address on your network, not the Cloudflare one.

**Add a PC**

1. Under **Add a computer**, type a name, such as `Office PC`, and press **Add**.
2. On that PC, open **PowerShell as administrator** (right-click the Start button, then **Terminal (Admin)**).
3. Press **Copy the line** in Settings, paste it into PowerShell and press Enter. The line works once, within an hour. If it runs out, press **New code** next to the PC.
4. The installer shows two fingerprints: the one from Settings and the one from the server. If they don't match, it stops and installs nothing.

The PC makes its own key, kept in its security chip (TPM) when it has one, and the key never leaves the PC. The PC then appears under **Hardware → Computers** (or **Servers** for Windows Server).

**What the list shows**

| Column | Meaning |
|---|---|
| **Status** | ✓ Reporting, ○ Offline (a PC that's off or away), ✕ Not reporting (a server that's been quiet for 5 minutes), ? Waiting for install, or ! Code ran out |
| **Agent** | Its version, and whether it's up to date. See [How agents talk, and stay up to date](#how-agents-talk-and-stay-up-to-date) |
| **Certificate** | When the PC's certificate runs out. Each PC renews its own a month before. |

**Remove** cancels that PC's certificate straight away, so it can't report again, even with its old files. To also take the agent off the PC, run this there in PowerShell as administrator:

```powershell
powershell -ExecutionPolicy Bypass -File "$env:ProgramData\BoxBeacon\SecureAgent\boxbeacon-secure-agent.ps1" -Uninstall
```

**Rebuilt Box Beacon?** In **Settings → Agents**, open **Restore from your recovery code** and type it in. PCs reconnect by themselves within a few minutes; rename them if you like. To check that a saved copy of the code is right, use **Recovery code and starting over → Check**. Lost the code? **Start over** makes a new one, but every PC must be added again.

**Good to know**

- PCs report to port **8443** on Box Beacon's address. If something else uses 8443, set `BOXBEACON_AGENT_PORT` in `.env` and run `docker compose up -d`.
- PCs report on your local network. A laptop away from the office shows as Offline, in grey, until it's back.
- Plain Windows doesn't report every temperature. If a PC's CPU temperature isn't available, its page says so instead of turning red. Graphics card temperatures and fan speeds aren't shown yet.
- To see what a PC would send, run the agent with `-Print` in PowerShell as administrator.

**The older Windows agent** (`agents/windows/install-task.ps1`, using `AGENT_TOKEN`) still works, and also checks stopped services, the event log and Microsoft Defender. Its reports aren't encrypted unless you use an https address.

### Macs

Macs use the same secure setup as Windows PCs: turn it on once in **Settings → Agents** (see [Windows PCs](#windows-pcs)), then for each Mac:

1. Open **New devices**, press **Mac** and give it a name.
2. On that Mac, open **Terminal** (press Command and Space, type *Terminal*, press Return).
3. Paste the line Box Beacon shows and press Return. It works once, within an hour.
4. Type that Mac's password when it asks. Nothing shows while you type.

If the Mac offers to install Apple's developer tools, choose **Install**, wait for it to finish, then paste the line again: they include Python, which the agent is written in. macOS 11 or later is needed.

The agent reads how the Mac is doing and nothing else: no files, no passwords, no browsing. To see exactly what it sends:

```bash
sudo python3 "/Library/Application Support/BoxBeacon/agent.py" show
```

To take it off a Mac, press **Remove** in **Settings → Agents**, then run this on the Mac:

```bash
sudo python3 "/Library/Application Support/BoxBeacon/agent.py" uninstall
```

**iPhones and iPads** can't have an agent: Apple doesn't let an app watch them in the background. Box Beacon can say whether one is on your network, and shows it in grey when it's asleep or away.

### How agents talk, and stay up to date

**They only say what's new.** An agent has a look every minute. It sends everything once, and after that only what has changed: straight away if it matters, such as a drive failing or a processor suddenly flat out, and otherwise with its next hello. An agent with nothing new just says it's still there, every 2 minutes, and whatever it doesn't mention is as it was. A hello is about 3 KB from a Windows PC or a Mac, nearly all of it the encryption, and under 1 KB from a Raspberry Pi.

Watching hundreds of computers? Raise `stale_minutes` in `config/config.yaml`, for example to 15. Box Beacon then waits that long before it says one has gone quiet, and agents with nothing new say hello every 6 minutes.

**They say which updates are waiting.** Four times a day an agent asks its own system which updates it has found and not installed: Windows Update, macOS, or `apt` on a Pi or Linux machine. It reads the list that's already there. It never looks for, downloads or installs anything. The answer is on the [Updates](#updates-and-downtime) page.

**They update themselves.** After Box Beacon updates, one agent of each kind fetches its new version, checks it and tries it out. Once it's working there, the others follow. If it doesn't work, that agent keeps the version it had, the others stay as they are, and **Settings → Agents** says why, with a **Try again** button. To stop agents updating, untick **Let agents update themselves** there.

New versions come from Box Beacon's official releases on GitHub, at an address built into the agent. Your Box Beacon only says which version, and the fingerprint the file must have. So nobody who breaks into your network, or even into your Box Beacon, can use this to run a program of their own on your computers. It also means each computer needs to be able to reach `raw.githubusercontent.com`.

- **Agents from before version 2.0.0** need one last update by hand. **Settings → Agents** lists them, with the line to paste on each. Names, history and certificates stay, and until then they carry on as they are.
- **An agent in Docker** is updated along with its image: on the Box Beacon machine that happens by itself.

Agents updating themselves is part of the free edition.

### Finding what's on your network

**New devices** looks at your network and lists everything that answers and isn't watched yet, with its maker and a best guess at what it is.

1. Type the network to look at, for example `192.168.1.0/24`, and press **Save and scan**. It takes a minute or two. Tick **Look again every hour** to be shown anything new.
2. Press **Add** beside something to be taken through it: a line to paste for a PC, Mac or Pi, or a simple check (does it answer, does its web page load, is a port open) for a printer, camera or anything else.
3. Press **Ignore** for things you know about and don't want to watch.

It knocks on each address and sees what answers. Nothing is sent to the devices and nothing on them is changed. Only scan a network you look after.

Finding and adding devices is part of the free edition.

### Anything else

Add it from **New devices → Something else**, or in `config.yaml`:

```yaml
ping:
  targets:
    - { name: Printer, host: 192.168.1.60 }                                # ping
    - { name: DNS server, host: 192.168.1.40, port: 53 }                   # port check
    - { name: Recorder web page, url: "http://192.168.1.70", category: network }  # web check
```

Box Beacon sorts these by their names: a name with *printer*, *camera*, *NVR*, *UPS* or *NAS* goes to that type, and anything it can't place goes to **Other**. To be sure, choose the type in **Settings → Device types** (see [Device types](#device-types)). The older `category` setting (`pi`, `qnap`, `homeassistant`, `windows`, `linux`) still works as a hint.

## Using the dashboard

The menu down the left has the **Overview**, the [**Map**](#the-map-and-your-switches), a page for each area, **Cloud**, and the pages for dealing with problems. Press an area and the types you have slide open under it, with **All** at the top. A number beside a page shows how many things there need attention. On a phone the menu is a strip along the top that slides sideways.

| Area | Types inside it |
|---|---|
| Network | Routers, Firewalls, Switches, Wi-Fi |
| Hardware | Storage, Computers, Servers, Cameras, Recorders, UPS, Mobiles, Desk phones, Printers |
| Internet | Connection, Websites |
| Software | Automation, Apps, Backups |
| Other | Anything Box Beacon couldn't place |

**The Overview** shows:

- **Five numbers**: down, critical, warnings, OK and offline. Press one to see only those.
- **Needs attention**: down first, then the longest-waiting, with what's wrong and for how long.
- **The circle**: a bubble for every device. Bubbles stay in the same place each time, so you learn where things are.
- **Last 24 hours**: a bar for each area, one block per half hour coloured by the worst thing that happened in it, with the share of time it was OK.
- **Recent changes**.

**An area** is one list, worst first: everything in it, or just the type you choose in the menu. **Problems only** and **Offline only** cut it down, and the search box finds a name, address or problem.

**A device's page** opens when you press it anywhere. It has its readings, a graph of any of them over 24 hours, 7 days, 30 days or a year, its checks, its errors and events, and what's known about it. **Mute** holds back its alerts. Its address can be bookmarked or sent to someone.

**How long a problem has lasted** changes its bubble:

| Stage | Looks like |
|---|---|
| ✓ OK | Green |
| ! Warning | Amber, a little larger (warnings stay amber) |
| ✕ Critical, first hour | Amber, a little larger |
| ✕ Critical, after an hour | Red, growing from twice to three times the size by 8 hours |
| ◆ Over 8 h | Purple, three times the size |
| ↓ Down | Flashing red, twice the size, moved to the middle of the circle. It goes back to its own place when it comes back. |
| ○ Offline | Light grey, normal size, in its own place |

A device is **down** when it can't be reached at all (not answering, or its agent has stopped reporting). If it's a PC, laptop, phone or tablet it is **offline** instead: it isn't listed under Needs attention, doesn't count against the 24-hour bars, and its page keeps the last readings it sent. A problem it had before it was switched off, such as a full disk, is still there when it comes back.

**Which is which** goes by [device type](#device-types): **Computers** and **Mobiles** go grey, every other type flashes red. Windows Server, Raspberry Pis and Linux machines with the agent count as Servers. If a PC must stay on, such as one running a till or a door system, give it the type **Servers** in Settings; if a Pi or Linux machine is really someone's desktop, give it **Computers**.

The hours can be changed in `config/config.yaml`:

```yaml
timing:
  amber_hours: 1    # critical problems stay amber this long
  purple_hours: 8   # then turn purple
```

Colours always come with an icon and a word (✓ OK, ! Warning, ✕ Critical, ◆ Over 8 h, ↓ Down, ○ Offline, ? Unknown), so nothing depends on colour alone. Every page works with the keyboard: bubbles can be reached with Tab and opened with Enter. Flashing stops if your device is set to reduce motion. The dashboard updates itself every few seconds; there is no need to refresh the page.

### Device types

Box Beacon sorts most devices by itself: where a device comes from decides most types (a QNAP is Storage, Home Assistant is Automation, a PC agent is a Computer, a Pi is a Server), and UniFi models are recognised exactly. Everything else is matched by its name against a list of common makers and models, which is only a best guess.

Open **Settings → Device types** to check:

- **Needs a type** lists the devices Box Beacon wasn't sure about, with its best guess already picked. Press **Use this**, or pick another type first. Your choice is remembered.
- **Change any device** – type part of a name or address, pick a type and press **Save**. Choose **Automatic** to let Box Beacon sort it again.
- **Your own rules** – for example *Name contains "cam" → Cameras*, or *Address starts with "192.168.20." → Desk phones*. Rules win over Box Beacon's own guesses; a type you choose for one device wins over both.
- **How Box Beacon recognises devices** shows the list of makers and models it knows.

**Short names.** Each bubble on the Overview and the wall screen shows a short name of up to 5 characters, so you can tell what it is at a glance. Box Beacon makes one from the device's name: *Main office PC* becomes **MO PC**, *File server* becomes **FS**, and names that are short already, like *NAS1*, stay as they are. To choose your own, type it in the small box beside the device's type in **Settings → Device types** and press **Save** (letters, digits, spaces, dots and dashes; for example **NAS-1**). Empty the box and save to go back to Box Beacon's own, which is shown in grey. The full name is always shown when you hover over or tap a bubble.

Device types and short names are part of the free edition.

## The Map and your switches

**The Map** is your whole network as a spider's web. The main switch is in the middle, with the way out to the internet straight up from it, and everything else joined to whatever it's plugged into.

![The map: a switch in the middle, with the internet, access points, other switches and devices around it](docs/map.png)

- **Dark circles** can be asked: switches, access points and the gateway. **White circles** can't, so Box Beacon goes by what's around them. **Dots** are everything else: phones, tablets, speakers and so on.
- **Press anything** to see where it's plugged in, how that's known, what's behind it, and what goes with it if it fails. **Find anything** searches by name or address.
- A **dashed line** is a best guess. Two simple switches on the same port look the same from outside, for example. When only a person can settle it, there's a question at the top: is this one plugged into that one, or what's the switch on port 30 that can't be seen?
- **Move it** puts something where you say. Your answer always wins, and **Work it out for me** takes it back.

**How does it know?** Each switch remembers which hardware addresses it has seen on each port. Put those lists together and there's only one way everything fits. UniFi adds which access point each phone is on.

Alerts use the map too: when a switch fails you get one email that lists what went with it, not one for each.

**Network → Switches** shows the front of each switch, with a cable in every port that's in use and a label saying what's on the end.

![A switch's front with a labelled cable in each port, what's plugged in, and one port in detail](docs/switches.png)

- **Press a port** for its device, address, speed, power, VLANs, errors, how long it's been connected, and its traffic over the last 24 hours.
- **An amber cable** means the port is getting errors: more than 100 in a day, and still happening. It's nearly always the cable.
- **Down** is what comes down to the device, and **up** is what it sends.
- **Find what's plugged in** searches the ports of every switch.

The Map and Switches are part of the free edition.

## Issues and mutes

**Issues** is a small help desk. Anything that's wrong for 2 minutes opens an issue by itself, and closes it once it's been right for 2 minutes. Each issue keeps its story: when it started, how it changed, and what people did.

- **Add a comment**, or choose who's looking after it.
- **Resolve** closes it. If it's still broken an hour later, or breaks again within 7 days, the same issue opens again marked **Returned**, with its story so far.
- **Mute** holds back its alerts for 1, 2, 4 or 8 hours. Eight is the most, so nothing is muted and forgotten. If it's still wrong when the mute ends, the alert comes back.

Checks carry on during a mute; only the alerts stop.

Issues, comments and mutes are part of the free edition.

## Updates and downtime

**Maintenance → Updates** lists everything that's waiting to be updated, on all your hardware and software. Box Beacon tells you; it never installs anything.

![The Updates page: security updates first, then restarts, then the rest, with one open to show what to do](docs/updates.png)

| Pressing | Shows |
|---|---|
| **Security** | Updates that close a known hole. Do these first |
| **Restart** | Installed, but not finished until it restarts |
| **Updates** | Everything else, for when it suits |
| **Up to date** | Nothing to do |
| **Can't tell** | Things that can't say, such as cameras and printers. Look yourself, then press **I've looked today**. It counts for three months |

Press a line to see what's in it, how long it has been waiting, what happens when you do it, and how. From there:

- **Plan downtime** picks a time and holds back the alerts. For a switch that covers everything behind it too, though only for not answering: a disk that fails on a server while its switch restarts is still news.
- **Skip this one** leaves it out until there's something newer.

Where the answers come from:

- **Windows, Mac, Raspberry Pi and Linux**: their own system, passed on by the agent. If a machine hasn't looked for updates for two weeks, it's listed under **Can't tell** rather than called up to date.
- **UniFi, QNAP and Home Assistant** say so themselves.
- **Switches** say which version they have. Box Beacon compares it with a short list of its own, brought up to date with each release. So far that covers Zyxel's GS1900 and GS1200 v3 switches; others are under **Can't tell**.

**Maintenance → Downtime** shows the next 7 days, and is where you:

- **Plan downtime** for backups, updates or anything else that would set off alerts: once, every day, on chosen days or once a month, for one device, a whole area or everything.
- **Mute something now**, for up to 8 hours.

Checks carry on during planned downtime; only the alerts stop. If something is still wrong when it ends, you're told then.

Updates is part of the free edition. Planning downtime is part of the paid edition.

## Email alerts

One email when something fails, and one when it's back. Nothing in between, however long it lasts. Things that fail together arrive in one email.

Open **Settings → Email alerts**, choose how to send, add who gets them, and press **Send a test**. Each person can have everything, critical and down, or down only. If the internet is down, emails wait and are tried again for a day.

### From a Microsoft 365 mailbox

1. In the Exchange admin centre, make a **shared mailbox** such as `alerts@example.com`. It needs no licence.
2. In Microsoft Entra, open **App registrations** and make one called **Box Beacon** (or use the one you made for signing in). Add a client secret under **Certificates & secrets**.
3. Let the app send, one of two ways:
   - **From that mailbox only (recommended).** In PowerShell, as an Exchange administrator, with the two IDs from **Enterprise applications → Box Beacon** (not from App registrations, where the Object ID is a different one):

     ```powershell
     Connect-ExchangeOnline
     Enable-OrganizationCustomization
     Set-Mailbox alerts@example.com -CustomAttribute1 "BoxBeacon"
     New-ServicePrincipal -AppId <Application ID> -ObjectId <Object ID> -DisplayName "Box Beacon"
     New-ManagementScope -Name "Box Beacon mailbox" -RecipientRestrictionFilter "CustomAttribute1 -eq 'BoxBeacon'"
     New-ManagementRoleAssignment -App <Object ID> -Role "Application Mail.Send" -CustomResourceScope "Box Beacon mailbox"
     Test-ServicePrincipalAuthorization -Identity "Box Beacon" -Resource alerts@example.com | Format-Table
     ```

     No `Connect-ExchangeOnline`? Run `Install-Module ExchangeOnlineManagement -Scope CurrentUser` first. It's fine if the second line says it's not required: smaller organisations usually need it once. The last line should say **InScope: True**; if it says False, wait a minute and run it again. Changes can take up to 2 hours to work. Don't also grant **Mail.Send** in Entra: that would let the app send from every mailbox again.
   - **From any mailbox (quicker).** In the app's **API permissions**, add **Microsoft Graph → Application permissions → Mail.Send**, then press **Grant admin consent**.
4. Copy the **Tenant ID**, **Application ID** and the secret's **Value** into Settings.

### Through an SMTP relay

Any mail service that gives you a server name, a username and a password. The connection is always encrypted; port 587 or 465.

Email alerts are part of the paid edition.

## Certificates

**Certificates** lists every website's certificate, soonest to run out first. Press **Add a website** for your own site, webmail or booking page. Anything Box Beacon already reaches over https is listed by itself. They're read four times a day, turning amber with 14 days left and red with 3; both can be changed there.

Certificates are part of the free edition.

## Cloud storage and costs

![Cloud costs: this month so far, where it's heading against the budget, each day, and what it's spent on](docs/cloud.png)

**Cloud** has two pages:

- **Storage**: how much is in each Azure storage account and S3 bucket, which tier it's in, and how it has changed over 30 days. Checked every hour.
- **Costs**: what each day cost and what it was spent on, the last six months, and where this month is heading. Updated once a day at 02:00. Set a **monthly budget** and you get a warning when the month is heading over it, and a critical problem once it's spent.

The clouds have their own timing: Azure works out sizes a few times a day, AWS once a day, and both take up to a day to add costs up. So a figure can stay the same for hours. The last days of a chart are paler while they're still being added up.

Box Beacon can only look. It can't change anything, and it never opens or lists your files. Connect as many accounts as you like in **Settings → Cloud**.

Cloud storage and costs are part of the paid edition.

### Azure

1. In Microsoft Entra, make an app registration called **Box Beacon** (or use one you already made), and add a client secret.
2. In the Azure portal, open your subscription, then **Access control (IAM) → Add role assignment**, and give the app **Monitoring Reader** for storage sizes. Do it again with **Cost Management Reader** for costs. Under **Select members**, type the app's name: it isn't listed until you do. Repeat for each subscription you want to see.
3. In **Settings → Cloud**, press **Azure**, paste the tenant ID, application ID and secret, and press **Save and check**. It says straight away if a role is missing. A new role can take 10 minutes to start working.

Sizes are for blobs. File shares, queues and tables aren't counted.

**Costs: waiting?** Azure only answers a few questions about costs a minute. If it says it has had enough, Box Beacon leaves it alone and asks again by itself, after 5 minutes at first and an hour at most. Settings shows when. Pressing **Save and check** doesn't hurry it.

### AWS

1. In IAM, create a user called `box-beacon` with no access to the console.
2. Give it an inline policy: choose **JSON** and paste the one Settings shows. It is:

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [{
       "Effect": "Allow",
       "Resource": "*",
       "Action": ["s3:ListAllMyBuckets", "cloudwatch:ListMetrics", "cloudwatch:GetMetricStatistics", "ce:GetCostAndUsage"]
     }]
   }
   ```

3. Under **Security credentials**, create an access key. In **Settings → Cloud**, press **AWS**, paste both parts and press **Save and check**.
4. **For costs**, tick **Costs**. First, signed in as the root user, open **Account** and switch on **IAM user and role access to Billing information**, then open **Cost Explorer** once; the first figures take about a day. Amazon charges your account $0.01 each time costs are asked for, about 30 cents a month. That's why it's off until you tick it.

## Users and roles

Until you add someone, everyone who can sign in is an admin. Add the first person in **Settings → Users and roles** and each person then has only their own role:

| | Admin | Power user | Reader |
|---|---|---|---|
| See every page, graph and issue | ✓ | ✓ | ✓ |
| Comment on issues, take them and resolve them | ✓ | ✓ | ✕ |
| Mute alerts, plan downtime and skip updates | ✓ | ✓ | ✕ |
| Add or remove devices and websites | ✓ | ✕ | ✕ |
| Find switches, and move things on the Map | ✓ | ✕ | ✕ |
| Settings | ✓ | ✕ | ✕ |

Give someone a password, an email for signing in with Microsoft or Cloudflare, or both. Passwords are at least 12 characters, and are kept only as a scrambled fingerprint that can't be turned back. Someone let in by Microsoft or Cloudflare who isn't on the list is a Reader, or refused: your choice.

The username and password in `.env` always work and are always an admin, so you can't be locked out.

One admin is part of the free edition. Adding more people is part of the paid edition.

## History

Box Beacon keeps every reading for 30 days, then one average a day for a year, so a device's page can show roughly how it has run. Errors, events, issues and comments are kept in full for a year.

Change any of that in **Settings → History**, which also shows the space used. The most it may use is 30 GB; if that ever fills first, the oldest days are averaged early. Most networks need far less.

Seven days of graphs are part of the free edition. Longer history is part of the paid edition.

## Wall screen

Show Box Beacon on a TV or a spare screen in your office, workshop or shop: the bubble circle, what needs attention and the last 24 hours, with text big enough to read across a room. It refreshes itself, has a clock, and fits the screen without scrolling. Nothing on it can be pressed or changed.

![The wall screen on a TV: the bubble circle, what needs attention and the last 24 hours](docs/wall.png)

**To set it up:**

1. Open **Settings → Wall screen** and press **Switch on the wall screen**.
2. Settings shows its address, for example `http://192.168.1.50:8082/wall/Xy7…/`. Open that address in the TV's web browser (or a Fire TV Stick, Chromecast with Google TV, a spare tablet or an old laptop) and leave it open.
3. If you opened Settings from outside your network, the address shows `BOX-BEACON-ADDRESS`: put your Box Beacon's address on your local network there instead.

No login is needed to look at it, because a TV can't sign in. To keep it safe, it is kept apart from the dashboard:

- **Off until you switch it on**, and only someone signed in to the dashboard can do that.
- **Its own port**, 8082 (change `BOXBEACON_WALL_PORT` in `.env` if something else uses it, then run `docker compose up -d`). The dashboard's port never shows it.
- **Local network only.** It refuses anything from the internet, and anything that comes through Cloudflare, even from inside your own network. **Never point a Cloudflare tunnel or a router port-forward at port 8082.**
- **A secret address.** Keep it to yourself: anyone on your network who has it can look. **New address** in Settings cuts off every screen using the old one; open the new one on the screens you want.
- **Names and colours only.** No IP addresses, no details of what's wrong, no settings.

Settings lists the screens that opened it in the last day, so you can see if one you don't recognise has. **Switch off** closes its port; screens showing it then say it has been switched off.

### Showing it inside Home Assistant or another page

Other pages can't show the wall screen inside themselves (in an *iframe*) unless you name them: until then the browser shows a broken-page picture where the wall screen should be. To show it on a Home Assistant dashboard:

1. In **Settings → Wall screen**, under **Show it inside another page**, type Home Assistant's address with its port, for example `192.168.1.101:8123`, one per line, and press **Save pages**. If Home Assistant is already connected in Settings, press **Add Home Assistant** instead. Add each name you open Home Assistant by, such as `homeassistant.local:8123`.
2. In Home Assistant, add a **Webpage** card with the wall screen's address:

   ```yaml
   type: iframe
   url: http://192.168.1.50:8082/wall/Xy7…/
   aspect_ratio: 100%
   ```

3. Reload the Home Assistant page.

**If you open Home Assistant at an `https://` address**, browsers won't show a plain `http://` page inside it. Switch on the local HTTPS address in **Settings → Sign-in** (see [Signing in with Microsoft on site](#signing-in-with-microsoft-on-site); only its first step, the local HTTPS address, is needed) with Box Beacon's address in its list. Settings → Wall screen then also shows an `https://…:8445/wall/…` address: use that in the card. The screen or browser showing Home Assistant must trust Box Beacon's certificate, the same as for the local HTTPS address. Port 8445 can be changed with `BOXBEACON_WALL_HTTPS_PORT` in `.env`; it is only open while the wall screen and the local HTTPS address are both switched on. **Never point a Cloudflare tunnel or a router port-forward at it.**

Either way the wall screen still only answers screens on your local network, so a Home Assistant dashboard opened from outside (for example through Home Assistant Cloud) shows the "only works on site" message in its place.

The wall screen, showing it in other pages and its HTTPS address are part of the free edition.

## Remote access

View Box Beacon from anywhere without opening any ports on your router:

1. In Cloudflare, go to **Zero Trust → Networks → Tunnels → Create a tunnel** and choose **Cloudflared**. Copy the token into `.env` as `CLOUDFLARE_TUNNEL_TOKEN`.
2. Add a **public hostname**, for example `status.example.com`, pointing to `http://boxbeacon:8080`.
3. Start Box Beacon with the tunnel:

   ```bash
   docker compose --profile tunnel up -d
   ```

4. **Add a second lock:** in **Zero Trust → Access → Applications**, add a **Self-hosted** application for `status.example.com` that only allows your email address. Cloudflare then asks for a one-time code before the Box Beacon login.

Agents outside your office can report over the internet too: add a second Access application for the path `status.example.com/api/agent/report` with a **Bypass** policy. That path still needs your `AGENT_TOKEN`.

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

Open your Cloudflare address: after Cloudflare's sign-in, the dashboard opens with no second login. The bottom of the menu shows who you're signed in as.

**Signing in with your work or Microsoft account.** Cloudflare Access can use Microsoft Entra ID (or Google, GitHub and others) instead of email codes: in Zero Trust, go to **Settings → Authentication → Login methods → Add new** and follow the steps, then allow it in your Box Beacon Access application. Box Beacon needs no change: it trusts whoever Cloudflare lets in.

**Still asked for the Box Beacon password through Cloudflare?** Single sign-on is not set up yet, or the settings don't match. Check both lines are in `.env` and Box Beacon was restarted with `docker compose up -d`, then look for the reason with `docker compose logs boxbeacon | grep sso` (for example `InvalidAudienceError` means the AUD tag is wrong). On site, the local address (`http://<pi-address>:8080`) still asks for `UI_USERNAME` and `UI_PASSWORD`. To allow only Cloudflare sign-in, leave `UI_PASSWORD` empty; the local address then shows a page pointing you to the Cloudflare address.

### Signing in with Microsoft on site

Staff can sign in to Box Beacon on your network with their Microsoft work account (Microsoft Entra ID), without going through Cloudflare and without the Box Beacon password. Microsoft only sends people back from its sign-in page to `https://` addresses, so this has two parts, both in **Settings → Sign-in**.

**1. The local HTTPS address**

1. Type the addresses people use to reach Box Beacon on site, one per line: its IP address (for example `192.168.1.50`) and any name your network gives it (for example `boxbeacon.local`). No port.
2. Press **Save and switch on**. Box Beacon makes its own certificate for those addresses and opens `https://<address>:8444/` (change `BOXBEACON_HTTPS_PORT` in `.env` if 8444 is in use, then run `docker compose up -d`).
3. Browsers warn about the certificate until a device trusts it. Press **Download certificate** and install it once on each PC and phone: Settings shows the steps for Windows, Mac, iPhone and Android, and the fingerprint to check. MSPs can push it to many PCs as a trusted root certificate with Intune or group policy. The certificate renews itself before it runs out.

**2. Sign in with Microsoft**

1. In the Microsoft Entra admin centre, open **App registrations → New registration**. Name it **Box Beacon** and choose **Accounts in this organizational directory only**.
2. Under **Redirect URI**, pick **Web** and paste the first address Settings shows under **Redirect URIs to add in Entra** (for example `https://192.168.1.50:8444/auth/entra/callback`). Add the others in **Authentication**.
3. In **Certificates & secrets**, make a **New client secret** and copy its **Value** straight away. Note when it expires: make a new one before then.
4. From the **Overview** page, copy the **Directory (tenant) ID** and **Application (client) ID** into Settings, paste the secret, tick **Switch on Microsoft sign-in** and press **Save**. Then press **Try signing in**.
5. Optional: list who may sign in (an email, or everyone at a domain such as `@example.com`). Or, in Entra, set **Enterprise applications → Box Beacon → Properties → Assignment required** to Yes and choose people under **Users and groups**.

On the HTTPS address, people then see a **Sign in with Microsoft** page. A sign-in lasts 12 hours, or until **Sign out** (next to your name at the bottom of the menu). Restarting Box Beacon signs everyone out; Microsoft signs them straight back in. The Box Beacon password still works: on the plain address (`http://<address>:8080`), or with **Use the Box Beacon password instead** on the sign-in page, so you can always get in if Microsoft or the internet is down. Through Cloudflare, nothing changes: Cloudflare Access signs people in as before.

**Sign-in didn't work?** The page says why and what to do. The usual causes: the redirect URI in Entra doesn't exactly match the address you opened (add it in Entra's **Authentication**), the client secret has expired (make a new one and save it in Settings), or you're not assigned to the app in Entra.

Signing in with Microsoft on site is part of the free edition.

## Settings

Only admins can open **Settings**. Changes there take effect straight away. **Updates and backup → Download settings backup** gives you a file with every setting: addresses, ports, usernames and choices. Passwords, API keys and tokens are never in it, so it is safe to email or print. To rebuild, type the settings back in and add the secrets from where you keep them.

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

After changing that file, restart with `docker compose restart boxbeacon`.

## Updating

### Automatic updates

Run this once in the Box Beacon folder:

```bash
sudo python3 updater/boxbeacon_update.py install
```

From then on, the updater checks every hour for a newly published version of Box Beacon. When it finds one, it installs it and rebuilds Box Beacon, then checks the new version is answering. If it isn't, the updater goes back to the version you had and tries no more until you ask. Your `.env`, `config/config.yaml`, devices and history are never touched.

Open **Settings → Updates and backup** to see what it found and did:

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
git checkout v2.2.0        # the version you want
docker compose up -d --build
```

Your settings, devices and history are kept. See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

### Agents

Agents on other computers follow by themselves: see [How agents talk, and stay up to date](#how-agents-talk-and-stay-up-to-date).

## Security

- **Every page needs a login**, and what each person may do is checked on the server for every request, not just hidden. Until a username and password are set, Box Beacon shows a setup page instead of the dashboard. People can also sign in with Cloudflare Access, or with Microsoft on the local HTTPS address; the Microsoft client secret is kept on the Box Beacon machine and never shown again or put in the settings backup. The one exception is the [wall screen](#wall-screen): it is off unless you switch it on, has its own port, only answers your local network, never through Cloudflare, and shows names and colours only.
- **Read-only.** Box Beacon only reads from your devices and never sends them commands. Use read-only or dedicated accounts wherever you can.
- **Agents can only report.** They need your `AGENT_TOKEN` or a certificate of their own, and can't read anything back. The one thing Box Beacon can tell an agent is that a newer version of it is out. The agent then fetches that from the official releases itself, and only uses it if its fingerprint is right.
- **Windows and Mac agents use a certificate each.** Their reports are encrypted, and both ends check each other: Box Beacon only accepts computers you added, and each only talks to your Box Beacon. Box Beacon never keeps your recovery code, only a fingerprint of it.
- **Host access is read-only.** The built-in agent can see the Pi's system information but cannot change it. It can also check your Docker containers' health; remove the `docker.sock` line from `docker-compose.yml` if you'd rather it didn't.
- **Switches are only looked at.** The questions go out over SNMP version 2c with a name made up for you, which only admins can see. That version isn't encrypted, so someone already listening on your network could learn the name, but all it's good for is looking. Give it to switches as *read-only*, and remove the `public` name they come with.
- **Cloud keys can only look.** The roles and the policy Box Beacon asks for can read names, sizes and costs, and nothing else.
- **Your secrets stay on the Box Beacon machine**, in `.env` and its data folder, readable only by Box Beacon. They're never shown again and never uploaded. Each is only used to sign in to the service it belongs to.

Found a security problem? Please report it privately – see [SECURITY.md](SECURITY.md).

## Licence

Copyright © 2026 Demi War Gods Software.

Box Beacon is licensed under the [PolyForm Strict License 1.0.0](LICENSE). In short:

- ✓ You may **use** Box Beacon for personal and other noncommercial purposes, including charities, schools and public bodies.
- ✕ You may not **copy, share or redistribute** it, or **change** it or build other software from it.
- ✕ Commercial use needs a separate commercial licence from Demi War Gods Software.

The [full licence text](LICENSE) is what applies; this summary is only a guide.
