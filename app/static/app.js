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
  windows: "Run <code>agents/windows/install-task.ps1</code> on each PC.",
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
      <section id="settings-updates" aria-labelledby="updates-title">${updates}</section>
      <section id="settings-qnap" aria-labelledby="qnap-title">${qnapForm(s.qnap)}</section>
      <section aria-labelledby="about-title">
        <h3 id="about-title">About</h3>
        <p class="note">Box Beacon v${esc(s.version)} by Demi War Gods Software.</p>
      </section>
    </div>`;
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
      ${fromConfig}
      <div class="buttons"><button type="submit" class="btn primary">Save QNAP settings</button></div>
      <p id="qnap-result" class="note" role="status"></p>
    </form>`;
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
});
document.getElementById("settings").addEventListener("click", (ev) => {
  if (ev.target.id === "settings") ev.target.close(); // click outside the window closes it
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
});
document.getElementById("settings").addEventListener("change", (ev) => {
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
