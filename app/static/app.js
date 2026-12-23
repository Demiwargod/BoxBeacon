/*
  Box Beacon dashboard - what makes the page work.

  What it does: asks the server for the latest state every few seconds and
  redraws the open tab. The top row of tabs holds the areas (Network,
  Hardware, Internet, Software, Other); opening one shows a second row with
  the types in it. The Overview shows the problems, a circle with a bubble
  for every device (bigger the longer a problem has lasted), a 24-hour bar
  for each area and the recent changes. Plain JavaScript, no build step.
  What uses it: app/static/index.html.
  What it needs: the server's /api/state and /api/events (behind the login),
  each area's colours in style.css, and circle.js loaded before it.
*/
"use strict";

// The stages' icons, words and colours, esc(), lasted(), clock() and the bubble
// circle come from circle.js, which index.html loads first.

// What to do when an area is empty.
const HELP = {
  network: "Connect your UniFi network in <strong>Settings</strong>, or add <code>ping:</code> checks to config.yaml.",
  hardware: "Add a QNAP in <strong>Settings</strong>, add Windows PCs in <strong>Settings → Windows agents</strong>, or run the Python agent on a Pi or Linux machine.",
  internet: "Connect UniFi for internet health, or add a web check (<code>url:</code>) to config.yaml.",
  software: "Connect Home Assistant in <strong>Settings</strong>.",
  other: "Devices Box Beacon couldn't place. Choose their type in <strong>Settings → Device types</strong>.",
};

// Simple line pictures for the areas and types (drawn here, no brand logos).
const PICTURES = {
  overview: '<circle cx="12" cy="12" r="9"/><circle cx="9" cy="10" r="2"/><circle cx="15" cy="9" r="1.4"/><circle cx="14" cy="15" r="2.6"/><circle cx="8.5" cy="15.5" r="1.2"/>',
  router: '<rect x="3" y="12" width="18" height="7" rx="2"/><path d="M7 12V5M17 12V5"/><circle cx="7.5" cy="15.5" r=".8"/><circle cx="10.5" cy="15.5" r=".8"/>',
  firewall: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
  switch: '<rect x="2.5" y="7" width="19" height="10" rx="2"/><path d="M6 13v-2M9 13v-2M12 13v-2M15 13v-2M18 13v-2"/>',
  wifi: '<path d="M2.5 9a14 14 0 0 1 19 0M5.5 12.5a9.5 9.5 0 0 1 13 0M8.6 16a5 5 0 0 1 6.8 0"/><circle cx="12" cy="19" r="1.2"/>',
  storage: '<ellipse cx="12" cy="5.5" rx="8" ry="2.8"/><path d="M4 5.5v13c0 1.5 3.6 2.8 8 2.8s8-1.3 8-2.8v-13"/><path d="M4 12c0 1.5 3.6 2.8 8 2.8s8-1.3 8-2.8"/>',
  computer: '<rect x="2.5" y="4" width="19" height="12.5" rx="2"/><path d="M8.5 20.5h7M12 16.5v4"/>',
  server: '<rect x="3.5" y="3.5" width="17" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="17" height="7" rx="1.5"/><circle cx="7.5" cy="7" r=".9"/><circle cx="7.5" cy="17" r=".9"/><path d="M12 7h5M12 17h5"/>',
  camera: '<path d="M3 8h12v8H3z"/><path d="M15 11l6-3v8l-6-3"/><circle cx="7" cy="12" r="1.6"/>',
  recorder: '<rect x="2.5" y="10" width="19" height="9" rx="2"/><circle cx="7" cy="14.5" r="1.6"/><path d="M11.5 14.5h6"/><path d="M8 10l2-5h4l2 5"/>',
  ups: '<rect x="3" y="6" width="16" height="13" rx="2"/><path d="M19 10.5h2v4h-2"/><path d="M11.5 8.5L8.5 13h4l-3 4.5"/>',
  mobile: '<rect x="7" y="2.5" width="10" height="19" rx="2.2"/><path d="M10.5 18.5h3"/>',
  phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.2"/><path d="M10.5 18.5h3"/>',
  printer: '<path d="M7 9V3.5h10V9"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M7 14h10v6.5H7z"/>',
  internet: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"/>',
  web: '<rect x="2.5" y="4" width="19" height="16" rx="2"/><path d="M2.5 8.5h19"/><path d="M7 14l2-2-2-2M11 15h5"/>',
  building: '<rect x="4.5" y="3" width="15" height="18" rx="1.5"/><path d="M8.5 7h2M13.5 7h2M8.5 11h2M13.5 11h2M8.5 15h2M13.5 15h2"/><path d="M10.5 21v-3h3v3"/>',
  apps: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
  backup: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v4h-4"/><path d="M12 8v4l3 2"/>',
  other: '<circle cx="5.5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="18.5" cy="12" r="1.6"/>',
};

let state = null;
let events = [];
let onlyProblems = false;
// When set to a stage ("down", "crit"...), the Overview shows only that. The chips above the circle set it.
let stageFilter = null;
let searchText = "";
let showAllProblems = false;
// The version this page was loaded from; if the server's changes, an update has finished.
let pageVersion = null;
let timer = null;

/** A line picture, e.g. picture("storage"). */
const picture = (name, size = 22) =>
  `<svg class="icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
     stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PICTURES[name] || PICTURES.other}</svg>`;

/** Turn a time (seconds since 1970) into "5m ago" style text. */
function ago(ts) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

/** A coloured status label with its icon and word, e.g. "✕ Critical". Down flashes. */
const pill = (stage, text) =>
  `<span class="pill ${esc(stage)}${stage === "down" ? " flash" : ""}">${ICON[stage] || "?"} ${esc(text ?? WORD[stage])}</span>`;
/** A small coloured square holding a status icon. */
const dot = (stage) => `<span class="dot ${esc(stage)}${stage === "down" ? " flash" : ""}" aria-hidden="true">${ICON[stage] || "?"}</span>`;
const isProblem = (d) => RANK[d.stage] >= RANK.warn;

/** The type picture for a device type, from the server's list. */
function typePicture(typeKey) {
  for (const area of state?.areas || []) {
    const type = area.types.find((t) => t.key === typeKey);
    if (type) return type.icon;
  }
  return "other";
}

/** Which tab is open, from the address: #overview, #hardware or #hardware/storage. */
function route() {
  const [areaKey, typeKey] = location.hash.replace("#", "").split("/");
  const area = state?.areas.find((a) => a.key === areaKey);
  if (!area) return { area: null, type: null };
  return { area, type: area.types.find((t) => t.key === typeKey) || null };
}

// ------------------------------------------------------------------ data
/** Fetch the latest state and recent changes, redraw, then wait and do it again. */
async function refresh() {
  clearTimeout(timer);
  try {
    const [s, e] = await Promise.all([fetch("/api/state"), fetch("/api/events?limit=25")]);
    // Signed out (a Microsoft session ran out): reloading goes to the sign-in page.
    if (s.status === 401) { location.reload(); return; }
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

// ------------------------------------------------------------------ header and tabs
/** The worst stage among some devices, or "ok". */
const worstOf = (devices) => devices.reduce((w, d) => (RANK[d.stage] > RANK[w] ? d.stage : w), "ok");

/** Fill in the title, the problems button, the update time and the version. */
function renderHeader() {
  document.title = state.title;
  document.getElementById("title").textContent = state.title;
  const who = document.getElementById("signed-in");
  if (state.user) {
    const how = { Cloudflare: "Signed in through Cloudflare", Microsoft: "Signed in with Microsoft" };
    // A Microsoft session can be ended here; the other two end when the browser or Cloudflare forgets them.
    who.innerHTML = esc(state.user.name) + (state.user.via === "Microsoft" ? ` · <a href="/auth/signout">Sign out</a>` : "");
    who.title = how[state.user.via] || "Signed in with the Box Beacon password";
    who.dataset.via = state.user.via;
  }
  // The button shows the worst thing going on, and opens the Overview filtered to it.
  const worst = worstOf(state.devices);
  const problems = state.devices.filter(isProblem).length;
  const overall = document.getElementById("overall");
  overall.className = `pill pill-button ${worst}${worst === "down" ? " flash" : ""}`;
  overall.dataset.stage = worst;
  overall.textContent = worst === "ok" ? "✓ All good"
    : RANK[worst] >= RANK.warn ? `${ICON[worst]} ${state.stages[worst]} ${WORD[worst].toLowerCase()}${problems > state.stages[worst] ? ` · ${problems} in all` : ""}`
    : `${ICON[worst]} ${WORD[worst]}`;
  overall.title = RANK[worst] >= RANK.warn ? `Show only ${WORD[worst].toLowerCase()} on the Overview` : "Open the Overview";
  document.getElementById("updated").textContent = `Updated ${clock(state.generated)}`;
  document.getElementById("version").textContent = `v${state.version}`;
}

/** The badge on a tab: how many have problems, in the worst one's colour, or how many devices there are. */
function badge(devices) {
  const problems = devices.filter(isProblem).length;
  const worst = worstOf(devices);
  if (problems) {
    const words = `${problems} with problems, worst: ${WORD[worst]}`;
    return `<span class="count ${worst}${worst === "down" ? " flash" : ""}" title="${words}"><span aria-hidden="true">${ICON[worst]}</span>${problems}<span class="sr"> ${words}</span></span>`;
  }
  const unknown = devices.filter((d) => d.stage === "unknown").length;
  if (unknown) return `<span class="count unknown" title="${unknown} unknown"><span aria-hidden="true">?</span>${unknown}<span class="sr"> unknown</span></span>`;
  return `<span class="count">${devices.length}</span>`;
}

/** Row 1: Overview and the areas, each a wide folder tab with a picture and its name. */
function renderTabs(open) {
  const tabs = [{ key: "overview", label: "Overview", icon: "overview", devices: state.devices },
    ...state.areas.map((a) => ({ key: a.key, label: a.label, icon: a.icon, devices: state.devices.filter((d) => d.area === a.key) }))];
  document.getElementById("tabs").innerHTML = tabs
    .map((t, i) => {
      const selected = t.key === (open?.key || "overview");
      return `<button class="tab" role="tab" id="tab-${esc(t.key)}" aria-selected="${selected}" aria-controls="main"
                tabindex="${selected ? 0 : -1}" title="${esc(t.label)}" style="z-index:${selected ? 40 : 30 - i}" data-tab="${esc(t.key)}">
                ${picture(t.icon)}<span class="t-label">${esc(t.label)}</span>${badge(t.devices)}</button>`;
    })
    .join("");
}

/** Row 2: the types in the open area, smaller, names only. Hidden on the Overview. */
function renderSubtabs(open, openType) {
  const row = document.getElementById("subtabs");
  row.hidden = !open;
  if (!open) { row.innerHTML = ""; return; }
  row.dataset.panel = open.key;
  const inArea = state.devices.filter((d) => d.area === open.key);
  const tabs = [{ key: "", label: "All", devices: inArea },
    ...open.types.map((t) => ({ key: t.key, label: t.label, devices: inArea.filter((d) => d.type === t.key) }))];
  row.innerHTML = tabs
    .map((t) => `<button class="subtab" role="tab" aria-selected="${(openType?.key || "") === t.key}"
                   data-subtab="${esc(open.key)}${t.key ? "/" + esc(t.key) : ""}">${esc(t.label)} ${badge(t.devices)}</button>`)
    .join("");
}

// ------------------------------------------------------------------ the circle
/** The circle with a bubble for every device (drawn by circle.js). Bubbles are buttons: they open that device. */
function bubbles() {
  return drawCircle(state.devices, {
    idOf: (d) => d.id,
    dimmed: (d) => !((!stageFilter || d.stage === stageFilter) && matchesSearch(d)),
    describe: (d) => d.summary,
    buttons: true,
  });
}

// ------------------------------------------------------------------ overview
/** True when a device matches what's typed in the search box (name, type, summary, address...). */
function matchesSearch(d) {
  if (!searchText) return true;
  const text = [d.name, d.type_label, d.summary, ...Object.values(d.info || {})].join(" ").toLowerCase();
  return searchText.toLowerCase().split(/\s+/).every((word) => text.includes(word));
}

/** One line in "Needs attention". */
function problemRow(d) {
  return `<button type="button" class="prob" data-device="${esc(d.id)}">${dot(d.stage)}
    <span style="min-width:0"><span class="p-name">${esc(d.name)}</span> <span class="p-kind">· ${esc(d.type_label)}</span>
      <span class="p-why"><span class="p-stage" data-stage="${esc(d.stage)}">${WORD[d.stage]}</span> · ${esc(d.summary)}</span></span>
    <span class="p-when">${d.since ? lasted(d.since) : ""}</span></button>`;
}

/** One area's 24-hour bar: a little block for each half hour, coloured by the worst thing in it. */
function areaRow(a) {
  const names = Object.keys(RANK);
  const slots = a.history.map((rank) => `<i class="${rank === null ? "" : names[rank]}"></i>`).join("");
  const now = worstOf(state.devices.filter((d) => d.area === a.key));
  return `<div class="area-row"><b>${esc(a.label)}</b>
    <span class="slots" role="img" aria-label="${esc(a.label)}, last 24 hours">${slots}</span>
    <span class="area-now">${pill(now)}<small>${a.uptime === null ? "No data yet" : `${a.uptime}% OK`}</small></span></div>`;
}

/** The Overview: what needs attention, the circle, and the four areas with recent changes. */
function renderOverview() {
  if (!state.devices.length) {
    return `<div class="empty-state">Nothing is being watched yet. Open <strong>Settings</strong> (the cog, top right) to connect
      UniFi, Home Assistant or a QNAP, or add Windows PCs. See the README for Pi and Linux agents.</div>`;
  }
  const problems = state.devices.filter((d) => isProblem(d) && (!stageFilter || d.stage === stageFilter) && matchesSearch(d))
    .sort((a, b) => RANK[b.stage] - RANK[a.stage] || (a.since || 0) - (b.since || 0));
  // Show as many as fit on the screen, so the Overview never needs scrolling; "Show all" lists the rest.
  const limit = showAllProblems ? problems.length : Math.max(3, Math.floor((window.innerHeight - 330) / 57));
  const rows = problems.length
    ? problems.slice(0, limit).map(problemRow).join("") +
      (problems.length > limit ? `<button type="button" class="btn" data-more>Show all ${problems.length}</button>` : "")
    : `<div class="all-good">${dot("ok")} ${stageFilter || searchText ? "Nothing matches." : "Nothing needs attention."}</div>`;

  const chips = [`<button type="button" class="chip" data-filter="all" aria-pressed="${!stageFilter}">All ${state.devices.length}</button>`,
    ...["down", "purple", "crit", "warn", "ok", "offline", "unknown"].filter((s) => state.stages[s])
      .map((s) => `<button type="button" class="chip ${s}" data-filter="${s}" aria-pressed="${stageFilter === s}">${ICON[s]} ${WORD[s]} ${state.stages[s]}</button>`)].join("");

  const changes = events.slice(0, 6).map((e) => `<div class="event"><span class="when">${clock(e.ts)}</span>
      <span class="spot" style="background:${COLOUR[e.new_status] || COLOUR.unknown}" aria-hidden="true"></span>
      <span class="what" title="${esc(e.summary)}"><b>${esc(e.device_name)}</b> ${WORD[e.new_status] ? WORD[e.new_status].toLowerCase() : esc(e.new_status)}: ${esc(e.summary)}</span></div>`).join("")
    || `<div class="muted" style="font-size:12.5px">No changes yet.</div>`;

  return `<div class="ov">
    <section class="box" aria-labelledby="attention-title"><h2 id="attention-title">Needs attention ${problems.length ? pill(worstOf(problems), String(problems.length)) : ""}</h2>
      <div>${rows}</div></section>
    <section class="map" aria-label="Every device">
      <div class="chips" role="group" aria-label="Show only">${chips}</div>
      ${bubbles()}
      <div class="map-note">Bigger means waiting longer: amber first, red after ${state.timing.amber_hours} h, purple after ${state.timing.purple_hours} h. Down flashes in the middle. Light grey is a PC or phone that's switched off.</div>
    </section>
    <div class="side">
      <section class="box" aria-labelledby="areas-title"><h2 id="areas-title">Last 24 hours <span class="muted">each block is 30 minutes</span></h2>
        ${state.areas.map(areaRow).join("")}</section>
      <section class="box" aria-labelledby="changes-title"><h2 id="changes-title">Recent changes</h2>${changes}</section>
    </div></div>`;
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
  const info = infoRows.length ? `<dl class="info">${infoRows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>` : "";
  const notes = d.notes?.length
    ? `<details class="notes" ${inDialog ? "open" : ""}><summary>Details (${d.notes.length})</summary>
       <ul>${d.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul></details>`
    : "";
  const off = d.stage === "offline";
  const lastedFor = (isProblem(d) || off) && d.since ? `<div class="sub">${WORD[d.stage]} for ${lasted(d.since)}</div>` : "";
  // Offline: the whole card goes grey, and the readings are marked as the last ones it sent.
  const lastKnown = off && d.gauges.length ? `<div class="last-known">Last readings before it went offline</div>` : "";
  return `<article class="card${off ? " is-offline" : ""}">
    <div class="card-head"><span class="pic">${picture(typePicture(d.type), 20)}</span>
      <div class="who"><h3 ${inDialog ? 'id="detail-title"' : ""}>${esc(d.name)}</h3>
        <div class="sub">${esc(d.type_label)} · ${esc(d.source.split(":")[0])}</div>${lastedFor}</div>
      ${pill(d.stage)}
      ${inDialog ? `<button class="btn close" data-close>Close</button>` : ""}
    </div>
    ${lastKnown}${gauges}${checks}${info}${notes}
    <div class="card-foot"><span>Seen ${ago(d.last_seen)}</span>
      ${d.removable ? `<button class="btn" data-forget="${esc(d.id)}">Forget</button>` : ""}</div>
  </article>`;
}

/** An area, or one type in it: a heading, the "Only show problems" switch and a card per device. */
function renderArea(area, type) {
  let devices = state.devices.filter((d) => d.area === area.key && (!type || d.type === type.key) && matchesSearch(d));
  const total = devices.length;
  if (onlyProblems) devices = devices.filter(isProblem);
  const title = type ? type.label : area.label;
  const head = `<div class="page-head"><h2>${picture(type ? type.icon : area.icon, 22)} ${esc(title)}</h2>
    <span class="muted">${type ? `${esc(area.label)} · ` : ""}${total} device${total === 1 ? "" : "s"}</span>
    <label class="toggle"><input type="checkbox" id="only-problems" ${onlyProblems ? "checked" : ""}> Only show problems</label></div>`;
  if (!total) return `${head}<div class="empty-state">${searchText ? "Nothing here matches the search." : `Nothing here yet. ${HELP[area.key] || ""}`}</div>`;
  if (!devices.length) return `${head}<div class="empty-state">${dot("ok")} No problems in ${esc(title)}.</div>`;
  if (type) return `${head}<div class="cards">${devices.map((d) => card(d)).join("")}</div>`;
  // "All" in an area: every card in one grid, type by type in tab order, so the next type's
  // cards fill any space the one before leaves instead of starting a new row. Each card
  // names its own type, and the tabs above give the count of each.
  const inOrder = area.types.flatMap((t) => devices.filter((d) => d.type === t.key));
  return `${head}<div class="cards">${inOrder.map((d) => card(d)).join("")}</div>`;
}

/** Search results from every area. */
function renderSearch() {
  const found = state.devices.filter(matchesSearch);
  const head = `<div class="page-head"><h2>Search: “${esc(searchText)}”</h2><span class="muted">${found.length} found</span>
    <button type="button" class="btn" data-clear-search style="margin-left:auto">Clear search</button></div>`;
  return found.length ? `${head}<div class="cards">${found.map((d) => card(d)).join("")}</div>`
    : `${head}<div class="empty-state">Nothing matches. Try part of a name, a type such as “storage”, or an IP address.</div>`;
}

// ------------------------------------------------------------------ render
/** Redraw everything for the open tab. */
function render() {
  if (!state) return;
  const { area, type } = route();
  renderHeader();
  renderTabs(area);
  renderSubtabs(area, type);
  const main = document.getElementById("main");
  main.dataset.panel = area ? area.key : "overview";
  main.setAttribute("aria-labelledby", `tab-${area ? area.key : "overview"}`);
  main.innerHTML = searchText && !area ? renderSearch() : area ? renderArea(area, type) : renderOverview();
  const dlg = document.getElementById("detail");
  if (dlg.open && dlg.dataset.showing) openDetail(dlg.dataset.showing, true);
}

/** Open (or refresh) the detail window for one device. */
function openDetail(id, refreshOnly = false) {
  const d = state.devices.find((x) => x.id === id);
  const dlg = document.getElementById("detail");
  if (!d) { if (dlg.open) dlg.close(); return; }
  const scroll = dlg.scrollTop;
  // Not called data-device, so a click inside the window is never mistaken for a click on a bubble.
  dlg.dataset.showing = id;
  dlg.dataset.panel = d.area;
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
          <section id="settings-homeassistant" data-panel="software" aria-labelledby="homeassistant-title">${haForm(s.homeassistant)}</section>
          <section id="settings-qnap" data-panel="hardware" aria-labelledby="qnap-title">${qnapForm(s.qnap)}</section>
        </div>
      </div>
      <section id="settings-agents" data-panel="hardware" aria-labelledby="agents-title">
        <h3 id="agents-title">Windows agents</h3><p class="note">Loading…</p>
      </section>
      <section id="settings-types" data-panel="other" aria-labelledby="types-title">
        <h3 id="types-title">Device types</h3><p class="note">Loading…</p>
      </section>
      <section id="settings-wall" data-panel="overview" aria-labelledby="wall-title">
        <h3 id="wall-title">Wall screen</h3><p class="note">Loading…</p>
      </section>
      <section id="settings-signin" data-panel="network" aria-labelledby="signin-title">
        <h3 id="signin-title">Sign-in on site</h3><p class="note">Loading…</p>
      </section>
      <section class="tint-about backup" aria-labelledby="about-title">
        <div>
          <h3 id="about-title">Backup</h3>
          <p class="note">Download all these settings as a file to keep somewhere safe: addresses, ports, usernames and choices.
            Passwords, API keys and tokens are <strong>never</strong> included, so the file is safe to email or print.</p>
          <p class="note">Box Beacon v${esc(s.version)}, produced by Demi War Gods Software.</p>
        </div>
        <a class="btn primary" href="/api/settings/backup" download>Download settings backup</a>
      </section>
    </div>`;
  loadAgents();
  loadTypes();
  loadWall();
  loadSignin();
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
  if (now - pc.last_report <= agents.stale_seconds) return pill("ok", "Reporting");
  // A PC or laptop that's off is grey; a Windows Server that goes quiet is a fault.
  const device = state?.devices.find((d) => d.id === `pc:${pc.id}`);
  return device?.stage === "offline" ? pill("offline") : pill("crit", "Not reporting");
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

// ------------------------------------------------------------------ Device types in Settings
let types = null; // the latest answer from /api/device-types

/** The list of types to choose from, grouped by area. `pick` is the one already chosen. */
function typeOptions(pick, withAuto = false) {
  const groups = types.areas.map((a) => `<optgroup label="${esc(a.label)}">${types.types.filter((t) => t.area === a.key)
    .map((t) => `<option value="${esc(t.key)}" ${t.key === pick ? "selected" : ""}>${esc(t.label)}</option>`).join("")}</optgroup>`).join("");
  return (withAuto ? `<option value="auto">Automatic</option>` : "") + groups;
}
const typeLabel = (key) => types.types.find((t) => t.key === key)?.label || key;

/** Fetch the device types and draw that part of Settings. */
async function loadTypes() {
  try {
    types = await agentRequest("GET", "/api/device-types");
    drawTypes();
  } catch (err) {
    const section = document.getElementById("settings-types");
    if (section) section.innerHTML = `<h3 id="types-title">Device types</h3><p class="note">${pill("crit", "Not loaded")} ${esc(err.message)}. Close Settings and open it again.</p>`;
  }
}

/** Needs a type, change any device, your own rules, and how Box Beacon recognises devices. */
function drawTypes(message) {
  const section = document.getElementById("settings-types");
  if (!section || !types) return;
  const keep = section.querySelector("#type-find")?.value || "";
  const unsure = types.devices.filter((d) => !d.sure && !d.chosen);
  const row = (d, guess) => `<div class="type-row"><div><b>${esc(d.name)}</b>
      <span class="sub">${esc([d.how, d.model, d.address].filter(Boolean).join(" · "))}</span></div>
      <select class="pick ${guess ? "guess" : ""}" data-type-for data-was="${guess ? "" : esc(d.type)}" aria-label="Type for ${esc(d.name)}">${typeOptions(d.type, !guess)}</select>
      <input class="pick short" type="text" maxlength="5" data-short-for value="${d.short_chosen ? esc(d.short) : ""}"
        placeholder="${esc(d.short_auto)}" title="Short name in its bubble, up to 5 characters. Empty: ${esc(d.short_auto)}" aria-label="Short name for ${esc(d.name)}">
      <button type="button" class="btn ${guess ? "primary" : ""}" data-type-save="${esc(d.id)}">${guess ? "Use this" : "Save"}</button></div>`;
  const needs = unsure.length
    ? unsure.map((d) => row(d, true)).join("")
    : `<p class="note">${pill("ok", "All sorted")} Every device has a type.</p>`;
  const found = keep ? types.devices.filter((d) => `${d.name} ${d.address} ${d.model}`.toLowerCase().includes(keep.toLowerCase())).slice(0, 12) : [];
  const rules = types.rules.length
    ? types.rules.map((r, i) => `<div class="rule"><span>${esc(types.rule_fields[r.field])} <b>“${esc(r.value)}”</b> → ${esc(typeLabel(r.type))}</span>
        <button type="button" class="btn danger" data-rule-remove="${i}">Remove</button></div>`).join("")
    : `<p class="note">No rules yet.</p>`;
  const catalogue = types.catalogue.map((c) => `<tr><td><b>${esc(c.maker)}</b></td><td>${esc(c.examples)}</td><td>${esc(typeLabel(c.type))}</td><td class="sub">${esc(c.how)}</td></tr>`).join("");
  section.innerHTML = `<h3 id="types-title">Device types ${unsure.length ? pill("warn", `${unsure.length} to check`) : ""}</h3>
    <div class="sorted-sum"><b>${types.devices.length - unsure.length} of ${types.devices.length}</b>
      <span>devices sorted into tabs by themselves. Anything Box Beacon wasn't sure about is below with its best guess: pick a type and it's remembered.
        <b>Computers</b> and <b>Mobiles</b> go grey (Offline) when they're switched off; every other type flashes red (Down) when it stops answering,
        so give a PC that must stay on the type <b>Servers</b>. The small box beside each type is the short name in its bubble on the Overview (up to 5 characters); leave it empty for the one shown in grey.</span></div>
    <p class="note result" role="status" data-result="types"></p>
    <div><b style="font-size:13.5px">Needs a type</b>${needs}</div>
    <div class="form"><label>Change any device <input type="text" id="type-find" value="${esc(keep)}" placeholder="Find a device by name or address" autocomplete="off"></label>
      ${found.map((d) => row(d, false)).join("")}${keep && !found.length ? `<p class="note">No device matches.</p>` : ""}</div>
    <div><b style="font-size:13.5px">Your own rules</b> <span class="note">For anything Box Beacon can't recognise. Your rules win over its own guesses; a type you choose for one device wins over both.</span>
      ${rules}
      <form class="rule-form" id="rule-form" autocomplete="off" style="margin-top:8px">
        <select class="pick" name="field" aria-label="What the rule looks at">${Object.entries(types.rule_fields).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("")}</select>
        <input class="pick" type="text" name="value" maxlength="60" placeholder="e.g. cam or 192.168.20." aria-label="What to look for">
        <select class="pick" name="type" aria-label="Goes in">${typeOptions("camera")}</select>
        <button type="submit" class="btn primary">Add rule</button></form></div>
    <details class="more"><summary>How Box Beacon recognises devices</summary>
      <p class="note">Where a device comes from decides most types: a QNAP is Storage, Home Assistant is Automation, a PC agent is a Computer.
        UniFi models are recognised exactly. For anything else, these names are a best guess you can confirm above.</p>
      <table class="type-table"><thead><tr><th>Maker</th><th>Examples</th><th>Goes in</th><th>Recognised by</th></tr></thead><tbody>${catalogue}</tbody></table>
    </details>`;
  if (message) section.querySelector('[data-result="types"]').innerHTML = message;
  if (keep) { const box = section.querySelector("#type-find"); box.focus(); box.setSelectionRange(keep.length, keep.length); }
}

/** Save a change to device types, then redraw that part and the dashboard. */
async function typeAction(method, url, body, done) {
  const result = document.querySelector('[data-result="types"]');
  try {
    types = await agentRequest(method, url, body);
    drawTypes(done);
    refresh();
  } catch (err) {
    if (result) result.innerHTML = `${pill("crit", "Not saved")} ${esc(err.message)}`;
  }
}

// ------------------------------------------------------------------ Wall screen in Settings
let wall = null; // the latest answer from /api/wall

/**
 * The address to show for the wall screen. If this dashboard was opened at a local-network
 * address, use it; if it was opened through Cloudflare, that address won't work for the
 * wall screen, so say what to put instead.
 */
function wallAddress() {
  const host = location.hostname;
  const local = /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host) || /\.(local|lan|internal)$/.test(host)
    || (!host.includes(".") && host !== "localhost");
  const shownHost = local ? host : "BOX-BEACON-ADDRESS";
  // The HTTPS address must use a name or IP address in Box Beacon's certificate.
  const secureHost = wall.https_addresses.includes(host) ? host : (wall.https_addresses[0] || shownHost);
  const bracket = (h) => (h.includes(":") ? `[${h}]` : h);
  return { local, link: `http://${shownHost}:${wall.port}${wall.path}`,
           secure: `https://${bracket(secureHost)}:${wall.https_port}${wall.path}` };
}

/** The part of the wall screen's Settings that lets pages such as Home Assistant show it. */
function wallFramesPart() {
  const list = wall.frame_from;
  const suggest = wall.home_assistant && !list.includes(wall.home_assistant)
    ? `<button type="button" class="btn" data-wall-frame-add="${esc(wall.home_assistant)}">Add Home Assistant (${esc(wall.home_assistant)})</button>` : "";
  const https = !wall.https_on
    ? `<p class="note">${pill("warn", "HTTPS off")} If that page is opened at an <code>https://</code> address, it can only show the wall screen over HTTPS too:
        switch on the local HTTPS address in <a href="#" data-go-signin>Sign-in on site</a> first.</p>`
    : wall.https_problem ? `<p class="note">${pill("crit", "Problem")} ${esc(wall.https_problem)}</p>` : "";
  return `<b class="wall-sub">Show it inside another page</b>
    <p class="note">Other pages can't show the wall screen inside themselves unless you name them here, for example a
      Home Assistant dashboard with a <b>Webpage</b> card. One per line: an address with its port, such as
      <code>192.168.10.101:8123</code>. ${list.length ? "" : "None yet."}</p>
    <div class="form"><label>Pages allowed to show the wall screen
      <textarea id="wall-frames" rows="3" spellcheck="false" placeholder="192.168.10.101:8123">${esc(list.join("\n"))}</textarea></label></div>
    ${https}
    <p class="note result" role="status" data-result="wall-frames"></p>
    <div class="buttons">${suggest}<button type="button" class="btn primary" data-wall-frames>Save pages</button></div>`;
}

/** Fetch the wall screen's state and draw that part of Settings. */
async function loadWall() {
  try {
    wall = await agentRequest("GET", "/api/wall");
    drawWall();
  } catch (err) {
    const section = document.getElementById("settings-wall");
    if (section) section.innerHTML = `<h3 id="wall-title">Wall screen</h3>
      <p class="note">${pill("crit", "Not loaded")} Couldn't load this part (${esc(err.message)}). Close Settings and open it again.</p>`;
  }
}

/** Off: what it is and a button to switch it on. On: its address, the screens using it, and how to cut them off. */
function drawWall(message) {
  const section = document.getElementById("settings-wall");
  if (!section || !wall) return;
  const safety = `<ul class="note wall-safe">
      <li>No login is needed to look at it, so it shows <strong>names and colours only</strong>: no addresses, no details, nothing to press or change.</li>
      <li>It only opens on screens connected to your <strong>local network</strong>. Anything from the internet or through Cloudflare is refused.</li>
      <li>It has its own port, ${esc(wall.port)}. <strong>Never point a Cloudflare tunnel or a router port-forward at it.</strong></li>
    </ul>`;
  if (!wall.enabled) {
    section.innerHTML = `<h3 id="wall-title">Wall screen ${pill("unknown", "Off")}</h3>
      <p class="note">Show Box Beacon on a TV or a spare screen in your office, workshop or shop: the bubble circle, what needs attention and the last 24 hours, big enough to read across a room.</p>
      ${safety}
      <p class="note result" role="status" data-result="wall"></p>
      <div class="buttons"><button type="button" class="btn primary" data-wall="on">Switch on the wall screen</button></div>`;
  } else {
    const { local, link } = wallAddress();
    const state = wall.running ? pill("ok", "On") : pill("crit", "Port closed");
    const screens = wall.screens.length
      ? `<table class="type-table"><thead><tr><th>Screen</th><th>Address</th><th>Last seen</th></tr></thead><tbody>
          ${wall.screens.map((s) => `<tr><td>${esc(s.browser)}</td><td>${esc(s.address)}</td><td>${ago(s.seen)}</td></tr>`).join("")}</tbody></table>`
      : `<p class="note">No screen has opened it in the last day.</p>`;
    const { secure } = wallAddress();
    const secureBox = wall.https_running
      ? `<div class="form"><label>Or over HTTPS, for pages at an https:// address (the screen must trust Box Beacon's certificate)
          <input type="text" id="wall-link-https" readonly value="${esc(secure)}" spellcheck="false"></label></div>` : "";
    section.innerHTML = `<h3 id="wall-title">Wall screen ${state}</h3>
      ${wall.problem ? `<p class="note">${pill("crit", "Problem")} ${esc(wall.problem)}</p>` : ""}
      <div class="form"><label>Open this address on the TV or screen
        <input type="text" id="wall-link" readonly value="${esc(link)}" spellcheck="false"></label></div>
      ${secureBox}
      <p class="note">${local ? "Tap the box to select it." : `You opened this dashboard from outside your network, so use your Box Beacon's address on your local network in place of <code>BOX-BEACON-ADDRESS</code> (for example 192.168.1.10).`}
        Keep the address to yourself: anyone on your network who has it can look.</p>
      <b class="wall-sub">Screens seen in the last day</b>${screens}
      ${wallFramesPart()}
      ${safety}
      <p class="note result" role="status" data-result="wall">${message || ""}</p>
      <div class="buttons">
        <button type="button" class="btn" data-wall="new">New address</button>
        <button type="button" class="btn danger" data-wall="off">Switch off</button>
      </div>`;
  }
  if (message && !wall.enabled) section.querySelector('[data-result="wall"]').innerHTML = message;
}

/** The wall screen's buttons: switch on, switch off, new address. */
async function wallButton(button) {
  const what = button.dataset.wall;
  if (what === "new" && !confirm("Make a new address? Every screen using the old one stops showing Box Beacon until you open the new address on it.")) return;
  if (what === "off" && !confirm("Switch off the wall screen? Screens showing it will say it has been switched off.")) return;
  try {
    wall = what === "new" ? await agentRequest("POST", "/api/wall/new-address")
      : await agentRequest("PUT", "/api/wall", { enabled: what === "on" });
    drawWall(what === "on" ? `${pill("ok", "Switched on")} Open the address above on your TV.`
      : what === "new" ? `${pill("ok", "New address")} Old screens have been cut off. Open this address on the screens you want.`
      : `${pill("ok", "Switched off")} Its port is closed.`);
  } catch (err) {
    const result = document.querySelector('[data-result="wall"]');
    if (result) result.innerHTML = `${pill("crit", "Not changed")} ${esc(err.message)}. Try again, or restart Box Beacon.`;
  }
}

/** Save the pages allowed to show the wall screen. `add` puts one more on the list first. */
async function saveWallFrames(add) {
  const box = document.getElementById("wall-frames");
  // One per line (commas also work). Spaces are kept, so a mistyped entry is refused rather than split up.
  const allowed = box.value.split(/[\n,]+/).map((line) => line.trim()).filter(Boolean);
  if (add && !allowed.includes(add)) allowed.push(add);
  const result = document.querySelector('[data-result="wall-frames"]');
  try {
    wall = await agentRequest("PUT", "/api/wall/frames", { allowed });
    drawWall();
    const shown = document.querySelector('[data-result="wall-frames"]');
    shown.innerHTML = wall.frame_from.length
      ? `${pill("ok", "Saved")} ${esc(wall.frame_from.join(", "))} can show the wall screen. Reload that page to see it.`
      : `${pill("ok", "Saved")} No other page can show the wall screen.`;
  } catch (err) {
    if (result) result.innerHTML = `${pill("crit", "Not saved")} ${esc(err.message)}`;
  }
}

// ------------------------------------------------------------------ Sign-in on site in Settings
let signin = null; // the latest answer from /api/signin

/** Fetch the sign-in settings and draw that part of Settings. */
async function loadSignin() {
  try {
    signin = await agentRequest("GET", "/api/signin");
    drawSignin();
  } catch (err) {
    const section = document.getElementById("settings-signin");
    if (section) section.innerHTML = `<h3 id="signin-title">Sign-in on site</h3>
      <p class="note">${pill("crit", "Not loaded")} Couldn't load this part (${esc(err.message)}). Close Settings and open it again.</p>`;
  }
}

/** A box showing text to copy: tapping it selects it all. */
const copyBox = (value, label) =>
  `<input type="text" class="copy" readonly value="${esc(value)}" aria-label="${esc(label)}" spellcheck="false">`;

/** Part 1, the local HTTPS address; part 2, Microsoft Entra sign-in. */
function drawSignin(message, where) {
  const section = document.getElementById("settings-signin");
  if (!section || !signin) return;
  const { https, entra } = signin;
  const suggest = /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(location.hostname) ? location.hostname : "";
  const addresses = https.addresses.join("\n") || suggest;
  const httpsState = !https.enabled ? pill("unknown", "Off") : https.running ? pill("ok", "On") : pill("crit", "Port closed");
  const entraState = entra.ready ? pill("ok", "On") : entra.enabled ? pill("warn", "Needs HTTPS") : pill("unknown", "Off");
  const expires = https.expires ? new Date(https.expires * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "";
  const trust = `<details class="more"><summary>How to make devices trust it (stops the browser warning)</summary>
      <ol class="note steps">
        <li><b>Windows:</b> open the downloaded file, choose <b>Install Certificate</b> → <b>Local Machine</b> → <b>Place all certificates in the following store</b> → <b>Trusted Root Certification Authorities</b>.</li>
        <li><b>Mac:</b> open the file; in Keychain Access double-click <b>Box Beacon local CA</b> → <b>Trust</b> → <b>Always Trust</b>.</li>
        <li><b>iPhone and iPad:</b> open the file, then <b>Settings → General → VPN & Device Management</b> to install it, then <b>Settings → General → About → Certificate Trust Settings</b> and switch it on.</li>
        <li><b>Android:</b> <b>Settings → Security → Encryption & credentials → Install a certificate → CA certificate</b>.</li>
        <li><b>Many PCs (MSPs):</b> push it as a trusted root certificate with Intune or group policy.</li>
      </ol>
      <p class="note">Check the fingerprint matches what your device shows: <code>${esc(https.fingerprint)}</code></p></details>`;
  const httpsPart = `<div class="signin-part">
      <b class="wall-sub">1. Local HTTPS address ${httpsState}</b>
      <p class="note">Box Beacon on your network over HTTPS, with its own certificate. Microsoft only signs people in to https addresses, so this comes first.</p>
      ${https.problem ? `<p class="note">${pill("crit", "Problem")} ${esc(https.problem)}</p>` : ""}
      <form class="form" id="https-form" autocomplete="off">
        <label>Addresses people use to reach Box Beacon on site
          <textarea name="addresses" rows="2" placeholder="192.168.10.50&#10;boxbeacon.local">${esc(addresses)}</textarea>
          <span class="note">One per line: its IP address, and any name your network gives it. No port.</span></label>
        <div class="buttons">
          <button type="submit" class="btn primary">${https.enabled ? "Save" : "Save and switch on"}</button>
          ${https.enabled ? `<button type="button" class="btn danger" data-signin="https-off">Switch off</button>` : ""}
        </div>
      </form>
      <p class="note result" role="status" data-result="https">${where === "https" ? message : ""}</p>
      ${https.enabled ? `<p class="note">Open it at: ${https.links.map((l) => `<a href="${esc(l)}" target="_blank" rel="noopener">${esc(l)}</a>`).join(" · ")}
          ${expires ? ` · certificate renews itself before ${esc(expires)}` : ""}</p>
        <p class="note"><a class="btn" href="/api/signin/certificate" download>Download certificate</a></p>${trust}` : ""}
    </div>`;
  const redirects = entra.redirects.length
    ? entra.redirects.map((r) => copyBox(r, "Redirect URI")).join("")
    : `<span class="note">Save the local HTTPS addresses first; the redirect URIs to copy will show here.</span>`;
  const entraPart = `<div class="signin-part">
      <b class="wall-sub">2. Sign in with Microsoft ${entraState}</b>
      <p class="note">People sign in with their Microsoft work account on the local HTTPS address. Through Cloudflare, Cloudflare Access does the sign-in as before. The Box Beacon password still works on the plain address (port 8080), so you can always get in.</p>
      <details class="more"><summary>Set up the app in Microsoft Entra (5 minutes)</summary>
        <ol class="note steps">
          <li>In the Microsoft Entra admin centre, open <b>App registrations → New registration</b>. Name it <b>Box Beacon</b> and choose <b>Accounts in this organizational directory only</b>.</li>
          <li>Under <b>Redirect URI</b>, pick <b>Web</b> and paste the first address below. Then, in <b>Authentication</b>, add the others.</li>
          <li>Open <b>Certificates & secrets → New client secret</b>. Copy its <b>Value</b> straight away; Microsoft only shows it once. Note when it expires.</li>
          <li>On the <b>Overview</b> page, copy the <b>Directory (tenant) ID</b> and the <b>Application (client) ID</b> into the boxes below.</li>
          <li>Optional: in <b>Enterprise applications → Box Beacon → Properties</b>, set <b>Assignment required</b> to Yes, then choose who may sign in under <b>Users and groups</b>.</li>
        </ol></details>
      <div class="form"><label>Redirect URIs to add in Entra ${redirects}</label></div>
      <form class="form" id="entra-form" autocomplete="off">
        <label>Directory (tenant) ID <input type="text" name="tenant" value="${esc(entra.tenant)}" placeholder="1a2b3c4d-…" spellcheck="false"></label>
        <label>Application (client) ID <input type="text" name="client_id" value="${esc(entra.client_id)}" placeholder="5e6f7a8b-…" spellcheck="false"></label>
        <label>Client secret value <input type="password" name="secret" autocomplete="new-password"
          placeholder="${entra.secret_set ? "Saved. Leave empty to keep it" : "Paste the secret's Value"}"></label>
        <label>Who may sign in <textarea name="allowed" rows="2" placeholder="Leave empty for anyone in your organisation">${esc(entra.allowed.join("\n"))}</textarea>
          <span class="note">Optional: one per line, an email (sam@example.com) or everyone at a domain (@example.com).</span></label>
        <label class="toggle"><input type="checkbox" name="enabled" ${entra.enabled ? "checked" : ""}> Switch on Microsoft sign-in</label>
        <div class="buttons">
          <button type="submit" class="btn primary">Save</button>
          ${entra.tenant || entra.secret_set ? `<button type="button" class="btn danger" data-signin="entra-clear">Clear</button>` : ""}
          ${entra.ready && https.links.length ? `<a class="btn" href="${esc(https.links[0])}auth/signin" target="_blank" rel="noopener">Try signing in</a>` : ""}
        </div>
      </form>
      <p class="note result" role="status" data-result="entra">${where === "entra" ? message : ""}</p>
    </div>`;
  section.innerHTML = `<h3 id="signin-title">Sign-in on site</h3>${httpsPart}${entraPart}`;
}

/** Save one part of Sign-in on site, then redraw it with the result. */
async function signinAction(method, url, body, where, done) {
  try {
    signin = await agentRequest(method, url, body);
    drawSignin(done, where);
  } catch (err) {
    const result = document.querySelector(`[data-result="${where}"]`);
    if (result) result.innerHTML = `${pill("crit", "Not saved")} ${esc(err.message)}`;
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
  if (ev.target.id === "https-form") {
    ev.preventDefault();
    signinAction("PUT", "/api/signin/https", { enabled: true, addresses: ev.target.addresses.value }, "https",
      `${pill("ok", "Saved")} The HTTPS address is on. Download the certificate below to stop browser warnings.`);
  }
  if (ev.target.id === "entra-form") {
    ev.preventDefault();
    const f = ev.target;
    signinAction("PUT", "/api/signin/entra", { enabled: f.enabled.checked, tenant: f.tenant.value, client_id: f.client_id.value,
      secret: f.secret.value, allowed: f.allowed.value }, "entra",
      f.enabled.checked ? `${pill("ok", "Saved")} Microsoft sign-in is on. Press <b>Try signing in</b> to check it.` : `${pill("ok", "Saved")} Saved, but switched off.`);
  }
  if (ev.target.id === "rule-form") {
    ev.preventDefault();
    const f = ev.target;
    typeAction("POST", "/api/device-types/rules", { field: f.field.value, value: f.value.value, type: f.type.value },
      `${pill("ok", "Rule added")} Matching devices have moved.`);
  }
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
  const typeSave = ev.target.closest("[data-type-save]");
  if (typeSave) {
    const id = typeSave.dataset.typeSave;
    // Read this row's own boxes: the same device can be listed twice (Needs a type, and a search).
    const row = typeSave.closest(".type-row");
    const pick = row.querySelector("[data-type-for]");
    const choice = pick.value;
    const short = row.querySelector("[data-short-for]").value.trim();
    // Only send the type when it was picked or changed, so changing just the short name
    // never pins a device that Box Beacon is sorting by itself.
    const body = { short };
    if (choice !== pick.dataset.was) body.type = choice;
    const moved = !("type" in body) ? `${pill("ok", "Saved")}`
      : choice === "auto" ? `${pill("ok", "Saved")} Sorted automatically again.` : `${pill("ok", "Saved")} Moved to ${esc(typeLabel(choice))}.`;
    typeAction("PUT", `/api/device-types/devices/${encodeURIComponent(id)}`, body,
      moved + (short ? ` Its bubble shows ${esc(short.toUpperCase())}.` : " Its bubble uses the automatic short name."));
  }
  const ruleRemove = ev.target.closest("[data-rule-remove]");
  if (ruleRemove) typeAction("DELETE", `/api/device-types/rules/${ruleRemove.dataset.ruleRemove}`, null, `${pill("ok", "Removed")}`);
  const agentsButton = ev.target.closest("[data-agents]");
  if (agentsButton) agentButton(agentsButton);
  const signinPressed = ev.target.closest("[data-signin]");
  if (signinPressed?.dataset.signin === "https-off" && confirm("Switch off the HTTPS address? Microsoft sign-in stops working until it's back on.")) {
    signinAction("PUT", "/api/signin/https", { enabled: false }, "https", `${pill("ok", "Switched off")} Its port is closed.`);
  }
  if (signinPressed?.dataset.signin === "entra-clear" && confirm("Clear the Microsoft sign-in settings, secret included?")) {
    signinAction("DELETE", "/api/signin/entra", null, "entra", `${pill("ok", "Cleared")}`);
  }
  if (ev.target.classList?.contains("copy")) ev.target.select();
  const wallPressed = ev.target.closest("[data-wall]");
  if (wallPressed) wallButton(wallPressed);
  const framesSave = ev.target.closest("[data-wall-frames]");
  if (framesSave) saveWallFrames();
  const frameAdd = ev.target.closest("[data-wall-frame-add]");
  if (frameAdd) saveWallFrames(frameAdd.dataset.wallFrameAdd);
  const goSignin = ev.target.closest("[data-go-signin]");
  if (goSignin) {
    ev.preventDefault();
    document.getElementById("settings-signin")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  if (ev.target.id === "wall-link") ev.target.select();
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
  const sub = ev.target.closest("[data-subtab]");
  if (sub) { location.hash = sub.dataset.subtab; return; }

  // A chip above the circle: show only that stage, or everything again.
  const filter = ev.target.closest("[data-filter]");
  if (filter) {
    const chosen = filter.dataset.filter;
    stageFilter = chosen === "all" || chosen === stageFilter ? null : chosen;
    render();
    return;
  }
  if (ev.target.closest("[data-more]")) { showAllProblems = true; render(); return; }
  if (ev.target.closest("[data-clear-search]")) { searchText = ""; document.getElementById("search").value = ""; render(); return; }

  // The problems button at the top: open the Overview showing the worst problems.
  if (ev.target.closest("#overall")) {
    const worst = ev.target.closest("#overall").dataset.stage;
    stageFilter = RANK[worst] >= RANK.warn ? worst : null;
    if (route().area) location.hash = "overview";
    else render();
    document.getElementById("main").focus({ preventScroll: true });
    return;
  }

  // Close first: buttons inside the detail window must never reopen it.
  if (ev.target.closest("[data-close]")) { ev.target.closest("dialog")?.close(); return; }

  const opener = ev.target.closest(".prob[data-device], .b[data-device]");
  if (opener) { openDetail(opener.dataset.device); return; }

  const forget = ev.target.closest("[data-forget]");
  if (forget && confirm("Forget this agent? It will come back if it reports again.")) {
    await fetch(`/api/devices/${encodeURIComponent(forget.dataset.forget)}`, { method: "DELETE" });
    document.getElementById("detail").close();
    refresh();
  }
});

// Finding a device in Settings → Device types redraws the matches as you type.
document.getElementById("settings").addEventListener("input", (ev) => {
  if (ev.target.id === "type-find") drawTypes();
});

// Bubbles are buttons too: Enter or Space opens the device.
document.addEventListener("keydown", (ev) => {
  const bubble = ev.target.closest?.(".b[data-device]");
  if (bubble && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); openDetail(bubble.dataset.device); }
});

document.getElementById("detail").addEventListener("click", (ev) => {
  if (ev.target.id === "detail") ev.target.close(); // click outside the card closes it
});
document.getElementById("detail").addEventListener("close", (ev) => delete ev.target.dataset.showing);

document.addEventListener("change", (ev) => {
  if (ev.target.id === "only-problems") { onlyProblems = ev.target.checked; render(); }
});

// Typing in the search box shows matching devices from every area (or narrows the open area).
document.getElementById("search").addEventListener("input", (ev) => {
  searchText = ev.target.value.trim();
  render();
});

// Left and right arrow keys move between the top tabs, as people expect from a tab row.
document.getElementById("tabs").addEventListener("keydown", (ev) => {
  if (ev.key !== "ArrowLeft" && ev.key !== "ArrowRight") return;
  const buttons = [...document.querySelectorAll("#tabs [data-tab]")];
  const now = buttons.findIndex((b) => b.getAttribute("aria-selected") === "true");
  const next = buttons[(now + (ev.key === "ArrowRight" ? 1 : -1) + buttons.length) % buttons.length];
  ev.preventDefault();
  location.hash = next.dataset.tab;
});

window.addEventListener("hashchange", () => {
  // Moving to another tab (for example with the Back button) closes any open detail window.
  const dlg = document.getElementById("detail");
  if (dlg.open) dlg.close();
  showAllProblems = false;
  render();
  window.scrollTo(0, 0);
  const open = document.querySelector('#tabs [aria-selected="true"]');
  if (document.activeElement?.closest?.("#tabs")) open?.focus();
  document.querySelector('#subtabs [aria-selected="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
// A taller or shorter window fits a different number of problems on the Overview.
let resizing = null;
window.addEventListener("resize", () => { clearTimeout(resizing); resizing = setTimeout(render, 200); });

refresh();
