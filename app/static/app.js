// Box Beacon dashboard - plain JavaScript, no build step.
// It fetches /api/state every few seconds and redraws the current tab.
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
let timer = null;

// Everything that came from a device is escaped before it touches the page.
const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function ago(ts) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

function clock(ts) {
  const d = new Date(ts * 1000);
  const today = new Date().toDateString() === d.toDateString();
  return today
    ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString([], { day: "numeric", month: "short" });
}

const pill = (status, text) =>
  `<span class="pill ${esc(status)}">${ICON[status] || "?"} ${esc(text ?? WORD[status])}</span>`;
const dot = (status) => `<span class="dot ${esc(status)}" aria-hidden="true">${ICON[status] || "?"}</span>`;

function currentTab() {
  const tab = location.hash.replace("#", "");
  return tab && (tab === "overview" || state?.categories.some((c) => c.key === tab)) ? tab : "overview";
}

// ------------------------------------------------------------------ data
async function refresh() {
  clearTimeout(timer);
  try {
    const [s, e] = await Promise.all([fetch("/api/state"), fetch("/api/events?limit=25")]);
    if (!s.ok) throw new Error(`HTTP ${s.status}`);
    state = await s.json();
    events = e.ok ? await e.json() : [];
    render();
  } catch (err) {
    document.getElementById("updated").textContent = `Can't reach server (${err.message})`;
  }
  timer = setTimeout(refresh, (state?.refresh_seconds || 15) * 1000);
}

// ------------------------------------------------------------------ chrome
function renderHeader() {
  document.title = state.title;
  document.getElementById("title").textContent = state.title;
  const overall = document.getElementById("overall");
  overall.className = `pill ${state.overall}`;
  const problems = state.counts.crit + state.counts.warn;
  overall.textContent = `${ICON[state.overall]} ${
    state.overall === "ok" ? "All good" : problems ? `${problems} issue${problems > 1 ? "s" : ""}` : WORD[state.overall]
  }`;
  document.getElementById("updated").textContent = `Updated ${clock(state.generated)}`;
  document.getElementById("version").textContent = `v${state.version}`;
}

function renderTabs(active) {
  const tabs = [{ key: "overview", label: "Overview", count: state.devices.length, status: null }, ...state.categories];
  document.getElementById("tabs").innerHTML = tabs
    .map((t) => {
      const badge =
        t.key === "overview"
          ? `<span class="count">${t.count}</span>`
          : `<span class="count ${t.count && t.status !== "ok" ? esc(t.status) : ""}">${
              t.count && t.status && t.status !== "ok" ? ICON[t.status] + " " : ""
            }${t.count}</span>`;
      return `<button class="tab ${t.count ? "" : "empty"}" role="tab" aria-selected="${t.key === active}"
                data-tab="${esc(t.key)}">${esc(t.label)} ${badge}</button>`;
    })
    .join("");
}

// ------------------------------------------------------------------ overview
function renderOverview() {
  const c = state.counts;
  const stats = ["crit", "warn", "ok", "unknown"]
    .map((s) => `<div class="stat"><span class="num">${c[s]}</span><span class="lbl">${dot(s)} ${WORD[s]}</span></div>`)
    .join("");

  const groups = state.categories
    .filter((cat) => cat.count)
    .map((cat) => {
      const tiles = state.devices
        .filter((d) => d.category === cat.key)
        .map(
          (d) => `<button class="tile ${esc(d.status)}" data-device="${esc(d.id)}"
                    title="${esc(d.name)} - ${WORD[d.status]}: ${esc(d.summary)}">
                    <span class="t-name"><span aria-hidden="true">${ICON[d.status]}</span><span>${esc(d.name)}</span></span>
                    <span class="t-sum"><span class="sr">${WORD[d.status]}: </span>${esc(d.summary)}</span>
                  </button>`
        )
        .join("");
      return `<h2><a href="#${esc(cat.key)}">${esc(cat.label)}</a> <span class="muted">${cat.count}</span></h2>
              <div class="heatmap">${tiles}</div>`;
    })
    .join("");

  const legend = `<div class="legend">${["ok", "warn", "crit", "unknown"]
    .map((s) => `<span>${dot(s)} ${WORD[s]}</span>`)
    .join("")}</div>`;

  const eventRows = events.length
    ? events
        .map(
          (e) => `<div class="event"><span class="when">${clock(e.ts)}</span>
                  <span class="what"><strong>${esc(e.device_name)}</strong>
                  ${e.old_status === "new" ? "" : pill(e.old_status) + " →"} ${pill(e.new_status)}
                  <span class="muted">${esc(e.summary)}</span></span></div>`
        )
        .join("")
    : `<div class="event"><span></span><span class="muted">No changes yet.</span></div>`;

  const body = state.devices.length
    ? `${groups}${legend}`
    : `<div class="empty-state">Nothing is being monitored yet.<br>Edit <code>config/config.yaml</code> and start an agent - see the README.</div>`;

  return `<section class="stats" aria-label="Totals">${stats}</section>
          ${body}
          <h2>Recent changes</h2><div class="events">${eventRows}</div>`;
}

// ------------------------------------------------------------------ device card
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
function render() {
  if (!state) return;
  const tab = currentTab();
  renderHeader();
  renderTabs(tab);
  const main = document.getElementById("main");
  main.innerHTML = tab === "overview" ? renderOverview() : renderCategory(tab);

  const dlg = document.getElementById("detail");
  if (dlg.open && dlg.dataset.device) openDetail(dlg.dataset.device, true);
}

function openDetail(id, refreshOnly = false) {
  const d = state.devices.find((x) => x.id === id);
  const dlg = document.getElementById("detail");
  if (!d) { if (dlg.open) dlg.close(); return; }
  const scroll = dlg.scrollTop;
  dlg.dataset.device = id;
  document.getElementById("detail-body").innerHTML = card(d, { inDialog: true });
  if (!refreshOnly) dlg.showModal();
  dlg.scrollTop = scroll;
}

document.addEventListener("click", async (ev) => {
  const tab = ev.target.closest("[data-tab]");
  if (tab) { location.hash = tab.dataset.tab; return; }

  const tile = ev.target.closest("[data-device]");
  if (tile) { openDetail(tile.dataset.device); return; }

  if (ev.target.closest("[data-close]")) { document.getElementById("detail").close(); return; }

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
document.getElementById("detail").addEventListener("close", (ev) => delete ev.target.dataset.device);

document.addEventListener("change", (ev) => {
  if (ev.target.id === "only-problems") { onlyProblems = ev.target.checked; render(); }
});

window.addEventListener("hashchange", () => { render(); window.scrollTo(0, 0); });
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });

refresh();
