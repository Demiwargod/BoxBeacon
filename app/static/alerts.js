/*
  Box Beacon dashboard - Settings, Alerts: who's told when something fails, and how.

  What it does: adds phones, Teams, Slack and webhooks, each with a test
  button; sets up email; and chooses when to tell people: when something new
  joins the network, and what happens when nobody responds.
  What uses it: app/static/settings.js, which draws the page this fills in.
  What it needs: app.js (windows, FORMS, ask), settings.js (secretBox,
  notLoaded), and the server's /api/settings/alerts and /api/settings/email.
*/
"use strict";

let ways = null; // the latest answer from /api/settings/alerts
const GETS = { all: "Everything", critical: "Critical and down", down: "Down only", backup: "Only if nobody responds" };
const WAYS = {
  phone: ["Phone", "A free app for iPhone and Android, with nothing to sign up for"],
  teams: ["Microsoft Teams", "A channel or a chat"],
  slack: ["Slack", "A channel"],
  webhook: ["Webhook", "Home Assistant, Node-RED, a help desk, or anything that takes JSON"],
};
/** The choices for what someone gets. Someone who only wants the weekly report can have no alerts, by email. */
const getsOptions = (chosen, byEmail = false) => Object.entries(byEmail ? { ...GETS, none: "No alerts" } : GETS).map(([k, v]) => `<option value="${k}" ${chosen === k ? "selected" : ""}>${v}</option>`).join("");

/** Fetch and draw all three parts of the page. */
async function loadAlerts() {
  loadWays();
  try { email = await ask("GET", "/api/settings/email"); } catch (err) { notLoaded("email", err); return; }
  drawEmail();
}
/** Fetch and draw the phones and chat channels, and when to tell people. */
async function loadWays() {
  try { ways = await ask("GET", "/api/settings/alerts"); } catch (err) { notLoaded("ways", err); return; }
  drawWays();
  drawWhen();
}

// ------------------------------------------------------------------ phones and chat
/** Everything set up so far, and a card to add each sort. */
function drawWays() {
  const box = document.getElementById("settings-ways");
  if (!box) return;
  const rows = ways.channels.map((c) => {
    const s = c.status, how = !c.on ? pill("off", "Off") : c.needs_licence ? pill("lock", "Needs a licence") : s.problem ? pill("warn", "Not getting through") : pill("ok", "On");
    const last = !c.on ? "" : s.problem ? `<span class="s wrong-words">${s.waiting ? `${plural(s.waiting, "message")} waiting. ` : ""}${esc(s.problem)}</span>`
      : `<span class="s">${s.last ? `Last sent ${whenInside(s.last.sent)}: ${esc(s.last.subject)}` : "Nothing sent yet"}</span>`;
    return `<tr><th scope="row">${esc(c.name)}<span class="s">${WAYS[c.kind][0]}${c.site ? ` · ${esc(c.site)}` : ""}</span></th><td>${GETS[c.gets]}${last}</td><td class="nowrap">${how}</td>
      <td class="r nowrap">${c.needs_licence ? "" : `<button type="button" class="btn small" data-way-test="${esc(c.id)}" aria-label="Send a test to ${esc(c.name)}">Test</button> `}<button type="button" class="btn small" data-way="${esc(c.id)}" aria-label="Change ${esc(c.name)}">Change</button></td></tr>`;
  }).join("");
  const free = !hasPart("alerts"), canAdd = ([kind]) => !free || (kind === "phone" && !ways.channels.some((c) => c.kind === "phone" && c.on));
  box.innerHTML = `<h3>Phones and chat</h3>${free ? lockedNote("alerts", "The free edition tells one phone. More phones, Teams, Slack and webhooks need a licence.") : ""}
    ${rows ? `<div class="scroll wide-list" style="margin-top:0"><table class="ways cards-on-phone"><thead><tr><th scope="col">Who or where</th><th scope="col">Gets</th><th scope="col">Working?</th><th scope="col"><span class="sr">Test or change</span></th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
    <div class="choices ways-to-add">${Object.entries(WAYS).filter(canAdd).map(([kind, [name, about]]) => `<button type="button" class="choice-card" data-way-add="${kind}"><b>Add ${kind === "phone" || kind === "webhook" ? "a " + name.toLowerCase() : name}</b><span class="note">${about}</span></button>`).join("")}</div>`;
}

// How to get the address each of these needs.
const HOW_TO_GET = {
  teams: ["In Teams, press <b>…</b> beside the channel, then <b>Workflows</b>.", "Choose <b>Send webhook alerts to a channel</b>, or to a chat, and follow the steps.", "Copy the address it gives you, and paste it here."],
  slack: [`Open <a href="https://api.slack.com/apps" target="_blank" rel="noreferrer">api.slack.com/apps</a>, then <b>Create New App</b> → <b>From scratch</b>.`, "Open <b>Incoming Webhooks</b>, switch it on, press <b>Add New Webhook</b> and choose the channel.", "Copy the webhook address, and paste it here."],
};

/** The window for adding a phone or channel, or changing one. */
function wayWindow(kind, c = null) {
  const steps = !c && HOW_TO_GET[kind] ? `<ol class="steps small">${HOW_TO_GET[kind].map((s) => `<li><div><span>${s}</span></div></li>`).join("")}</ol>` : "";
  const address = kind === "phone" ? "" : `<label>${kind === "webhook" ? "Address to send to" : "Address"}<input type="text" name="url" inputmode="url" autocapitalize="off" spellcheck="false" ${c ? "" : "required"} placeholder="${c ? "Saved – leave empty to keep it" : { teams: "https://…", slack: "https://hooks.slack.com/services/…", webhook: "http://192.168.1.101:1880/alerts" }[kind]}">${kind === "webhook" ? "<small>Each alert is sent there as JSON, with POST. The README says what's in it.</small>" : "<small>Anyone with this address can post there, so it's kept like a password.</small>"}</label>`;
  const server = kind !== "phone" ? "" : `<details class="more"><summary>Use your own ntfy server</summary><div class="form" style="padding-top:8px"><label>Server<input type="text" name="server" inputmode="url" autocapitalize="off" spellcheck="false" value="${esc(c?.server || ways.ntfy)}"></label>
      ${secretBox("Access token", "token", Boolean(c?.token_saved), "Only if your server needs one")}</div></details>`;
  const names = { phone: "Sam's phone", teams: "IT channel", slack: "#alerts", webhook: "Node-RED" };
  openWindow(c ? `Change ${c.name}` : `Add ${kind === "phone" || kind === "webhook" ? "a " + WAYS[kind][0].toLowerCase() : WAYS[kind][0]}`, `${steps}<form class="form" data-form="way" data-kind="${kind}" data-id="${esc(c?.id || "")}" autocomplete="off">
    ${address}<div class="pair"><label>${kind === "phone" ? "Whose phone is it?" : "What to call it"}<input type="text" name="name" maxlength="40" required value="${esc(c?.name || "")}" placeholder="${names[kind]}"></label>
      <label>Gets<select name="gets">${getsOptions(c?.gets || "all")}</select></label></div>${server}
    ${c ? `<label class="toggle"><input type="checkbox" name="on" ${c.on ? "checked" : ""}> Send alerts here</label>` : ""}
    <div class="buttons"><button class="btn primary">${c ? "Save" : kind === "phone" ? "Next" : "Add it"}</button><button type="button" class="btn" data-window-close>Cancel</button>
      ${c && kind === "phone" ? `<button type="button" class="btn" data-way-code="${esc(c.id)}">Show its code</button>` : ""}${c ? `<button type="button" class="btn danger" data-way-remove="${esc(c.id)}" data-name="${esc(c.name)}">Remove</button>` : ""}</div></form>`);
}

/** How to get a phone listening: the app, then the code or the name to type. */
function phoneSteps(c) {
  openWindow(`Set up ${c.name}`, `<ol class="steps"><li><div><b>Put the free ntfy app on it</b><span class="line"><a class="btn small" href="https://apps.apple.com/us/app/ntfy/id1625396347" target="_blank" rel="noreferrer">iPhone</a> <a class="btn small" href="https://play.google.com/store/apps/details?id=io.heckel.ntfy" target="_blank" rel="noreferrer">Android</a></span></div></li>
      <li><div><b>Tell it what to listen for</b><div class="scan-code">${c.code}<div><p class="note"><b>Android:</b> scan this with the camera.</p><p class="note"><b>iPhone:</b> in the app press +, then type this name. Copy it if you're on that phone now.</p></div></div>${codeLine(c.topic)}${c.server === ways.ntfy ? "" : `<span class="s">On your own server, ${esc(c.server)}</span>`}</div></li>
      <li><div><b>Send a test</b><span class="line"><button type="button" class="btn primary" data-way-test="${esc(c.id)}">Send a test</button> <button type="button" class="btn" data-window-close>Done</button></span><span class="way-said" role="status"></span></div></li></ol>
    <p class="note">Anyone who knows that name can read the alerts, so treat it like a password.${c.server === ways.ntfy ? " Messages pass through ntfy.sh, a free public service. To keep them to yourself, run your own ntfy server and choose it under Change." : ""}</p>`);
}
FORMS.way = async (form) => {
  const { id, kind } = form.dataset, body = { kind, name: form.name.value, gets: form.gets.value, on: form.on ? form.on.checked : true };
  for (const name of ["url", "server", "token"]) if (form[name]) body[name] = form[name].value;
  ways = await ask(id ? "PUT" : "POST", `/api/settings/alerts/channels${id ? `/${encodeURIComponent(id)}` : ""}`, body);
  drawWays();
  drawWhen();
  if (kind === "phone" && !id) { phoneSteps(ways.channels.find((c) => c.id === ways.added)); return; }
  closeWindow();
  say(id ? "Saved" : "Added. Press Test to be sure.");
};

// ------------------------------------------------------------------ when to tell people
/** New devices, what happens when nobody responds, and what messages look like. */
function drawWhen() {
  const box = document.getElementById("settings-when"), w = ways;
  if (!box) return;
  const here = /^\d|localhost|\.local$/.test(location.hostname) || location.protocol === "https:" ? location.origin : "";
  const learning = w.learning_until === 0 ? "It starts once Box Beacon can see your network: connect UniFi, or turn on the hourly scan in New devices."
    : w.learning_until ? `Box Beacon is learning what belongs here. It starts telling you ${whenInside(w.learning_until)}.` : "It goes to everyone who gets Everything.";
  box.innerHTML = `<h3>When to tell people</h3><form class="form" data-form="when">
      <div><label class="toggle"><input type="checkbox" name="new_devices" ${w.new_devices ? "checked" : ""}> When something new joins the network</label><p class="note indent">${learning}</p></div>
      <div><label class="toggle after">When nobody has responded after <input type="number" name="nobody_after" min="5" max="1440" required value="${w.nobody_after}"> minutes, tell the backup</label>
        <p class="note indent">The backup is anyone set to <b>Only if nobody responds</b>.${w.has_backup ? "" : " Nobody is yet, so this does nothing."} Taking an issue, commenting on it or muting it all count as responding.</p></div>
      <label>Address of this Box Beacon<input type="text" name="link" inputmode="url" autocapitalize="off" spellcheck="false" placeholder="https://192.168.1.50:8444" value="${esc(w.link || w.used_link || here)}"><small>So a message can open the issue. Use an address that works where people read them.</small></label>
      <div class="buttons"><button class="btn primary">Save</button></div></form>
    <h3>What they look like</h3>
    <div class="choices"><div class="mail"><b style="background:#fbe9e8;color:#a82722">Down: Core switch</b><p>Not answering since 14:02. 6 behind it can't be reached either: Backup NAS, File server, Main NAS, Office AP, Reception AP, Warehouse AP.</p></div>
      <div class="mail"><b style="background:#e3f2e9;color:#1d6439">Back: Core switch</b><p>Back to normal at 14:26, after 24 minutes. 6 behind it are back too.</p></div>
      <div class="mail"><b style="background:#e8effb;color:#1d4aa8">New on the network: Samsung phone</b><p>It joined at 18:42 on Reception AP. Is it yours?</p></div></div>
    <p class="note">When a switch or router fails, everything behind it goes in the same message. The <a href="#map">Map</a> knows what's plugged into what. If it has something wrong, move it there.</p>`;
}
FORMS.when = async (form) => {
  ways = await ask("PUT", "/api/settings/alerts", { new_devices: form.new_devices.checked, nobody_after: form.nobody_after.value, link: form.link.value });
  delete form.dataset.changed;
  drawWhen();
  say("Saved");
};

// ------------------------------------------------------------------ email
let email = null; // the latest answer from /api/settings/email

// The three data- words ask password managers to leave the box alone: it isn't somebody signing in.
const whoRow = (p = {}) => `<div class="who-row"><input type="text" class="who-email" inputmode="email" autocapitalize="off" spellcheck="false" aria-label="Email" data-lpignore="true" data-1p-ignore data-bwignore placeholder="ops@example.com" value="${esc(p.email || "")}">
    <select class="who-gets" aria-label="Gets">${getsOptions(p.gets, true)}</select><label class="toggle who-weekly"><input type="checkbox" ${p.weekly ? "checked" : ""}> Weekly report</label>
    <button type="button" class="btn icon" data-who-remove aria-label="Remove this person">✕</button></div>`;

/** How to send, who gets them, and what they look like. */
function drawEmail(message = "") {
  const box = document.getElementById("settings-email"), e = email, m365 = e.how === "m365";
  if (!box) return;
  if (!hasPart("alerts")) {
    box.innerHTML = `<h3>Email ${pill("lock", "Needs a licence")}</h3><p class="note">${e.from ? `What you set up is kept: from ${esc(e.from)} to ${plural(e.recipients.length, "person", "people")}. It works again as soon as there's a licence.` : "Alerts by email come with a licence."}</p>`;
    return;
  }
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
  const status = s.problem ? `<p class="wrong">${s.waiting ? `${plural(s.waiting, "email")} waiting. ` : ""}${esc(s.problem)}</p>` : s.last ? `<p class="note">Last sent: “${esc(s.last.subject)}” to ${esc(s.last.address)}, ${whenInside(s.last.sent)}.</p>` : "";
  const saved = e.recipients.length && e.from;
  box.innerHTML = `<form class="form" data-form="email" autocomplete="off">
      <h3>Email ${e.enabled ? pill("ok", "On") : pill("off", "Off")}</h3>
      <div class="choices">${card("m365", "Microsoft 365 mailbox", "Free with your tenant: a shared mailbox needs no licence")}${card("smtp", "SMTP relay", "Any mail service that gives you a server name and password")}</div>
      <label>Send from<input type="text" name="from" inputmode="email" autocapitalize="off" spellcheck="false" placeholder="alerts@example.com" value="${esc(e.from)}"></label>
      ${m365 ? microsoft : smtp}
      <fieldset><legend>Who gets them</legend><div id="who-rows" style="display:flex;flex-direction:column;gap:8px">${(e.recipients.length ? e.recipients : [{}]).map(whoRow).join("")}</div>
        <button type="button" class="btn small" data-who-add style="align-self:flex-start">Add someone</button></fieldset>
      <label class="toggle"><input type="checkbox" name="enabled" ${e.enabled ? "checked" : ""}> Send email alerts</label>
      <div id="email-said">${message}</div><div class="buttons"><button class="btn primary">Save</button>${saved ? `<select class="pick" id="test-to" aria-label="Send a test to" style="width:auto">${e.recipients.map((p) => `<option>${esc(p.email)}</option>`).join("")}</select><button type="button" class="btn" data-email-test>Send a test</button>` : ""}</div>${status}</form>`;
}
/** What's typed in the form now, for saving or for switching between the two ways of sending. */
function emailTyped(form) {
  const typed = { how: email.how, enabled: form.enabled.checked, from: form.from.value,
    recipients: [...form.querySelectorAll(".who-row")].map((row) => ({ email: row.querySelector(".who-email").value, gets: row.querySelector(".who-gets").value, weekly: row.querySelector(".who-weekly input").checked })) };
  for (const name of ["tenant", "client_id", "secret", "host", "port", "username", "password"]) if (form[name]) typed[name] = form[name].value;
  return typed;
}
FORMS.email = async (form) => {
  email = await ask("PUT", "/api/settings/email", { ...email, ...emailTyped(form) });
  drawEmail(`<p class="good" role="status">${email.enabled ? "Saved. Email alerts are on. Send a test to be sure." : "Saved, but switched off."}</p>`);
  loadWays();
};

// ------------------------------------------------------------------ what this file's buttons do
document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const add = on("way-add"), change = on("way"), code = on("way-code"), remove = on("way-remove"), tryIt = on("way-test");
  const channel = (id) => ways.channels.find((c) => c.id === id);
  if (add) { wayWindow(add.dataset.wayAdd); return; }
  if (change) { const c = channel(change.dataset.way); wayWindow(c.kind, c); return; }
  if (code) { phoneSteps(channel(code.dataset.wayCode)); return; }
  if (remove && confirm(`Stop sending alerts to ${remove.dataset.name}?`)) {
    try { ways = await ask("DELETE", `/api/settings/alerts/channels/${encodeURIComponent(remove.dataset.wayRemove)}`); } catch (err) { windowProblem(err.message); return; }
    closeWindow();
    drawWays();
    drawWhen();
    say("Removed");
    return;
  }
  if (tryIt) {
    const words = tryIt.textContent, said = document.querySelector("dialog[open] .way-said");
    tryIt.disabled = true;
    tryIt.textContent = "Sending…";
    let wrong = "";
    try { await ask("POST", `/api/settings/alerts/channels/${encodeURIComponent(tryIt.dataset.wayTest)}/test`); } catch (err) { wrong = err.message; }
    tryIt.disabled = false;
    tryIt.textContent = words;
    const done = `Sent to ${channel(tryIt.dataset.wayTest)?.name}. It should be there now.`;
    if (said) said.innerHTML = `<p class="${wrong ? "wrong" : "good"}">${esc(wrong || done)}</p>`; else say(wrong || done, Boolean(wrong));
    return;
  }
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
});
