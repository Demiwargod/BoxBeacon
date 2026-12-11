# Learn the Box Beacon code

This is the map of the project: every file, what it does, and the Python idea
it is a good example of. Read it top to bottom once, then use it as an index.
The numbered lessons are in [lessons.md](lessons.md).

## How the pieces fit

```
 Agents (Pi, Linux, Windows)  ──push every minute──►  ┐
                                                      │   app/main.py  ──►  app/store.py  ──►  dashboard
 Collectors (UniFi, HA, QNAP, ping)  ◄──pull──────────┘   (web server)     (memory + SQLite)    (app/static)
```

1. **Agents** run on each machine and *send* a report to the server.
2. **Collectors** run inside the server and *fetch* data from things that
   cannot run an agent: the UniFi controller, Home Assistant, a QNAP.
3. Both become **Devices** (`app/models.py`), each with a list of **Checks**
   coloured green, amber, red or grey.
4. The **store** keeps the latest state and logs every colour change.
5. The **dashboard** asks the server for the state every few seconds and
   draws the heat map.

## The server – `app/`

| File | What it does | Python idea to look for |
| --- | --- | --- |
| `__init__.py` | Holds the version number. Its presence makes `app` a *package* you can import from. | packages |
| `main.py` | The web server: login check, the API the dashboard calls, the endpoint agents post to, and the loops that run collectors. | `async`/`await`, decorators (`@app.get`) |
| `config.py` | Reads `config.yaml`, fills in defaults, and swaps `${NAME}` for values from `.env`. | dictionaries, recursion, regular expressions |
| `models.py` | The shared shapes: `Status`, `Check`, `Gauge`, `Device`. Everything else builds these. | `dataclass`, `IntEnum`, `@property` |
| `thresholds.py` | Turns a number into green, amber or red, and formats uptime and sizes for people. | small pure functions, tuples |
| `agents.py` | Turns an agent's report into a `Device`, applying your thresholds. | input validation, `dict.get` |
| `store.py` | Keeps current devices in memory; saves colour changes and agent reports to SQLite. | classes, `sqlite3`, SQL |
| `collectors/base.py` | The parent class every collector inherits from. | inheritance |
| `collectors/__init__.py` | Reads the config and builds the list of collectors to run. | a registry dictionary |
| `collectors/unifi.py` | Talks to the UniFi Network API (API key or local login). | `httpx` web requests, `asyncio.gather` |
| `collectors/homeassistant.py` | Reads Home Assistant: errors in the log, unavailable entities, updates. | `Counter`, dates and time zones |
| `collectors/qnap.py` | Reads a QNAP NAS through its web API. | running blocking code in a thread |
| `collectors/ping.py` | Ping, TCP port and web checks for anything else. | subprocesses, timeouts |

## The dashboard – `app/static/`

Browsers only run HTML, CSS and JavaScript, so this is the one part that is not
Python (rule 4).

| File | What it does |
| --- | --- |
| `index.html` | The page skeleton: header, tabs, the area the content is drawn into. |
| `style.css` | All colours, spacing and layout, dark and light mode, phone sizes. |
| `app.js` | Fetches `/api/state`, draws the heat map, tabs and device cards, refreshes every few seconds. |
| `logo.svg` | The Box Beacon logo used in the header and browser tab. |

## The agents – `agents/`

| File | What it does | Language |
| --- | --- | --- |
| `python/boxbeacon_agent.py` | Collects CPU, memory, temperature, disks, Pi power warnings and Docker health, then posts them every minute. | Python |
| `python/install.sh` | Installs the Python agent as a background service on a Pi. | shell (installer exception) |
| `python/boxbeacon-agent.service` | Tells Linux how to run the agent at start-up. | systemd config |
| `windows/boxbeacon-agent.ps1` | The Windows agent: CPU, memory, disks, reboot pending, services, event log, Defender. | PowerShell (exception: built into Windows) |
| `windows/install-task.ps1` | Sets the Windows agent to run every minute. | PowerShell |

## Tests – `tests/`

| File | What it checks |
| --- | --- |
| `conftest.py` | Shared setup: test passwords, a throw-away data folder, a fake browser. |
| `test_thresholds.py` | Green, amber and red boundaries; uptime and size formatting. |
| `test_agents.py` | Agent reports become the right colour; silent agents turn red. |
| `test_api.py` | Login is enforced; agents can report; devices can be forgotten. |

## Running it

| File | What it does |
| --- | --- |
| `Dockerfile` | The recipe for the Box Beacon container image. |
| `docker-compose.yml` | Starts the server, the Pi's own agent and, optionally, Cloudflare Tunnel. |
| `config/config.example.yaml` | Example settings: what to monitor and the thresholds. |
| `.env.example` | Example secrets file: passwords and tokens. |
