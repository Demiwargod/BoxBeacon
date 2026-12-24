/*
  Box Beacon dashboard - what an event means.

  What it does: pressing a line in a device's "Errors and events", or in
  "Recent changes" on the Overview, opens a box that says which device it was,
  what it means in plain words, what to do, when it started and how long it
  lasted, how often it has happened, and what else went wrong in the same few
  minutes. The server works all of that out (app/episodes.py).

  What uses it: app/static/index.html, after app.js, whose lists have the lines.
  What it needs: app.js for the window and the shared helpers, and the server's
  /api/events/{id}.
*/
"use strict";

/** "Fri 19 Dec, 19:03", or only the time when the day has just been said. */
function dayAndTime(ts, after = null) {
  const d = new Date(ts * 1000), time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (after !== null && new Date(after * 1000).toDateString() === d.toDateString()) return time;
  return `${d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })}, ${time}`;
}
/** An event's stage as the pages show it: a device that isn't answering is "Critical" in the list of changes. */
const eventPill = (stage) => pill(stage in WORD ? stage : "unknown");

/** Open the box that explains one event. */
async function explainEvent(id) {
  let e;
  try { e = await ask("GET", `/api/events/${encodeURIComponent(id)}`); } catch (err) { say(err.message, true); return; }
  const type = state.types.find((t) => t.key === e.type), one = type ? oneOf(type.label) : "Device", what = { wifi: "access point", firewall: "gateway" }[e.type] || one.toLowerCase();
  const itself = e.where.hub ? `This is the ${what} itself, not something connected to it.` : "";
  const facts = [["Device", `${esc(e.name)}<span class="s">${esc([e.type === "wifi" ? "Access point" : one, e.model, e.address].filter(Boolean).join(" · "))}</span>`],
    ["Lasted", e.ended ? `${esc(e.lasted)}<span class="s">${dayAndTime(e.started)} to ${dayAndTime(e.ended, e.started)}</span>` : `${esc(e.lasted)} so far<span class="s">Since ${dayAndTime(e.started)}</span>`],
    [e.where.link === "wifi" ? "Joined to" : e.where.link === "inside" ? "Runs on" : "Plugged into", e.where.to_name ? `${esc(e.where.to_name)}${e.where.port ? `, port ${esc(e.where.port)}` : ""}` : ""],
    ["Behind it", e.where.behind ? plural(e.where.behind, "device") : ""],
    ["How often", e.month > 1 ? `${plural(e.week, "time")} in the week up to then<span class="s">${e.month} in 30 days</span>` : "The first time in 30 days"],
    ["Issue", e.issue ? `<a href="#issues/${e.issue}">Issue ${e.issue}</a>` : ""]].filter(([, v]) => v);
  const line = (x) => `<li>${eventPill(x.stage)}<span>${x.name ? `<b>${esc(x.name)}</b> ` : ""}${esc(x.stage === "ok" ? "Back to normal" : x.summary)}</span><span class="s nowrap">${clockTime(x.ts)}</span></li>`;
  const steps = e.steps.length ? `<h3>Step by step</h3><ul class="happened">${e.steps.map(line).join("")}</ul>` : "";
  const others = `<h3>At the same time</h3><p class="plain">${esc(e.suggests)}</p>${e.others.length ? `<ul class="happened">${e.others.map(line).join("")}</ul>${e.more ? `<p class="note">And ${e.more} more.</p>` : ""}` : ""}`;
  const elsewhere = e.here && parts()[1] !== e.device_id ? `<a class="btn primary" href="${deviceLink(e.device_id)}">Open ${esc(e.name)}</a>` : "";
  openWindow(`${e.name}: ${e.detail || e.check}`, `<div class="event-box"><p class="event-top">${eventPill(e.stage)}<span>${esc(e.check)}${e.detail ? `: ${esc(e.detail)}` : ""}</span></p>
    ${e.means ? `<div><h3>What it means</h3><p class="plain">${esc(e.means)}${itself ? ` <b>${esc(itself)}</b>` : ""}</p></div>` : itself ? `<p class="plain">${esc(itself)}</p>` : ""}
    ${e.do ? `<div><h3>What to do</h3><p class="plain">${esc(e.do)}</p></div>` : ""}
    <dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>${steps}${others}
    <div class="buttons">${elsewhere}<button type="button" class="btn" data-window-close>Close</button></div></div>`);
}
/** The time to the second: things that happen together are told apart by seconds. */
const clockTime = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

document.addEventListener("click", (ev) => {
  const event = ev.target.closest?.("[data-event]");
  if (event) explainEvent(event.dataset.event);
});
