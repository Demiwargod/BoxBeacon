/*
  Box Beacon dashboard - the Settings pages. Only admins can open them.

  What it does: one page for each part of Settings, chosen from a list down the
  side: connections (UniFi, Home Assistant, QNAP), agents, device types, email
  alerts, users and roles, history, the wall screen, sign-in, and updates with
  the settings backup.
  What uses it: app/static/index.html, after app.js and pages.js.
  What it needs: app.js for the shared helpers. Passwords, keys and tokens are
  never sent here: the server only says whether one is saved.
*/
"use strict";

// Each page: its place in the address, its name, a line about it, the parts it's made of, and what fetches them.
const SETTINGS = [
  ["connections", "Connections", "What Box Beacon watches by asking it directly.", ["unifi", "homeassistant", "qnap"], () => loadConnections()],
  ["agents", "Agents", "Small programs that report from each Windows PC, Mac, Raspberry Pi and Linux machine.", ["agents"], () => loadAgents()],
  ["types", "Device types", "Which list each device goes in, and the short name in its bubble.", ["types"], () => loadTypes()],
  ["email", "Email alerts", "One email when something fails and one when it's back. Nothing in between.", ["email"], () => loadEmail()],
  ["users", "Users and roles", "Give each person their own sign-in, with only what they need.", ["users"], () => loadUsers()],
  ["history", "History", "How long Box Beacon keeps what your devices report. The oldest goes first when a limit is reached.", ["history"], () => loadHistory()],
  ["wall", "Wall screen", "A view-only screen for a TV, with no sign-in.", ["wall"], () => loadWall()],
  ["signin", "Sign-in", "Signing in with Microsoft, at an https address on your own network.", ["signin"], () => loadSignin()],
  ["updates", "Updates and backup", "Keep Box Beacon up to date, and keep a copy of your settings.", ["updates", "backup"], () => loadUpdates()],
];

PAGES.settings = {
  /** The list of pages, and empty parts that are filled in by after(). */
  draw(second) {
    const [key, name, about, sections] = SETTINGS.find((p) => p[0] === second) || SETTINGS[0];
    const nav = SETTINGS.map(([k, label]) => `<a href="#settings/${k}"${k === key ? ' aria-current="page"' : ""}>${label}</a>`).join("");
    return `<header class="head"><div><h1>Settings</h1><p>Only admins can see this</p></div></header>
      <div class="set"><nav class="set-nav" aria-label="Settings">${nav}</nav>
        <div class="settings" id="settings"><div><h2>${name}</h2><p class="note">${about}</p></div>
          ${sections.map((s) => (s === "backup" ? backupPart() : `<section id="settings-${s}"><p class="note">Loading…</p></section>`)).join("")}</div></div>`;
  },
  /** Fill the page in once. The regular refresh leaves it alone, so nothing being typed is lost. */
  after(second) {
    const box = document.getElementById("settings"), page = SETTINGS.find((p) => p[0] === second) || SETTINGS[0];
    if (box.dataset.loaded && page[0] !== "updates") return;
    box.dataset.loaded = "1";
    page[4]();
  },
};

/** The backup part, which never changes. */
const backupPart = () => `<section><h3>Settings backup</h3>
    <p class="note">Download all these settings as a file to keep somewhere safe: addresses, ports, usernames and choices.
      Passwords, API keys and tokens are <strong>never</strong> included, so the file is safe to email or print.</p>
    <div class="buttons"><a class="btn primary" href="/api/settings/backup" download>Download settings backup</a></div></section>`;

/** Say in a part of the page that it couldn't be loaded. */
function notLoaded(part, err) {
  const box = document.getElementById(`settings-${part}`);
  if (box) box.innerHTML = `<p class="wrong">Couldn't load this part (${esc(err.message)}). Reload the page to try again.</p>`;
}

/** Fetch and draw UniFi, Home Assistant and QNAP. */
async function loadConnections() {
  try {
    lastSettings = await ask("GET", "/api/settings");
    document.getElementById("settings-unifi").innerHTML = unifiForm(lastSettings.unifi);
    document.getElementById("settings-homeassistant").innerHTML = haForm(lastSettings.homeassistant);
    document.getElementById("settings-qnap").innerHTML = qnapForm(lastSettings.qnap);
  } catch (err) { notLoaded("unifi", err); }
}

/** Fetch how updates are going, and draw that part. */
async function loadUpdates() {
  clearTimeout(settingsTimer);
  if (!document.getElementById("settings-updates")) return; // another page has been opened
  try {
    const reply = await fetch("/api/settings");
    if (!reply.ok) throw new Error(`error ${reply.status}`);
    lastSettings = await reply.json();
    drawUpdates(lastSettings);
  } catch (err) {
    if (lastSettings?.updater?.state === "updating") {
      // Expected for a few seconds near the end of an update: keep showing progress and try again.
      drawUpdates(lastSettings, true);
      settingsTimer = setTimeout(loadUpdates, 3000);
    } else notLoaded("updates", err);
  }
}

// ------------------------------------------------------------------ History
/** A number box with its unit and a line under it. */
const numberBox = (name, label, value, least, most, unit, note) => `<label>${label}<span class="unit"><input type="number" name="${name}" min="${least}" max="${most}" required value="${value}">${unit}</span><small>${note}</small></label>`;

/** Fetch and draw the history limits and the space used. */
async function loadHistory(message = "") {
  let h;
  try { h = await ask("GET", "/api/settings/history"); } catch (err) { notLoaded("history", err); return; }
  const box = document.getElementById("settings-history");
  if (!box) return;
  const u = h.usage, share = Math.min(100, u.bytes / u.limit_bytes * 100), fits = u.free_bytes + u.bytes >= u.limit_bytes;
  const year = h.event_days === 365 ? "a year" : `${h.event_days} days`;
  box.innerHTML = `<h3>What is kept, and for how long</h3>
    <div class="kept"><div style="border-color:#2458c6"><b>Today to ${h.days} days ago</b><span class="s">Every reading, about one a minute: processor, memory, disks, temperature</span></div>
      ${h.daily ? `<div style="border-color:#9db7ea"><b>${h.days + 1} to ${h.daily_days} days ago</b><span class="s">One record a day for each reading: that day's average</span></div>` : ""}
      <div style="border-color:#dde3ea"><b>After that</b><span class="s">Deleted</span></div></div>
    <p class="note">Errors, events, issues and comments are kept in full for ${year}.</p>
    <form class="form" data-form="history"><div class="pair">${numberBox("days", "Keep every reading for", h.days, 1, 90, "days", "1 to 90 days.")}
        ${numberBox("max_gb", "Use no more than", h.max_gb, 1, 1000, "GB", "If this fills first, the oldest day is averaged early.")}</div>
      <label class="toggle"><input type="checkbox" name="daily" ${h.daily ? "checked" : ""}> Then keep one average a day, to see roughly how each device runs over a year</label>
      <div class="pair">${numberBox("daily_days", "Keep daily averages for", h.daily_days, 30, 1825, "days", "Up to 5 years.")}
        ${numberBox("event_days", "Keep errors and events for", h.event_days, 30, 1825, "days", "Issues and their comments too.")}</div>
      ${message ? `<p class="good" role="status">${message}</p>` : ""}<div class="buttons"><button class="btn primary">Save</button></div></form>
    <div class="line" style="justify-content:space-between"><h3>Space used</h3><span><b>${bytes(u.bytes)}</b> of ${h.max_gb} GB</span></div>
    <div class="progress"><i style="width:${Math.max(1, share)}%"></i></div>
    <p class="note">${u.since ? `Every reading since ${when(u.since)}, for ${plural(u.readings, "reading")} on your devices. ` : ""}This disk has ${bytes(u.free_bytes)} free.${fits ? "" : ` ${"That's less than the limit above, so choose a smaller one: a full disk stops Box Beacon."}`}</p>`;
}
FORMS.history = async (form) => {
  await ask("PUT", "/api/settings/history", { days: form.days.value, max_gb: form.max_gb.value, daily: form.daily.checked, daily_days: form.daily_days.value, event_days: form.event_days.value });
  await loadHistory("Saved.");
};

// ------------------------------------------------------------------ Email alerts
let email = null; // the latest answer from /api/settings/email
const GETS = { all: "Everything", critical: "Critical and down", down: "Down only" };

/** Fetch and draw the email settings. */
async function loadEmail(message = "") {
  try { email = await ask("GET", "/api/settings/email"); } catch (err) { notLoaded("email", err); return; }
  drawEmail(message);
}
// The three data- words ask password managers to leave the box alone: it isn't somebody signing in.
const whoRow = (p = {}) => `<div class="who-row"><input type="text" class="who-email" inputmode="email" autocapitalize="off" spellcheck="false" aria-label="Email" data-lpignore="true" data-1p-ignore data-bwignore placeholder="ops@example.com" value="${esc(p.email || "")}">
    <select class="who-gets" aria-label="Gets">${Object.entries(GETS).map(([k, v]) => `<option value="${k}" ${p.gets === k ? "selected" : ""}>${v}</option>`).join("")}</select>
    <button type="button" class="btn icon" data-who-remove aria-label="Remove this person">✕</button></div>`;

/** How to send, who gets them, and what they look like. */
function drawEmail(message = "") {
  const box = document.getElementById("settings-email"), e = email, m365 = e.how === "m365";
  if (!box) return;
  const card = (key, name, about) => `<button type="button" class="choice-card" data-email-how="${key}" aria-pressed="${e.how === key}"><b>${name}</b><span class="note">${about}</span></button>`;
  const text = (name, label, value, note = "", more = "") => `<label>${label}<input type="text" name="${name}" value="${esc(value)}" autocapitalize="off" spellcheck="false" ${more}>${note ? `<small>${note}</small>` : ""}</label>`;
  const same = e.signin_app && !e.client_id ? e.signin_app : null; // the app already used for signing in
  const microsoft = `<div class="pair">${text("tenant", "Tenant ID", e.tenant || same?.tenant || "")}${text("client_id", "Application ID", e.client_id || same?.client_id || "", "The app you made for signing in with Microsoft can send email too.")}</div>
    ${secretBox("Client secret", "secret", e.secret_saved || Boolean(same), "Its Value, not its Secret ID")}
    <details class="more"><summary>What to do in Microsoft first</summary><ol style="margin:0;padding-left:20px;line-height:1.6">
      <li>In the Exchange admin centre, make a <b>shared mailbox</b> such as alerts@example.com. It needs no licence.</li>
      <li>In Entra, open the app registration, then <b>API permissions</b> → <b>Add a permission</b> → <b>Microsoft Graph</b> → <b>Application permissions</b>. Tick <b>Mail.Send</b>, add it, then press <b>Grant admin consent</b>.</li>
      <li>That lets the app send as any mailbox. To limit it to this one, use Exchange's <b>RBAC for Applications</b> <b>instead of</b> step 2; the README has the commands.</li></ol></details>`;
  const smtp = `<div class="pair">${text("host", "Mail server", e.host, "", 'placeholder="mail.example.com"')}<label>Port<input type="number" name="port" min="1" max="65535" value="${e.port || 587}"><small>Usually 587, or 465. Always encrypted.</small></label></div>
    <div class="pair">${text("username", "Username", e.username)}${secretBox("Password", "password", e.password_saved)}</div>
    <details class="more"><summary>If an email doesn't arrive</summary><ol style="margin:0;padding-left:20px;line-height:1.6">
      <li>Look in <b>Junk</b>, then in quarantine. For Microsoft 365 that's <a href="https://security.microsoft.com/quarantine" target="_blank" rel="noreferrer">security.microsoft.com/quarantine</a>.</li>
      <li>Check the mail service has <b>verified your domain</b>. In Cloudflare, the DNS records it gave you have to be set to <b>DNS only</b>.</li>
      <li>Look at the mail service's own list of what it sent. <b>“451 Server busy”</b> means Microsoft 365 is holding back a sender it isn't used to. It's tried again by itself. To stop it, add a connector for your domain in the Exchange admin centre; the README has the steps.</li></ol></details>`;
  const s = e.status;
  const status = s.problem ? `<p class="wrong">${s.waiting ? `${plural(s.waiting, "email")} waiting. ` : ""}${esc(s.problem)}</p>` : s.last ? `<p class="note">Last sent: “${esc(s.last.subject)}” to ${esc(s.last.address)}, ${when(s.last.sent).toLowerCase()}.</p>` : "";
  const link = e.link || (/^\d|localhost|\.local$/.test(location.hostname) || location.protocol === "https:" ? location.origin : "");
  const saved = e.recipients.length && e.from;
  box.innerHTML = `<form class="form" data-form="email" autocomplete="off">
      <h3>Send with ${e.enabled ? pill("ok", "On") : pill("off", "Off")}</h3>
      <div class="choices">${card("m365", "Microsoft 365 mailbox", "Free with your tenant: a shared mailbox needs no licence")}${card("smtp", "SMTP relay", "Any mail service that gives you a server name and password")}</div>
      <label>Send from<input type="text" name="from" inputmode="email" autocapitalize="off" spellcheck="false" placeholder="alerts@example.com" value="${esc(e.from)}"></label>
      ${m365 ? microsoft : smtp}
      <fieldset><legend>Who gets them</legend><div id="who-rows" style="display:flex;flex-direction:column;gap:8px">${(e.recipients.length ? e.recipients : [{}]).map(whoRow).join("")}</div>
        <button type="button" class="btn small" data-who-add style="align-self:flex-start">Add someone</button></fieldset>
      <label>Address of this Box Beacon<input type="text" name="link" inputmode="url" autocapitalize="off" spellcheck="false" placeholder="https://192.168.1.50:8444" value="${esc(link)}"><small>So emails can link straight to the issue. Leave empty for no link.</small></label>
      <label class="toggle"><input type="checkbox" name="enabled" ${e.enabled ? "checked" : ""}> Send email alerts</label>
      <div id="email-said">${message}</div><div class="buttons"><button class="btn primary">Save</button>${saved ? `<select class="pick" id="test-to" aria-label="Send a test to" style="width:auto">${e.recipients.map((p) => `<option>${esc(p.email)}</option>`).join("")}</select><button type="button" class="btn" data-email-test>Send a test</button>` : ""}</div>${status}</form>
    <h3>What they look like</h3>
    <div class="choices"><div class="mail"><b style="background:#fbe9e8;color:#a82722">Down: Core switch</b><p>Not answering since 14:02. 6 behind it can't be reached either: Backup NAS, File server, Main NAS, Office AP, Reception AP, Warehouse AP.</p></div>
      <div class="mail"><b style="background:#e3f2e9;color:#1d6439">Back: Core switch</b><p>Back to normal at 14:26, after 24 minutes. 6 behind it are back too.</p></div></div>
    <p class="note">When a switch or router fails, everything behind it goes in the same email. The <a href="#map">Map</a> knows what's plugged into what. If it has something wrong, move it there.</p>`;
}
/** What's typed in the form now, for saving or for switching between the two ways of sending. */
function emailTyped(form) {
  const typed = { how: email.how, enabled: form.enabled.checked, from: form.from.value, link: form.link.value,
    recipients: [...form.querySelectorAll(".who-row")].map((row) => ({ email: row.querySelector(".who-email").value, gets: row.querySelector(".who-gets").value })) };
  for (const name of ["tenant", "client_id", "secret", "host", "port", "username", "password"]) if (form[name]) typed[name] = form[name].value;
  return typed;
}
FORMS.email = async (form) => {
  email = await ask("PUT", "/api/settings/email", { ...email, ...emailTyped(form) });
  drawEmail(`<p class="good" role="status">${email.enabled ? "Saved. Alerts are on. Send a test to be sure." : "Saved, but switched off."}</p>`);
};

// ------------------------------------------------------------------ Users and roles
let folk = null; // the latest answer from /api/users
const ROLE_CAN = [["See every page, graph and issue", 1, 1, 1], ["Comment on issues, take them and resolve them", 1, 1, 0], ["Mute alerts, up to 8 hours", 1, 1, 0],
  ["Plan downtime, and skip updates", 1, 1, 0], ["Add or remove devices and websites", 1, 0, 0], ["Settings, users, email and history", 1, 0, 0]];

/** Fetch and draw the list of people. */
async function loadUsers() {
  try { folk = await ask("GET", "/api/users"); } catch (err) { notLoaded("users", err); return; }
  drawUsers();
}
/** The people, what each role can do, and what happens to someone new. */
function drawUsers() {
  const box = document.getElementById("settings-users");
  if (!box) return;
  const how = (p) => [p.has_password ? "Password" : "", p.email ? "Microsoft or Cloudflare" : ""].filter(Boolean).join(", ");
  const main = folk.main_admin ? `<tr><th scope="row">${esc(folk.main_admin)}<span class="s">The main admin, set in the .env file</span></th><td>Admin</td><td>Password</td><td></td><td></td></tr>` : "";
  const rows = folk.people.map((p) => `<tr><th scope="row">${esc(p.name)}<span class="s">${esc(p.email)}</span></th><td>${esc(folk.roles[p.role])}</td><td>${how(p)}</td>
      <td class="nowrap muted">${p.last_seen ? when(p.last_seen) : "Not yet"}</td><td class="r"><button type="button" class="text" data-person="${esc(p.id)}" aria-label="Change ${esc(p.name)}">Change</button></td></tr>`).join("");
  const yes = `<span class="pill ok">${mark("ok")}Yes</span>`, no = `<span class="muted">No</span>`;
  const start = folk.switched_on ? "" : `<p class="note" style="background:#fdf3d9;color:#7a5300;border-radius:8px;padding:10px 12px">Until you add the first person, everyone who can sign in is an admin. After that, each person has only their own role.${folk.you.email ? ` You'll be added as an admin too, as ${esc(folk.you.email)}.` : ""}</p>`;
  const strangers = folk.switched_on ? `<div class="with-switch"><button type="button" class="switch" role="switch" aria-checked="${folk.new_people === "reader"}" aria-labelledby="strangers" data-strangers><i></i></button>
      <div><b id="strangers">Let in people who aren't on the list</b><span class="s">Someone let in by Microsoft or Cloudflare who isn't listed here is a Reader until you change it. Off means they're refused.</span></div></div>` : "";
  box.innerHTML = `<div class="line" style="justify-content:space-between"><h3>${plural(folk.people.length + (main ? 1 : 0), "person", "people")}</h3><button type="button" class="btn primary" data-person="">Add a person</button></div>${start}
    <div class="scroll wide-list"><table style="min-width:600px"><thead><tr><th scope="col">Name</th><th scope="col">Role</th><th scope="col">Signs in with</th><th scope="col">Last here</th><th scope="col"><span class="sr">Change</span></th></tr></thead><tbody>${main}${rows}</tbody></table></div>${strangers}
    <h3>What each role can do</h3><div class="scroll" style="margin-top:0"><table style="min-width:540px"><thead><tr><th scope="col"><span class="sr">What</span></th><th scope="col">Admin</th><th scope="col">Power user</th><th scope="col">Reader</th></tr></thead>
      <tbody>${ROLE_CAN.map(([what, ...who]) => `<tr><th scope="row" style="font-weight:500">${what}</th>${who.map((w) => `<td>${w ? yes : no}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
/** The window for adding or changing someone. */
function personWindow(id) {
  const p = folk.people.find((x) => x.id === id) || { name: "", email: "", role: "reader", has_password: false };
  openWindow(id ? `Change ${p.name}` : "Add a person", `<form class="form" data-form="person" data-id="${esc(id)}" autocomplete="off">
    <label>Name<input type="text" name="name" maxlength="40" required value="${esc(p.name)}" placeholder="Sam"><small>What they type to sign in, and what's shown beside their comments.</small></label>
    <label>Role<select name="role">${Object.entries(folk.roles).map(([k, v]) => `<option value="${k}" ${k === p.role ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    <label>Email<input type="email" name="email" value="${esc(p.email)}" placeholder="sam@example.com"><small>For signing in with Microsoft or Cloudflare. Leave empty if they only use a password.</small></label>
    <label>Password<input type="password" name="password" autocomplete="new-password" minlength="12" placeholder="${p.has_password ? "Saved. Leave empty to keep it" : ""}"><small>12 characters or more, or leave empty if they only use Microsoft or Cloudflare. They can change it themselves.</small></label>
    <div class="buttons"><button class="btn primary">${id ? "Save" : "Add"}</button><button type="button" class="btn" data-window-close>Cancel</button>${id ? `<button type="button" class="btn danger" data-person-remove="${esc(id)}" data-name="${esc(p.name)}">Remove</button>` : ""}</div></form>`);
}
FORMS.person = async (form) => {
  const id = form.dataset.id, body = { name: form.name.value, email: form.email.value, role: form.role.value, password: form.password.value };
  folk = await ask(id ? "PUT" : "POST", id ? `/api/users/${encodeURIComponent(id)}` : "/api/users", body);
  say(id ? "Saved" : `${body.name} can sign in now`);
  drawUsers();
};

// ------------------------------------------------------------------ Updates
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
      <p class="note">${esc(restarting ? "Box Beacon is restarting with the new version. This page carries on by itself in a moment." : report.message || "")}</p>
      <p class="note">Running for ${duration(now - (report.started_at || now))}${estimate}. You can leave this page; the update carries on.</p>
    </div>`;
}

/** Draw the Updates part: the running version, automatic updates, and the updater's last report. */
function drawUpdates(s, restarting = false) {
  const report = s.updater || {};
  const busy = report.state === "updating" && s.updater_running; // no buttons while an update is installing
  let status;
  if (report.state === "updating" && s.updater_running) {
    status = `<div class="line">${pill("warn", "Installing")}${report.latest ? ` <span>New version: <strong>${esc(report.latest)}</strong></span>` : ""}</div>
      ${progressBlock(report, restarting)}`;
    // Keep the bar moving while the window is open.
    settingsTimer = setTimeout(loadUpdates, 3000);
  } else if (!s.updater_running) {
    status = `<div class="line">${pill("off", "Updater not set up")}</div>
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

  const box = document.getElementById("settings-updates");
  if (box) box.innerHTML = updates;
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
               placeholder="https://192.168.1.5:11443" value="${esc(u.url)}"></label>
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
        <p class="note">Use a <strong>local</strong> UniFi account set to <strong>View Only</strong>, not your Ubiquiti cloud login. This also adds your internet connection's health.</p>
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
               placeholder="http://192.168.1.101:8123" value="${esc(h.url)}"></label>
      <p class="note">Leave out <code>:8123</code> if you open Home Assistant without a port number, e.g. <code>http://192.168.1.101</code>.</p>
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
    const area = kind === "unifi" ? "Network" : "Software";
    const done = method === "DELETE"
      ? `${pill("ok", "Cleared")} Everything saved here, key included, has been forgotten.${
          answer[kind].from_config.length ? " The config.yaml settings are being used again." : ""}`
      : `${pill("ok", "Saved")} Watching it now. It appears in ${area} within a minute; a wrong address or key shows there in red.`;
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
      <input type="text" class="nas-address" placeholder="IP address, e.g. 192.168.1.20" aria-label="NAS IP address"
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
        <p class="note">If your NAS web page uses another port, add it after a colon, e.g. <code>192.168.1.20:8080</code>.</p>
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
      ? `${pill("ok", "Saved")} Watching ${count} NAS. They appear in Hardware within a minute; a wrong login shows there in red.`
      : `${pill("ok", "Saved")} No NAS addresses, so none are being watched from here.`;
    refresh();
  } catch (err) {
    result.innerHTML = `${pill("crit", "Not saved")} Couldn't reach Box Beacon (${esc(err.message)}). Try again.`;
  } finally {
    button.disabled = false;
  }
}

// ------------------------------------------------------------------ Agents for Windows and Mac in Settings
let agents = null;        // the latest answer from /api/agents
let recoveryCode = null;  // shown once, straight after Set up; the server never sends it again
let addedPc = null;       // the PC just added: its one-time code and install line

/** Fetch the secure agents' state and draw that part of Settings. */
async function loadAgents() {
  try {
    agents = await ask("GET", "/api/agents");
    drawAgents();
  } catch (err) {
    const section = document.getElementById("settings-agents");
    if (section) section.innerHTML = `<h3 id="agents-title">Computers with the agent</h3>
      <p class="note">${pill("crit", "Not loaded")} Couldn't load this part (${esc(err.message)}). Reload the page to try again.</p>`;
  }
}

/** Do something to the secure agents, then redraw. `done` is the message to show when it worked. Says whether it did. */
async function agentAction(method, url, body, done) {
  const result = document.querySelector('[data-result="agents"]');
  if (result) result.textContent = "Working…";
  try {
    const answer = await ask(method, url, body);
    agents = answer;
    if (answer.recovery_code) recoveryCode = answer.recovery_code;
    addedPc = answer.added || null;
    drawAgents(done);
    refresh();
    return true;
  } catch (err) {
    if (result) result.innerHTML = `${pill("crit", "Not done")} ${esc(err.message)}`;
    return false;
  }
}

/** Draw the Agents part of Settings for whichever stage it's at. */
function drawAgents(message) {
  const section = document.getElementById("settings-agents");
  if (!section || !agents) return;
  section.innerHTML = recoveryCode ? recoveryPanel() : (agents.token_can_be_guessed ? guessableToken() : "") + (agents.set_up ? agentsOn(agents) : agentsOff()) + agentUpdates(agents);
  const result = section.querySelector('[data-result="agents"]');
  if (result && message) result.innerHTML = message;
}

/** What to do about a token that anyone could look up or guess. It's kept in a file that only someone at the machine can change. */
function guessableToken() {
  const steps = ["On the machine Box Beacon runs on, make a new one: <code>openssl rand -hex 32</code>", "In the Box Beacon folder there, open the file called <code>.env</code> and put it straight after <code>AGENT_TOKEN=</code>",
    "Then run <code>docker compose up -d</code>", 'Every other Pi and Linux machine needs the new one too, so add each of them again from <a href="#new">New devices</a>.'];
  return `<div class="hint red"><p style="margin-top:0"><b>The token your Pis and Linux machines use can be guessed.</b> It's the one from the example file, or a very short one, so anyone who can reach Box Beacon could send it made-up reports. To change it:</p>
    <ol class="steps">${steps.map((s) => `<li><div><span>${s}</span></div></li>`).join("")}</ol></div>`;
}

/** Before set-up: what it is, Set up, and Restore for a rebuilt Box Beacon. */
function agentsOff() {
  return `<h3 id="agents-title">Computers with the agent ${pill("off", "Off")}</h3>
    <p class="note">Watch each Windows PC and Mac: processor, memory, drives and their health, battery and network.
      Every one gets its own certificate and reports encrypted, straight to this Box Beacon. Only computers you add here can report.</p>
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
  return `<h3 id="agents-title">Computers with the agent ${pill("warn", "Save your recovery code")}</h3>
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

// How up to date an agent is (app/agent_updates.py decides): the colour and the word for each.
const AGENT_STATES = {
  newest: ["ok", "Up to date"], updating: ["unknown", "Updating"], waiting: ["unknown", "Waiting"],
  failed: ["warn", "Not updated"], off: ["off", "Update ready"], "by hand": ["warn", "Update by hand"],
};

/** An agent's version, and what happens next if it isn't the newest. */
function agentCell(a) {
  if (!a) return "–";
  const [look, word] = AGENT_STATES[a.state];
  // The panel under the list says how to update by hand, so it needn't be said on every row.
  const more = a.state === "newest" || a.state === "by hand" ? "" : `. ${a.words}`;
  return `<span>${pill(look, word)}<span class="sub">Version ${esc(a.version || "not known")}${esc(more)}</span></span>`;
}

/** A button to have another go at a version that didn't work. */
const againButton = (id, a) => a?.state === "failed" ? `<button type="button" class="btn" data-agent-again="${esc(id)}">Try again</button>` : "";

/** Under the lists: the switch for updates, the agents that need one last update by hand, and the Pis and Linux machines. */
function agentUpdates(a) {
  const old = [...a.pcs, ...a.linux].filter((one) => one.agent?.state === "by hand");
  const names = old.map((one) => esc(one.name)), few = names.length > 4 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : names.join(names.length === 2 ? " and " : ", ");
  const steps = a.pcs.some((pc) => pc.agent?.state === "by hand") ? `<div>
      <p>On a Windows PC, open <strong>Terminal as administrator</strong> (right-click the Start button) and paste this:</p>
      <div class="code" id="by-hand-line">${esc(a.updates.by_hand)}</div>
      <div class="buttons" style="margin-top:8px"><button type="button" class="btn" data-agents="copy-by-hand">Copy the line</button></div></div>` : "";
  const pis = a.linux.some((pi) => pi.agent.state === "by hand")
    ? `<p>On a Raspberry Pi or Linux machine, add it again from <a href="#new">New devices</a> and paste the line it gives you there. If its agent runs in Docker, update that instead.</p>` : "";
  const byHand = old.length ? `<div class="install">
      <h3>${old.length === 1 ? `${few} needs` : `${old.length} agents need`} one last update by hand</h3>
      <p class="note">${old.length === 1 ? "Its agent was" : `${few}. Their agents were`} installed before agents could update themselves. Do this once on each and it's the last time: names, history and certificates all stay. Until then ${old.length === 1 ? "it carries" : "they carry"} on as ${old.length === 1 ? "it is" : "they are"}.</p>
      ${steps}${pis}</div>` : "";
  const table = a.linux.length ? `<h3 style="margin-top:8px">Raspberry Pis and Linux machines</h3>
    <table class="pc-table"><thead><tr><th>Machine</th><th>Agent</th><th>Last heard from</th><th><span class="sr">Actions</span></th></tr></thead><tbody>${a.linux.map((pi) => `<tr>
      <td data-label="Machine"><strong><a href="#device/${encodeURIComponent(pi.id)}">${esc(pi.name)}</a></strong><span class="sub">${esc([pi.os, pi.ip].filter(Boolean).join(" · "))}</span></td>
      <td data-label="Agent">${agentCell(pi.agent)}</td><td data-label="Last heard from">${esc(ago(pi.last_report))}</td>
      <td class="actions">${againButton(pi.id, pi.agent)}</td></tr>`).join("")}</tbody></table>` : "";
  return `${table}${byHand}
    <h3 style="margin-top:8px">Keeping agents up to date</h3>
    <label class="toggle"><input type="checkbox" id="agent-updates" ${a.updates.on ? "checked" : ""}> Let agents update themselves</label>
    <p class="note">After Box Beacon updates, one agent of each kind tries its new version first. The others follow once it works there, and if it doesn't, everything stays as it was and it says so here. Each agent fetches its new version from Box Beacon's official releases, so it needs to reach raw.githubusercontent.com.</p>`;
}

/** One row of the PC list (shown as a card on a phone). */
function pcRow(pc, now) {
  const about = [pc.os.replace(/ \(.*\)$/, ""), pc.ip].filter(Boolean).join(" · ") || (pc.status === "waiting" ? "Not installed yet" : "");
  const certificate = pc.cert_expires
    ? `<span>To ${esc(day(pc.cert_expires))}<span class="sub">${pc.renew_due ? "Renewing now" : "Renews itself"}</span></span>` : "–";
  return `<tr>
      <td data-label="PC"><strong>${esc(pc.name)}</strong><span class="sub">${esc(about)}${pc.came_back ? " · came back after a restore" : ""}</span></td>
      <td data-label="Status"><span>${pcStatus(pc, now)}${pc.last_report ? `<span class="sub">Heard from ${esc(ago(pc.last_report))}</span>` : ""}</span></td>
      <td data-label="Agent">${agentCell(pc.agent)}</td>
      <td data-label="Certificate">${certificate}</td>
      <td class="actions">
        ${againButton(`pc:${pc.id}`, pc.agent)}
        ${pc.status === "waiting" ? `<button type="button" class="btn" data-pc-code="${esc(pc.id)}">New code</button>` : ""}
        <button type="button" class="btn" data-pc-rename="${esc(pc.id)}">Rename</button>
        <button type="button" class="btn danger" data-pc-remove="${esc(pc.id)}">Remove</button>
      </td>
    </tr>`;
}

/** After adding a computer: the steps, with its one-time install line. */
function installPanel(pc, a) {
  const mac = pc.system === "mac";
  const open = mac ? `On ${esc(pc.name)}, open <strong>Terminal</strong> (press Command and Space, type Terminal, press Return).`
    : `On ${esc(pc.name)}, open <strong>Terminal as administrator</strong> (right-click the Start button, then <strong>Terminal (Admin)</strong>).`;
  const last = mac ? `Type that Mac's password when it asks. If it offers to install developer tools, choose <strong>Install</strong>, wait for it to finish, then paste the line again.`
    : `The installer shows Box Beacon's fingerprint and stops if it isn't this one: <code>${esc(a.fingerprint)}</code>`;
  return `<div class="install" aria-live="polite">
      <h3>Install on ${esc(pc.name)}</h3>
      <ol>
        <li>${open}</li>
        <li>Paste this line and press ${mac ? "Return" : "Enter"}. It works once, within the next hour.
          <div class="code" id="install-line">${esc(pc.install_line)}</div>
          <div class="buttons"><button type="button" class="btn primary" data-agents="copy-line">Copy the line</button></div></li>
        <li>${last}</li>
      </ol>
      <p class="note">One-time code: <strong>${esc(pc.code)}</strong>. Lost the line? Press <strong>New code</strong> beside it below.</p>
      <div class="buttons"><button type="button" class="btn" data-agents="hide-install">Done</button></div>
    </div>`;
}

/** Once set up: the agent port, the address, adding PCs, the list, and the recovery code tools. */
function agentsOn(a) {
  const now = Date.now() / 1000;
  const port = a.listener.running
    ? `${pill("ok", "Agent port open")} <span>PCs report to port <strong>${esc(a.agent_port)}</strong>, encrypted.</span>`
    : `${pill("crit", "Agent port closed")} <span>${esc(a.listener.problem || "Not started yet. Reload the page to try again.")}</span>`;
  // A sensible first guess for the address: the one this page was opened with, when it's a plain IP address.
  const guess = /^\d+\.\d+\.\d+\.\d+$/.test(location.hostname) ? location.host : "";
  const list = a.pcs.length
    ? `<table class="pc-table"><thead><tr><th>Computer</th><th>Status</th><th>Agent</th><th>Certificate</th><th><span class="sr">Actions</span></th></tr></thead>
        <tbody>${[...a.pcs].sort((x, y) => x.name.localeCompare(y.name, undefined, { numeric: true, sensitivity: "base" })).map((pc) => pcRow(pc, now)).join("")}</tbody></table>`
    : `<p class="note">None yet. Add one above.</p>`;
  return `<h3 id="agents-title">Computers with the agent ${pill("ok", "On")}</h3>
    <div class="line">${port}</div>
    <div class="line">Fingerprint <code>${esc(a.fingerprint)}</code></div>
    <div class="agent-forms">
      <form class="form" data-agents-form="address" autocomplete="off">
        <label>Address computers use to reach Box Beacon
          <span class="row"><input type="text" name="address" inputmode="url" autocapitalize="off" spellcheck="false"
                 placeholder="192.168.1.50:8080" value="${esc(a.address || guess)}">
          <button type="submit" class="btn">Save</button></span></label>
        <p class="note">The IP address of the machine Box Beacon runs on, with the dashboard's port. Not the Cloudflare address.</p>
      </form>
      <form class="form" data-agents-form="add" autocomplete="off">
        <label>Add a computer
          <span class="row"><input type="text" name="name" maxlength="60" placeholder="Name, e.g. Office PC">
          <select name="system" aria-label="Windows or Mac" style="flex:0 0 112px"><option value="windows">Windows</option><option value="mac">Mac</option></select>
          <button type="submit" class="btn primary" ${a.address ? "" : "disabled title=\"Save the address first\""}>Add</button></span></label>
        <p class="note">${a.address ? "You'll get one line to paste on that computer." : "Save the address first."}</p>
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

/** The recovery code as a small text file, to download or print. */
function recoveryText() {
  return `Box Beacon recovery code\n\n${recoveryCode}\n\nFingerprint: ${agents.fingerprint}\nMade: ${new Date().toLocaleString()}\n\n`
    + "Keep this safe and offline. If Box Beacon is ever rebuilt, open Settings > Agents >\n"
    + "Restore from your recovery code, and type it in. Every PC then reconnects by itself.\n";
}

/** The buttons in the Agents part of Settings. */
async function agentButton(button) {
  const what = button.dataset.agents;
  const result = document.querySelector('[data-result="agents"]');
  if (what === "setup") {
    agentAction("POST", "/api/agents/setup");
  } else if (what.startsWith("copy-")) {
    const text = what === "copy-code" ? recoveryCode : what === "copy-line" ? addedPc.install_line : agents.updates.by_hand;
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

/** The forms in the Agents part of Settings. */
async function agentForm(form) {
  const what = form.dataset.agentsForm;
  if (what === "restore") {
    agentAction("POST", "/api/agents/restore", { code: form.code.value },
      `${pill("ok", "Restored")} PCs set up before will reconnect by themselves within a minute.`);
  } else if (what === "address") {
    agentAction("PUT", "/api/agents/address", { address: form.address.value }, `${pill("ok", "Saved")} PCs will use this address.`);
  } else if (what === "add") {
    agentAction("POST", "/api/agents/pcs", { name: form.name.value, system: form.system.value });
  } else if (what === "check") {
    const result = document.querySelector('[data-result="agents"]');
    try {
      const answer = await ask("POST", "/api/agents/check-code", { code: form.code.value });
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
    if (confirm(`Remove ${pc.name}? Its certificate is cancelled straight away, so it can't report again, even with its old files. To take the agent off the computer too, see the README.`)) {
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
    types = await ask("GET", "/api/device-types");
    drawTypes();
  } catch (err) {
    const section = document.getElementById("settings-types");
    if (section) section.innerHTML = `<h3 id="types-title">Device types</h3><p class="note">${pill("crit", "Not loaded")} ${esc(err.message)}. Reload the page to try again.</p>`;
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
      <span>devices sorted by themselves. Anything Box Beacon wasn't sure about is below with its best guess: pick a type and it's remembered.
        Things people switch off go grey (Offline) when they stop answering: computers, phones, tablets, 3D printers, smart plugs, lights, TVs and the like. Every other type flashes red (Down),
        so give a PC that must stay on the type <b>Servers</b>. The small box beside each type is the short name in its bubble on the Overview (up to 5 characters); leave it empty for the one shown in grey.</span></div>
    <p class="note result" role="status" data-result="types"></p>
    <div><b >Needs a type</b>${needs}</div>
    <div class="form"><label>Change any device <input type="text" id="type-find" value="${esc(keep)}" placeholder="Find a device by name or address" autocomplete="off"></label>
      ${found.map((d) => row(d, false)).join("")}${keep && !found.length ? `<p class="note">No device matches.</p>` : ""}</div>
    <div><b >Your own rules</b> <span class="note">For anything Box Beacon can't recognise. Your rules win over its own guesses; a type you choose for one device wins over both.</span>
      ${rules}
      <form class="rule-form" id="rule-form" autocomplete="off" style="margin-top:8px">
        <select class="pick" name="field" aria-label="What the rule looks at">${Object.entries(types.rule_fields).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("")}</select>
        <input class="pick" type="text" name="value" maxlength="60" placeholder="e.g. cam or 192.168.2." aria-label="What to look for">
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
    types = await ask(method, url, body);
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
        switch on the local HTTPS address in <a href="#settings/signin">Sign-in</a> first.</p>`
    : wall.https_problem ? `<p class="note">${pill("crit", "Problem")} ${esc(wall.https_problem)}</p>` : "";
  return `<b class="wall-sub">Show it inside another page</b>
    <p class="note">Other pages can't show the wall screen inside themselves unless you name them here, for example a
      Home Assistant dashboard with a <b>Webpage</b> card. One per line: an address with its port, such as
      <code>192.168.1.101:8123</code>. ${list.length ? "" : "None yet."}</p>
    <div class="form"><label>Pages allowed to show the wall screen
      <textarea id="wall-frames" rows="3" spellcheck="false" placeholder="192.168.1.101:8123">${esc(list.join("\n"))}</textarea></label></div>
    ${https}
    <p class="note result" role="status" data-result="wall-frames"></p>
    <div class="buttons">${suggest}<button type="button" class="btn primary" data-wall-frames>Save pages</button></div>`;
}

/** Fetch the wall screen's state and draw that part of Settings. */
async function loadWall() {
  try {
    wall = await ask("GET", "/api/wall");
    drawWall();
  } catch (err) {
    const section = document.getElementById("settings-wall");
    if (section) section.innerHTML = `<h3 id="wall-title">Wall screen</h3>
      <p class="note">${pill("crit", "Not loaded")} Couldn't load this part (${esc(err.message)}). Reload the page to try again.</p>`;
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
    section.innerHTML = `<h3 id="wall-title">Wall screen ${pill("off", "Off")}</h3>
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
    wall = what === "new" ? await ask("POST", "/api/wall/new-address")
      : await ask("PUT", "/api/wall", { enabled: what === "on" });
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
    wall = await ask("PUT", "/api/wall/frames", { allowed });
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
    signin = await ask("GET", "/api/signin");
    drawSignin();
  } catch (err) {
    const section = document.getElementById("settings-signin");
    if (section) section.innerHTML = `<h3 id="signin-title">Sign-in on site</h3>
      <p class="note">${pill("crit", "Not loaded")} Couldn't load this part (${esc(err.message)}). Reload the page to try again.</p>`;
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
  const httpsState = !https.enabled ? pill("off", "Off") : https.running ? pill("ok", "On") : pill("crit", "Port closed");
  const entraState = entra.ready ? pill("ok", "On") : entra.enabled ? pill("warn", "Needs HTTPS") : pill("off", "Off");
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
          <textarea name="addresses" rows="2" placeholder="192.168.1.50&#10;boxbeacon.local">${esc(addresses)}</textarea>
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
    signin = await ask(method, url, body);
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

/** Change something about updates, then show how things stand. */
async function changeSettings(method, url, body) {
  const answer = await tryTo(method, url, body);
  if (answer) lastSettings = answer;
  loadUpdates();
}

// ------------------------------------------------------------------ what this file's buttons and forms do
document.getElementById("main").addEventListener("submit", (ev) => {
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
document.getElementById("main").addEventListener("change", (ev) => {
  // Show the boxes for the chosen way of signing in to UniFi.
  if (ev.target.name === "method") {
    const form = ev.target.form;
    form.querySelector(".by-key").hidden = ev.target.value !== "key";
    form.querySelector(".by-password").hidden = ev.target.value !== "password";
  }
});
document.getElementById("main").addEventListener("click", (ev) => {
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
  const again = ev.target.closest("[data-agent-again]");
  if (again) {
    agentAction("POST", "/api/agents/updates/again", { id: again.dataset.agentAgain })
      .then((worked) => say(worked ? "It has another go the next time it reports." : "That didn't work. Reload the page and try again.", !worked));
  }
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
  if (ev.target.id === "wall-link") ev.target.select();
  const pcButtonPressed = ev.target.closest("[data-pc-rename], [data-pc-remove], [data-pc-code]");
  if (pcButtonPressed) pcButton(pcButtonPressed);
});
document.getElementById("main").addEventListener("change", (ev) => {
  // The recovery code's Continue button only works once its box is ticked.
  if (ev.target.id === "saved-code") document.querySelector('[data-agents="code-saved"]').disabled = !ev.target.checked;
  if (ev.target.id === "agent-updates") {
    const on = ev.target.checked;
    agentAction("PUT", "/api/agents/updates", { on }).then((worked) => {
      if (!worked) ev.target.checked = !on;
      say(!worked ? "Not saved. Reload the page and try again." : on ? "Agents keep themselves up to date." : "Agents stay on the version they have.", !worked);
    });
  }
  if (ev.target.id === "auto-update") changeSettings("PUT", "/api/settings", { auto_update: ev.target.checked });
});
// Finding a device in Device types redraws the matches as you type.
document.getElementById("main").addEventListener("input", (ev) => {
  if (ev.target.id === "type-find") drawTypes();
});

document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const how = on("email-how");
  if (how) { email = { ...email, ...emailTyped(how.closest("form")), how: how.dataset.emailHow }; drawEmail(); return; }
  if (on("who-add")) { document.getElementById("who-rows").insertAdjacentHTML("beforeend", whoRow()); document.querySelector("#who-rows .who-row:last-child input").focus(); return; }
  if (on("who-remove")) {
    const rows = document.getElementById("who-rows");
    if (rows.children.length > 1) on("who-remove").closest(".who-row").remove(); else rows.querySelector("input").value = "";
    return;
  }
  const test = on("email-test");
  if (test) {
    // Only the answer is put on the page, so anything typed but not saved yet stays as it is.
    const to = document.getElementById("test-to").value, said = document.getElementById("email-said");
    test.disabled = true;
    test.textContent = "Sending…";
    try {
      await ask("POST", "/api/settings/email/test", { to });
      said.innerHTML = `<p class="good" role="status">${email.how === "m365" ? "Microsoft 365" : "Your mail service"} took it and is passing it on to ${esc(to)}. If it isn't there in a few minutes, look in their junk folder, then in quarantine if their mailbox is with Microsoft 365: <a href="https://security.microsoft.com/quarantine" target="_blank" rel="noopener">security.microsoft.com/quarantine</a>. Emails from a new domain often wait there.</p>`;
    } catch (err) { said.innerHTML = `<p class="wrong" role="alert">${esc(err.message)}</p>`; }
    test.disabled = false;
    test.textContent = "Send a test";
    return;
  }
  const person = on("person");
  if (person) { personWindow(person.dataset.person); return; }
  const gone = on("person-remove");
  if (gone && confirm(`Remove ${gone.dataset.name}? They're signed out straight away.`)) {
    try { folk = await ask("DELETE", `/api/users/${encodeURIComponent(gone.dataset.personRemove)}`); closeWindow(); say("Removed"); drawUsers(); } catch (err) { windowProblem(err.message); }
    return;
  }
  const strangers = on("strangers");
  if (strangers) {
    const answer = await tryTo("PUT", "/api/users/new", { what: folk.new_people === "reader" ? "refuse" : "reader" }, "Saved");
    if (answer) { folk = answer; drawUsers(); }
  }
});
