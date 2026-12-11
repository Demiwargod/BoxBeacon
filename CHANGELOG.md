# Changelog

Every change to the Box Beacon product is recorded here, newest first.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and version numbers follow [Semantic Versioning](https://semver.org/):
MAJOR.MINOR.PATCH, where MAJOR breaks something for users, MINOR adds
features, and PATCH fixes bugs.

## [Unreleased]

### Added
- Box Beacon logo: a lighthouse on a six-port network switch. Shown in the
  dashboard header and the browser tab; SVG and PNG files in `assets/`.

### Changed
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
