<p align="center"><img src="assets/logo-icon.svg" width="112" alt="Box Beacon logo: a lighthouse on a network switch"></p>

<h1 align="center">Box Beacon</h1>

<p align="center"><strong>See the health of every device on your network at a glance.</strong><br>
A traffic-light dashboard for home offices, small offices and small MSPs, running on a Windows PC or a Raspberry Pi.<br>
Produced by Demi War Gods Software.</p>

<p align="center"><a href="https://github.com/Demiwargod/BoxBeacon/actions/workflows/tests.yml"><img src="https://github.com/Demiwargod/BoxBeacon/actions/workflows/tests.yml/badge.svg" alt="Tests"></a></p>

![Box Beacon overview: a circle of every device, what needs attention, and the last 24 hours for each area](docs/overview.png)

Box Beacon watches your switches, access points, Raspberry Pis, Docker containers, QNAP storage, Home Assistant, Windows PCs, Macs, printers, cameras, smart plugs, and what you keep in Azure and AWS. It finds what's on your network and works out what each thing is by itself. Every device is sorted into an area (Network, Hardware, CCTV, IoT…) and a type (switches, printers, smart plugs…), and a plan of your building shows which room everything is in and what's switched on. The Overview shows what needs attention first, with a circle of every device that grows the longer a problem lasts. Press anything for its graphs and details. Problems become issues you can comment on, mute or resolve, and email tells you once when something fails and once when it's back. It runs on a Windows PC, or in Docker on a Pi or Linux, needs a login for every page, and can be reached securely from anywhere through Cloudflare.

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
- [The building and your smart things](#the-building-and-your-smart-things)
- [Issues and mutes](#issues-and-mutes)
- [Updates and downtime](#updates-and-downtime)
- [Alerts](#alerts)
- [Certificates](#certificates)
- [The internet record](#the-internet-record)
- [Reports](#reports)
- [Cloud storage and costs](#cloud-storage-and-costs)
- [Users and roles](#users-and-roles)
- [Reading it from another program](#reading-it-from-another-program)
- [Asking an AI assistant](#asking-an-ai-assistant)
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
| **Raspberry Pi** | Box Beacon agent | CPU, memory, temperature, disk space, under-voltage and throttling, reboot needed, updates waiting, failed services |
| **Docker containers** | The Raspberry Pi and Linux agent | Every container on each machine: running, stopped, unhealthy or stuck restarting, since when, and how it's reached |
| **QNAP** | QNAP's own web interface (nothing to install) | System health, CPU, memory, temperature, free space on each volume, disk health and temperature, fan alerts, firmware updates |
| **Home Assistant** | Home Assistant API | Errors in the log (with the messages), unavailable devices, waiting updates for Core, OS and add-ons |
| **Smart plugs, lights and heating** | Home Assistant if you have it. If not, it asks them itself: Shelly, Philips Hue, Meross, Tapo and Kasa | What you called each one, whether it's on, how much power it's using, and whether it's been left on |
| **Windows** | Secure Windows agent, added in Settings (encrypted, a certificate for each PC) | CPU load and temperature, memory, graphics card load, disk space, drive health, wear and temperature, battery health, network adapters, updates and restarts waiting |
| **Mac** | Mac agent, added in New devices (encrypted, a certificate for each Mac) | CPU, memory, disk space and health, battery health, network, updates waiting, time since start-up |
| **Linux** | Box Beacon agent | The same as a Pi, without the Pi-only power checks |
| **Printers** | Built in, nothing to set up | Ready, printing or stopped, paper jams and empty trays, and how full each toner or ink is |
| **Anything else** | Built in | Ping, port or web-page checks: cameras, recorders, 3D printers, other makes of smart plug, doorbells, alarms, iPads, DNS, web apps |
| **Websites** | Built in | When each website's certificate runs out |
| **The internet** | Built in | Every dropout, whether your own router was still there, how quickly it answers, and its speed if you switch tests on |
| **Battery backups (UPS)** | Found by themselves, through the NAS or computer they're plugged into, or their own network card | On the mains or the battery, how full it is, how long it would last, and how much is plugged in |
| **Azure and AWS** | Read-only keys, added in Settings | How much is in each storage account and S3 bucket, and what the account costs |

Each device gets a list of checks, and shows the worst one:

| Status | Meaning |
|---|---|
| ✓ Green | Everything is fine |
| ! Amber | Worth a look soon |
| ✕ Red | Needs attention now |
| ? Grey | No data yet |
| ○ Light grey | Offline: a PC, phone, smart plug or something else that's switched off or away |

When something stops answering, or stops reporting for 5 minutes, what happens depends on what it is. Servers, Pis, storage, network kit, cameras, alarms and everything else that should always be on flash red. Things people switch off just go grey: PCs, laptops, phones, tablets, 3D printers, smart plugs, lights and TVs. Every change is listed under **Recent changes**.

## What you need

| | |
|---|---|
| **Computer** | One that's always on: Windows 10 or 11, Windows Server 2016 or newer, a Raspberry Pi 4 or 5, or 64-bit Linux |
| **Software** | Nothing. Windows needs nothing else, and on a Pi or Linux it installs Docker and git itself |
| **Network** | It needs to reach the devices you want to watch |
| **Optional** | A Cloudflare account and domain, for viewing it from anywhere |

## Install

### On a Windows PC

Download [BoxBeacon-Setup.exe](https://github.com/Demiwargod/BoxBeacon/releases/latest/download/BoxBeacon-Setup.exe), double-click it and press **Install**. It takes about two minutes, and asks you nothing. At the end it shows an address, a name and a password: open the address, and sign in.

If Windows says it protected your PC, that's because the file is new to it: press **More info**, then **Run anyway**.

- It runs as a Windows service, under an account of its own, so it starts with the PC and carries on when nobody's signed in. Use a PC that's always on, because it can't watch while the PC is off or asleep.
- To put it somewhere else, press **Choose where** before you install. The program and your settings and history each have a folder, and can be on different disks. They have to be disks inside the PC, set up as NTFS, as nearly all are.
- Unless you chose somewhere else, settings are in `C:\ProgramData\BoxBeacon\config`, which only administrators can open. After a change, run `Restart-Service BoxBeacon` in PowerShell, opened as administrator.
- It updates itself, with a task called **Box Beacon Updates**. To remove it, use **Settings → Apps**: it asks whether to keep your settings and history.
- It doesn't watch its own PC until you add it under **New devices**, the same as [any other PC](#windows-pcs).
- With no window: `BoxBeacon-Setup.exe /quiet` installs or updates, and `/remove /quiet` removes. The first time, `/folder=D:\Apps /data=E:\Data` puts it in `D:\Apps\Box Beacon` and `E:\Data\Box Beacon data`. They end with 0 if all went well, and `setup.log`, next to the program, says what they did. If it stopped before it began, that's in `%TEMP%\BoxBeacon-Setup.log`.

The program is in [`installer/windows`](installer/windows), if you'd like to read it first.

### On a Raspberry Pi or Linux

Paste this into the Pi, or into any 64-bit Linux computer, and press Enter:

```bash
curl -fsSL https://boxbeacon.co.uk/install | sudo python3 -
```

It takes about ten minutes on a Raspberry Pi, and asks you nothing. It installs Docker and git if they're missing, puts the newest version in `/opt/boxbeacon`, makes a password for you, starts Box Beacon and switches on [automatic updates](#updating). At the end it shows an address, a name and a password: open the address, and sign in.

If it stops halfway, paste the same line again. It carries on from there, and never replaces a password, a setting or your history. The program is [`installer/install.py`](installer/install.py), if you'd like to read it first. For the commands in this guide, start with `cd /opt/boxbeacon`, and put `sudo` in front of anything that begins with `docker`.

### By hand

If you'd rather do each step yourself on a Pi or Linux, or put it somewhere else, you need Docker with the Docker Compose plugin, and git.

```bash
git clone https://github.com/Demiwargod/BoxBeacon.git
cd BoxBeacon
cp .env.example .env
cp config/config.example.yaml config/config.yaml
```

1. **Set your passwords** in `.env`:
   - `UI_USERNAME` and `UI_PASSWORD` – your dashboard login. The password must be at least 12 characters; the dashboard will not open without it. Use letters and numbers, without quotes: Docker changes a `$` in this file, so avoid it.
   - `AGENT_TOKEN` – a long random string that agents use to prove who they are. Make one with `openssl rand -hex 32`. Until it's filled in, nothing with an agent can report, and that includes this Pi.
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

UniFi also tells Box Beacon which switch or access point everything is connected to. Together with your [switches](#switches), that makes the [Map](#the-map-and-your-switches). It says which networks you have as well, so [New devices](#finding-whats-on-your-network) can offer to look at all of them. The link is shown as **Connected through** on each device's page, where you can choose another.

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

**Names, rooms and what's on** come from Home Assistant too: every plug, light and heater it has goes under **IoT** and on the [plan of your building](#the-building-and-your-smart-things), by the name you gave it. There's nothing more to set up.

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

**The easy way – in Settings:** open **Settings → Connections**. Under **QNAP storage**, enter the username and password, then the IP address of each NAS; press **+ Add another NAS** for more. If you add one later, type the password again: a saved one is only ever sent to the addresses it was saved for. Press **Save QNAP settings**. They appear under **Hardware → Storage** within a minute, with no restart needed. If a NAS's web page uses a port other than 443, add it after a colon, for example `192.168.1.20:8080`. The password is kept on your Box Beacon machine only and is never shown again; leave the box empty to keep it.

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

### Docker containers

Any Raspberry Pi or Linux machine with the agent lists its containers, much as a host lists its virtual machines. There's nothing to set up. Find them under **Software → Containers**, on the **Containers** tab of the machine's own page, and round the machine on the Map.

![The Containers page: each machine, and the containers on it with their status, ports and how long they've been that way](docs/containers.png)

- A container that's unhealthy is amber, and one that keeps restarting is red. The problem shows on its machine, so you get one alert and not two.
- One that has stopped is grey. A backup job that runs and finishes is supposed to stop.
- Containers aren't counted as devices.
- The agent sends each container's name, image, state, ports and address on your network. It never sends its settings, labels or the command it runs, because people keep passwords in those.
- Using the agent in Docker? It needs the `docker.sock` line in `docker-compose.yml`.

Machines need agent 2.3.0. Agents from 2.0.0 onwards update themselves.

Containers are part of the free edition.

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

**They say which updates are waiting.** Four times a day an agent asks its own system which updates it has found and not installed: Windows Update, macOS, or `apt` on a Pi or Linux machine. It reads the list that's already there. The agent never looks for, downloads or installs anything. The answer is on the [Updates](#updates-and-downtime) page.

**They update themselves.** After Box Beacon updates, one agent of each kind fetches its new version, checks it and tries it out. Once it's working there, the others follow. If it doesn't work, that agent keeps the version it had, the others stay as they are, and **Settings → Agents** says why, with a **Try again** button. To stop agents updating, untick **Let agents update themselves** there.

New versions come from Box Beacon's official releases on GitHub, at an address built into the agent. Your Box Beacon only says which version, and the fingerprint the file must have. So nobody who breaks into your network, or even into your Box Beacon, can use this to run a program of their own on your computers. It also means each computer needs to be able to reach `raw.githubusercontent.com`.

- **Agents from before version 2.0.0** need one last update by hand. **Settings → Agents** lists them, with the line to paste on each. Names, history and certificates stay, and until then they carry on as they are.
- **An agent in Docker** is updated along with its image: on the Box Beacon machine that happens by itself.

Agents updating themselves is part of the free edition.

### Finding what's on your network

**New devices** looks at your network and lists everything that answers and isn't watched yet, under the same headings as the menu. Things of the same sort from the same maker are one line, such as **Meross smart plugs**, which opens to show each of them.

![New devices: printers, phones, cameras and smart plugs in groups, each with Add all and Ignore all](docs/new-devices.png)

1. Check the networks to look at. The first time, they're filled in with the ones UniFi knows, or a guess. For several, put a comma between them: `192.168.1.0/24, 192.168.2.0/24`. Press **Save and scan**. Each network takes a minute or two. Leave **Look again every hour** ticked to be shown anything new.
2. Press **Add all** to watch a whole group, or **Add** for just one. They keep the name, type and address in the list. A PC, Mac or Pi has to be added one at a time, because it needs a line pasted on it. A smart plug or light that says [what it's called](#names-and-whats-on) isn't in the list, because it's under **IoT** already.
3. Press **Ignore** or **Ignore all** for things you don't want to watch.

If UniFi knows about a network that isn't being looked at, there's a line at the top with a **Look there too** button.

**How does it know what things are?** From each one's name, from what UniFi calls it, and from who made it. The first half of a hardware (MAC) address belongs to the maker, and the full public list of more than 30,000 makers comes with Box Beacon. So it works without the internet, and no website is told what you have. Printers are also asked their make and model. Anything it can't name is called after what it is, such as *Hikvision camera 0c:22*.

**If something's address changes**, Box Beacon goes on watching it at the new one, going by its hardware address. A NAS with several network sockets is one line, not several.

It knocks on each address and sees what answers. Nothing on your devices is changed. Only scan networks you look after.

### Who's that?

Box Beacon spends its first day learning what belongs on your network. After that, it tells you when something joins that it has never seen: what it looks like, and which access point or port it's on.

It's also at the top of **New devices**. Press **It's ours** and it won't be mentioned again. Press **Don't know it** and an issue is opened, with where it's connected, so somebody finds it.

- Phones often hide their real address and make one up. One that changes it but keeps its name is recognised as the same phone.
- It knows from UniFi, your switches and the hourly scan. With only the scan, something new is noticed within the hour.
- It only looks and tells. It can't block anything.

Switch the message off in **Settings → Alerts**.

Finding and adding devices, and being told about new ones, is part of the free edition.

### Printers

Add a printer from **New devices**, on Wi-Fi or a cable. Box Beacon then asks it about itself every ten minutes, in the same way a phone does when it prints (IPP), which nearly every network printer made since 2010 answers. There's nothing to set up, and nothing is ever printed.

Its page shows how full each toner or ink is, with a graph. It's amber when one is nearly out, and red when nobody can print until someone goes to it: a paper jam, an empty tray or an open cover. While it's stopped, it's asked every minute, so it goes green soon after it's put right.

A printer you already watch only needs the type **Printers**, in **Settings → Device types**.

**3D printers** have a type of their own. Their make and model come from their name when it says so, such as *Creality K1C*. If not, choose it from the list on the printer's own page: it has more than 350 models from 11 makes.

Printers and 3D printers are part of the free edition.

### Anything else

Add it from **New devices → Something else**, or in `config.yaml`:

```yaml
ping:
  targets:
    - { name: Printer, host: 192.168.1.60 }                                # ping
    - { name: DNS server, host: 192.168.1.40, port: 53 }                   # a real DNS question
    - { name: Till, host: 192.168.1.62, port: 9100 }                       # port check
    - { name: Recorder web page, url: "http://192.168.1.70", category: network }  # web check
```

Box Beacon sorts these by their names: a name with *printer*, *camera*, *NVR*, *plug*, *alarm* or *NAS* goes to that type, and anything it can't place goes to **Other**. To be sure, choose the type in **Settings → Device types** (see [Device types](#device-types)). The older `category` setting (`pi`, `qnap`, `homeassistant`, `windows`, `linux`) still works as a hint.

#### DNS servers

DNS turns names into addresses, so when it stops, nothing seems to work. Watch AdGuard, Pi-hole or any other DNS server on port **53**, and Box Beacon asks it to look up a name once a minute, as every PC and phone does.

- **One slow answer isn't called slow.** It's asked again straight away, and the better answer counts.
- **Lost questions** counts how often it had to be asked twice, over about half an hour. It goes amber at one in five, because each one makes a website slow to open. That's nearly always a cable or Wi-Fi, not the server.
- **Red** means it's off, or it's on but can't look names up.
- You'll see `example.com` in the server's own list of questions once a minute. That's Box Beacon. If yours only knows names on your own network, add `ask: fileserver.example.lan`, with a name it does know, to its line in `config.yaml`.

DNS checks are part of the free edition.

## Using the dashboard

The menu down the left has the **Overview**, the [**Map**](#the-map-and-your-switches), the [**Building**](#the-building-and-your-smart-things), a page for each area, **Cloud**, and the pages for dealing with problems. Press an area and the types you have slide open under it, with **All** at the top. A number beside a page shows how many things there need attention. On a phone the menu is a strip along the top that slides sideways.

| Area | Types inside it |
|---|---|
| Network | Routers, Firewalls, Switches, Wi-Fi |
| Hardware | Storage, Computers, Servers, Printers, 3D printers, UPS |
| Phones and tablets | Phones, Tablets, Desk phones |
| CCTV | Cameras, Recorders |
| IoT | Smart plugs, Smart switches, Lights, Doorbells, Alarms, Heating, Energy, Speakers, TVs and screens, Smart hubs, Appliances, Other smart devices |
| Internet | Connection, Websites |
| Software | Automation, Apps, Backups, [Containers](#docker-containers) |
| Other | Anything Box Beacon couldn't place |

Only the ones you have are shown. Smart devices, phones and cameras are there as soon as Box Beacon has [found them](#finding-whats-on-your-network), before you've added anything: their page lists them, with **Watch all** to start watching them. **IoT** is sorted by type and then by maker, so your Meross plugs are together, and so are your Lightwave ones.

**The Overview** shows:

- **Five numbers** along the top: down, critical, warnings, OK and offline. Press one to see only those.
- **The circle**, on the left: a bubble for every device. Bubbles stay in the same place each time, so you learn where things are.
- **Needs attention**, on the right: down first, then the longest-waiting, with what's wrong and for how long.
- **Last 24 hours**: a bar for each area, one block per half hour coloured by the worst thing that happened in it, with the share of time it was OK.
- **Recent changes**. Press one to see [what it means](#what-an-event-means).

For a TV or a spare screen, the [wall screen](#wall-screen) shows the same circle beside your network.

**An area** is one list, worst first: everything in it, or just the type you choose in the menu. **Problems only** and **Offline only** cut it down, and the search box finds a name, address or problem. **IoT** has a list of its own, with [what's on](#the-building-and-your-smart-things).

**The menu** goes three deep and never more. Pressing a heading such as **Network** slides open its types, and pressing a type such as **Switches** lists each one by name, in gold. A gold name opens that device's own page, or under **IoT**, everything from one maker. A number such as **5 +4** there means it has 5, and 4 more have been found that you aren't watching yet. With more than ten of the same type, the menu shows ten, always with the ones that need a look, and **Show all** has the rest.

**A device's page** has its readings, a graph of any of them over 24 hours, 7 days, 30 days or a year, its checks, its errors and events, and what's known about it. **Mute** holds back its alerts. **Write it down** is for what Box Beacon can't know: where the device is, and what someone should know about it. Its address can be bookmarked or sent to someone. The page also has:

- **What's connected to it**, for an access point, a firewall or anything else with something behind it: each device with its address, hardware address and who made it. Press one with more behind it to go on from there.
- **Containers**, on a machine with Docker. They're also under **Software → Containers**, for each machine.
- **What's running on it**, for virtual machines and programs you watch by themselves, such as a web page.
- **Its ports**, for a switch. See [The Map and your switches](#the-map-and-your-switches).

### What an event means

"Connection – Getting ready" is hard to do much with. Press any line under **Recent changes**, or **Errors and events** on a device's page, and a box opens with:

- what it means in plain words, and what to do about it;
- which device it was, and where that's plugged in;
- when it started, how long it lasted, and how often it has happened lately;
- what else went wrong within three minutes of it, and what that suggests. If the switch it's plugged into failed as well, start there. If nothing else did, it's most likely the device itself, its power or its cable.

![Pressing an event: what it means, what to do, how long it lasted, how often, and what else happened then](docs/event.png)

An issue has the same **What it means** at the top. This is part of the free edition.

### How long a problem has lasted

The longer a problem lasts, the more its bubble stands out:

| Stage | Looks like |
|---|---|
| ✓ OK | Green |
| ! Warning | Amber, a little larger (warnings stay amber) |
| ✕ Critical, first hour | Amber, a little larger |
| ✕ Critical, after an hour | Red, growing from twice to three times the size by 8 hours |
| ◆ Over 8 h | Purple, three times the size |
| ↓ Down | Flashing red, twice the size, moved to the middle of the circle. It goes back to its own place when it comes back. |
| ○ Offline | Light grey, normal size, in its own place |

A device is **down** when it can't be reached at all (not answering, or its agent has stopped reporting). If it's something people switch off, it is **offline** instead: it isn't listed under Needs attention, doesn't count against the 24-hour bars, and its page keeps the last readings it sent. A problem it had before it was switched off, such as a full disk, is still there when it comes back.

**Which is which** goes by [device type](#device-types). Computers, phones, tablets, 3D printers, and smart plugs, switches, lights, doorbells, speakers, TVs, appliances and other smart devices go grey. Every other type flashes red, alarms, heating and cameras included. Windows Server, Raspberry Pis and Linux machines with the agent count as Servers. If a PC must stay on, such as one running a till or a door system, give it the type **Servers** in Settings; if a Pi or Linux machine is really someone's desktop, give it **Computers**.

The hours can be changed in `config/config.yaml`:

```yaml
timing:
  amber_hours: 1    # critical problems stay amber this long
  purple_hours: 8   # then turn purple
```

Colours always come with an icon and a word (✓ OK, ! Warning, ✕ Critical, ◆ Over 8 h, ↓ Down, ○ Offline, ? Unknown), so nothing depends on colour alone. Every page works with the keyboard: bubbles can be reached with Tab and opened with Enter. Flashing stops if your device is set to reduce motion. The dashboard updates itself every few seconds; there is no need to refresh the page.

### Device types

Box Beacon sorts most devices by itself: where a device comes from decides most types (a QNAP is Storage, Home Assistant is Automation, a PC agent is a Computer, a Pi is a Server), and UniFi models are recognised exactly. Everything else is matched by its name against a list of common makers and models, which is only a best guess. A page on your own network counts as an app, and one on the internet as a website.

Open **Settings → Device types** to check:

- **Needs a type** lists the devices Box Beacon wasn't sure about, with its best guess already picked. Press **Use this**, or pick another type first. Your choice is remembered.
- **Change any device** – type part of a name or address, pick a type and press **Save**. Choose **Automatic** to let Box Beacon sort it again.
- **Your own rules** – for example *Name contains "cam" → Cameras*, or *Address starts with "192.168.2." → Desk phones*. Rules win over Box Beacon's own guesses; a type you choose for one device wins over both.
- **How Box Beacon recognises devices** shows the list of makers and models it knows.

**Short names.** Each bubble on the Overview and the wall screen shows a short name of up to 5 characters, so you can tell what it is at a glance. Box Beacon makes one from the device's name: *Main office PC* becomes **MO PC**, *File server* becomes **FS**, and names that are short already, like *NAS1*, stay as they are. To choose your own, type it in the small box beside the device's type in **Settings → Device types** and press **Save** (letters, digits, spaces, dots and dashes; for example **NAS-1**). Empty the box and save to go back to Box Beacon's own, which is shown in grey. The full name is always shown when you hover over or tap a bubble.

Device types and short names are part of the free edition.

## The Map and your switches

**The Map** is your whole network as a spider's web. The main switch is in the middle, with the way out to the internet straight up from it, and everything else joined to whatever it's plugged into.

![The map: a switch in the middle, with the internet, access points, other switches and devices around it](docs/map.png)

- **Dark circles** can be asked: switches, access points and the gateway. **White circles** can't, so Box Beacon goes by what's around them. **Small circles** with a name are other devices you watch. **Dots** are everything else: phones, smart plugs, speakers and so on.
- **Thin grey lines** lead to what runs on a machine: its containers, and programs you watch by themselves, such as a web page. They aren't out on the internet, so they aren't drawn there.
- **Press anything** to see where it's plugged in, its address and hardware address, who made it, what's behind it, and what goes with it if it fails. When there's too much behind it to list, press **and … more** for all of it. **Find anything** searches by name or address.
- A **dashed line** is a best guess. Two simple switches on the same port look the same from outside, for example. When only a person can settle it, there's a question at the top: is this one plugged into that one, or what's the switch on port 30 that can't be seen?
- **Move it** puts something where you say. Your answer always wins, and **Work it out for me** takes it back.

**How does it know?** Each switch remembers which hardware addresses it has seen on each port. Put those lists together and there's only one way everything fits. UniFi adds which access point each phone is on.

Alerts use the map too: when a switch fails you get one email that lists what went with it, not one for each.

**Network → Switches** has every switch, and each has a page of its own: a picture of its front, with a cable in every port that's in use and a label saying what's on the end.

![A switch's front with a labelled cable in each port, what's plugged in, and one port in detail](docs/switches.png)

- **Press a port** for its device, address, speed, power, VLANs, errors, how long it's been connected, and its traffic over the last 24 hours.
- **An amber cable** means the port is getting errors: more than 100 in a day, and still happening. It's nearly always the cable.
- **Down** is what comes down to the device, and **up** is what it sends.
- **Find what's plugged in** searches the ports of every switch.
- **Add something to this switch** is for anything Box Beacon can't see, or has in the wrong place. Start typing to choose a device it knows, which moves there, or type any name you like. Give the port and it's drawn in that port.

**A switch that can't be asked** has the same page. Add it once in **Find switches → Add one by hand**, and what the switch above it sees goes on it by itself. It says **Manually added**, and has no speed, traffic or power, because there's nobody to ask.

**A dashed cable** means nobody knows the port, so it's drawn in the next free one. Press it and choose the right port under **Which port is it in?** Anything else that was only filled in moves along to make room.

![A switch added by hand, with dashed cables for the things whose port isn't known](docs/switch-by-hand.png)

The Map and Switches are part of the free edition.

## The building and your smart things

**Building** is a plan of each floor, with everything in its room: smart plugs, lights and heating, and your computers, switches, cameras and printers as well.

![A plan of the ground floor. The rooms with a light on are yellow, and a fan heater has been picked: it's been on for 16 hours](docs/building.png)

- **Dark** is on and **white** is off. A **green ring** is something that's working but isn't switched on and off, such as a camera. Amber and red need a look, as they do everywhere else, and the word is always there too.
- **A room with a light on is yellow.**
- **Press anything** to see how long it's been on, its last 24 hours, how much power it's using, and why it's in that room. **Move it** puts it in another one: press where it goes, or choose the room. **Rename** calls it something else.
- **Press a room** to see what's in it.
- **On a phone** there's a dot for each thing, and a list of them under the plan.

**IoT** has the same things as a list: whether each is on, which room it's in, what it's using now, and a bar of its last 24 hours that's dark while it was on.

![Smart plugs: which are on, where they are, what they're using, and when they were on in the last day](docs/iot.png)

**Left on?** When something has been on for much longer than it has ever been in the last two weeks, such as a fan heater after everyone has gone, it turns amber. Box Beacon needs a week with something to learn what's usual. What's always on, such as a fridge, never counts.

Something that stops answering is red for a week, and then grey. A light goes grey straight away, because it may only be switched off at the wall. Box Beacon doesn't send alerts about what's on or left on.

### Names, and what's on

Every half a minute, Box Beacon asks your smart things whether they're on. **It only looks.** To switch something, use its maker's app.

**If you have Home Assistant**, [connect it](#home-assistant) and there's nothing else to do.

**If you don't**, or there's something it doesn't have, open **IoT → Makes**:

| Make | What you do, once |
|---|---|
| **Shelly**, and older **Kasa** | Nothing. They tell anyone on your network. |
| **Philips Hue** | Press **Connect**, then the round button on the Hue Bridge. |
| **Meross** | Sign in with your Meross email and password. They're sent to Meross once, to fetch the names and a key for the plugs. Box Beacon keeps the key and forgets the password, and from then on asks the plugs directly. |
| **Tapo**, and newer **Kasa** | Sign in with your TP-Link email and password, and turn on **Third-Party Compatibility** (below). The sign-in isn't sent anywhere. The plugs want proof of it every time, so Box Beacon keeps a scrambled copy that works for them, but not for signing in to TP-Link. |

![Makes: Shelly is being read, Philips Hue has a Connect button, and Meross asks for a sign-in](docs/makes.png)

**Third-Party Compatibility** is in the Tapo app under **Me → Third-Party Services**, and in the Kasa app under **Me → Settings**. Until it's on, the newest Tapo and Kasa plugs only talk to TP-Link's own apps. TP-Link says that having it on can make them a little less secure, so it's up to you.

Anything you'd rather not sign in for is still watched like everything else. You just don't get its name, or whether it's on. The switch at the bottom of **Makes** stops all of this.

### The plan makes itself

If Home Assistant or the Hue app knows your rooms, or your things have names like *Kitchen radio*, there's a plan as soon as Box Beacon knows two rooms. It's only roughly right until you draw it the way it is.

**Building → Shape** is where you do that. Near enough is good enough:

1. **Start with** an oblong, an L, a T, a U, or long and thin. Your rooms are laid out in it.
2. Drag a room to move it, and its corner to make it bigger. With a keyboard, use the arrow keys, and hold Shift to change its size.
3. Press a name under **Rooms it knows about** to add that room, or **Another room** for one of your own. **Add a floor** adds one, and it can be **Outside** too.
4. **Draw over a photo** puts a picture of your fire plan faintly underneath. The photo stays in your browser, and isn't sent anywhere.
5. Press **Save the plan**. Until then, nobody else sees a difference.

![Shape: the rooms on squares of a metre, ready shapes along the top, and more rooms to add](docs/shape.png)

### Not placed yet

What Box Beacon couldn't put in a room by itself is in **Building → Not placed yet**, with its best guess when it has one, and why: the label on the port it's plugged into, for example, or which access point it's on. Press **Yes**, choose another room, or leave it off the plan.

![Not placed yet: three best guesses to say yes to, shown with dashed rings on the plan](docs/not-placed.png)

What you say always wins. **Let Box Beacon decide**, after **Move it**, takes it back.

The [wall screen](#wall-screen) can show the building too.

The building, and names and what's on, are part of the free edition for up to 20 smart devices.

## Issues and mutes

**Issues** is a small help desk. Anything that's wrong for 2 minutes opens an issue by itself, and closes it once it's been right for 2 minutes. Each issue keeps its story: when it started, how it changed, and what people did.

- **What it means** says it in plain words, and what to do.
- **Add a comment**, or choose who's looking after it.
- **Resolve** closes it. If it's still broken an hour later, or breaks again within 7 days, the same issue opens again marked **Returned**, with its story so far.
- **Mute** holds back its alerts for 1, 2, 4 or 8 hours. Eight is the most, so nothing is muted and forgotten. If it's still wrong when the mute ends, the alert comes back.

Checks carry on during a mute; only the alerts stop.

Issues, comments and mutes are part of the free edition.

## Updates and downtime

**Maintenance → Updates** lists everything that's waiting to be updated, on all your hardware and software. This page only tells you. To have Box Beacon install them, see [Update controller](#update-controller).

![The Updates page: security updates first, then restarts, then the rest, with one open to show what to do](docs/updates.png)

| Pressing | Shows |
|---|---|
| **Security** | Updates that close a known hole. Do these first |
| **Restart** | Installed, but not finished until it restarts |
| **Updates** | Everything else, for when it suits |
| **Up to date** | Nothing to do |
| **Can't tell** | Things that can't say if there's a newer version, such as cameras and printers. Look yourself, then press **I've looked today**. It counts for three months |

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

### Update controller

**Assist → Update controller** installs the updates on your Windows PCs, Raspberry Pis and Linux machines, in the order and at the times you choose, and checks afterwards that they went in and nothing broke. It's part of the paid edition, and only admins see it.

1. Under **Machines**, press **Allow it** and paste the line on that machine. Nothing is updated until you do.
2. On the **Plan**, put it in **Bronze**, **Silver**, **Gold** or **Platinum**. They go in that order. Give each group a week of the month, a day and its hours.
3. Under **Working hours**, say when people are working. Nothing starts or restarts then.

If one machine fails, every update stops, on every machine, until an admin decides. The page says why, what to do, and shows the machine's own log entries.

[Letting it install updates](https://boxbeacon.co.uk/guide/assist) has the rest: the 2-week repeat, what somebody at a PC sees, holding an update back, and how it's kept safe.

### Too old

A hole found after a maker stops fixing something stays open for good. **Maintenance → Too old** lists what's past that day, what soon will be, and what to do about each one.

![The Too old page: a PC past its last day, a server that ends next year, and what to do about it](docs/too-old.png)

- **Computers and servers** are worked out by themselves, from the version each one runs and the dates on Microsoft's, Canonical's and Debian's own pages. Apple doesn't give dates, so a Mac is judged by which versions Apple is still fixing. The page says when the dates were last checked; each release of Box Beacon brings them up to date.
- **Switches, cameras, printers and the like** can't be worked out, because most makers don't publish it in one place. Each model is listed once. Press **Look it up**, then say what you found: **Still looked after**, with the month it ends if there is one, or **Too old**. Without a month, Box Beacon asks again after a year.

Too old and Updates are part of the free edition. Planning downtime is part of the paid edition.

## Alerts

One message when something fails, and one when it's back. Nothing in between, however long it lasts. Things that fail together arrive in one message, with whatever is behind a failed switch listed under it.

They can go to phones, Microsoft Teams, Slack, email, or any program that takes JSON. Set them up in **Settings → Alerts**, and press **Test** or **Send a test** to be sure. If the internet is down, messages wait and are tried again for a day.

![Settings, Alerts: two phones and a Teams channel, each with what it gets and whether it's working](docs/alerts.png)

Each phone, channel and person gets what you choose:

| Gets | What that means |
|---|---|
| **Everything** | Warnings, critical, down, and anything new on the network |
| **Critical and down** | Nothing that can wait |
| **Down only** | Something has stopped answering |
| **Only if nobody responds** | The backup. They're told when something critical has waited 30 minutes, or as long as you choose, without anyone taking it, commenting on it or muting it |

### On a phone

Alerts reach phones through [ntfy](https://ntfy.sh), a free app for iPhone and Android with nothing to sign up for.

1. Press **Add a phone**, and say whose it is.
2. Put the ntfy app on it.
3. **Android:** scan the code with the camera. **iPhone:** press **+** in the app and type the name shown.
4. Press **Send a test**.

Something down or critical makes a sound and pops up. "It's back" arrives quietly, so good news doesn't wake anyone.

Box Beacon makes up a long random name for each phone to listen to. Anyone who knows it can read the alerts, so treat it like a password. Messages pass through ntfy.sh, which is a public service. To keep them to yourself, run your own ntfy server and choose it under **Use your own ntfy server**.

### In Microsoft Teams or Slack

- **Teams:** press **…** beside the channel, then **Workflows → Send webhook alerts to a channel**. Copy the address it gives you and paste it in Box Beacon. The old Teams "connectors" stopped working in May 2026, so an address with `webhook.office.com` in it won't work.
- **Slack:** at [api.slack.com/apps](https://api.slack.com/apps), make an app, switch on **Incoming Webhooks**, press **Add New Webhook** and choose the channel. Copy the address and paste it in Box Beacon.

Anyone with one of these addresses can post in your channel, so Box Beacon keeps it like a password and never shows it again.

### To another program

A **webhook** sends each alert to an address of your choice, as JSON, with POST. Use it for Home Assistant, Node-RED or a help desk:

```json
{
  "from": "Box Beacon",
  "sent": "2026-12-24T14:04:10Z",
  "subject": "Down: Core switch",
  "alerts": [
    {
      "title": "Down: Core switch",
      "text": "Not answering since 14:02. 6 behind it can't be reached either: …",
      "level": "down",
      "link": "https://192.168.1.50:8444/#issues/41",
      "device": "Core switch",
      "device_id": "switch:bccf4f000001",
      "check": "Reachable",
      "issue": 41
    }
  ]
}
```

`level` is `warn`, `crit`, `down`, `back` or `news`. News, such as something new on the network, has no `device`, `check` or `issue`. Any answer from 200 to 299 means it arrived.

### By email

Choose how to send in **Settings → Alerts**, then add who gets them.

#### From a Microsoft 365 mailbox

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

#### Through an SMTP relay

Any mail service that gives you a server name, a username and a password. The connection is always encrypted; port 587 or 465.

First, verify the domain you send from with the mail service. It gives you two or three DNS records to add, which show that the emails really are from you. If your DNS is with Cloudflare, set those records to **DNS only**.

#### If an email doesn't arrive

**Send a test** says whether the mail service took the email. If it did, and nothing has come:

1. Look in **Junk**. Then look in quarantine, where emails can be held without telling you. For Microsoft 365 that's [security.microsoft.com/quarantine](https://security.microsoft.com/quarantine).
2. Look at the mail service's own list of what it has sent. It shows what the other end answered.
3. **"451 4.7.500 Server busy"** means Microsoft 365 is holding back a sender it isn't used to. The mail service tries again by itself, so the email comes late rather than not at all. Alerts can't wait like that, so do one of these:
   - Send them [from a Microsoft 365 mailbox](#from-a-microsoft-365-mailbox) instead, if they go to your own Microsoft 365. Then they never leave it.
   - Tell Microsoft 365 to expect them. In the Exchange admin centre, open **Mail flow → Connectors → Add a connector**. The connection is from a **Partner organization**, and it's identified by the domain you send from.

Alerts to one phone are part of the free edition. More phones, Teams, Slack, webhooks, email and a backup are part of the paid edition.

## Certificates

**Certificates** lists every website's certificate, soonest to run out first. Press **Add a website** for your own site, webmail or booking page. Anything Box Beacon already reaches over https is listed by itself. They're read four times a day, turning amber with 14 days left and red with 3; both can be changed there.

Certificates are part of the free edition.

## The internet record

**Internet → Connection** keeps a record of your internet connection. There's nothing to set up.

![The internet record: a block for each of the last 30 days, the speed against what was promised, and a list of dropouts](docs/internet.png)

- **Dropouts.** Every 30 seconds, Box Beacon opens and closes a connection to Cloudflare, Google or Quad9. Nothing is sent. If none of them answers twice running, the internet is down, and it's written down from when until when.
- **Your router.** Each dropout says whether your own router was still there. If it was, the fault was on the line or with the provider, which is the first thing they'll ask.
- **Speed.** Choose how often to test it, or press **Test the speed now**. Each test takes about 16 seconds and uses up to 300 MB on a fast line, so tests are off until you choose. They use Cloudflare's speed test, which sees your internet address.
- **What you were promised.** Type the speeds from your contract and the page says how close you get. With enough tests, it also says if evenings are slower.
- **Print or save as PDF** makes one page to send to your provider.

A small computer can't keep up with a very fast line, so a result near 1,000 Mb/s can read low. To switch the record off, open **Settings → Connections → Internet connection**. If UniFi also has a card for the internet, this one takes its place, so you're only told once.

Seeing the record is part of the free edition. Keeping more than seven days of it, and printing it, is part of the paid edition.

## Reports

Pages to read, print or send on. Each has **Print or save as PDF**.

### Your week

What went wrong last week and for how long, in plain words, with what needs doing this week: what's still broken, security updates that have waited too long, certificates about to run out, and disks filling up.

![The weekly report: last week in four sentences, and what to do this week](docs/week.png)

It's always at **Reports → This week**. To get it by email every Monday at 8:00, tick **Weekly report** beside someone's address in **Settings → Alerts**. Someone who only wants the report can be set to **No alerts**.

### Power cuts

When the power goes, the hard part is knowing what didn't come back. **Reports → Power cuts** lists it for each one: what went off and came back, what stayed on, and what's still missing. Ten minutes after the power is back, everyone who gets every alert is told.

Box Beacon works it out from how long each thing says it has been on. If your network equipment, your storage and Box Beacon's own machine all started within a few minutes of each other, that was a power cut. PCs restarting for updates don't count.

With a **battery backup (UPS)** it knows to the second. One that's plugged into a NAS, a Pi or a Linux machine by USB is found by itself, once it's shared as a network UPS:

- **QNAP:** in **Control Panel → External Device → UPS**, switch on network UPS support and add Box Beacon's address.
- **Synology:** in **Control Panel → Hardware & Power → UPS**, switch on the network UPS server and allow Box Beacon's address.
- **A Pi or Linux machine:** share it with NUT (Network UPS Tools), on its usual port, 3493.
- **A UPS with a network card:** it's asked over SNMP, with the same read-only name as your switches.

Not found? Press **New devices → Something else**, choose the type **UPS** and type the address.

### Disks filling up

Box Beacon watches how fast each disk fills. One that will be full within a month says so above its graph. One that will be full within two weeks gets a warning, while there's still time to do something.

### Cyber Essentials

**Reports → Cyber Essentials** helps you get ready for the UK government's scheme, against its requirements version 3.3 (April 2026).

![The Cyber Essentials page: for each of the five things, what Box Beacon sees and what to check yourself](docs/cyber.png)

For each of the five things it asks about, the page says what Box Beacon can see, and what to check yourself. Under that are the lists the form asks for, already counted: which systems your computers and servers run, your phones and tablets, and your network equipment.

It isn't a certificate, and a good page isn't a pass. Box Beacon can't see passwords, accounts, programs or cloud services. How long an update has waited is counted from when Box Beacon first saw it, which can be later than the day it came out.

### If it breaks and you're not there

**Reports → If it breaks** is one page to print and put on the wall, for whoever is there when the network goes. It says what to try and in what order, from the internet inwards, with the names and places of your own equipment, and which things must never be switched off at the wall. The steps write themselves, and change when your network does.

![If it breaks and I'm not here: six steps, who to call, and what not to switch off](docs/if-it-breaks.png)

Two things only you know: press **Who to call** to add people and your internet provider's number, and **Write it down** on a device's page to say where it is. Each person has a code that calls them when it's scanned. You can also put the [wall screen](#wall-screen) on it as a code, but then anyone holding the page can open that screen.

### Handover pack

**Reports → Handover pack** is everything the next person would need: what's in each port, every device with its address and where it is, what to know about each one, certificates, and who gets told. It fills itself in. **What they should know** is for the rest, and for where the passwords are kept. Say where; never write one there. Nothing Box Beacon keeps secret is ever in it.

### Stickers

A sticker on a printer or an access point lets anyone say it's broken. They scan it, see what's already known, say what's wrong, and it becomes an [issue](#issues-and-mutes). Anyone who can sign in may do that, Readers too, and they only sign in once on that phone.

**Reports → Stickers** prints them for a whole type at a time, on ordinary paper or on sheets of 21 labels (63.5 × 38.1 mm). For one device, press **Print a sticker for it** on its page. They open the address in **Settings → Alerts**, so set that to one people's phones can reach.

### Port labels

**Print port labels**, on a switch's page, makes strips to cut out and stick above its ports, with what's in each one. Measure from the middle of one socket to the middle of the next and type it in. Print at 100%.

### Spreadsheets

**Spreadsheet** downloads what you're looking at as a file for Excel, Google Sheets or Numbers. It's on every list of devices, and on IoT, Issues, Updates, Switches, the internet record and each graph.

Power cuts, battery backups, disk warnings, If it breaks, port labels and spreadsheets are part of the free edition. The weekly report, Cyber Essentials, the handover pack and stickers are part of the paid edition.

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
| Say which room things are in, and rename smart things | ✓ | ✓ | ✕ |
| Add or remove devices and websites | ✓ | ✕ | ✕ |
| Find switches, and move things on the Map | ✓ | ✕ | ✕ |
| Draw the plan of the building, and connect makes of smart things | ✓ | ✕ | ✕ |
| Settings | ✓ | ✕ | ✕ |

Give someone a password, an email for signing in with Microsoft or Cloudflare, or both. Passwords are at least 12 characters, and are kept only as a scrambled fingerprint that can't be turned back. Someone let in by Microsoft or Cloudflare who isn't on the list is a Reader, or refused: your choice.

The username and password in `.env` always work and are always an admin, so you can't be locked out.

### Two-step sign-in

With this on, signing in takes a 6-digit code from your phone as well as your password, so a stolen password isn't enough. Press **Sign-in**, beside your name in the menu, then **Turn it on**, and scan the code with any authenticator app: Microsoft Authenticator, Google Authenticator and most password managers all work.

You're then given eight **recovery codes**. Each one gets you in once without your phone, and they're never shown again, so keep them somewhere that isn't that phone.

- **Someone has lost their phone and their codes:** an admin opens **Settings → Users and roles**, presses **Change** beside them, and turns it off. They can set it up again.
- **The admin in `.env` has lost everything:** add `BOXBEACON_TWO_STEP=off` to `.env` and run `docker compose up -d`. Nobody is asked for a code while that line is there. Sign in, press **Sign-in** and turn it off for that account, then take the line out and run the command again.
- **A program that signs in with your name and password** can't type a code. Give it a [key](#reading-it-from-another-program) instead.

People who sign in with Microsoft or Cloudflare use the second step those have.

### Who changed what

**Settings → Change log** has a line for every change made in Box Beacon: who, when, and to what. It also has every sign-in, and wrong passwords with the address they came from. Search it, or download it as a spreadsheet. What was typed is never kept, in case it was a password. It's kept for as long as events are.

One admin and two-step sign-in are part of the free edition. Adding more people and the change log are part of the paid edition.

## Reading it from another program

A dashboard, a help desk or a script can read what Box Beacon knows, with a key of its own. In **Settings → Other programs**, press **Make a key** and copy it; it's only shown once. A key can only look, never change anything, and only at the addresses below. Remove it and it stops working at once.

```bash
curl -H "X-Api-Key: bb_your-key" http://192.168.1.50:8080/api/v1/summary
```

`Authorization: Bearer bb_your-key` works too. Every answer is JSON, and times look like `2026-12-24T14:02:00Z`.

| Address | What's there |
|---|---|
| `/api/v1/summary` | `devices`, `open_issues`, `internet_up`, and `status`: how many are `ok`, `warning`, `critical`, `down`, `offline` and `unknown` |
| `/api/v1/devices` | Every device: `id`, `name`, `type`, `area`, `make`, `model`, `address`, `mac`, `status`, `problem`, `since`, `last_seen`, `connected_to`, `port`, `where`, `readings` and `checks` |
| `/api/v1/devices/{id}` | One of them |
| `/api/v1/issues` | What's wrong now: `id`, `device`, `check`, `detail`, `level`, `opened`, `owner`, `muted`. Add `?status=all` for the last month's resolved ones too |
| `/api/v1/switches` | Every switch and its `ports`: `number`, `in_use`, `speed_mbps`, `device`, `address`, `mac`, `vlan`, `errors_24h`, and `guessed` when the port isn't known for sure |
| `/api/v1/internet` | `up`, `since`, `response_ms`, `dropouts` and `speed_tests`. Add `?days=30` for how far back |

New parts may be added. Nothing here will be renamed or taken away without a new `/api/v2/`.

Keys for other programs are part of the paid edition.

## Asking an AI assistant

Connect an AI assistant when you want one to dig into something for you: "why was the file server slow on Tuesday?", "what changed before the phones stopped?", "is anything about to go wrong?". It reads the logs, readings and events itself, and works through them.

![AI assistants, in Settings](docs/assistants.png)

**Nothing is connected until you connect it, and you say for how long**: an hour, a day, a week, or until you stop it. Any that you've added stay on the list, so the next time is one press of **Connect**.

1. In **Settings → AI assistants**, press **Add an assistant** and copy the address.
2. In your assistant's settings, look for **Add custom connector** or **Add MCP server**, and paste it in. If it asks how to sign in, choose **OAuth**.
3. It brings you back to Box Beacon. Sign in as an admin, choose how long it may look, and press **Allow it to look**.
4. Ask it something.

**If it would rather have a key**, press **It wants a key** instead, and give it the address and the key. The key is only shown once.

Any assistant that can use an MCP server will do. One that runs on the internet, such as an app on your phone, needs the https address you open Box Beacon with when you're out: see [Remote access](#remote-access). Signing in only works at an address that starts with `https`. A program on your own network can use `http://<address>:8080/mcp` with a key.

**It can only look.** There's nothing in what it's given that changes, switches, restarts or deletes anything, here or on your devices, whatever it's told to do.

**What it reads goes to the company that runs the assistant**: the names of your devices, their addresses on your own network, readings, events, and lines from logs. It's never told passwords or keys, the wall screen's address, hardware addresses, your address on the internet, who uses Box Beacon, or the notes you've written about a device. Anything in a log line that looks like a password, a key or an email address is taken out first. The same page lists what it has looked at.

**If you use Cloudflare Access**, it stops an assistant before it gets to Box Beacon, whatever key it has. Let the assistants' own addresses through: in Zero Trust, go to **Access controls → Applications**, choose **Edit** on your Box Beacon application, then **Destinations → Manage public paths**. Add `/mcp`, `/mcp/*` and `/.well-known/*`, press **Apply**, then **Save**. Everything else still needs you to sign in, the page where you say yes included. `/mcp` answers nobody that isn't connected at that moment, and the other two only tell an assistant how to ask.

AI assistants are part of the free edition.

## History

Box Beacon keeps every reading for 30 days, then one average a day for a year, so a device's page can show roughly how it has run. Errors, events, issues and comments are kept in full for a year.

Change any of that in **Settings → History**, which also shows the space used. The most it may use is 30 GB; if that ever fills first, the oldest days are averaged early. Most networks need far less.

Seven days of graphs are part of the free edition. Longer history is part of the paid edition.

## Wall screen

Show Box Beacon on a TV or a spare screen in your office, workshop or shop, big enough to read across a room. It refreshes itself, has a clock, and fits the screen without scrolling. Nothing on it can be pressed or changed.

![The wall screen on a TV: every device in a circle and the network as a web, each with its last 24 hours under it, and current issues along the bottom](docs/wall.png)

- **On the left, every device.** It's the same circle as the Overview, with how many are down, critical and so on beside it, and the last 24 hours of each area under it.
- **On the right, your network**, joined up like a spider's web with your main switch in the middle. Switches and access points have their names, and most other things are dots. When something goes wrong, its dot becomes a circle in its colour, with its picture and name. If it has stopped answering, it flashes and the line to it turns red and broken. Under the web is the last 24 hours of the internet, DNS, your gateway, each switch and the Wi-Fi.
- **Along the bottom, current issues**, worst first, with how long each has lasted. They move along if they don't all fit, with the latest changes after them. When nothing is wrong, the line stands still and says so.

If you're watching 12 things or fewer, not counting switches and access points, they all have their names. Anything that no switch has seen is joined to the middle with a dashed line, as a best guess. That's everything, if you have neither UniFi nor a switch that Box Beacon can ask.

On a tall screen or a phone, one half goes above the other.

**It can take turns with your building.** Switch on **Take turns with the building** in **Settings → Wall screen**, and it shows that picture for a minute, then each floor for a minute, and so on. Current issues stay along the bottom all the time.

![The wall screen showing the ground floor, with current issues along the bottom](docs/wall-building.png)

This is off until you switch it on, because anyone who can see the screen can then see what's on and what isn't.

**To set it up:**

1. Open **Settings → Wall screen** and press **Switch on the wall screen**.
2. Settings shows its address, for example `http://192.168.1.50:8082/wall/Xy7…/`. Open that address in the TV's web browser (or a Fire TV Stick, Chromecast with Google TV, a spare tablet or an old laptop) and leave it open.
3. If you opened Settings from outside your network, the address shows `BOX-BEACON-ADDRESS`: put your Box Beacon's address on your local network there instead.
4. Does your network have a name for it, such as `wall.example.com`? Type it under **The wall screen's name** and the address shows it from then on. With [your own certificate](#your-own-certificate) you don't need to: open the wall screen by that name once, and Box Beacon notices.

No login is needed to look at it, because a TV can't sign in. To keep it safe, it is kept apart from the dashboard:

- **Off until you switch it on**, and only someone signed in to the dashboard can do that.
- **Its own port**, 8082 (change `BOXBEACON_WALL_PORT` in `.env` if something else uses it, then run `docker compose up -d`). The dashboard's port never shows it.
- **Local network only.** It refuses anything from the internet, and anything that comes through Cloudflare, even from inside your own network. **Never point a Cloudflare tunnel or a router port-forward at port 8082.**
- **A secret address.** Keep it to yourself: anyone on your network who has it can look. **New address** in Settings cuts off every screen using the old one; open the new one on the screens you want.
- **Names, colours and what's joined to what**, and if you've switched the building on, which room things are in and whether they're on. No addresses, no details of what's wrong, no settings. It says that something has a warning, but not what the warning is.

Settings lists the screens that opened it in the last day, so you can see if one you don't recognise has. **Switch off** closes its port; screens showing it then say it has been switched off.

### Showing it inside Home Assistant or another page

Other pages can't show the wall screen inside themselves (in an *iframe*) unless you name them: until then the browser shows a broken-page picture where the wall screen should be. To show it on a Home Assistant dashboard:

1. In **Settings → Wall screen**, under **Show it inside another page**, type Home Assistant's address with its port, for example `192.168.1.101:8123`, one per line, and press **Save pages**. If Home Assistant is already connected in Settings, press **Add Home Assistant** instead. Add each name you open Home Assistant by, such as `homeassistant.local:8123`.
2. In Home Assistant, add a **Webpage** card with the wall screen's address:

   ```yaml
   type: iframe
   url: http://192.168.1.50:8082/wall/Xy7…/
   aspect_ratio: 60%
   ```

   `aspect_ratio` is how tall the card is, as a share of its width. 60% suits a wide card or a whole page. In a narrow column, try 300%, as one half goes above the other there.

3. Reload the Home Assistant page.

An address on its own is let in whether it's opened with `http://` or `https://`. Start one with `https://`, such as `https://home.example.com`, and only that exact address is. You can also paste a finished line that starts with `frame-ancestors`.

**If you open Home Assistant at an `https://` address**, browsers won't show a plain `http://` page inside it. The best way is [your own certificate](#your-own-certificate): nothing has to be installed on the screens, and the `https://…:8445/wall/…` address opens by itself. Without one, switch on the local HTTPS address in **Settings → Sign-in** (see [Signing in with Microsoft on site](#signing-in-with-microsoft-on-site); only its first step, the local HTTPS address, is needed) with Box Beacon's address in its list. Settings → Wall screen then also shows an `https://…:8445/wall/…` address: use that in the card. The screen or browser showing Home Assistant must trust Box Beacon's certificate, the same as for the local HTTPS address. Port 8445 can be changed with `BOXBEACON_WALL_HTTPS_PORT` in `.env`. **Never point a Cloudflare tunnel or a router port-forward at it.**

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

Have a certificate that browsers trust already? Use [your own](#your-own-certificate) and skip step 3.

**2. Sign in with Microsoft**

1. In the Microsoft Entra admin centre, open **App registrations → New registration**. Name it **Box Beacon** and choose **Accounts in this organizational directory only**.
2. Under **Redirect URI**, pick **Web** and paste the first address Settings shows under **Redirect URIs to add in Entra** (for example `https://192.168.1.50:8444/auth/entra/callback`). Add the others in **Authentication**.
3. In **Certificates & secrets**, make a **New client secret** and copy its **Value** straight away. Note when it expires: make a new one before then.
4. From the **Overview** page, copy the **Directory (tenant) ID** and **Application (client) ID** into Settings, paste the secret, tick **Switch on Microsoft sign-in** and press **Save**. Then press **Try signing in**.
5. Optional: list who may sign in (an email, or everyone at a domain such as `@example.com`). Or, in Entra, set **Enterprise applications → Box Beacon → Properties → Assignment required** to Yes and choose people under **Users and groups**.

On the HTTPS address, people then see a **Sign in with Microsoft** page. A sign-in lasts 12 hours, or until **Sign out** (next to your name at the bottom of the menu). Restarting Box Beacon signs everyone out; Microsoft signs them straight back in. The Box Beacon password still works: on the plain address (`http://<address>:8080`), or with **Use the Box Beacon password instead** on the sign-in page, so you can always get in if Microsoft or the internet is down. Through Cloudflare, nothing changes: Cloudflare Access signs people in as before.

**Sign-in didn't work?** The page says why and what to do. The usual causes: the redirect URI in Entra doesn't exactly match the address you opened (add it in Entra's **Authentication**), the client secret has expired (make a new one and save it in Settings), or you're not assigned to the app in Entra.

Signing in with Microsoft on site is part of the free edition.

### Your own certificate

If you own a domain name, you can get a certificate that every browser trusts already, from Let's Encrypt for example. Box Beacon then uses it for both https addresses, the dashboard's (8444) and the wall screen's (8445), and nothing has to be installed on anybody's device.

1. Make a folder called `certs` inside Box Beacon's `config` folder, and put two files in it: `fullchain.pem`, the certificate with whoever signed it, and `privkey.pem`, its private key. Box Beacon runs as user 1000, which has to be able to read them.
2. Give Box Beacon a name on your own network that the certificate covers, such as `beacon.example.com` for a certificate for `*.example.com`. AdGuard Home, Pi-hole and most routers can do this. It doesn't need to be a name the internet knows.
3. Restart Box Beacon with `docker restart boxbeacon`.
4. In **Settings → Sign-in**, type that name in place of the addresses there and press **Save**.

The dashboard and the wall screen can have a name each, such as `console.example.com` and `wall.example.com`. Give both names the same address on your network, and open each one by its own. Box Beacon notices which name is used for which, and shows the right one in Settings, in messages and on what you print. You can also type the wall screen's in **Settings → Wall screen**.

Box Beacon only reads the two files. It never asks for a certificate or renews one, so whatever gets yours has to copy the new files in and run `docker restart boxbeacon` each time. If it can't restart Box Beacon, the new files are noticed within the hour. **Certificates**, in the menu, turns amber two weeks before it runs out and opens an issue, so you hear about it like anything else that needs attention. `docker logs boxbeacon` says which certificate is in use each time Box Beacon starts.

**If a file is missing or can't be read**, the https addresses stay closed, and `docker logs boxbeacon` and Settings say which file and why. Box Beacon never puts its own certificate in place of yours without telling you. To go back to Box Beacon's on purpose, take the `certs` folder away, restart, and press **Use Box Beacon's own certificate** in **Settings → Sign-in**.

Keep `privkey.pem` private. The `certs` folder is left out of the code Box Beacon updates and of what it's built from. To keep the files elsewhere in the `config` folder, name them with `BOXBEACON_CERT_FILE` and `BOXBEACON_KEY_FILE` in `.env`.

Using your own certificate is part of the free edition.

### One address, at work and away

If you use [Cloudflare](#remote-access) when you're away, you can open Box Beacon by the same address on site, without going out to the internet and back. You need [your own certificate](#your-own-certificate) for that name first.

1. **Use the usual port.** Check nothing else on the machine uses port 443: `sudo ss -ltnp | grep ':443 '` should say nothing. Then put `BOXBEACON_HTTPS_PORT=443` in `.env` and run `docker compose up -d`.
2. **Switch on the https address** in **Settings → Sign-in**, if it isn't on yet, with the name you use, such as `status.example.com`.
3. **Signing in with Microsoft on site?** Add `https://status.example.com/auth/entra/callback` to your app in Entra as well. Settings shows it, ready to copy.
4. **Do this last.** In whatever looks up names on your network (AdGuard Home, Pi-hole or your router), point `status.example.com` at the address of the machine Box Beacon runs on. If you have two of those, do it in both.

On site, the address now goes straight to Box Beacon, which asks for its own sign-in. Away, it goes through Cloudflare as before. Leave the tunnel's settings as they are: it should point at the machine's address and port, never at this name. The wall screen still only opens on site.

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

If you installed Box Beacon with the file for Windows or the one line for a Raspberry Pi, automatic updates are on already. On Windows, a task called **Box Beacon Updates** fetches the new installer, checks that it's exactly the file that was published, and runs it; what it did is in `updater.log`, next to the program.

On a Pi or Linux that was set up by hand, run this once in the Box Beacon folder:

```bash
sudo python3 updater/boxbeacon_update.py install
```

From then on, the updater checks every hour for a newly published version of Box Beacon. When it finds one, it rebuilds Box Beacon from it, on the newest Python and libraries so their security fixes arrive too, then checks the new version is answering. The version you had is kept until then: if the new one doesn't answer, it's put straight back, and the updater tries no more until you ask. If you use the Cloudflare tunnel that comes with Box Beacon, that's brought up to date as well. Your `.env`, `config/config.yaml`, devices and history are never touched.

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
git checkout v2.4.1          # the version you want
docker compose build --pull  # --pull gets the newest Python too, with its security fixes
docker compose up -d
```

If you use the Cloudflare tunnel that comes with Box Beacon, bring that up to date as well:

```bash
docker compose --profile tunnel pull cloudflared
docker compose --profile tunnel up -d
```

Your settings, devices and history are kept. See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

### Agents

Agents on other computers follow by themselves: see [How agents talk, and stay up to date](#how-agents-talk-and-stay-up-to-date).

## Security

- **Every page needs a login**, and what each person may do is checked on the server for every request, not just hidden. Until a username and password are set, Box Beacon shows a setup page instead of the dashboard. People can also sign in with Cloudflare Access, or with Microsoft on the local HTTPS address; the Microsoft client secret is kept on the Box Beacon machine and never shown again or put in the settings backup. The one exception is the [wall screen](#wall-screen): it is off unless you switch it on, has its own port, only answers your local network, never through Cloudflare, and shows names and colours only, with which rooms things are in and what's on if you ask it to.
- **Guessing passwords gets nowhere.** Every wrong one takes longer to be answered, up to 5 seconds, wherever it comes from, and only 20 can be tried at the same moment. Nobody is ever locked out by it.
- **A second step when you want it.** [Two-step sign-in](#two-step-sign-in) works with any authenticator app. Each code works once. Five wrong ones send whoever it is back to the password, and after twenty in an hour only a recovery code gets into that account.
- **Keys for other programs can only look.** Box Beacon keeps a fingerprint of each one, never the key, and none of them opens anything but the addresses made for programs.
- **AI assistants can only look, and only while you've connected them.** None is connected until an admin signs in and says yes, or gives it a key, and each stops by itself when its time is up. What it's given opens one address, `/mcp`, where there are questions and nothing that acts. The addresses an assistant uses to ask are the only others that work without signing in. They're only there over https, they give nothing away, and the page where you say yes shows whose assistant it is. What it may be told is a fixed list, and passwords, keys and email addresses are taken out of log lines on the way. Text from your network could have been written to mislead an assistant, so it's told to treat all of it as information; even if one were fooled, there's nothing here for it to press.
- **Nothing on your network can run code in the dashboard.** Names come from whatever is plugged in, so each one is made safe before it's shown. As a second lock, the page tells your browser to run nothing but Box Beacon's own scripts.
- **It only looks, unless you ask it to assist.** Box Beacon reads from your devices and never sends them commands. Use read-only or dedicated accounts wherever you can.
- **The Update controller can't send a command either.** Machines ask whether it's their turn, and are told yes or no. Each has said yes for itself, has a certificate of its own, and only installs updates that it found for itself. Box Beacon has no password for any of them.
- **Agents can only report.** They need your `AGENT_TOKEN` or a certificate of their own, and can't read anything back. The one thing Box Beacon can tell an agent is that a newer version of it is out. The agent then fetches that from the official releases itself, and only uses it if its fingerprint is right.
- **The lines you paste check what they fetch.** Each one has the program's fingerprint in it. If the program was changed on its way to that computer, it isn't run.
- **Windows and Mac agents use a certificate each.** Their reports are encrypted, and both ends check each other: Box Beacon only accepts computers you added, and each only talks to your Box Beacon. Box Beacon never keeps your recovery code, only a fingerprint of it.
- **Host access is read-only.** The built-in agent can see the Pi's system information but cannot change it. It can also list your Docker containers and check their health, but never sends their settings; remove the `docker.sock` line from `docker-compose.yml` if you'd rather it didn't.
- **Switches are only looked at.** The questions go out over SNMP version 2c with a name made up for you, which only admins can see. That version isn't encrypted, so someone already listening on your network could learn the name, but all it's good for is looking. Give it to switches as *read-only*, and remove the `public` name they come with.
- **Smart things are only looked at.** Box Beacon never switches anything. Your Meross password is used once and forgotten. Your TP-Link one is never sent anywhere, and only a scrambled copy is kept, which can't be used to sign in to TP-Link.
- **Cloud keys can only look.** The roles and the policy Box Beacon asks for can read names, sizes and costs, and nothing else.
- **Your secrets stay on the Box Beacon machine**, in `.env` and its data folder, readable only by Box Beacon. They're never shown again and never uploaded. Each is only used to sign in to the service it belongs to, at the address it was saved for: change the address, and Box Beacon asks you for it again.
- **Every update brings security fixes for everything inside.** Box Beacon is built again each time, on the newest Python and libraries there are.

Found a security problem? Please report it privately – see [SECURITY.md](SECURITY.md).

## Licence

Copyright © 2026 Demi War Gods Software.

Box Beacon is licensed under the [PolyForm Strict License 1.0.0](LICENSE). In short:

- ✓ You may **use** Box Beacon for personal and other noncommercial purposes, including charities, schools and public bodies.
- ✕ You may not **copy, share or redistribute** it, or **change** it or build other software from it.
- ✕ Commercial use needs a separate commercial licence from Demi War Gods Software.

The [full licence text](LICENSE) is what applies; this summary is only a guide.
