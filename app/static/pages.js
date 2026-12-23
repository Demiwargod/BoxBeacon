/*
  Box Beacon dashboard - the pages for dealing with problems.

  What it does: Issues (the small help desk), Downtime (planned work and
  mutes), New devices (what the network scan found, and how to add it) and
  Certificates (how long each website's has left).
  What uses it: app/static/index.html, after app.js. Each page adds itself to
  PAGES, and each form to FORMS, both in app.js.
  What it needs: app.js for the shared helpers, and the server's /api/issues,
  /api/maintenance, /api/scan and /api/certificates.
*/
"use strict";

// ------------------------------------------------------------------ Issues
let desk = null;        // the latest list from /api/issues
let openIssue = null;   // the issue being read, with its story
let lookedFor = "";     // the number of the issue last asked for
let issueShow = "open"; // which list is shown: "open", "muted" or "resolved"
/** The list an issue is in. */
const listOf = (i) => (i.status === "resolved" ? "resolved" : i.quiet ? "muted" : "open");

const LEVEL_NAMES = { warn: "Warning", crit: "Critical", down: "Down" };
/** How an issue is shown: like its device on the Overview, so a critical one left over 8 hours is purple there and here. */
function issueStage(issue) {
  if (issue.status === "resolved") return "ok";
  if (issue.level !== "crit") return issue.level;
  return (Date.now() / 1000 - (issue.crit_since || issue.opened)) / 3600 >= state.timing.purple_hours ? "purple" : "crit";
}
const issuePill = (issue) => (issue.status === "resolved" ? pill("ok", "Resolved") : pill(issueStage(issue)));
/** What's wrong in a line, e.g. "Disk /data: 97% of 4.0 TB". */
const issueWords = (issue) => (issue.level === "down" ? issue.detail || "Not answering" : `${issue.check_name.replace(/:$/, "")}: ${issue.detail}`);
/** A colour for someone's initial, always the same for the same name. */
const faceColour = (name) => ["#3a4f6d", "#28824c", "#5f3dc4", "#8a4b12", "#1f6f8b", "#9a2f5c"][hashOf(name) % 6];

PAGES.issues = {
  async load(id) {
    const [list, one] = await Promise.all([ask("GET", "/api/issues"), id ? ask("GET", `/api/issues/${encodeURIComponent(id)}`).catch(() => null) : null]);
    desk = list;
    if (parts()[1] !== id) return; // another was chosen while this one was on its way
    openIssue = one;
    // Following a link to an issue shows the list it's in. After that, the buttons decide.
    if (one && lookedFor !== id) issueShow = listOf(one);
    lookedFor = id;
  },
  /** The list on the left, the chosen issue on the right. On a phone, one or the other. */
  draw(id) {
    const head = `<header class="head"><div><h1>Issues</h1><p>${can.change ? "Every problem lands here. Comment on it, mute it or resolve it." : "Every problem lands here, with what's being done about it."}</p></div>${searchBox("Device, problem or number")}</header>`;
    if (!desk) return `${head}<p class="empty">Loading…</p>`;
    const groups = {
      open: desk.issues.filter((i) => listOf(i) === "open"),
      muted: desk.issues.filter((i) => listOf(i) === "muted"),
      resolved: desk.issues.filter((i) => listOf(i) === "resolved"),
    };
    const button = (key, label) => `<button type="button" class="btn" data-issues="${key}" aria-pressed="${issueShow === key}">${label} <span class="muted">${groups[key].length}</span></button>`;
    const find = (i) => !searchText || `${i.id} ${i.device_name} ${i.check_name} ${i.detail} ${i.owner}`.toLowerCase().includes(searchText.toLowerCase());
    const shown = groups[issueShow].filter(find);
    const list = shown.map((i) => `<a class="issue" href="#issues/${i.id}"${String(i.id) === id ? ' aria-current="true"' : ""}>
        <span class="top"><span>${issuePill(i)}${i.returned && i.status === "open" ? pill("info", "Returned") : ""}</span><span class="s">${i.status === "open" ? lasted(i.opened) : when(i.closed)}</span></span>
        <b>${esc(i.device_name)}</b><span>${esc(issueWords(i))}</span>
        <span class="s">${i.id} · ${esc(i.owner || "Nobody yet")}${i.comments ? ` · ${plural(i.comments, "comment")}` : ""}${i.quiet ? ` · quiet until ${until(i.quiet.until)}` : ""}</span></a>`).join("");
    const none = searchText ? "Nothing matches." : { open: "No open issues. A problem appears here once it has lasted 2 minutes.", muted: "Nothing is muted.", resolved: "Nothing has been resolved in the last 30 days." }[issueShow];
    return `${head}<div class="chips" role="group" aria-label="Show">${button("open", "Open")}${button("muted", "Muted")}${button("resolved", "Resolved, last 30 days")}</div>
      <div class="issues${id ? " one" : ""}"><section class="box list" aria-label="Issues">${list || `<p class="empty">${none}</p>`}</section>
      ${id ? issueDetail(openIssue, id) : `<section class="box empty only-large"><h2>Choose an issue</h2>Its story, comments and buttons appear here.</section>`}</div>`;
  },
};

/** One issue: what it is, its buttons, its story and a box to add to it. */
function issueDetail(issue, id) {
  const back = `<a class="back only-small" href="#issues">${picture("back", 15)}All issues</a>`;
  if (!issue || String(issue.id) !== id) return `<section class="box pad">${back}<p class="empty">${lookedFor === id ? "That issue isn't here any more." : "Loading…"}</p></section>`;
  const open = issue.status === "open", device = state.devices.find((d) => d.id === issue.device_id);
  const buttons = !can.change ? "" : open
    ? `${muteButton("issue", String(issue.id), issue.quiet)}<button type="button" class="btn primary" data-issue-do="resolve">Resolve</button>`
    : `<button type="button" class="btn" data-issue-do="reopen">Open again</button>`;
  const line = (s) => (s.kind === "note" ? `<li class="auto"><span>${esc(s.text)}, ${when(s.ts)}</span></li>`
    : `<li><span class="face" style="background:${faceColour(s.who)}" aria-hidden="true">${esc(s.who[0]?.toUpperCase() || "?")}</span><div><span class="by"><b>${esc(s.who)}</b> <span class="s" style="display:inline">${when(s.ts)}</span></span>
${esc(s.kind === "resolved" ? "Resolved this issue" : s.text)}</div></li>`);
  const fact = (k, v) => `<div><dt>${k}</dt><dd>${v}</dd></div>`;
  const earlier = issue.earlier.map((e) => `<a href="#issues/${e.id}">${when(e.opened)}</a>`).join(", ");
  const people = desk.people.map((p) => `<option${p === issue.owner ? " selected" : ""}>${esc(p)}</option>`).join("");
  const add = can.change ? `<form class="form" data-form="comment"><label>Add a comment<textarea class="in" name="text" rows="3" maxlength="4000" placeholder="What did you find or do?"></textarea></label>
      <div class="buttons"><button class="btn primary">Add comment</button>${open ? `<label class="sr" for="owner">Looked after by</label><select class="pick" id="owner" style="width:auto"><option value="">Nobody yet</option>${people}</select>` : ""}</div></form>` : "";
  const after = !open && issue.closed_by !== "Box Beacon" ? `<p class="good">Resolved by ${esc(issue.closed_by)}. If it's still wrong an hour later, or it happens again, a new alert is sent and this issue opens again with its story.</p>` : "";
  return `<section class="box pad" style="display:flex;flex-direction:column;gap:18px" aria-labelledby="issue-title">${back}
    <div class="head" style="align-items:flex-start"><div><span class="muted">Issue ${issue.id}</span><h2 id="issue-title" style="font-size:20px;margin:2px 0 6px">${esc(issue.device_name)}: ${esc(issueWords(issue))}</h2>
      <span class="buttons muted">${issuePill(issue)}${issue.returned ? pill("info", issue.returned === 1 ? "Returned once" : `Returned ${issue.returned} times`) : ""}<span>${open ? `open for ${lasted(issue.opened)}` : `${when(issue.closed)}, by ${esc(issue.closed_by)}`}</span></span></div>
      <div class="buttons">${buttons}</div></div>${after}
    <dl class="row">${fact("Device", device ? `<a href="${deviceLink(device.id)}">${esc(device.name)}</a>` : /^(cert|cloud):/.test(issue.device_id) ? `<a href="#${issue.device_id.startsWith("cert:") ? "certificates" : issue.check_name === "Monthly budget" ? "cloud/costs" : "cloud"}">${esc(issue.device_name)}</a>` : esc(issue.device_name))}
      ${fact("How bad", LEVEL_NAMES[issue.level])}${fact("Looked after by", esc(issue.owner || "Nobody yet"))}${fact("Started", when(issue.opened))}${earlier ? fact("Seen before", earlier) : ""}</dl>
    <ul class="story">${issue.story.map(line).join("")}</ul>${add}</section>`;
}

FORMS.comment = async (form) => {
  if (!form.text.value.trim()) throw new Error("Type a comment first.");
  openIssue = await ask("POST", `/api/issues/${parts()[1]}/comment`, { text: form.text.value });
  render();
  loadPage(true);
};

/** Change the open issue, show the answer, and bring the menu's number up to date. */
async function issueDo(what, body, done) {
  const answer = await tryTo("POST", `/api/issues/${parts()[1]}/${what}`, body || {}, done);
  if (!answer) return;
  openIssue = answer;
  if (what === "resolve") issueShow = "resolved";
  if (what === "reopen") issueShow = "open";
  refresh();
  loadPage();
}

// ------------------------------------------------------------------ Maintenance, Downtime
let plan = null; // the latest answer from /api/maintenance
// Each window's colours in the week: [background, ink]. Decoration only: every block has its name on it.
const SHADES = [["#dbe6fa", "#1f4fae"], ["#e6dffa", "#5230b0"], ["#fbe3a4", "#6b4900"], ["#d9efe2", "#1d6439"], ["#f9dcd9", "#a82722"], ["#d6ecf2", "#1b5566"]];
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const HOUR = 3600;

/** The next 7 days as columns, midnight at the top, with a block for each window. */
function weekView() {
  const midnight = (offset) => { const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + offset); return d; };
  const height = 8; // pixels for an hour
  const names = [], columns = [];
  for (let i = 0; i < 7; i++) {
    const start = midnight(i).getTime() / 1000, end = midnight(i + 1).getTime() / 1000;
    names.push(`<span class="dayname${i ? "" : " today"}">${midnight(i).toLocaleDateString([], { weekday: "short", day: "numeric" })}</span>`);
    const blocks = plan.windows.flatMap((w) => w.week.filter(([from, to]) => from < end && to > start).map(([from, to]) => {
      const top = Math.max(0, (from - start) / HOUR) * height, bottom = Math.min(24, (to - start) / HOUR) * height, [back, ink] = shade(w.id);
      return `<div class="slot" title="${esc(w.name)}: ${esc(w.when)}" style="top:${Math.min(top, 172)}px;height:${Math.max(bottom - top, 20)}px;background:${back};color:${ink}">${esc(w.name)}</div>`;
    })).join("");
    const now = i ? "" : `<div class="now" style="top:${((Date.now() / 1000 - start) / HOUR) * height}px" title="Now"></div>`;
    columns.push(`<div class="col">${blocks}${now}</div>`);
  }
  const hours = [0, 6, 12, 18].map((h) => `<span style="top:${h ? h * height : 7}px">${String(h).padStart(2, "0")}:00</span>`).join("");
  return `<div class="scroll"><div class="week"><span></span>${names.join("")}<div class="hours-col">${hours}</div>${columns.join("")}</div></div>`;
}
/** A window's colours: by its place in the list, so they stay the same from day to day. */
const shade = (id) => SHADES[[...plan.windows].map((w) => w.id).sort().indexOf(id) % SHADES.length];

PAGES.downtime = {
  async load() { plan = await ask("GET", "/api/maintenance"); },
  /** The week, what's planned, what's muted, and a quick way to mute something. */
  draw() {
    const button = can.change ? `<button type="button" class="btn primary" data-plan="">Plan downtime</button>` : "";
    const head = `<header class="head"><div><h1>Downtime</h1><p>Planned work and mutes. Checks carry on; only the alerts stop.</p></div>${button}</header>`;
    if (!plan) return `${head}<p class="empty">Loading…</p>`;
    const rows = plan.windows.map((w) => `<tr><th scope="row"><i class="swatch" style="background:${shade(w.id)[0]}"></i>${esc(w.name)}</th><td>${esc(w.covers.join(", "))}</td><td>${esc(w.when)}</td>
        <td class="nowrap">${w.on_until ? pill("info", `On until ${until(w.on_until)}`) : w.next ? new Date(w.next * 1000).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }) : "Finished"}</td>
        <td class="r">${can.change ? `<button type="button" class="text" data-plan="${esc(w.id)}" aria-label="Change ${esc(w.name)}">Change</button>` : ""}</td></tr>`).join("");
    const planned = rows ? `<div class="scroll"><table style="min-width:680px"><thead><tr><th scope="col">Name</th><th scope="col">Covers</th><th scope="col">When</th><th scope="col">Next</th><th scope="col"><span class="sr">Change</span></th></tr></thead><tbody>${rows}</tbody></table></div>`
      : `<p class="empty">Nothing planned. ${can.change ? "Press Plan downtime to add backups, updates or anything else that would set off alerts." : ""}</p>`;
    const mutes = plan.mutes.map((m) => `<tr><th scope="row">${esc(m.name)}<span class="s">Muted by ${esc(m.who)} at ${clock(m.started)}${m.note ? `. “${esc(m.note)}”` : ""}</span></th><td class="nowrap"><b>until ${clock(m.until)}</b></td>
        <td class="r">${can.change ? `<button type="button" class="btn small" data-unmute="${m.id}">Unmute</button>` : ""}</td></tr>`).join("");
    const choose = `<optgroup label="Everything"><option value="all:">Everything</option></optgroup><optgroup label="Areas">${state.areas.map((a) => `<option value="area:${esc(a.key)}">All of ${esc(a.label)}</option>`).join("")}</optgroup>
      <optgroup label="Devices">${[...state.devices].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })).map((d) => `<option value="device:${esc(d.id)}">${esc(d.name)}</option>`).join("")}</optgroup>`;
    const quick = can.change ? `<section class="box pad" style="flex:1 1 380px"><form class="form" data-form="mute"><h2>Mute something now</h2>
        <label>What<select name="what"><option value="">Choose a device or area</option>${choose}</select></label>
        <fieldset><legend>For how long</legend><div class="chips">${[1, 2, 4, 8].map((h) => `<label class="toggle"><input type="radio" name="hours" value="${h}" ${h === 2 ? "checked" : ""}> ${h} h</label>`).join("")}</div></fieldset>
        <label>Why <small>Optional. Shown to everyone.</small><input type="text" name="note" maxlength="200" placeholder="Replacing the switch"></label>
        <div class="buttons"><button class="btn primary">${picture("mute", 16)}Mute</button></div></form></section>` : "";
    return `${head}<section class="box pad"><div class="title" style="padding:0 0 12px"><h2>The next 7 days</h2><span>the red line is now</span></div>${weekView()}</section>
      <section class="box"><h2>Planned</h2>${planned}</section>
      <div class="cols even"><section class="box" style="flex:1 1 380px"><h2>Muted now</h2>${mutes ? `<table><tbody>${mutes}</tbody></table>` : `<p class="empty">Nothing is muted.</p>`}
        <p class="foot-note">A mute lasts 8 hours at most. If it's still wrong when the mute ends, the alert comes back by itself.</p></section>${quick}</div>`;
  },
};

FORMS.mute = async (form) => {
  if (!form.what.value) throw new Error("Choose what to mute first.");
  const cut = form.what.value.indexOf(":"), hours = Number(form.hours.value);
  await ask("POST", "/api/mutes", { kind: form.what.value.slice(0, cut), id: form.what.value.slice(cut + 1), hours, note: form.note.value });
  say(`Muted until ${until(Date.now() / 1000 + hours * 3600)}`);
  delete form.dataset.changed;
  refresh();
  loadPage();
};

/** The window for planning downtime, or changing it. `start` fills in a new one, when it's planned from the Updates page. */
function planWindow(id, start = null) {
  const w = plan.windows.find((x) => x.id === id) || start || { name: "", repeat: "weekly", days: [1], start: "04:00", end: "06:00", targets: [], nth: 1, weekday: 0, date: "" };
  const has = (kind, target) => w.targets.some((t) => t.kind === kind && (kind === "all" || t.id === target));
  const tick = (kind, target, label) => `<label class="toggle"><input type="checkbox" name="target" value="${esc(`${kind}:${target}`)}" ${has(kind, target) ? "checked" : ""}> ${esc(label)}</label>`;
  const option = (value, label, now) => `<option value="${value}" ${String(now) === String(value) ? "selected" : ""}>${label}</option>`;
  openWindow(id ? `Change ${w.name}` : "Plan downtime", `<form class="form" data-form="plan"><input type="hidden" name="id" value="${esc(id || "")}">
    <label>Name<input type="text" name="name" maxlength="60" required value="${esc(w.name)}" placeholder="Windows updates"></label>
    <fieldset><legend>What it covers</legend><div class="targets">${tick("all", "", "Everything")}${state.areas.map((a) => tick("area", a.key, `All of ${a.label}`)).join("")}
      ${[...state.devices].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })).map((d) => tick("device", d.id, d.name)).join("")}</div></fieldset>
    <label>How often<select name="repeat">${option("once", "Once", w.repeat)}${option("daily", "Every day", w.repeat)}${option("weekly", "On chosen days of the week", w.repeat)}${option("monthly", "Once a month", w.repeat)}</select></label>
    <label data-for="once">Date<input type="date" name="date" value="${esc(w.date || "")}"></label>
    <fieldset data-for="weekly"><legend>Days</legend><div class="chips">${DAYS.map((d, i) => `<label class="toggle"><input type="checkbox" name="days" value="${i}" ${(w.days || []).includes(i) ? "checked" : ""}> ${d.slice(0, 3)}</label>`).join("")}</div></fieldset>
    <div class="pair" data-for="monthly"><label>Which<select name="nth">${["First", "Second", "Third", "Fourth", "Last"].map((n, i) => option(i + 1, n, w.nth)).join("")}</select></label>
      <label>Day<select name="weekday">${DAYS.map((d, i) => option(i, d, w.weekday)).join("")}</select></label></div>
    <div class="pair"><label>Starts<input type="time" name="start" required value="${esc(w.start)}"></label><label>Ends<input type="time" name="end" required value="${esc(w.end)}"><small>Earlier than the start means the next morning.</small></label></div>
    <div class="buttons"><button class="btn primary">Save</button><button type="button" class="btn" data-window-close>Cancel</button>${id ? `<button type="button" class="btn danger" data-plan-remove="${esc(id)}">Remove</button>` : ""}</div></form>`);
  planParts();
}
/** Show only the boxes that go with how often it happens. */
function planParts() {
  const form = document.querySelector('[data-form="plan"]');
  form?.querySelectorAll("[data-for]").forEach((part) => { part.hidden = part.dataset.for !== form.repeat.value; });
}
FORMS.plan = async (form) => {
  const ticked = (name) => [...form.querySelectorAll(`[name="${name}"]:checked`)].map((box) => box.value);
  plan = await ask("PUT", "/api/maintenance", {
    id: form.id.value || undefined, name: form.name.value, repeat: form.repeat.value, date: form.date.value, days: ticked("days").map(Number),
    nth: Number(form.nth.value), weekday: Number(form.weekday.value), start: form.start.value, end: form.end.value,
    targets: ticked("target").map((t) => ({ kind: t.slice(0, t.indexOf(":")), id: t.slice(t.indexOf(":") + 1) })) });
  say("Saved");
  render();
};

// ------------------------------------------------------------------ New devices
let found = null;       // the latest answer from /api/scan
let adding = "";        // the address of the one being added, or a kind picked by hand ("windows", "mac", "linux", "watch")
let added = null;       // what the server gave back after adding: a line to paste, or that it's being watched
let showIgnored = false;
const STEPS = { windows: "Windows PC", mac: "Mac", linux: "Raspberry Pi or Linux machine", watch: "Something else" };

PAGES.new = {
  async load() { found = await ask("GET", "/api/scan"); },
  /** What the scan found, and the steps to add the one that's chosen. */
  draw() {
    if (!found) return `<header class="head"><div><h1>New devices</h1></div></header><p class="empty">Loading…</p>`;
    const busyNow = found.progress, networks = found.networks.join(", ");
    const count = found.new.length, looked = found.last_scan ? `Looked at ${networks} ${when(found.last_scan).toLowerCase()}${found.auto ? ", again every hour" : ""}` : networks ? "Not scanned yet" : "";
    const sub = count ? `${count} on your network that Box Beacon isn't watching yet` : found.last_scan ? "Everything that answered is being watched" : "Find what's on your network, and add it";
    const buttons = can.admin && networks ? `<button type="button" class="btn" data-scan-setup>Change</button><button type="button" class="btn primary" data-scan-now ${busyNow ? "disabled" : ""}>${busyNow ? "Scanning…" : "Scan now"}</button>` : "";
    const head = `<header class="head"><div><h1>New devices</h1><p>${sub}</p></div><span class="note">${esc(looked)}</span><div class="buttons">${buttons}</div></header>`;
    const bar = busyNow ? `<div class="box pad"><p class="note" style="padding-bottom:8px">Looking at ${busyNow[1]} addresses. This takes a minute or two.</p><div class="progress"><i style="width:${Math.round(busyNow[0] / busyNow[1] * 100)}%"></i></div></div>` : "";
    const row = (i, hidden) => `<tr><th scope="row">${esc(i.name.split(".")[0] || "No name")}<span class="s">${esc([i.maker || (i.private ? "Private address" : ""), i.address].filter(Boolean).join(" · "))}</span></th>
        <td class="c-kind">${esc(i.kind_words)}</td><td class="nowrap muted">${when(i.first_seen)}</td><td class="r nowrap c-do">${!can.admin ? "" : hidden ? `<button type="button" class="btn small" data-ignore="${esc(i.address)}" data-to="">Bring back</button>`
          : `<button type="button" class="btn small" data-add="${esc(i.address)}" aria-pressed="${adding === i.address}" aria-label="Add ${esc(i.name || i.address)}">Add</button> <button type="button" class="btn small" data-ignore="${esc(i.address)}" data-to="1" aria-label="Ignore ${esc(i.name || i.address)}">Ignore</button>`}</td></tr>`;
    const rows = found.new.map((i) => row(i, false)).join("") + (showIgnored ? found.ignored.map((i) => row(i, true)).join("") : "");
    const setup = can.admin && !networks ? scanSetup() : "";
    const list = rows ? `<div class="scroll"><table class="found-table"><thead><tr><th scope="col">Found</th><th scope="col">Looks like</th><th scope="col">First seen</th><th scope="col"><span class="sr">Add or ignore</span></th></tr></thead><tbody>${rows}</tbody></table></div>`
      : `<p class="empty">${esc(found.problem || (found.last_scan ? "Nothing new." : networks ? "Press Scan now to look." : can.admin ? "" : "An admin can start a scan."))}</p>`;
    const warning = rows && found.problem ? `<p class="foot-note">${esc(found.problem)}</p>` : "";
    const ignored = found.ignored.length ? `<p class="foot-note">${found.ignored.length} ignored. <button type="button" class="text" data-ignored>${showIgnored ? "Hide them" : "Show them"}</button></p>` : "";
    return `${head}${bar}<div class="cols"><section class="box" style="flex:3 1 460px">${setup || list}${warning}${ignored}</section>${can.admin ? `<section class="box pad" style="flex:2 1 360px;display:flex;flex-direction:column;gap:18px" aria-live="polite">${addPanel()}</section>` : ""}</div>`;
  },
};

/** Which network to scan, the first time. The guess comes from the addresses already known. */
function scanSetup() {
  const seen = {};
  for (const d of state.devices) { const net = /^((?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.[\d.]*)\.\d+/.exec(d.address || "")?.[1]; if (net) seen[net] = (seen[net] || 0) + 1; }
  const guess = Object.keys(seen).filter((n) => n.split(".").length === 3).sort((a, b) => seen[b] - seen[a])[0];
  const here = /^\d+\.\d+\.\d+\.\d+$/.test(location.hostname) ? location.hostname.split(".").slice(0, 3).join(".") : "";
  const now = found.networks.join(", ") || (guess || here ? `${guess || here}.0/24` : "");
  return `<form class="form pad" data-form="scan"><h2 style="padding:0">Which network should it look at?</h2>
    <label>Network<input type="text" name="networks" value="${esc(now)}" placeholder="192.168.1.0/24" spellcheck="false" required><small>192.168.1.0/24 means every address from 192.168.1.1 to 192.168.1.254. Put a comma between two or more.</small></label>
    <label class="toggle"><input type="checkbox" name="auto" ${found.auto ? "checked" : ""}> Look again every hour</label>
    <p class="note">It knocks on each address and sees what answers. Nothing is sent to them and nothing is changed. Only scan a network you look after.</p>
    <div class="buttons"><button class="btn primary">Save and scan</button></div></form>`;
}
FORMS.scan = async (form) => {
  await ask("PUT", "/api/scan", { networks: form.networks.value, auto: form.auto.checked });
  found = await ask("POST", "/api/scan/start");
  delete form.dataset.changed;
  render();
  watchScan();
};
/** Keep the progress bar moving until the scan ends. */
async function watchScan() {
  while (parts()[0] === "new" && found?.progress) {
    await new Promise((done) => setTimeout(done, 1500));
    try { found = await ask("GET", "/api/scan"); } catch { return; }
    if (parts()[0] === "new") render(true);
  }
  refresh();
}

/** The steps to add whatever is chosen, or a choice of what to add. */
function addPanel() {
  const item = found.new.find((i) => i.address === adding), kind = item ? item.steps : STEPS[adding] ? adding : "";
  if (!kind) {
    return `<h2>Add a device</h2><p class="note">Press Add next to something in the list, or choose what you want to add:</p>
      <div class="choices">${Object.entries(STEPS).map(([key, label]) => `<button type="button" class="choice-card" data-add="${key}"><b>${label}</b></button>`).join("")}</div>`;
  }
  const words = kind === "watch" ? `Watch ${item ? { "Not sure": "this device" }[item.kind_words] || `a ${item.kind_words.toLowerCase()}` : "something"}` : `Add a ${STEPS[kind]}`;
  const other = `<button type="button" class="text" data-add="">Add something else</button>`;
  const name = item?.name.split(".")[0] || "";
  if (added?.line) return `<div class="title" style="padding:0"><h2>${esc(added.title)}</h2>${other}</div>${lineSteps(kind)}`;
  if (kind === "watch") return `<div class="title" style="padding:0"><h2>${esc(words)}</h2>${other}</div>${watchForm(item, name)}`;
  const need = kind === "windows" || kind === "mac" ? `<p class="note">It reports over an encrypted connection with its own certificate. Set up secure agents in <a href="#settings/agents">Settings</a> first if you haven't.</p>`
    : `<p class="note">For Raspberry Pi OS, Debian and Ubuntu.</p>`;
  return `<div class="title" style="padding:0"><h2>${esc(words)}</h2>${other}</div><form class="form" data-form="add-agent" data-kind="${kind}">
    <label>Give it a name<input type="text" name="name" maxlength="60" required value="${esc(name)}" placeholder="${{ windows: "Stock office PC", mac: "Design iMac", linux: "Door sign Pi" }[kind]}"></label>${need}
    <div class="buttons"><button class="btn primary">Next</button></div></form>`;
}

/** What to do on the computer itself, with its one-time line. */
function lineSteps(kind) {
  const once = `<span class="s">Works once, within an hour.</span>`;
  const steps = {
    windows: [`<b>On that PC, open Terminal as administrator</b><span class="s">Right-click the Start button, then Terminal (Admin).</span>`, `<b>Paste this line and press Enter</b>${codeLine(added.line)}${once}`,
      `<b>Check the two fingerprints match</b><span class="s">If they don't, the installer stops and installs nothing.</span>`],
    mac: [`<b>On that Mac, open Terminal</b><span class="s">Press Command and Space, type Terminal, press Return.</span>`, `<b>Paste this line and press Return</b>${codeLine(added.line)}${once}`,
      `<b>Type that Mac's password when it asks</b><span class="s">Nothing shows while you type. If it offers to install developer tools, choose Install, wait for it to finish, then paste the line again.</span>`],
    linux: [`<b>Connect to it</b><span class="s">From a computer on the same network: ssh, then the name and address you use for it.</span>`, `<b>Paste this line and press Enter</b>${codeLine(added.line)}${once}`],
  }[kind];
  // Once it reports, it turns up in the list of devices under the name just given.
  const here = state.devices.find((d) => d.name === added.name && Date.now() / 1000 - d.last_seen < 180);
  return `<ol class="steps">${steps.map((s) => `<li><div>${s}</div></li>`).join("")}</ol>${here
    ? `<p class="good">${esc(added.name)} is reporting. <a href="${deviceLink(here.id)}">Open it</a></p>` : `<div class="waiting"><i></i>Waiting for its first report. This page moves on by itself.</div>`}`;
}

/** Watching something with nothing to install: a printer, a camera, an iPad. */
function watchForm(item, name) {
  const kinds = state.types.map((t) => `<option value="${esc(t.key)}" ${t.key === (item?.suggested || "other") ? "selected" : ""}>${esc(t.label)}</option>`).join("");
  const phone = item?.kind === "mobile" ? `<p class="note">Phones and tablets don't let an app watch them in the background, so Box Beacon can only say whether it's on the network. It goes grey when it's asleep or away.</p>` : "";
  const how = [["ping", "Is it answering?"], ["web", "Its web page"], ["port", "A port"]];
  return `<form class="form" data-form="watch"><label>Name<input type="text" name="name" maxlength="60" required value="${esc(name)}" placeholder="Upstairs printer"></label>
    <div class="pair"><label>Type<select name="type">${kinds}</select></label><label>Address<input type="text" name="host" required value="${esc(item?.address || "")}" placeholder="192.168.1.33" spellcheck="false"></label></div>
    <fieldset><legend>How to check it</legend><div class="chips">${how.map(([k, label], i) => `<label class="toggle"><input type="radio" name="how" value="${k}" ${i ? "" : "checked"}> ${label}</label>`).join("")}</div></fieldset>
    <label data-port hidden>Port<input type="number" name="port" min="1" max="65535" value="${item?.kind === "printer" ? 9100 : ""}"></label>${phone}
    <div class="buttons"><button class="btn primary">Start watching</button></div><p class="note">Nothing to install. It shows up within a minute.</p></form>`;
}
FORMS.watch = async (form) => {
  found = await ask("POST", "/api/checks", { name: form.name.value, type: form.type.value, how: form.how.value, host: form.host.value, port: form.port.value });
  say(`Watching ${form.name.value}. It shows up within a minute.`);
  adding = ""; added = null;
  render();
  refresh();
};
FORMS["add-agent"] = async (form) => {
  const kind = form.dataset.kind, name = form.name.value.trim();
  const answer = kind === "linux" ? await ask("POST", "/api/checks/linux", { name }) : (await ask("POST", "/api/agents/pcs", { name, system: kind })).added;
  added = { name, title: `Now on ${name}`, line: answer.line || answer.install_line };
  render();
};

// ------------------------------------------------------------------ Certificates
let certs = null; // the latest answer from /api/certificates

PAGES.certificates = {
  async load() { certs = await ask("GET", "/api/certificates"); },
  /** Every certificate, soonest to run out first. */
  draw() {
    const add = can.admin ? `<div class="buttons"><button type="button" class="btn" data-certs-check>Check again now</button><button type="button" class="btn primary" data-site-add>Add a website</button></div>` : "";
    const head = (sub) => `<header class="head"><div><h1>Certificates</h1><p>${sub}</p></div>${add}</header>`;
    if (!certs) return `${head("")}<p class="empty">Loading…</p>`;
    const now = Date.now() / 1000;
    const rows = certs.rows.map((r) => {
      const left = r.expires ? Math.floor((r.expires - now) / 86400) : null;
      const bar = left === null ? `<span class="muted">${esc(r.words)}</span>` : `<span class="left ${r.level === "ok" ? "" : r.level}"><i style="--v:${Math.max(2, Math.min(100, left / 90 * 100))}%"></i><b>${left < 0 ? "Ran out" : plural(left, "day")}</b></span>`;
      const words = r.level !== "ok" && left !== null && !r.words.includes("runs out") ? `<span class="s">${esc(r.words)}</span>` : "";
      return `<tr><td>${pill(r.level)}</td><th scope="row">${esc(r.name)}<span class="s">${esc(r.where.replace(/:443$/, ""))}</span></th><td>${bar}${words}</td>
        <td class="nowrap">${r.expires ? new Date(r.expires * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : ""}</td><td>${esc(r.issuer)}</td><td>${esc(r.renewal)}</td>
        <td class="r">${r.issue ? `<a href="#issues/${r.issue}">Issue ${r.issue}</a>` : ""} ${r.added && can.admin ? `<button type="button" class="text" data-site-remove="${esc(r.id)}" data-name="${esc(r.name)}">Remove</button>` : ""}</td></tr>`;
    }).join("");
    const list = rows ? `<div class="scroll"><table style="min-width:860px"><thead><tr><th scope="col">Status</th><th scope="col">Website or device</th><th scope="col" style="width:24%">Time left</th><th scope="col">Runs out</th><th scope="col">Issued by</th><th scope="col">Renewal</th><th scope="col"><span class="sr">More</span></th></tr></thead><tbody>${rows}</tbody></table></div>`
      : `<p class="empty">No certificates yet. ${can.admin ? "Add your website, webmail or booking page and you'll hear well before it runs out." : ""}</p>`;
    const limits = can.admin ? `<section class="box pad" style="max-width:460px"><form class="form" data-form="cert-limits"><h2>When to warn</h2><div class="pair"><label>Amber, days left<input type="number" name="amber" min="1" max="90" value="${certs.amber}"></label>
        <label>Red, days left<input type="number" name="red" min="0" max="89" value="${certs.red}"></label></div><div class="buttons"><button class="btn">Save</button></div></form></section>` : "";
    return `${head(certs.rows.length ? `${plural(certs.rows.length, "website or device", "websites and devices")}, soonest to run out first` : "Know before a certificate runs out")}
      <section class="box">${list}<p class="foot-note">Read four times a day. Things Box Beacon already reaches over https are listed by themselves; those often sign their own certificate, which is fine on your own network, so only the date counts.</p></section>${limits}`;
  },
};
FORMS.site = async (form) => {
  certs = await ask("POST", "/api/certificates", { name: form.name.value, address: form.address.value });
  say("Added. It's checked every minute, and its certificate four times a day.");
  render();
  refresh();
};
FORMS["cert-limits"] = async (form) => {
  certs = await ask("PUT", "/api/certificates", { amber: form.amber.value, red: form.red.value });
  delete form.dataset.changed;
  say("Saved");
  render();
};

// ------------------------------------------------------------------ what this file's buttons do
document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const list = on("issues");
  if (list) { issueShow = list.dataset.issues; if (parts()[1]) location.hash = "issues"; else render(); return; }
  const act = on("issue-do");
  if (act) { issueDo(act.dataset.issueDo, null, act.dataset.issueDo === "resolve" ? "Resolved" : "Open again"); return; }
  const planned = on("plan");
  if (planned) { planWindow(planned.dataset.plan); return; }
  const gone = on("plan-remove");
  if (gone && confirm("Remove this planned downtime?")) {
    const answer = await tryTo("DELETE", `/api/maintenance/${encodeURIComponent(gone.dataset.planRemove)}`, null, "Removed");
    if (answer) { plan = answer; closeWindow(); render(); }
    return;
  }
  const add = on("add");
  if (add) {
    added = null;
    adding = add.dataset.add;
    render();
    if (adding) document.querySelector("[aria-live] input")?.focus();
    return;
  }
  const ignore = on("ignore");
  if (ignore) { const answer = await tryTo("POST", "/api/scan/ignore", { address: ignore.dataset.ignore, ignored: Boolean(ignore.dataset.to) }); if (answer) { found = answer; render(); refresh(); } return; }
  if (on("ignored")) { showIgnored = !showIgnored; render(); return; }
  if (on("scan-setup")) { openWindow("Network scan", scanSetup().replace("form pad", "form").replace(/<h2.*?<\/h2>/, "")); return; }
  if (on("scan-now")) { const answer = await tryTo("POST", "/api/scan/start"); if (answer) { found = answer; render(); watchScan(); } return; }
  if (on("certs-check")) { say("Checking…"); const answer = await tryTo("POST", "/api/certificates/check", null, "Checked"); if (answer) { certs = answer; render(); } return; }
  if (on("site-add")) {
    openWindow("Add a website", `<form class="form" data-form="site"><label>Its address<input type="text" name="address" required placeholder="www.example.com" autocapitalize="off" spellcheck="false"></label>
      <label>Name<input type="text" name="name" maxlength="60" placeholder="Company website"><small>Leave empty to use the address.</small></label>
      <p class="note">Box Beacon checks the page loads, and tells you before its certificate runs out.</p><div class="buttons"><button class="btn primary">Add</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
    return;
  }
  const site = on("site-remove");
  if (site && confirm(`Stop checking ${site.dataset.name}?`)) {
    const answer = await tryTo("DELETE", `/api/certificates/${encodeURIComponent(site.dataset.siteRemove)}`, null, "Removed");
    if (answer) { certs = answer; render(); refresh(); }
  }
});
document.addEventListener("change", (ev) => {
  if (ev.target.id === "owner") { issueDo("owner", { owner: ev.target.value }, ev.target.value ? `${ev.target.value} has this issue now` : "Nobody has this issue now"); ev.target.blur(); }
  if (ev.target.name === "repeat") planParts();
  if (ev.target.name === "how") ev.target.form.querySelector("[data-port]").hidden = ev.target.value !== "port";
});
