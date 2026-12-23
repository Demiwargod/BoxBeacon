# Changelog

Every change to the Box Beacon product is recorded here, newest first.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and version numbers follow [Semantic Versioning](https://semver.org/):
MAJOR.MINOR.PATCH, where MAJOR breaks something for users, MINOR adds
features, and PATCH fixes bugs.

## [Unreleased]

### Added

- Offline, in grey: a PC, laptop, phone or tablet that is switched off or away
  now goes light grey instead of flashing red. It isn't counted as a problem,
  keeps its last readings, and says how long it has been off. Servers, Pis,
  storage and network kit still flash red.
- A new device type, **Mobiles**, for iPhones, iPads, Android phones and
  tablets. **Phones** is now called **Desk phones**, and still flashes red.
- PCs, laptops and servers watched by a ping are now recognised by their name.

### Changed

- Raspberry Pis are now sorted into **Servers** instead of **Computers**, so one
  that stops answering flashes red. A type you chose yourself is kept.

### Fixed

- A NAS or Home Assistant that stopped answering wasn't listed under Recent
  changes. It is now.

## [1.3.1] - 2026-12-20

### Changed

- An area's **All** tab no longer leaves empty space at the end of each type:
  the next type's cards carry on in the same rows, still in tab order. Each
  card already names its type, and the tabs above give the count of each.

## [1.3.0] - 2026-12-20

### Added

- Short names in the bubbles: every bubble on the Overview and the wall
  screen shows a short name of up to 5 characters, such as MO PC for "Main
  office PC". Box Beacon makes one from each device's name; choose your own
  in Settings → Device types. Short names are in the settings backup.

### Fixed

- Settings → Device types: saving a device that was listed twice (under Needs
  a type and in a search) now always saves the row you pressed.

## [1.2.0] - 2026-12-20

### Added

- Show the wall screen inside Home Assistant or another page: name the pages
  allowed to show it in Settings → Wall screen (Home Assistant can be added
  with one press). Until a page is named, no other page can show it.
- The wall screen over HTTPS on port 8445 (`BOXBEACON_WALL_HTTPS_PORT`), for
  pages opened at an https:// address. It uses Box Beacon's local certificate,
  so it opens while the local HTTPS address is switched on.

## [1.1.2] - 2026-12-20

### Fixed
- Adding a Windows PC then stopped at "Windows could not store the certificate
  Box Beacon signed". Windows refuses to store a certificate from an authority
  it doesn't trust, and Box Beacon's is deliberately not trusted by the PC (the
  agent checks it by fingerprint instead). The agent now stores it the way
  Windows allows for this, joined to the PC's own key, without changing what
  the PC trusts. Leftovers from failed attempts are tidied away.
- The agent's last install message now points to Hardware → Computers.

## [1.1.1] - 2026-12-20

### Fixed
- Adding a Windows PC with the secure agent failed with "The PC sent a
  certificate request Box Beacon can't read" on Windows PowerShell 5.1, which
  every Windows 10 and 11 PC has. The agent now sends its request as plain
  text, and Box Beacon also accepts the way older agents sent it, so their
  yearly certificate renewals keep working.

## [1.1.0] - 2026-12-19

### Added
- Sign in with Microsoft (Entra ID) on site: staff sign in to the local HTTPS
  address with their Microsoft work account. Set it up in Settings → Sign-in
  on site, which shows the redirect URIs to copy into Entra and the steps.
  Optionally limit it to listed emails or domains. A sign-in lasts 12 hours;
  Sign out is next to your name.
- A local HTTPS address (port 8444, `BOXBEACON_HTTPS_PORT`) with Box Beacon's
  own certificate for the addresses you type, renewed by itself. Download the
  certificate from Settings to make PCs and phones trust it.

### Security
- Microsoft sign-in checks Microsoft's signature, the app, your organisation,
  the expiry, a one-time nonce and PKCE, and only returns to pages on this Box
  Beacon. Sessions use a secure, HTTP-only cookie, and changes sent from other
  sites are refused. The client secret is never shown again or put in the
  settings backup. The Box Beacon password keeps working as a way in.

## [1.0.0] - 2026-12-17

### Added
- A wall screen for a TV or spare screen on site: the bubble circle, what
  needs attention (names, types and how long) and the last 24 hours, with a
  clock, big enough to read across a room and fitting the screen without
  scrolling. Switch it on in Settings → Wall screen, which shows its address
  and the screens that opened it in the last day.

### Changed
- Wording throughout is now for offices and the small MSPs who look after
  them: "local network" and "on site" instead of words about houses, and the
  "Smart home" type is now **Automation** (with a building picture). Choices
  and rules saved for the old type move across by themselves.
- The dashboard, Settings and the wall screen say "Produced by Demi War Gods
  Software".

### Security
- The wall screen needs no login, so it is kept apart from the dashboard: off
  until switched on, its own port (8082, `BOXBEACON_WALL_PORT`), local network
  only, refusing anything through Cloudflare, a secret address that can be
  replaced to cut off every screen, and names and colours only.

## [0.7.0] - 2026-12-16

### Added
- Secure Windows agents, set up in Settings → Windows agents. Each PC gets
  its own certificate and reports its hardware over an encrypted connection
  to its own port (8443, or `BOXBEACON_AGENT_PORT`). Box Beacon only accepts
  PCs you have added, and each PC only talks to your Box Beacon.
- A recovery code, shown once at set-up, with Copy, Download and Print. Typing
  it into a rebuilt Box Beacon brings every PC back by itself. Settings can
  also check that a saved copy is right.
- Adding a PC gives a one-line install that works once, within an hour. The
  installer checks Box Beacon's fingerprint and stops if it doesn't match.
- The PC list shows each PC's status, its encrypted connection, when its
  certificate runs out (each PC renews its own) and its last report, with
  Rename, Remove and New code. Remove stops a PC reporting straight away.
- Windows PC cards show CPU load and temperature, memory, graphics card load,
  disk space, each drive's health, wear and temperature, battery health and
  charge cycles, network adapters, and a waiting restart. New limits for
  these in `config.yaml`: `cpu_temp_c`, `gpu_temp_c`, `drive_temp_c`,
  `disk_wear_percent`, `network_errors` and `battery_health_percent`.
- A new Overview: a list of what needs attention (down first, then the
  longest-waiting), a circle with a bubble for every device, and a 24-hour
  bar for each area showing the worst thing in each half hour and the share
  of time it was OK.
- Bubbles grow the longer a problem lasts: amber for the first hour, then red
  growing to three times the size, then purple after 8 hours. A device that
  is down flashes red at twice the size in the middle of the circle, and goes
  back to its place when it comes back. Change the hours with `timing:` in
  `config.yaml`.
- Device types: every device is sorted into a type (switches, storage,
  cameras, recorders, UPS, printers, websites, automation and more) using
  where it came from and a list of common makers and models. Settings →
  Device types shows the ones Box Beacon wasn't sure about with its best
  guess, lets you choose the type of any device, and lets you add your own
  rules such as "Name contains cam → Cameras". Device types are in the
  settings backup.
- Search across every device by name, type, address or problem.

### Changed
- A lighter look. The tabs are now two rows: Overview and five areas
  (Network, Hardware, Internet, Software, Other) along the top, and the types
  in the open area in a smaller row below. On a phone the top tabs show their
  pictures only.
- The dashboard now fits a 1366 × 768 laptop screen without scrolling.
- The problems button at the top now says how many are down, and opens the
  Overview showing only the worst kind.

## [0.6.0] - 2026-12-14

### Added
- Home Assistant in Settings now has "What counts as a problem": amber and
  red limits for unavailable entities and for errors in its log, whether
  pending updates show as a warning, and a list of entities to ignore
  (patterns such as `sensor.*_battery`).
- The Home Assistant tile says which types of entity are unavailable,
  biggest first, for example "420 unavailable: 180 sensor, 120 switch,
  60 light".
- Settings warns when a NAS added there has the same name as one in
  config.yaml, which means the config.yaml one (and its login) is used.
- The top right shows who is signed in: the email address when signed in
  through Cloudflare (marked ☁), or the Box Beacon username.

### Changed
- Clearer Home Assistant token instructions: the token is at the bottom of
  your profile page on most versions, or on the Security tab on some. The
  instructions link straight to your Home Assistant's profile page, and say
  the port can be left out.
- When one connection can't be reached (a Home Assistant, a NAS), it shows
  as one red card saying why, instead of a grey card and a red card.
- Devices are listed by name everywhere, with numbers counted properly
  (NAS1, NAS2 … NAS10), instead of problems first. A device's volumes and
  disks are listed in name order too; its checks still show problems first.

## [0.5.0] - 2026-12-13

### Added
- UniFi and Home Assistant in Settings: enter the address and an API key
  (or a local username and password) for UniFi, and the address and a
  long-lived access token for Home Assistant, then Save. Watching starts
  straight away. Keys, passwords and tokens are never sent back to the
  browser. A connection already in config.yaml is shown, with Manage it
  here instead to copy it across; a Settings connection replaces the
  config.yaml one, so nothing is watched twice.
- Save and Clear under every part of Settings. Clear forgets what was saved
  there, password, key or token included, so you can start over.
- Download settings backup: a Markdown file of every setting (addresses,
  ports, usernames, choices). Passwords, API keys and tokens are never in it.

### Changed
- Settings is laid out in two columns, each part on its own colour:
  UniFi, Home Assistant and QNAP use the colours of their tabs.

## [0.4.1] - 2026-12-13

### Fixed
- The updater now waits for Box Beacon to come back before reporting, and
  keeps trying for up to 2 minutes. Before, a report sent while Box Beacon
  was restarting was lost: Settings kept showing "Installing" and a pressed
  Update now was retried every 5 minutes.
- The updater refuses a release whose version inside does not match its
  name, before building anything, and says why. Such a release used to be
  installed, judged a failure and removed again.
- The updater's log lines now appear as they happen, each with its own time.

## [0.4.0] - 2026-12-13

### Added
- QNAP storage in Settings: enter one QNAP username and password and the IP
  address of each NAS, with + Add another NAS for more, then Save. Box
  Beacon starts watching them straight away, without a restart. Mistakes
  (a mistyped address, a missing password) are explained and nothing is
  saved until they are fixed. The password is never sent back to the
  browser.
- Update progress in Settings: while a new version installs, a progress bar
  shows the step (Downloading, Building, Restarting, Checking), how long it
  has been running and how long building usually takes on this machine.
  The window keeps going while Box Beacon restarts, and the dashboard
  reloads itself on the new version when the update finishes.

### Fixed
- A QNAP that gives no usable answer now says to check the address and
  port, instead of showing a confusing internal error.

## [0.3.0] - 2026-12-13

### Added
- Single sign-on through Cloudflare Access: set `CF_ACCESS_TEAM_DOMAIN` and
  `CF_ACCESS_AUD` in `.env` and anyone Cloudflare Access lets in needs no
  Box Beacon password. Every visit's Cloudflare pass is checked (signature,
  application, team and expiry), so it cannot be faked. The local address
  still asks for the password, or can be turned off by leaving
  `UI_PASSWORD` empty. See README > Single sign-on.

## [0.2.0] - 2026-12-13

### Added
- Press a total on the Overview (Critical, Warning, OK or Unknown) to show
  only those devices and recent changes; press it again or Show all to
  clear it.
- The issues badge at the top right opens the Overview showing only the
  critical devices (or the warnings, if nothing is critical).
- Settings window, opened with the cog in the top right corner. Shows the
  running version and controls updates: install automatically (on by
  default), Check now and Update now.
- Automatic updates: run `sudo python3 updater/boxbeacon_update.py install`
  once and Box Beacon checks hourly for a newly published version, installs
  it, makes sure it starts, and goes back to the previous version if it does
  not. Hand-edited files are never overwritten: the update waits and
  Settings says which files are in the way.
- `BOXBEACON_PORT` in `.env` sets the dashboard's port, for machines where
  another app already uses 8080. No need to edit `docker-compose.yml`.
- Box Beacon logo: a lighthouse on a six-port network switch. Shown in the
  dashboard header and the browser tab; SVG and PNG files in `assets/`.

### Changed
- The example settings now name the dashboard "Box Beacon".
- New dashboard look: each device type has a folder-shaped tab in its own
  dark colour, and the open tab joins a panel of the same colour. The tab row
  lines up exactly with the panel, and scrolls sideways on phones. The page
  around it fades from charcoal to dark purple. The dashboard is now always
  dark.
- Tab badges now show how many devices have problems (for example ✕ 2)
  instead of the total, which they still show when everything is fine.
- The detail window takes the colour of the device's type, and closes when
  you move to another tab.
- Left and right arrow keys move between tabs.
- New README: what Box Beacon watches, what you need, a step-by-step install,
  how to connect each kind of device, remote access, settings and updating.
- Renamed the project from LabPulse to Box Beacon. Settings are now
  `BOXBEACON_*`, agent files are `boxbeacon_agent.py` and
  `boxbeacon-agent.ps1`, and the Windows agent installs to
  `C:\ProgramData\BoxBeacon`.
- Licence is now the PolyForm Strict License 1.0.0: free to use for
  noncommercial purposes; no copying, sharing, changing or commercial use
  without a separate licence (was MIT). Copyright: Demi War Gods Software.
- Docker images are now published only for tagged releases.

### Fixed
- The Close button in a device's detail window now closes it. Clicking
  anywhere inside the window used to reopen it straight away.

### Security
- Login is now compulsory. Until `UI_USERNAME` and a `UI_PASSWORD` of at
  least 12 characters are set, the dashboard shows a setup page instead of
  opening. Only agent reports, the health check and the logo work without
  logging in.

## [0.1.0] - 2026-12-11

First working build. Not published.

### Added
- Web dashboard with an Overview heat map (green, amber, red, grey) and a tab
  per device type: Network, Raspberry Pi, QNAP, Home Assistant, Windows,
  Linux and Services.
- Device detail pop-up with checks, usage bars and device information.
- Recent changes list that records every colour change.
- UniFi collector, using an API key or a local account: gateways, switches,
  access points, firmware updates, client counts, WAN and internet health.
- Home Assistant collector: log errors from the last hour, unavailable
  entities and pending updates.
- QNAP collector: system health, CPU, memory, temperatures, volumes, disk
  SMART status, fans and firmware updates.
- Ping, TCP port and web checks for any other device or service.
- Python agent for Raspberry Pi and Linux: CPU, memory, temperature, disks,
  under-voltage and throttling, reboot required, failed services, and
  unhealthy Docker containers. Runs in Docker or as a systemd service.
- PowerShell agent for Windows: CPU, memory, disks, pending reboot, stopped
  services, event log errors and Microsoft Defender status. Installs as a
  scheduled task.
- Docker and Docker Compose setup for the Raspberry Pi, with an optional
  Cloudflare Tunnel service for remote viewing.
- Optional username and password for the dashboard.
- GitHub Actions workflow that builds the Docker image for arm64 and amd64.
