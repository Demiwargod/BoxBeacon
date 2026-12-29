# Box Beacon - runs on Raspberry Pi (arm64) and normal PCs (amd64).
FROM python:3.12-slim

# So the updater can tell old versions of Box Beacon from anything else on the machine, and clear them away.
LABEL com.demiwargods.boxbeacon=""

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BOXBEACON_CONFIG=/config/config.yaml \
    BOXBEACON_DATA_DIR=/data

# iputils-ping for the ping checks
RUN apt-get update \
 && apt-get install -y --no-install-recommends iputils-ping \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/boxbeacon
# Each version of Box Beacon fetches its packages afresh, so their security fixes come with it. Docker only does
# a step again when something it copies has changed, so it's shown the version number first.
COPY app/__init__.py /tmp/version
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY agents ./agents
COPY config/config.example.yaml /opt/boxbeacon/config.example.yaml

# The web server runs as a normal user, not root.
RUN useradd --system --uid 1000 --home /opt/boxbeacon boxbeacon \
 && mkdir -p /data /config && chown boxbeacon /data
USER boxbeacon

EXPOSE 8080 8443 8082 8444 8445
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4).status == 200 else 1)"

# No page uses web sockets, so none can be opened. Only the Home Assistant reader does, and that calls out.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--ws", "none", "--proxy-headers", "--forwarded-allow-ips", "*"]
