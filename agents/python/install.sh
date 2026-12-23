#!/usr/bin/env bash
# Installs the Box Beacon agent as a systemd service on a Raspberry Pi / Debian / Ubuntu box.
#
#   sudo ./install.sh http://192.168.1.50:8080 YOUR_AGENT_TOKEN ["Friendly name"]
#
# After this the agent keeps itself up to date. Running it again does no harm. Remove with:
#   sudo systemctl disable --now boxbeacon-agent && sudo rm -rf /opt/boxbeacon-agent /etc/boxbeacon-agent.env /etc/systemd/system/boxbeacon-agent.service
set -euo pipefail

URL="${1:?usage: install.sh <server-url> <token> [name]}"
TOKEN="${2:?usage: install.sh <server-url> <token> [name]}"
NAME="${3:-$(hostname -s)}"
HERE="$(cd "$(dirname "$0")" && pwd)"

[ "$(id -u)" -eq 0 ] || { echo "Please run with sudo"; exit 1; }

apt-get update -qq && apt-get install -y -qq python3-venv ca-certificates >/dev/null
id boxbeacon >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin boxbeacon
getent group video >/dev/null && usermod -aG video boxbeacon   # lets vcgencmd work on Pis

mkdir -p /opt/boxbeacon-agent
cp "$HERE/boxbeacon_agent.py" /opt/boxbeacon-agent/
python3 -m venv /opt/boxbeacon-agent/venv
/opt/boxbeacon-agent/venv/bin/pip install -q -r "$HERE/requirements.txt"

install -m 600 /dev/null /etc/boxbeacon-agent.env   # private before the token goes in
cat > /etc/boxbeacon-agent.env <<EOF
BOXBEACON_URL=$URL
BOXBEACON_TOKEN=$TOKEN
BOXBEACON_NAME=$NAME
EOF

cp "$HERE/boxbeacon-agent.service" /etc/systemd/system/boxbeacon-agent.service
if ! getent group docker >/dev/null; then
  sed -i '/^SupplementaryGroups=docker/d' /etc/systemd/system/boxbeacon-agent.service
fi

systemctl daemon-reload
systemctl enable boxbeacon-agent
systemctl restart boxbeacon-agent
sleep 3
systemctl --no-pager --lines=5 status boxbeacon-agent || true
echo "Done. It should appear on the dashboard within a minute."
