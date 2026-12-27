/*
  Box Beacon dashboard - the licence: Settings, Licence, and what's shown in
  place of anything that needs one.

  What it does: says whether this is the free trial, the free edition or a
  licence, and what it covers. An admin adds a key here, and chooses which
  devices are watched when there are more than it covers. A page that needs a
  licence says what it does and how to get one, and the Overview has a line
  about it, for admins, when something is about to stop or isn't watched.
  What uses it: app.js, for every page, and app/static/settings.js.
  What it needs: app.js (state, windows, FORMS, ask), front.js for the labels,
  and the server's /api/licence. What needs a licence is decided there, in
  app/editions.py: this file only draws it.
*/
"use strict";

const COSTS = "https://boxbeacon.co.uk/costs";
const GET_ONE = `<a class="btn" href="${COSTS}" target="_blank" rel="noreferrer">See the licences</a>`;
// The pages that need a licence, by the start of their address: which part they belong to, their name, and where what was set up before is listed.
const LOCKED = {
  cloud: ["cloud", "Cloud", "/api/settings/cloud", "connections"],
  "maintenance/downtime": ["downtime", "Downtime", "/api/maintenance", "windows"],
  "reports/week": ["reports", "This week"], "reports/cyber": ["reports", "Cyber Essentials"], "reports/handover": ["reports", "Handover pack"], "reports/stickers": ["reports", "Stickers"],
};
// What each part is for, for the page shown in its place. The same words are on the Licence page, from the server.
const PART_WORDS = {
  cloud: "See how much is in your Azure and AWS storage, and what each account costs.",
  downtime: "Tell Box Beacon when you'll be working on something, and it won't send alerts about it. You can still mute anything for up to 8 hours.",
  reports: "The weekly report, Cyber Essentials, the handover pack and stickers to scan, ready to print or send.",
};

/** True if this Box Beacon has a part that needs a licence now. */
const hasPart = (part) => !state || state.licence.has.includes(part);
/** The entry in LOCKED for an address, if it needs a licence and there isn't one. */
function lockedBy(first, second) {
  const page = LOCKED[first] || LOCKED[`${first}/${(second || (first === "reports" ? "week" : "")).split("/")[0]}`];
  return page && !hasPart(page[0]) ? page : null;
}
/** What goes in a button that looks further back than this edition does: it can't be pressed, and says why. */
const tooFarBack = (days) => (hasPart("history") || days <= state.licence.free_days ? "" : ' disabled title="Needs a licence"');
/** A line for a page that's only partly there, saying what isn't, or "" when nothing's missing. */
const lockedNote = (part, words) => (hasPart(part) ? "" : `<p class="locked-note">${picture("lock", 17)}<span>${words} <a href="#settings/licence">About your licence</a></span></p>`);

// ------------------------------------------------------------------ in place of a page
let keptThere = { of: "", rows: [] }; // what was set up on the locked page that's open, before it needed a licence

PAGES.locked = {
  /** What was set up here before: it can be taken away without a licence, passwords and all. */
  async load() {
    const [, name, address, list] = lockedBy(...parts()) || [];
    keptThere = { of: name, rows: address && can.admin ? (await ask("GET", address))[list] : [] };
  },
  draw(second, first) {
    const [part, name, address] = lockedBy(first, second);
    const rows = keptThere.of !== name ? "" : keptThere.rows.map((r) => `<tr><th scope="row">${esc(r.name)}</th><td class="r"><button type="button" class="btn small" data-kept-remove="${esc(`${address}/${encodeURIComponent(r.id)}`)}" data-name="${esc(r.name)}">Remove</button></td></tr>`).join("");
    return `<header class="head"><div><h1>${esc(name)}</h1><p>Part of a licence</p></div></header>
      <section class="box locked">${picture("lock", 34)}<h2>${esc(name)} needs a licence</h2><p>${PART_WORDS[part]}</p>
        <div class="buttons">${can.admin ? '<a class="btn primary" href="#settings/licence">Add a licence</a>' : ""}${GET_ONE}</div>${can.admin ? "" : '<p class="note">An admin can add one.</p>'}</section>
      ${rows ? `<section class="box"><div class="title"><h2>Still set up, but not used</h2><span>It's kept for when there's a licence</span></div><table><tbody>${rows}</tbody></table></section>` : ""}`;
  },
};

// ------------------------------------------------------------------ on the Overview, and in New devices
/** One line for admins when the trial is nearly over, or some devices aren't watched. Nothing the rest of the time. */
function licenceLine() {
  const l = state.licence, resting = state.stages.resting;
  if (!can.admin) return "";
  const soon = l.kind === "trial" && l.days_left <= 7;
  const words = soon ? `<b>${l.days_left <= 1 ? "Your free trial ends today" : `${l.days_left} days left of your free trial`}.</b> <a href="#settings/licence">See what changes after it</a>`
    : l.kind === "free" && l.ended ? `<b>Your licence has ended,</b> so this is the free edition${resting ? `, and ${resting === 1 ? "1 device isn't" : `${resting} devices aren't`} watched` : ""}. <a href="#settings/licence">Put it right</a>`
    : resting ? `<b>${resting === 1 ? "1 device isn't" : `${resting} devices aren't`} watched.</b> ${l.kind === "free" ? "The free edition" : "Your licence"} covers ${l.devices}. <a href="#settings/licence">Choose which</a>` : "";
  return words ? `<p class="licence-line">${picture("certificate", 18)}<span>${words}</span></p>` : "";
}
/** For New devices: said when anything added now wouldn't be watched. */
function noRoomLeft() {
  const l = state.licence;
  if (l.devices === null || l.count < l.devices) return "";
  return `<p class="hint amber">${l.kind === "free" ? "The free edition" : "Your licence"} covers ${l.devices} devices, and you have ${l.count}. Anything you add now is only listed, until you ${can.admin ? '<a href="#settings/licence">choose it instead of another</a>' : "ask an admin to choose it instead of another"} or get a ${l.kind === "free" ? "" : "bigger "}licence.</p>`;
}

// ------------------------------------------------------------------ Settings, Licence
let covered = null; // the latest answer from /api/licence

/** Fetch and draw the page. */
async function loadLicence() {
  try { covered = await ask("GET", "/api/licence"); } catch (err) { notLoaded("licence", err); return; }
  drawLicence();
}
/** What there is now, a box for a key, what a licence adds, and which devices are watched. */
function drawLicence(message = "") {
  const box = document.getElementById("settings-licence"), l = covered;
  if (!box) return;
  const date = (ts) => new Date(ts * 1000).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" });
  const label = l.kind === "trial" ? pill("info", `${plural(l.days_left, "day")} left`) : l.kind === "paid" ? (l.problem ? pill("warn", "Couldn't be checked") : pill("ok", "On")) : l.ended ? pill("warn", "Licence ended") : "";
  const room = l.devices === null ? `As many devices as you like. You have ${l.count}.` : `${l.devices} devices. You have ${l.count}.`;
  const about = { trial: `You have everything until ${date(l.until)}. There's nothing to pay and nothing to cancel.${l.stops.length ? "" : " Nothing here changes after that."}`,
    paid: l.problem ? `The licence service couldn't be reached. Everything carries on until ${date(l.until)}, and it's tried again every hour.` : `Checked ${whenInside(l.checked)}. It's checked once a day.`,
    free: l.ended ? "The licence ended. If you've put it right, press Check now." : l.key ? "The licence service couldn't be reached for too long. It's tried again every hour." : "Free for as long as you like." }[l.kind];
  const key = l.key ? `<p class="note">Your key ends in <code>${esc(l.key)}</code>. This Box Beacon is number <code>${esc(l.id)}</code>.</p>
      <div class="buttons"><button type="button" class="btn" data-licence-check>Check now</button><button type="button" class="btn danger" data-licence-stop>Stop using this key</button></div>` : "";
  const form = `<form class="form" data-form="licence" autocomplete="off"><label>${l.key ? "Use a different key" : "Licence key"}<input type="text" name="key" required autocapitalize="off" spellcheck="false" autocomplete="off" data-lpignore="true" data-1p-ignore data-bwignore placeholder="Paste it from the email it came in"></label>
      <div class="buttons"><button class="btn primary">Use this key</button>${l.kind === "paid" ? "" : GET_ONE}</div><p class="note">Only the key is sent, to boxbeacon.co.uk, to see if it's good. Nothing about your network or your devices.</p></form>`;
  const stops = l.kind === "trial" && l.stops.length ? `<h3>When the trial ends</h3><ul class="plain-list">${l.stops.map((s) => `<li>${esc(s)}</li>`).join("")}</ul><p class="note">Nothing is deleted. Add a key at any time and it all comes back.</p>` : "";
  const adds = l.kind === "paid" ? "" : `<h3>What a licence adds</h3><div class="adds"><div><b>More devices</b><span class="note">More than the ${l.free_devices} that are free.</span></div>${l.features.map((f) => `<div><b>${esc(f.name)}</b><span class="note">${esc(f.about)}</span></div>`).join("")}</div>`;
  box.innerHTML = `<div class="line"><h3>${esc(l.name)}${l.kind === "free" ? " edition" : ""}</h3>${label}</div><p style="margin:0">${room}</p><p class="note">${about}</p>${message}${key}${form}${stops}${chooser()}${adds}`;
  countTicks();
}
/** Which devices are watched, when there are more than are covered. During the trial it's which will be. */
function chooser() {
  const l = covered, over = l.limit !== null && l.count > l.limit;
  if (!over) return "";
  const boxes = l.rows.map((r) => `<label><input type="checkbox" class="tick" value="${esc(r.id)}" ${r.watched ? "checked" : ""}><span><b>${esc(r.name)}</b><span class="s">${esc([oneOf(r.type), r.address].filter(Boolean).join(" · "))}</span></span></label>`).join("");
  return `<h3>${l.kind === "trial" ? `Which ${l.limit} stay watched after the trial` : `Which ${l.limit} are watched`}</h3><p class="note">The ones added first, unless you choose others. The rest stay in your lists, in grey, and come back when there's room.</p>
    <form data-form="watch"><div class="tick-list">${boxes}</div><div class="buttons" style="margin-top:14px"><button class="btn primary">Save</button><span class="note" id="watch-count" role="status"></span></div></form>`;
}
/** Say how many are ticked, and stop more being ticked than there's room for. */
function countTicks() {
  const ticks = [...document.querySelectorAll('[data-form="watch"] .tick')], on = ticks.filter((t) => t.checked).length, full = on >= covered.limit;
  ticks.forEach((t) => { t.disabled = full && !t.checked; });
  const said = document.getElementById("watch-count");
  if (said) said.textContent = full ? `${on} of ${covered.limit} chosen. Untick one to choose another.` : `${on} of ${covered.limit} chosen. ${plural(covered.limit - on, "more", "more")} will be filled in for you.`;
}

FORMS.licence = async (form) => {
  covered = await ask("PUT", "/api/licence", { key: form.key.value });
  await refresh();
  drawLicence(`<p class="good" role="status">Thank you. ${covered.devices === null ? "There's no limit on devices" : `It covers ${covered.devices} devices`}, and everything is switched on.</p>`);
};
FORMS.watch = async (form) => {
  covered = await ask("PUT", "/api/licence/devices", { watch: [...form.querySelectorAll(".tick:checked")].map((t) => t.value) });
  await refresh();
  drawLicence();
  say("Saved");
};

document.addEventListener("change", (ev) => { if (ev.target.matches(".tick")) countTicks(); });
document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const check = on("licence-check"), kept = on("kept-remove");
  if (check) {
    check.disabled = true;
    const answer = await tryTo("POST", "/api/licence/check");
    if (answer) { covered = answer; await refresh(); drawLicence(); say(covered.problem ? "Still can't be reached" : covered.ended ? "It has still ended" : "Your licence is fine", Boolean(covered.problem || covered.ended)); } else check.disabled = false;
    return;
  }
  if (on("licence-stop") && confirm("Stop using this key here? This becomes the free edition, and the key can be used on another Box Beacon.")) {
    const answer = await tryTo("DELETE", "/api/licence", null, "The key is free to use somewhere else");
    if (answer) { covered = answer; await refresh(); drawLicence(); }
    return;
  }
  if (kept && confirm(`Remove ${kept.dataset.name}?`)) {
    if (await tryTo("DELETE", kept.dataset.keptRemove, null, "Removed")) loadPage();
  }
});
