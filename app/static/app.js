/*
  Box Beacon dashboard - what makes the page work.

  What it does: asks the server for the latest state every few seconds and
  redraws the open tab. Builds the folder tabs (one per device type, each in
  its own colour), the Overview heat map, the device cards and the detail
  window. Plain JavaScript, no build step.
  What uses it: app/static/index.html.
  What it needs: the server's /api/state and /api/events (behind the login),
  and the colours in style.css for each device type.
*/
"use strict";

const ICON = { ok: "✓", warn: "!", crit: "✕", unknown: "?" };
const WORD = { ok: "OK", warn: "Warning", crit: "Critical", unknown: "Unknown" };
const HELP = {
  network: "Add a <code>unifi:</code> block to config.yaml, or <code>ping:</code> targets with <code>category: network</code>.",
  pi: "Run the Python agent on each Pi (Docker or <code>agents/python/install.sh</code>).",
  qnap: "Add a <code>qnap:</code> block per NAS to config.yaml.",
  homeassistant: "Add a <code>homeassistant:</code> block with a long-lived token to config.yaml.",
  windows: "Add each PC in <strong>Settings → Windows agents</strong>: it gets its own certificate and reports encrypted. (The older <code>agents/windows/install-task.ps1</code> still works too.)",
  linux: "Run the Python agent on the machine.",
  service: "Add <code>ping:</code> targets (host, host + port, or url) to config.yaml.",
};

let state = null;
let events = [];
let onlyProblems = false;
// When set ("crit", "warn", "ok" or "unknown"), the Overview shows only devices
// and recent changes with that status. Clicking a total box sets it.
let statusFilter = null;
// The version this page was loaded from; if the server's changes, an update has finished.
let pageVersion = null;
let timer = null;

// The first tab sits on top of the second, the second on top of the third,
// and so on, so each tab's sloped edge tucks over the next one.
const TAB_LAYER_TOP = 20;

/** Make text safe to put on the page: everything that came from a device goes through this. */
const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/** Turn a time (seconds since 1970) into "5m ago" style text. */
function ago(ts) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

/** Show a time as "21:40" if it was today, otherwise as "11 Dec". */
function clock(ts) {
  const d = new Date(ts * 1000);
  const today = new Date().toDateString() === d.toDateString();
  return today
    ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString([], { day: "numeric", month: "short" });
}

/** A coloured status label with its icon and word, e.g. "✕ Critical". */
const pill = (status, text) =>
  `<span class="pill ${esc(status)}">${ICON[status] || "?"} ${esc(text ?? WORD[status])}</span>`;
/** A small coloured square holding a status icon. */
const dot = (status) => `<span class="dot ${esc(status)}" aria-hidden="true">${ICON[status] || "?"}</span>`;

/** Which tab is open, read from the address (#network); Overview if unknown. */
function currentTab() {
  const tab = location.hash.replace("#", "");
  return tab && (tab === "overview" || state?.categories.some((c) => c.key === tab)) ? tab : "overview";
}

// ------------------------------------------------------------------ data
/** Fetch the latest state and recent changes, redraw, then wait and do it again. */
async function refresh() {
  clearTimeout(timer);
  try {
    const [s, e] = await Promise.all([fetch("/api/state"), fetch("/api/events?limit=25")]);
    if (!s.ok) throw new Error(`HTTP ${s.status}`);
    state = await s.json();
    // After an update, load the page again so the new version's look and features appear.
    pageVersion ??= state.version;
    if (state.version !== pageVersion) { location.reload(); return; }
    events = e.ok ? await e.json() : [];
    render();
    if (document.getElementById("settings").open) loadSettings();
  } catch (err) {
    document.getElementById("updated").textContent = `Can't reach server (${err.message})`;
  }
  timer = setTimeout(refresh, (state?.refresh_seconds || 15) * 1000);
}

// ------------------------------------------------------------------ chrome
/** Fill in the title, the overall issues pill, the update time and the version. */
function renderHeader() {
  document.title = state.title;
  document.getElementById("title").textContent = state.title;
  // Who is signed in, and how: their email through Cloudflare, or the Box Beacon username.
  const who = document.getElementById("signed-in");
  if (state.user) {
    who.textContent = state.user.name;
    who.title = state.user.via === "Cloudflare" ? "Signed in through Cloudflare" : "Signed in with the Box Beacon password";
    who.dataset.via = state.user.via;
  }
  const overall = document.getElementById("overall");
  overall.className = `pill pill-button ${state.overall}`;
  const worst = state.counts.crit ? "crit" : state.counts.warn ? "warn" : null;
  overall.title = worst ? `Show ${WORD[worst].toLowerCase()} devices on the Overview` : "Open the Overview";
  const problems = state.counts.crit + state.counts.warn;
  overall.textContent = `${ICON[state.overall]} ${
    state.overall === "ok" ? "All good" : problems ? `${problems} issue${problems > 1 ? "s" : ""}` : WORD[state.overall]
  }`;
  document.getElementById("updated").textContent = `Updated ${clock(state.generated)}`;
  document.getElementById("version").textContent = `v${state.version}`;
}

/**
 * The small badge on a tab. If any devices of that type have problems it shows
 * how many, with the worst one's colour and icon ("✕ 2"); otherwise it shows
 * how many devices there are.
 */
function tabBadge(t) {
  if (t.key === "overview") return `<span class="count">${t.count}</span>`;
  const devices = state.devices.filter((d) => d.category === t.key);
  const problems = devices.filter((d) => d.status === "warn" || d.status === "crit").length;
  const unknown = devices.filter((d) => d.status === "unknown").length;
  if (problems) {
    const words = `${problems} with problems`;
    return `<span class="count ${esc(t.status)}" title="${words}"><span aria-hidden="true">${ICON[t.status]}</span> ${problems}<span class="sr"> ${words}</span></span>`;
  }
  if (unknown) {
    return `<span class="count unknown" title="${unknown} unknown"><span aria-hidden="true">?</span> ${unknown}<span class="sr"> unknown</span></span>`;
  }
  return `<span class="count">${t.count}</span>`;
}

/** Draw the folder tabs: one per device type, each in its own colour. */
function renderTabs(active) {
  const tabs = [{ key: "overview", label: "Overview", count: state.devices.length, status: null }, ...state.categories];
  document.getElementById("tabs").innerHTML = tabs
    .map((t, i) => {
      const open = t.key === active;
      return `<button class="tab ${t.count ? "" : "empty"}" role="tab" id="tab-${esc(t.key)}"
                aria-selected="${open}" aria-controls="main" tabindex="${open ? 0 : -1}"
                style="z-index:${TAB_LAYER_TOP - i}" data-tab="${esc(t.key)}">${esc(t.label)} ${tabBadge(t)}</button>`;
    })
    .join("");
}

// ------------------------------------------------------------------ overview
/** Build the Overview: the four totals, a heat map grouped by type, and recent changes. */
function renderOverview() {
  const c = state.counts;
  // The four totals are buttons: press one to show only that status, press it again to show all.
  const stats = ["crit", "warn", "ok", "unknown"]
    .map(
      (s) => `<button type="button" class="stat ${statusFilter === s ? "chosen" : ""}" data-filter="${s}"
                aria-pressed="${statusFilter === s}" title="${statusFilter === s ? "Show all devices" : `Show only ${WORD[s].toLowerCase()}`}">
                <span class="num">${c[s]}</span><span class="lbl">${dot(s)} ${WORD[s]}</span></button>`
    )
    .join("");
  const shown = (d) => !statusFilter || d.status === statusFilter;

  const groups = state.categories
    .filter((cat) => state.devices.some((d) => d.category === cat.key && shown(d)))
    .map((cat) => {
      const members = state.devices.filter((d) => d.category === cat.key && shown(d));
      const tiles = members
        .map(
          (d) => `<button class="tile ${esc(d.status)}" data-device="${esc(d.id)}"
                    title="${esc(d.name)} - ${WORD[d.status]}: ${esc(d.summary)}">
                    <span class="t-name"><span aria-hidden="true">${ICON[d.status]}</span><span>${esc(d.name)}</span></span>
                    <span class="t-sum"><span class="sr">${WORD[d.status]}: </span>${esc(d.summary)}</span>
                  </button>`
        )
        .join("");
      const count = statusFilter ? `${members.length} of ${cat.count}` : cat.count;
      return `<h2><span class="chip" data-panel="${esc(cat.key)}" aria-hidden="true"></span>
              <a href="#${esc(cat.key)}">${esc(cat.label)}</a> <span class="muted">${count}</span></h2>
              <div class="heatmap">${tiles}</div>`;
    })
    .join("");

  const legend = `<div class="legend">${["ok", "warn", "crit", "unknown"]
    .map((s) => `<span>${dot(s)} ${WORD[s]}</span>`)
    .join("")}</div>`;

  const filterBar = statusFilter
    ? `<div class="filter-bar" role="status">Showing only ${pill(statusFilter)} devices and changes
         <button type="button" class="btn" data-filter="all">Show all</button></div>`
    : "";

  const shownEvents = events.filter((e) => !statusFilter || e.new_status === statusFilter);
  const eventRows = shownEvents.length
    ? shownEvents
        .map(
          (e) => `<div class="event"><span class="when">${clock(e.ts)}</span>
                  <span class="what"><strong>${esc(e.device_name)}</strong>
                  ${e.old_status === "new" ? "" : pill(e.old_status) + " →"} ${pill(e.new_status)}
                  <span class="muted">${esc(e.summary)}</span></span></div>`
        )
        .join("")
    : `<div class="event"><span></span><span class="muted">${statusFilter ? `No recent changes to ${WORD[statusFilter].toLowerCase()}.` : "No changes yet."}</span></div>`;

  let body;
  if (!state.devices.length) {
    body = `<div class="empty-state">Nothing is being monitored yet.<br>Edit <code>config/config.yaml</code> and start an agent - see the README.</div>`;
  } else if (!groups) {
    body = `<div class="empty-state">${dot(statusFilter)} No devices are ${WORD[statusFilter].toLowerCase()} right now.</div>`;
  } else {
    body = `${groups}${legend}`;
  }

  return `<section class="stats" aria-label="Totals - press one to show only that status">${stats}</section>
          ${filterBar}${body}
          <h2>Recent changes</h2><div class="events">${eventRows}</div>`;
}

// ------------------------------------------------------------------ device card
/** Build one device's card: gauges, checks, extra information and notes. */
function card(d, { inDialog = false } = {}) {
  const gauges = d.gauges.length
    ? `<div class="gauges">${d.gauges
        .map((g) => {
          const pct = Math.max(0, Math.min(100, (g.value / g.max) * 100));
          return `<div class="gauge"><span class="g-label" title="${esc(g.label)}">${esc(g.label)}</span>
                  <span class="bar" role="img" aria-label="${esc(g.label)} ${g.value}${esc(g.unit)}, ${WORD[g.status]}">
                  <i class="${esc(g.status)}" style="width:${pct}%"></i></span>
                  <span class="g-val">${g.value}${esc(g.unit.trim() === "%" ? "%" : g.unit)}</span></div>`;
        })
        .join("")}</div>`
    : "";

  const checks = `<ul class="checks">${d.checks
    .map((c) => `<li>${dot(c.status)}<span class="c-name">${esc(c.name)}</span><span class="c-detail">${esc(c.detail)}</span></li>`)
    .join("")}</ul>`;

  const infoRows = Object.entries(d.info || {});
  const info = infoRows.length
    ? `<dl class="info">${infoRows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>`
    : "";

  const notes = d.notes?.length
    ? `<details class="notes" ${inDialog ? "open" : ""}><summary>Details (${d.notes.length})</summary>
       <ul>${d.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul></details>`
    : "";

  const cat = state.categories.find((c) => c.key === d.category);
  return `<article class="card">
    <div class="card-head">
      <div><h3 ${inDialog ? 'id="detail-title"' : ""}>${esc(d.name)}</h3>
        <div class="sub">${esc(cat?.label || d.category)} · ${esc(d.source.split(":")[0])}</div></div>
      ${pill(d.status)}
      ${inDialog ? `<button class="btn close" data-close>Close</button>` : ""}
    </div>
    ${gauges}${checks}${info}${notes}
    <div class="card-foot"><span>Seen ${ago(d.last_seen)}</span>
      ${d.removable ? `<button class="btn" data-forget="${esc(d.id)}">Forget</button>` : ""}</div>
  </article>`;
}

/** Build one device type's tab: a heading, the "Only show problems" switch and a card per device. */
function renderCategory(key) {
  const cat = state.categories.find((c) => c.key === key);
  let devices = state.devices.filter((d) => d.category === key);
  const total = devices.length;
  if (onlyProblems) devices = devices.filter((d) => d.status === "warn" || d.status === "crit");

  const toolbar = `<div class="toolbar"><h2>${esc(cat.label)}</h2>
    <label class="toggle"><input type="checkbox" id="only-problems" ${onlyProblems ? "checked" : ""}> Only show problems</label></div>`;

  if (!total) return `${toolbar}<div class="empty-state">Nothing here yet. ${HELP[key] || ""}</div>`;
  if (!devices.length) return `${toolbar}<div class="empty-state">${dot("ok")} No problems in ${esc(cat.label)}.</div>`;
  return `${toolbar}<div class="cards">${devices.map((d) => card(d)).join("")}</div>`;
}

// ------------------------------------------------------------------ render + events
/** Redraw everything for the open tab. The panel takes that tab's colour. */
function render() {
  if (!state) return;
  const tab = currentTab();
  renderHeader();
  renderTabs(tab);
  const main = document.getElementById("main");
  main.dataset.panel = tab;
  main.setAttribute("aria-labelledby", `tab-${tab}`);
  main.innerHTML = tab === "overview" ? renderOverview() : renderCategory(tab);

  const dlg = document.getElementById("detail");
  if (dlg.open && dlg.dataset.showing) openDetail(dlg.dataset.showing, true);
}

/** Open (or refresh) the detail window for one device, in its type's colour. */
function openDetail(id, refreshOnly = false) {
  const d = state.devices.find((x) => x.id === id);
  const dlg = document.getElementById("detail");
  if (!d) { if (dlg.open) dlg.close(); return; }
  const scroll = dlg.scrollTop;
  // Remember which device is shown. Not called data-device, so a click inside
  // the window is never mistaken for a click on a heat map tile.
  dlg.dataset.showing = id;
  dlg.dataset.panel = d.category;
  document.getElementById("detail-body").innerHTML = card(d, { inDialog: true });
  if (!refreshOnly) dlg.showModal();
  dlg.scrollTop = scroll;
}

// ------------------------------------------------------------------ settings window
// What each updater state looks like: status colour and the word shown with it.
const UPDATE_STATE = {
  up_to_date: ["ok", "Up to date"],
  updated: ["ok", "Updated"],
  update_available: ["warn", "Update available"],
  updating: ["warn", "Installing"],
  blocked: ["warn", "Can't update"],
  error: ["warn", "Check failed"],
  failed: ["crit", "Update failed"],
};

// The last settings we saw, kept so an update's progress stays on screen while
// Box Beacon restarts, and a timer that refreshes the window during an update.
let lastSettings = null;
let settingsTimer = null;

// How much of the whole bar each step of an update fills. Building takes longest.
const STEP_SHARE = { 1: 0.05, 2: 0.75, 3: 0.1, 4: 0.1 };

/** "95" seconds -> "1 min 35 s". */
function duration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}

/**
 * How far through an update we are, from 0 to 1. Finished steps count in
 * full. The step in progress fills by time: building against how long the
 * last build took on this machine, other steps against about a minute.
 * It never reaches the end until the updater says it is done.
 */
function updateFraction(report, now) {
  const step = report.step || 1;
  let done = 0;
  for (let i = 1; i < step; i++) done += STEP_SHARE[i] || 0;
  const expected = step === 2 ? report.build_estimate || 480 : 60;
  const inStep = Math.min((now - (report.step_started_at || now)) / expected, 0.95);
  return Math.min(done + (STEP_SHARE[step] || 0) * inStep, 0.98);
}

/** The progress bar and words shown while an update is being installed. */
function progressBlock(report, restarting) {
  const now = Date.now() / 1000;
  const percent = Math.round(updateFraction(report, now) * 100);
  const steps = report.steps || 4;
  const estimate = report.build_estimate ? ` · building usually takes about ${Math.round(report.build_estimate / 60)} min here` : "";
  return `<div class="update-progress">
      <div class="line"><strong>Step ${report.step || 1} of ${steps}: ${esc(report.step_name || "Starting")}</strong><span class="muted">${percent}%</span></div>
      <div class="bar big" role="progressbar" aria-label="Update progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${percent}"><i class="ok" style="width:${percent}%"></i></div>
      <p class="note">${esc(restarting ? "Box Beacon is restarting with the new version. This window carries on by itself in a moment." : report.message || "")}</p>
      <p class="note">Running for ${duration(now - (report.started_at || now))}${estimate}. You can close this window; the update carries on.</p>
    </div>`;
}

/** Ask the server for the settings and redraw the Settings window. */
async function loadSettings() {
  clearTimeout(settingsTimer);
  try {
    const reply = await fetch("/api/settings");
    if (!reply.ok) throw new Error(`HTTP ${reply.status}`);
    lastSettings = await reply.json();
    renderSettings(lastSettings);
  } catch (err) {
    if (lastSettings?.updater?.state === "updating") {
      // Expected for a few seconds near the end of an update: keep showing progress and try again.
      renderSettings(lastSettings, true);
      settingsTimer = setTimeout(loadSettings, 3000);
      return;
    }
    document.getElementById("settings-body").innerHTML =
      `<div class="settings-body"><p>Couldn't load settings (${esc(err.message)}). Close this window and try again.</p>
       <button class="btn close" data-close>Close</button></div>`;
  }
}

/** Draw the Settings window: the running version, automatic updates, and the updater's last report. */
function renderSettings(s, restarting = false) {
  const report = s.updater || {};
  const busy = report.state === "updating" && s.updater_running; // no buttons while an update is installing
  let status;
  if (report.state === "updating" && s.updater_running) {
    status = `<div class="line">${pill("warn", "Installing")}${report.latest ? ` <span>New version: <strong>${esc(report.latest)}</strong></span>` : ""}</div>
      ${progressBlock(report, restarting)}`;
    // Keep the bar moving while the window is open.
    settingsTimer = setTimeout(() => document.getElementById("settings").open && loadSettings(), 3000);
  } else if (!s.updater_running) {
    status = `<div class="line">${pill("unknown", "Updater not set up")}</div>
      <p class="note">To keep Box Beacon up to date by itself, run this once on the machine it runs on, in the Box Beacon folder:<br>
      <code>sudo python3 updater/boxbeacon_update.py install</code></p>`;
  } else {
    const [colour, word] = UPDATE_STATE[report.state] || ["unknown", "Waiting"];
    const checked = report.checked_at ? `Last checked ${ago(report.checked_at)}.` : "Not checked yet.";
    status = `<div class="line">${pill(colour, word)}${report.latest ? ` <span>Newest published: <strong>${esc(report.latest)}</strong></span>` : ""}</div>
      ${report.message ? `<p class="note">${esc(report.message)}</p>` : ""}
      <p class="note">${checked} Checks every hour.</p>`;
  }
  const waiting = s.check_requested || s.update_requested
    ? `<p class="note">Asked the updater – it picks this up within 5 minutes.</p>` : "";
  const updates = `
        <h3 id="updates-title">Updates</h3>
        <div class="line">Running <strong>Box Beacon v${esc(s.version)}</strong></div>
        ${status}
        <label class="toggle"><input type="checkbox" id="auto-update" ${s.auto_update ? "checked" : ""}>
          Install new versions automatically</label>
        <div class="buttons">
          <button class="btn" data-update-action="check" ${s.check_requested || busy ? "disabled" : ""}>Check now</button>
          <button class="btn primary" data-update-action="install" ${s.update_available && !s.update_requested && !busy ? "" : "disabled"}>Update now</button>
        </div>
        ${waiting}`;

  // The window refreshes every few seconds. Only the Updates part is redrawn,
  // so anything being typed into the QNAP form is never wiped.
  const existing = document.getElementById("settings-updates");
  if (existing) { existing.innerHTML = updates; return; }
  document.getElementById("settings-body").innerHTML = `
    <div class="settings-body">
      <div class="settings-head">
        <h2 id="settings-title">Settings</h2>
        <button class="btn close" data-close>Close</button>
      </div>
      <div class="settings-grid">
        <div class="settings-col">
          <section id="settings-updates" class="tint-updates" aria-labelledby="updates-title">${updates}</section>
          <section id="settings-unifi" data-panel="network" aria-labelledby="unifi-title">${unifiForm(s.unifi)}</section>
        </div>
        <div class="settings-col">
          <section id="settings-homeassistant" data-panel="homeassistant" aria-labelledby="homeassistant-title">${haForm(s.homeassistant)}</section>
          <section id="settings-qnap" data-panel="qnap" aria-labelledby="qnap-title">${qnapForm(s.qnap)}</section>
        </div>
      </div>
      <section id="settings-agents" data-panel="windows" aria-labelledby="agents-title">
        <h3 id="agents-title">Windows agents</h3><p class="note">Loading…</p>
      </section>
      <section class="tint-about backup" aria-labelledby="about-title">
        <div>
          <h3 id="about-title">Backup</h3>
          <p class="note">Download all these settings as a file to keep somewhere safe: addresses, ports, usernames and choices.
            Passwords, API keys and tokens are <strong>never</strong> included, so the file is safe to email or print.</p>
          <p class="note">Box Beacon v${esc(s.version)} by Demi War Gods Software.</p>
        </div>
        <a class="btn primary" href="/api/settings/backup" download>Download settings backup</a>
      </section>
    </div>`;
  loadAgents();
}

// ------------------------------------------------------------------ UniFi and Home Assistant in Settings
/** A password-style box for a key or token: never filled in, it only says whether one is saved. */
function secretBox(label, name, saved, hint = "") {
  return `<label>${label} <input type="password" name="${name}" autocomplete="new-password" spellcheck="false"
            placeholder="${saved ? "Saved – leave empty to keep it" : esc(hint)}"></label>`;
}

/**
 * What config.yaml has for this kind of connection, shown when Settings has none.
 * Offers to copy it into Settings; keys and passwords are copied on the server, never via the browser.
 */
function fromConfigNote(kind, data) {
  if (data.configured || !data.from_config.length) return "";
  const c = data.from_config[0];
  return `<div class="from-config">
      <p class="note">Set up in <code>config.yaml</code> now: <strong>${esc(c.url)}</strong> (signs in with ${esc(c.sign_in)}).</p>
      <button type="button" class="btn" data-adopt="${kind}">Manage it here instead</button>
    </div>`;
}

/** Buttons under a connection form: Save, and Clear to forget everything saved and start over. */
function connectionButtons(kind, data, label) {
  return `<div class="buttons">
      <button type="submit" class="btn primary">Save</button>
      <button type="button" class="btn" data-clear="${kind}" title="Forget the ${label} settings and start over">Clear</button>
    </div>
    <p class="note result" role="status" data-result="${kind}"></p>`;
}

/** The UniFi form: the controller's address, then an API key or a username and password. */
function unifiForm(u) {
  const byPassword = !u.api_key_saved && !!u.username;
  return `<h3 id="unifi-title">UniFi network ${u.configured ? pill("ok", "Set up") : ""}</h3>
    ${fromConfigNote("unifi", u)}
    <form class="form" data-connection="unifi" autocomplete="off">
      <label>Address of your UniFi console or server
        <input type="text" name="url" inputmode="url" autocapitalize="off" spellcheck="false"
               placeholder="https://192.168.10.5:11443" value="${esc(u.url)}"></label>
      <fieldset class="choice">
        <legend>Sign in with</legend>
        <label class="toggle"><input type="radio" name="method" value="key" ${byPassword ? "" : "checked"}> API key (recommended)</label>
        <label class="toggle"><input type="radio" name="method" value="password" ${byPassword ? "checked" : ""}> Username and password</label>
      </fieldset>
      <div class="by-key" ${byPassword ? "hidden" : ""}>
        ${secretBox("API key", "api_key", u.api_key_saved, "Paste the key from UniFi")}
        <p class="note">In UniFi: <strong>Settings → Integrations</strong> (on some versions <strong>Control Plane → Integrations</strong>) → <strong>Create API Key</strong>. It's shown once, so copy it straight away.</p>
      </div>
      <div class="by-password" ${byPassword ? "" : "hidden"}>
        <label>Username <input type="text" name="username" autocapitalize="off" spellcheck="false" value="${esc(u.username)}"></label>
        ${secretBox("Password", "password", u.password_saved)}
        <p class="note">Use a <strong>local</strong> UniFi account set to <strong>View Only</strong>, not your Ubiquiti cloud login. This also adds an Internet tile with your connection's health.</p>
      </div>
      <label>Site <input type="text" name="site" autocapitalize="off" spellcheck="false" value="${esc(u.site || "default")}"></label>
      ${connectionButtons("unifi", u, "UniFi")}
    </form>`;
}

/** A pair of boxes for "amber at" and "red at". */
function limitBoxes(name, label, limits) {
  return `<div class="limits" role="group" aria-label="${esc(label)}">
      <span>${esc(label)}</span>
      <label class="limit">${pill("warn", "Amber at")}<input type="number" name="${name}_amber" min="1" max="100000" inputmode="numeric" value="${limits[0]}"></label>
      <label class="limit">${pill("crit", "Red at")}<input type="number" name="${name}_red" min="1" max="100000" inputmode="numeric" value="${limits[1]}"></label>
    </div>`;
}

/** The Home Assistant form: address, token, and what counts as a problem. */
function haForm(h) {
  // A direct link to the profile page of this Home Assistant, once its address is known.
  const profile = h.url ? `<a href="${esc(h.url)}/profile" target="_blank" rel="noopener">open your profile page</a>` : "open your profile page";
  return `<h3 id="homeassistant-title">Home Assistant ${h.configured ? pill("ok", "Set up") : ""}</h3>
    ${fromConfigNote("homeassistant", h)}
    <form class="form" data-connection="homeassistant" autocomplete="off">
      <label>Address of Home Assistant
        <input type="text" name="url" inputmode="url" autocapitalize="off" spellcheck="false"
               placeholder="http://192.168.10.101:8123" value="${esc(h.url)}"></label>
      <p class="note">Leave out <code>:8123</code> if you open Home Assistant without a port number, e.g. <code>http://192.168.10.101</code>.</p>
      ${secretBox("Long-lived access token", "token", h.token_saved, "Paste the token from Home Assistant")}
      <p class="note">Signed in to Home Assistant as an <strong>administrator</strong>, ${profile} (click your name at the bottom of the sidebar). Scroll to the bottom to <strong>Long-lived access tokens</strong>; on some versions it's on the <strong>Security</strong> tab. Choose <strong>Create token</strong>, name it Box Beacon, and copy it straight away.</p>
      <fieldset class="problems">
        <legend>What counts as a problem</legend>
        ${limitBoxes("unavailable", "Unavailable entities", h.unavailable)}
        ${limitBoxes("errors", "Errors in its log (last hour)", h.errors)}
        <label class="toggle"><input type="checkbox" name="warn_on_updates" ${h.warn_on_updates ? "checked" : ""}> Show pending updates as a warning</label>
        <label>Ignore these entities <span class="muted">(one per line; * matches anything, e.g. <code>sensor.*_battery</code> or <code>media_player.*</code>)</span>
          <textarea name="ignore" rows="4" spellcheck="false" autocapitalize="off">${esc(h.ignore.join("\n"))}</textarea></label>
        <p class="note">Ignored entities are left out of the unavailable count. Good candidates: things that are often off, like phones, TVs and battery sensors.</p>
      </fieldset>
      ${connectionButtons("homeassistant", h, "Home Assistant")}
    </form>`;
}

/** Redraw one connection's section after a change, and say what happened. */
function showConnection(kind, data, message) {
  const forms = { unifi: unifiForm, homeassistant: haForm };
  document.getElementById(`settings-${kind}`).innerHTML = forms[kind](data[kind]);
  const result = document.querySelector(`[data-result="${kind}"]`);
  if (result && message) result.innerHTML = message;
}

/** Send a connection change to the server: save (PUT), remove (DELETE) or copy from config.yaml (POST). */
async function changeConnection(kind, method, url, body) {
  const result = document.querySelector(`[data-result="${kind}"]`);
  if (result) result.textContent = "Saving…";
  try {
    const reply = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
    });
    const answer = await reply.json().catch(() => ({}));
    if (!reply.ok) {
      if (result) result.innerHTML = `${pill("crit", "Not saved")} ${esc(answer.detail || `HTTP ${reply.status}`)}`;
      return;
    }
    lastSettings = answer;
    const tab = kind === "unifi" ? "Network" : "Home Assistant";
    const done = method === "DELETE"
      ? `${pill("ok", "Cleared")} Everything saved here, key included, has been forgotten.${
          answer[kind].from_config.length ? " The config.yaml settings are being used again." : ""}`
      : `${pill("ok", "Saved")} Watching it now. It appears on the ${tab} tab within a minute; a wrong address or key shows there as a red tile.`;
    showConnection(kind, answer, done);
    refresh();
  } catch (err) {
    if (result) result.innerHTML = `${pill("crit", "Not saved")} Couldn't reach Box Beacon (${esc(err.message)}). Try again.`;
  }
}

// ------------------------------------------------------------------ QNAP part of Settings
/** One row of the NAS list: an optional name, the address, and a button to remove the row. */
function qnapRow(device = {}) {
  return `<div class="nas-row">
      <input type="text" class="nas-name" placeholder="Name (optional)" aria-label="NAS name (optional)"
             maxlength="60" value="${esc(device.name || "")}">
      <input type="text" class="nas-address" placeholder="IP address, e.g. 192.168.10.20" aria-label="NAS IP address"
             inputmode="url" autocapitalize="off" spellcheck="false" value="${esc(device.address || "")}">
      <button type="button" class="btn icon" data-remove-nas aria-label="Remove this NAS" title="Remove">✕</button>
    </div>`;
}

/** The QNAP form: one login for all your NAS units, then a list of their addresses. */
function qnapForm(q) {
  const rows = (q.devices.length ? q.devices : [{}]).map(qnapRow).join("");
  const fromConfig = q.from_config.length
    ? `<p class="note">Also watching from <code>config.yaml</code>: ${q.from_config.map(esc).join(", ")}.</p>` : "";
  const clashes = q.clashes.length
    ? `<p class="note warn-note">${pill("warn", "Not used")} ${q.clashes.map(esc).join(", ")}: <code>config.yaml</code> has a NAS with the same name, and that one (with its own login) is used instead. Rename it here, or remove it from <code>config.yaml</code>.</p>` : "";
  return `<h3 id="qnap-title">QNAP storage</h3>
    <form id="qnap-form" class="form" autocomplete="off">
      <p class="note">Use a QNAP <strong>administrator</strong> account with 2-step verification turned off. The same login is used for every NAS below.</p>
      <label>Username <input type="text" name="username" autocapitalize="off" spellcheck="false" value="${esc(q.username)}"></label>
      <label>Password <input type="password" name="password" autocomplete="new-password"
             placeholder="${q.password_saved ? "Saved – leave empty to keep it" : ""}"></label>
      <fieldset>
        <legend>NAS addresses</legend>
        <div id="nas-rows">${rows}</div>
        <button type="button" class="btn" id="add-nas">+ Add another NAS</button>
        <p class="note">If your NAS web page uses another port, add it after a colon, e.g. <code>192.168.10.20:8080</code>.</p>
      </fieldset>
      ${fromConfig}${clashes}
      <div class="buttons">
        <button type="submit" class="btn primary">Save</button>
        <button type="button" class="btn" data-clear="qnap" title="Forget the QNAP settings and start over">Clear</button>
      </div>
      <p id="qnap-result" class="note" role="status"></p>
    </form>`;
}

/** Forget the QNAP login and all addresses, then show the empty form. */
async function clearQnaps() {
  const reply = await fetch("/api/settings/qnap", { method: "DELETE" });
  const body = await reply.json().catch(() => ({}));
  if (!reply.ok) {
    document.getElementById("qnap-result").innerHTML = `${pill("crit", "Not cleared")} ${esc(body.detail || `HTTP ${reply.status}`)}`;
    return;
  }
  lastSettings = body;
  document.getElementById("settings-qnap").innerHTML = qnapForm(body.qnap);
  document.getElementById("qnap-result").innerHTML = `${pill("ok", "Cleared")} The QNAP login and addresses have been forgotten.`;
  refresh();
}

/** Send the QNAP form to the server; show what happened, in words. */
async function saveQnaps(form) {
  const result = document.getElementById("qnap-result");
  const devices = [...form.querySelectorAll(".nas-row")].map((row) => ({
    name: row.querySelector(".nas-name").value,
    address: row.querySelector(".nas-address").value,
  }));
  const button = form.querySelector("[type=submit]");
  button.disabled = true;
  result.textContent = "Saving…";
  try {
    const reply = await fetch("/api/settings/qnap", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: form.username.value, password: form.password.value, devices }),
    });
    const body = await reply.json().catch(() => ({}));
    if (!reply.ok) {
      result.innerHTML = `${pill("crit", "Not saved")} ${esc(body.detail || `HTTP ${reply.status}`)}`;
      return;
    }
    lastSettings = body;
    document.getElementById("settings-qnap").innerHTML = qnapForm(body.qnap);
    const count = body.qnap.devices.length;
    document.getElementById("qnap-result").innerHTML = count
      ? `${pill("ok", "Saved")} Watching ${count} NAS. They appear on the QNAP tab within a minute; a wrong login shows there as a red tile.`
      : `${pill("ok", "Saved")} No NAS addresses, so none are being watched from here.`;
    refresh();
  } catch (err) {
    result.innerHTML = `${pill("crit", "Not saved")} Couldn't reach Box Beacon (${esc(err.message)}). Try again.`;
  } finally {
    button.disabled = false;
  }
}

// ------------------------------------------------------------------ Windows agents (encrypted) in Settings
let agents = null;        // the latest answer from /api/agents
let recoveryCode = null;  // shown once, straight after Set up; the server never sends it again
let addedPc = null;       // the PC just added: its one-time code and install line

/** Send a request about secure agents; throws with the server's own message if it says no. */
async function agentRequest(method, url, body) {
  const reply = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const answer = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(answer.detail || `HTTP ${reply.status}`);
  return answer;
}

/** Fetch the secure agents' state and draw that part of Settings. */
async function loadAgents() {
  try {
    agents = await agentRequest("GET", "/api/agents");
    drawAgents();
  } catch (err) {
    const section = document.getElementById("settings-agents");
    if (section) section.innerHTML = `<h3 id="agents-title">Windows agents</h3>
      <p class="note">${pill("crit", "Not loaded")} Couldn't load this part (${esc(err.message)}). Close Settings and open it again.</p>`;
  }
}

/** Do something to the secure agents, then redraw. `done` is the message to show when it worked. */
async function agentAction(method, url, body, done) {
  const result = document.querySelector('[data-result="agents"]');
  if (result) result.textContent = "Working…";
  try {
    const answer = await agentRequest(method, url, body);
    agents = answer;
    if (answer.recovery_code) recoveryCode = answer.recovery_code;
    addedPc = answer.added || null;
    drawAgents(done);
    refresh();
  } catch (err) {
    if (result) result.innerHTML = `${pill("crit", "Not done")} ${esc(err.message)}`;
  }
}

/** Draw the Windows agents part of Settings for whichever stage it's at. */
function drawAgents(message) {
  const section = document.getElementById("settings-agents");
  if (!section || !agents) return;
  section.innerHTML = recoveryCode ? recoveryPanel() : agents.set_up ? agentsOn(agents) : agentsOff();
  const result = section.querySelector('[data-result="agents"]');
  if (result && message) result.innerHTML = message;
}

/** Before set-up: what it is, Set up, and Restore for a rebuilt Box Beacon. */
function agentsOff() {
  return `<h3 id="agents-title">Windows agents ${pill("unknown", "Off")}</h3>
    <p class="note">Watch each Windows PC's hardware: CPU, memory, graphics, drives and their health, battery, network and pending restarts.
      Every PC gets its own certificate and reports encrypted, straight to this Box Beacon. Only PCs you add here can report.</p>
    <p class="note">Set up makes a <strong>recovery code</strong>, shown once. Keep it safe: it's what lets a rebuilt Box Beacon take back every PC.</p>
    <div class="buttons"><button type="button" class="btn primary" data-agents="setup">Set up</button></div>
    <details class="more">
      <summary>Rebuilt Box Beacon? Restore from your recovery code</summary>
      <form class="form" data-agents-form="restore" autocomplete="off">
        <label>Recovery code <input type="text" name="code" placeholder="XXXX-XXXX-XXXX-XXXX-XXXX-XXXX"
               autocapitalize="characters" spellcheck="false"></label>
        <div class="buttons"><button type="submit" class="btn primary">Restore</button></div>
        <p class="note">PCs that were set up before reconnect by themselves within a minute. Rename them here if you like.</p>
      </form>
    </details>
    <p class="note result" role="status" data-result="agents"></p>`;
}

/** Straight after set-up: the recovery code, shown this once, with ways to keep it. */
function recoveryPanel() {
  return `<h3 id="agents-title">Windows agents ${pill("warn", "Save your recovery code")}</h3>
    <div class="recovery">
      <p class="note">This is the <strong>only time</strong> it is shown. You need it if Box Beacon is ever rebuilt: typing it in brings every PC back without visiting them.</p>
      <div class="code big" id="recovery-code">${esc(recoveryCode)}</div>
      <div class="buttons">
        <button type="button" class="btn" data-agents="copy-code">Copy</button>
        <button type="button" class="btn" data-agents="download-code">Download</button>
        <button type="button" class="btn" data-agents="print-code">Print</button>
      </div>
      <p class="note">Keep it somewhere safe and offline, like a password manager or on paper in a drawer. Don't email it to yourself.</p>
      <label class="toggle"><input type="checkbox" id="saved-code"> I've saved the recovery code somewhere safe</label>
      <div class="buttons"><button type="button" class="btn primary" data-agents="code-saved" disabled>Continue</button></div>
      <p class="note result" role="status" data-result="agents"></p>
    </div>`;
}

/** How a PC on the list is doing, as icon and word. */
function pcStatus(pc, now) {
  if (pc.status === "waiting") return pc.code_expired ? pill("warn", "Code ran out") : pill("unknown", "Waiting for install");
  if (!pc.last_report) return pill("unknown", "No report yet");
  return now - pc.last_report > agents.stale_seconds ? pill("crit", "Not reporting") : pill("ok", "Reporting");
}

/** A date such as 14 Dec 2027. */
const day = (ts) => new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

/** One row of the PC list (shown as a card on a phone). */
function pcRow(pc, now) {
  const about = [pc.os.replace(/ \(.*\)$/, ""), pc.ip].filter(Boolean).join(" · ") || (pc.status === "waiting" ? "Not installed yet" : "");
  const certificate = pc.cert_expires
    ? `<span>Valid to ${esc(day(pc.cert_expires))}<span class="sub">${pc.renew_due ? "renewing now" : "renews itself"}</span></span>` : "–";
  return `<tr>
      <td data-label="PC"><strong>${esc(pc.name)}</strong><span class="sub">${esc(about)}${pc.came_back ? " · came back after a restore" : ""}</span></td>
      <td data-label="Status">${pcStatus(pc, now)}</td>
      <td data-label="Connection">${pc.status === "active" ? `<span class="pill lock">🔒 Encrypted</span>` : "–"}</td>
      <td data-label="Certificate">${certificate}</td>
      <td data-label="Last report">${pc.last_report ? esc(ago(pc.last_report)) : "–"}</td>
      <td class="actions">
        ${pc.status === "waiting" ? `<button type="button" class="btn" data-pc-code="${esc(pc.id)}">New code</button>` : ""}
        <button type="button" class="btn" data-pc-rename="${esc(pc.id)}">Rename</button>
        <button type="button" class="btn danger" data-pc-remove="${esc(pc.id)}">Remove</button>
      </td>
    </tr>`;
}

/** After adding a PC: the steps, with its one-time install line. */
function installPanel(pc, a) {
  return `<div class="install" aria-live="polite">
      <h4>Install on ${esc(pc.name)}</h4>
      <ol>
        <li>On ${esc(pc.name)}, open <strong>PowerShell as administrator</strong> (right-click the Start button, then <strong>Terminal (Admin)</strong>).</li>
        <li>Paste this line and press Enter. It works once, within the next hour.
          <div class="code" id="install-line">${esc(pc.install_line)}</div>
          <div class="buttons"><button type="button" class="btn primary" data-agents="copy-line">Copy the line</button></div></li>
        <li>The installer shows Box Beacon's fingerprint and stops if it isn't this one:
          <code>${esc(a.fingerprint)}</code></li>
      </ol>
      <p class="note">One-time code: <strong>${esc(pc.code)}</strong>. Lost the line? Press <strong>New code</strong> next to the PC below.</p>
      <div class="buttons"><button type="button" class="btn" data-agents="hide-install">Done</button></div>
    </div>`;
}

/** Once set up: the agent port, the address, adding PCs, the list, and the recovery code tools. */
function agentsOn(a) {
  const now = Date.now() / 1000;
  const port = a.listener.running
    ? `${pill("ok", "Agent port open")} <span>PCs report to port <strong>${esc(a.agent_port)}</strong>, encrypted.</span>`
    : `${pill("crit", "Agent port closed")} <span>${esc(a.listener.problem || "Not started yet. Close Settings and open it again.")}</span>`;
  // A sensible first guess for the address: the one this page was opened with, when it's a plain IP address.
  const guess = /^\d+\.\d+\.\d+\.\d+$/.test(location.hostname) ? location.host : "";
  const list = a.pcs.length
    ? `<table class="pc-table"><thead><tr><th>PC</th><th>Status</th><th>Connection</th><th>Certificate</th><th>Last report</th><th><span class="sr">Actions</span></th></tr></thead>
        <tbody>${[...a.pcs].sort((x, y) => x.name.localeCompare(y.name, undefined, { numeric: true, sensitivity: "base" })).map((pc) => pcRow(pc, now)).join("")}</tbody></table>`
    : `<p class="note">No PCs yet. Add one above.</p>`;
  return `<h3 id="agents-title">Windows agents ${pill("ok", "On")}</h3>
    <div class="line">${port}</div>
    <div class="line">Fingerprint <code>${esc(a.fingerprint)}</code></div>
    <div class="agent-forms">
      <form class="form" data-agents-form="address" autocomplete="off">
        <label>Address PCs use to reach Box Beacon
          <span class="row"><input type="text" name="address" inputmode="url" autocapitalize="off" spellcheck="false"
                 placeholder="192.168.10.117:8090" value="${esc(a.address || guess)}">
          <button type="submit" class="btn">Save</button></span></label>
        <p class="note">The IP address of the machine Box Beacon runs on, with the dashboard's port. Not the Cloudflare address.</p>
      </form>
      <form class="form" data-agents-form="add" autocomplete="off">
        <label>Add a PC
          <span class="row"><input type="text" name="name" maxlength="60" placeholder="Name, e.g. Office PC">
          <button type="submit" class="btn primary" ${a.address ? "" : "disabled title=\"Save the address first\""}>Add PC</button></span></label>
        <p class="note">${a.address ? "You'll get a one-line install for that PC." : "Save the address first."}</p>
      </form>
    </div>
    <p class="note result" role="status" data-result="agents"></p>
    ${addedPc ? installPanel(addedPc, a) : ""}
    ${list}
    <details class="more">
      <summary>Recovery code and starting over</summary>
      <form class="form" data-agents-form="check" autocomplete="off">
        <label>Check a saved copy of your recovery code
          <span class="row"><input type="text" name="code" placeholder="XXXX-XXXX-XXXX-XXXX-XXXX-XXXX" autocapitalize="characters" spellcheck="false">
          <button type="submit" class="btn">Check</button></span></label>
        <p class="note">Box Beacon can't show the code again, but it can tell you if a copy is right.</p>
      </form>
      <p class="note">Lost the code? <strong>Start over</strong> makes a new one, but every PC stops reporting until it's added again.</p>
      <div class="buttons"><button type="button" class="btn danger" data-agents="start-over">Start over</button></div>
    </details>`;
}

/** Copy text, even on a plain http:// address where the browser's clipboard API isn't allowed. */
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const box = document.createElement("textarea");
    box.value = text;
    box.setAttribute("readonly", "");
    box.style.position = "fixed";
    box.style.opacity = "0";
    document.getElementById("settings").append(box);
    box.select();
    const copied = document.execCommand("copy");
    box.remove();
    return copied;
  }
}

/** The recovery code as a small text file, to download or print. */
function recoveryText() {
  return `Box Beacon recovery code\n\n${recoveryCode}\n\nFingerprint: ${agents.fingerprint}\nMade: ${new Date().toLocaleString()}\n\n`
    + "Keep this safe and offline. If Box Beacon is ever rebuilt, open Settings > Windows agents >\n"
    + "Restore from your recovery code, and type it in. Every PC then reconnects by itself.\n";
}

/** The buttons in the Windows agents part of Settings. */
async function agentButton(button) {
  const what = button.dataset.agents;
  const result = document.querySelector('[data-result="agents"]');
  if (what === "setup") {
    agentAction("POST", "/api/agents/setup");
  } else if (what === "copy-code" || what === "copy-line") {
    const text = what === "copy-code" ? recoveryCode : addedPc.install_line;
    const copied = await copyText(text);
    if (result) result.innerHTML = copied ? `${pill("ok", "Copied")}` : `${pill("warn", "Not copied")} Select the text and copy it yourself.`;
  } else if (what === "download-code") {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([recoveryText()], { type: "text/plain" }));
    link.download = "Box Beacon recovery code.txt";
    link.click();
    URL.revokeObjectURL(link.href);
  } else if (what === "print-code") {
    const page = window.open("", "_blank", "width=600,height=400");
    if (!page) { if (result) result.innerHTML = `${pill("warn", "Blocked")} Allow pop-ups for this page to print, or use Download.`; return; }
    page.document.write(`<pre style="font:16px ui-monospace,Menlo,Consolas,monospace;white-space:pre-wrap">${esc(recoveryText())}</pre>`);
    page.document.close();
    page.print();
  } else if (what === "code-saved") {
    recoveryCode = null; // gone from this page too
    drawAgents(`${pill("ok", "Set up")} Next, save the address PCs use to reach Box Beacon, then add your first PC.`);
  } else if (what === "hide-install") {
    addedPc = null;
    drawAgents();
  } else if (what === "start-over") {
    if (confirm("Start over? Box Beacon forgets its agent key and every PC. They all stop reporting until each is added again with a new code.")) {
      agentAction("DELETE", "/api/agents", null, `${pill("ok", "Done")} Everything was forgotten. Press Set up to begin again.`);
    }
  }
}

/** The forms in the Windows agents part of Settings. */
async function agentForm(form) {
  const what = form.dataset.agentsForm;
  if (what === "restore") {
    agentAction("POST", "/api/agents/restore", { code: form.code.value },
      `${pill("ok", "Restored")} PCs set up before will reconnect by themselves within a minute.`);
  } else if (what === "address") {
    agentAction("PUT", "/api/agents/address", { address: form.address.value }, `${pill("ok", "Saved")} PCs will use this address.`);
  } else if (what === "add") {
    agentAction("POST", "/api/agents/pcs", { name: form.name.value });
  } else if (what === "check") {
    const result = document.querySelector('[data-result="agents"]');
    try {
      const answer = await agentRequest("POST", "/api/agents/check-code", { code: form.code.value });
      result.innerHTML = answer.matches
        ? `${pill("ok", "Right")} That's your recovery code. Keep it safe.`
        : `${pill("crit", "Wrong")} That isn't the code in use. Check each group; if it's lost, keep this Box Beacon backed up or use Start over.`;
    } catch (err) {
      result.innerHTML = `${pill("crit", "Not checked")} ${esc(err.message)}`;
    }
  }
}

/** Rename, Remove and New code next to each PC. */
function pcButton(target) {
  const id = target.dataset.pcRename || target.dataset.pcRemove || target.dataset.pcCode;
  const pc = agents.pcs.find((p) => p.id === id);
  if (!pc) return;
  if (target.dataset.pcRename) {
    const name = prompt(`New name for ${pc.name}:`, pc.name);
    if (name && name.trim() !== pc.name) agentAction("PUT", `/api/agents/pcs/${encodeURIComponent(id)}`, { name }, `${pill("ok", "Renamed")}`);
  } else if (target.dataset.pcRemove) {
    if (confirm(`Remove ${pc.name}? Its certificate is cancelled straight away, so it can't report again, even with its old files. To uninstall the agent from the PC as well, run the agent with -Uninstall there.`)) {
      agentAction("DELETE", `/api/agents/pcs/${encodeURIComponent(id)}`, null, `${pill("ok", "Removed")} ${esc(pc.name)} can no longer report.`);
    }
  } else {
    agentAction("POST", `/api/agents/pcs/${encodeURIComponent(id)}/code`);
  }
}

// Leaving the page before the recovery code is saved would lose it for good, so ask first.
window.addEventListener("beforeunload", (ev) => {
  if (recoveryCode) { ev.preventDefault(); ev.returnValue = ""; }
});

/** Send a change to the server, then show the new settings. */
async function changeSettings(method, url, body) {
  const reply = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!reply.ok) {
    const detail = (await reply.json().catch(() => ({}))).detail || `HTTP ${reply.status}`;
    alert(`That didn't work: ${detail}`);
  }
  loadSettings();
}

document.getElementById("settings").addEventListener("close", () => clearTimeout(settingsTimer));
document.getElementById("open-settings").addEventListener("click", () => {
  document.getElementById("settings-body").innerHTML = ""; // draw the whole window afresh each time it opens
  document.getElementById("settings").showModal();
  loadSettings();
});
document.getElementById("settings").addEventListener("submit", (ev) => {
  if (ev.target.id === "qnap-form") { ev.preventDefault(); saveQnaps(ev.target); }
  if (ev.target.dataset.agentsForm) { ev.preventDefault(); agentForm(ev.target); }
  const kind = ev.target.dataset.connection;
  if (kind) {
    ev.preventDefault();
    const form = ev.target;
    const body = { url: form.url.value };
    if (kind === "unifi") {
      const byKey = form.method.value === "key";
      Object.assign(body, {
        api_key: byKey ? form.api_key.value : "",
        username: byKey ? "" : form.username.value,
        password: byKey ? "" : form.password.value,
        site: form.site.value,
      });
    } else {
      Object.assign(body, {
        token: form.token.value,
        unavailable: [form.unavailable_amber.value, form.unavailable_red.value],
        errors: [form.errors_amber.value, form.errors_red.value],
        warn_on_updates: form.warn_on_updates.checked,
        ignore: form.ignore.value,
      });
    }
    changeConnection(kind, "PUT", `/api/settings/connection/${kind}`, body);
  }
});
document.getElementById("settings").addEventListener("change", (ev) => {
  // Show the boxes for the chosen way of signing in to UniFi.
  if (ev.target.name === "method") {
    const form = ev.target.form;
    form.querySelector(".by-key").hidden = ev.target.value !== "key";
    form.querySelector(".by-password").hidden = ev.target.value !== "password";
  }
});
document.getElementById("settings").addEventListener("click", (ev) => {
  if (ev.target.id === "settings") ev.target.close(); // click outside the window closes it
  const adopt = ev.target.closest("[data-adopt]");
  if (adopt) changeConnection(adopt.dataset.adopt, "POST", `/api/settings/connection/${adopt.dataset.adopt}/adopt`);
  const clear = ev.target.closest("[data-clear]");
  if (clear) {
    const kind = clear.dataset.clear;
    const names = { unifi: "UniFi", homeassistant: "Home Assistant", qnap: "QNAP" };
    if (confirm(`Clear the ${names[kind]} settings? Box Beacon stops watching them and forgets the saved password, key or token, so you can start over.`)) {
      if (kind === "qnap") clearQnaps();
      else changeConnection(kind, "DELETE", `/api/settings/connection/${kind}`);
    }
  }
  if (ev.target.closest("#add-nas")) {
    document.getElementById("nas-rows").insertAdjacentHTML("beforeend", qnapRow());
    document.querySelector("#nas-rows .nas-row:last-child .nas-address").focus();
  }
  const remove = ev.target.closest("[data-remove-nas]");
  if (remove) {
    const rows = document.getElementById("nas-rows");
    if (rows.children.length > 1) remove.closest(".nas-row").remove();
    else rows.querySelectorAll("input").forEach((input) => (input.value = "")); // keep one empty row
  }
  const action = ev.target.closest("[data-update-action]");
  if (action) changeSettings("POST", `/api/updates/${action.dataset.updateAction}`);
  const agentsButton = ev.target.closest("[data-agents]");
  if (agentsButton) agentButton(agentsButton);
  const pcButtonPressed = ev.target.closest("[data-pc-rename], [data-pc-remove], [data-pc-code]");
  if (pcButtonPressed) pcButton(pcButtonPressed);
});
document.getElementById("settings").addEventListener("change", (ev) => {
  // The recovery code's Continue button only works once its box is ticked.
  if (ev.target.id === "saved-code") document.querySelector('[data-agents="code-saved"]').disabled = !ev.target.checked;
  if (ev.target.id === "auto-update") changeSettings("PUT", "/api/settings", { auto_update: ev.target.checked });
});

document.addEventListener("click", async (ev) => {
  const tab = ev.target.closest("[data-tab]");
  if (tab) { location.hash = tab.dataset.tab; return; }

  // A total box on the Overview: show only that status, or everything again.
  const filter = ev.target.closest("[data-filter]");
  if (filter) {
    const chosen = filter.dataset.filter;
    statusFilter = chosen === "all" || chosen === statusFilter ? null : chosen;
    render();
    return;
  }

  // The issues pill at the top: open the Overview showing the worst problems.
  if (ev.target.closest("#overall")) {
    statusFilter = state.counts.crit ? "crit" : state.counts.warn ? "warn" : null;
    if (currentTab() === "overview") render();
    else location.hash = "overview";
    document.getElementById("main").focus({ preventScroll: true });
    return;
  }

  // Close first: buttons inside the detail window must never reopen it.
  if (ev.target.closest("[data-close]")) { ev.target.closest("dialog")?.close(); return; }

  const tile = ev.target.closest(".tile[data-device]");
  if (tile) { openDetail(tile.dataset.device); return; }

  const forget = ev.target.closest("[data-forget]");
  if (forget && confirm("Forget this agent? It will come back if it reports again.")) {
    await fetch(`/api/devices/${encodeURIComponent(forget.dataset.forget)}`, { method: "DELETE" });
    document.getElementById("detail").close();
    refresh();
  }
});

document.getElementById("detail").addEventListener("click", (ev) => {
  if (ev.target.id === "detail") ev.target.close(); // click outside the card closes it
});
document.getElementById("detail").addEventListener("close", (ev) => delete ev.target.dataset.showing);

document.addEventListener("change", (ev) => {
  if (ev.target.id === "only-problems") { onlyProblems = ev.target.checked; render(); }
});

// Left and right arrow keys move between tabs, as people expect from a tab row.
document.getElementById("tabs").addEventListener("keydown", (ev) => {
  if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
  const buttons = [...document.querySelectorAll("#tabs [data-tab]")];
  const now = buttons.findIndex((b) => b.dataset.tab === currentTab());
  const next = buttons[(now + (ev.key === "ArrowRight" ? 1 : -1) + buttons.length) % buttons.length];
  ev.preventDefault();
  location.hash = next.dataset.tab;
});

window.addEventListener("hashchange", () => {
  // Moving to another tab (for example with the Back button) closes any open detail window.
  const dlg = document.getElementById("detail");
  if (dlg.open) dlg.close();
  render();
  window.scrollTo(0, 0);
  // On a phone the tabs scroll sideways: bring the open one into view and give it focus.
  const open = document.querySelector('#tabs [aria-selected="true"]');
  open?.scrollIntoView({ block: "nearest", inline: "nearest" });
  if (document.activeElement?.closest?.("#tabs")) open?.focus();
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });

refresh();
