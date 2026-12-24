/*
  Box Beacon dashboard - Reports: pages written to be read, printed or sent on.

  What it does: "This week" says what went wrong last week in plain words and
  what needs doing, and "Power cuts" tells the story of each one. Every page
  has Print or save as PDF, and prints without the menu and buttons.
  What uses it: app/static/index.html, after pages.js.
  What it needs: app.js (menu, windows, FORMS, ask), reports.css for how they
  look on screen and on paper, and the server's /api/reports.
*/
"use strict";

// Each report by its place in the address: its name in the menu, what fetches it, what draws it, and true to leave it
// out of the menu. office.js and labels.js add theirs.
const REPORTS = {
  week: ["This week", () => ask("GET", "/api/reports/week"), (r) => weekPage(r)],
  power: ["Power cuts", () => ask("GET", "/api/reports/power"), (r) => powerPage(r)],
};
let report = { key: "", data: null }; // the one that's open, as it was last fetched

PAGES.reports = {
  /** Which report an address means. The first one is where the heading in the menu leads. */
  which: (second) => (REPORTS[second.split("/")[0]] ? second.split("/")[0] : Object.keys(REPORTS)[0]),
  async load(second) {
    const key = this.which(second), data = await REPORTS[key][1](second.split("/")[1]);
    if (this.which(parts()[1]) === key) report = { key, data };
  },
  draw(second) {
    const key = this.which(second);
    return report.key === key && report.data ? REPORTS[key][2](report.data, second.split("/")[1]) : `<header class="head"><div><h1>${REPORTS[key][0]}</h1></div></header><p class="empty">Loading…</p>`;
  },
};

const PRINT = '<button type="button" class="btn" data-print>Print or save as PDF</button>';
/** A button that downloads a list as a spreadsheet. */
const sheetButton = (what, more = "") => `<a class="btn" href="/api/export/${what}${more}" download>Spreadsheet</a>`;
const clockOf = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const dayOf = (ts, long = true) => new Date(ts * 1000).toLocaleDateString([], { weekday: long ? "long" : "short", day: "numeric", month: long ? "long" : "short" });

// ------------------------------------------------------------------ this week
/** Last week in sentences, the jobs for this week, and everything that went wrong. */
function weekPage(r) {
  const sign = (kind) => dot(kind === "news" ? "info" : kind);
  const lines = r.lines.map((l) => `<li>${sign(l.kind)}<span>${esc(l.text)}</span></li>`).join("");
  const jobs = r.jobs.map((j) => `<li>${sign(j.kind)}<a href="#${esc(j.link)}">${esc(j.text)}</a></li>`).join("");
  const rows = r.issues.map((i) => `<tr><td>${pill(i.status === "open" ? i.level : "ok", i.status === "open" ? WORD[i.level] : "Over")}</td><th scope="row"><a href="#issues/${i.id}">${esc(i.device_name)}</a><span class="s">${esc(i.check_name)}: ${esc(i.detail)}</span></th>
      <td class="nowrap">${dayOf(i.opened, false)}<span class="s">${clockOf(i.opened)}</span></td><td class="nowrap">${howLong(i.seconds)}</td><td>${esc(i.owner || "")}</td></tr>`).join("");
  const goes = r.goes_to.length && r.email_on ? `It goes by email every Monday at 8:00 to ${esc(r.goes_to.join(", "))}.` : "It can go by email every Monday at 8:00.";
  const send = can.admin && r.goes_to.length ? `<button type="button" class="btn" data-week-send="${esc(r.goes_to[0])}">Email it now</button>` : "";
  return `<header class="head"><div><p class="crumb"><a href="#reports">Reports</a></p><h1>Your week</h1><p>${dayOf(r.from)} to ${dayOf(r.to)}, watching ${plural(r.watching, "device")}</p></div><div class="buttons">${send}${PRINT}</div></header>
    <div class="cols even"><section class="box says" style="flex:1 1 380px"><div class="title"><h2>Last week</h2></div><ul>${lines}</ul></section>
      <section class="box says" style="flex:1 1 380px"><div class="title"><h2>To do this week</h2><span>${r.jobs.length || ""}</span></div>${jobs ? `<ul>${jobs}</ul>` : '<p class="empty">Nothing needs doing.</p>'}${r.more_jobs ? `<p class="note pad">And ${r.more_jobs} more.</p>` : ""}</section></div>
    <section class="box"><div class="title"><h2>What went wrong</h2><span class="no-print">${sheetButton("issues")}</span></div>${rows ? `<table class="cards-on-phone"><thead><tr><th scope="col">Now</th><th scope="col">Device</th><th scope="col">Started</th><th scope="col">Lasted</th><th scope="col">Looked after by</th></tr></thead><tbody>${rows}</tbody></table>` : '<p class="empty">Nothing at all.</p>'}</section>
    <p class="note no-print">${goes} ${can.admin ? 'Choose who gets it in <a href="#settings/alerts">Settings, Alerts</a>.' : ""}</p>`;
}

// ------------------------------------------------------------------ power cuts
/** Each power cut: when, and what went off, stayed on and never came back. */
function powerPage(r) {
  const list = (title, rows, kind, none, said) => `<div class="cut-list"><h3>${pill(kind, title)} <span class="muted">${rows.length || ""}</span></h3>${rows.length ? `<ul>${rows.map((d) => `<li><span>${esc(d.name)}</span>${d.at && said ? `<span class="s">${clockOf(d.at)}</span>` : ""}</li>`).join("")}</ul>` : `<p class="note">${none}</p>`}</div>`;
  const cuts = r.cuts.map((c) => `<section class="box pad cut"><div class="line-head"><div><h2>${dayOf(c.went)}, ${clockOf(c.went)} to ${clockOf(c.back)}</h2><p class="note">${c.how === "ups" ? "The UPS ran on its battery" : "Off"} for ${howLong(c.seconds)}. ${c.how === "ups" ? "It knows the times exactly." : "The times are about right: they come from when things started again."}</p></div></div>
      <div class="cut-lists">${c.gone.length ? list("Hasn't come back", c.gone, "crit") : list("Everything came back", [], "ok", "Nothing is missing.")}${list("Went off, and came back", c.returned, "ok", "Nothing.", true)}${list("Stayed on", c.stayed, "off", "Nothing that says how long it's been on.")}</div></section>`).join("");
  return `<header class="head"><div><p class="crumb"><a href="#reports">Reports</a></p><h1>Power cuts</h1><p>What went off, what came back, and what didn't</p></div><div class="buttons">${PRINT}</div></header>
    ${cuts || `<section class="box empty"><h2>No power cuts yet</h2>Box Beacon notices one when your network equipment, your storage and it all start again together. With a battery backup (UPS) it knows to the second.</section>`}
    <p class="note no-print">Ten minutes after the power is back, everyone who gets every alert is told what hasn't come back. A UPS plugged into a QNAP, a Synology, a Pi or a Linux machine is found by itself, once it's shared there as a network UPS.</p>`;
}

document.addEventListener("click", async (ev) => {
  const send = ev.target.closest?.("[data-week-send]");
  if (!send) return;
  const to = report.data.goes_to.length > 1 ? prompt(`Who to? ${report.data.goes_to.join(", ")}`, send.dataset.weekSend) : send.dataset.weekSend;
  if (!to) return;
  send.disabled = true;
  await tryTo("POST", "/api/reports/week/send", { to }, `Sent to ${to}`);
  send.disabled = false;
});
