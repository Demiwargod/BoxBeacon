/*
  Box Beacon dashboard - Maintenance, Too old.

  What it does: lists what its maker has stopped fixing, or soon will. Systems
  are worked out from their version. For a switch or a camera nobody can work
  it out, so there's a button to look it up, and a place to say what you found.
  What uses it: app/static/index.html, after patches.js.
  What it needs: app.js for the shared helpers, network.js for starred(), the
  look of the Updates page in network.css, and the server's /api/too-old.
*/
"use strict";

let tooOld = null;     // the latest answer from /api/too-old
let oldTile = "";      // the tile that's pressed: "", "ended", "soon", "unknown" or "ok"
let oldPick = "";      // the line that's pressed
// Each state: its name on the tile, its colour, the line under the number, and the mark and word on a line.
const OLD = { ended: ["Too old", "#cf3a34", "No more fixes", "crit", "Too old"], soon: ["Ending soon", "#f2b01e", "Plan ahead", "warn", "Ending"],
  unknown: ["Can't tell", "#6b7686", "Look it up", "unknown", "Can't tell"], ok: ["Looked after", "#28824c", "Nothing to do", "ok", "Fine"] };

/** "2026-10-13" as "13 Oct 2026", and "2027-05" as "May 2027". */
const dayInWords = (date) => new Date(`${date.length === 7 ? `${date}-28` : date}T12:00`).toLocaleDateString([], { ...(date.length === 7 ? {} : { day: "numeric" }), month: "short", year: "numeric" });

PAGES.tooOld = {
  async load() { tooOld = await ask("GET", "/api/too-old"); },
  /** The lines to show. What's still looked after stays out of the way until its tile is pressed or it's searched for. */
  shown() {
    const text = searchText.toLowerCase();
    return tooOld.rows.filter((r) => (oldTile ? r.state === oldTile : text || r.state !== "ok") && (!text || `${r.name} ${r.what} ${r.devices.map((d) => d.name).join(" ")}`.toLowerCase().includes(text)));
  },
  draw() {
    const head = `<header class="head"><div><h1>Too old</h1><p>What its maker has stopped fixing. A hole found after that stays open.</p></div>${searchBox("Find a device or system")}</header>`;
    if (!tooOld) return `${head}<p class="empty">Loading…</p>`;
    const many = (state) => tooOld.rows.filter((r) => r.state === state).reduce((sum, r) => sum + r.devices.length, 0);
    const tiles = Object.entries(OLD).map(([key, [label, colour, note]]) => `<button type="button" class="tile" data-old-tile="${key}" aria-pressed="${oldTile === key}"><span class="k"><i class="sq" style="background:${colour}"></i>${label}</span><strong>${many(key)}</strong><span class="s">${note}</span></button>`).join("");
    const rows = this.shown(), pick = rows.find((r) => r.key === oldPick) || rows[0];
    const lines = rows.map((r) => `<button type="button" class="patch" data-old="${esc(r.key)}" aria-pressed="${r === pick}"><span>${pill(OLD[r.state][3], OLD[r.state][4])}</span><span><b>${esc(r.name)}</b><span class="s">${r.what ? esc(r.what) : plural(r.devices.length, "device")}</span></span>
        <span>${r.state === "unknown" ? '<span class="muted">No date known</span>' : esc(r.why)}</span><span class="s">${r.ends ? dayInWords(r.ends) : ""}</span></button>${r === pick ? `<div class="patch-here">${this.detail(r)}</div>` : ""}`).join("");
    const none = tooOld.rows.length ? (oldTile || searchText ? "Nothing here matches." : "Everything is still looked after.") : "Nothing to show yet. Add a PC, a Mac, a Pi or a switch first.";
    return `${head}<div class="tiles four">${tiles}</div>
      <div class="cols"><section class="box" style="flex:5 1 520px">${rows.length ? `<div class="patch-head" aria-hidden="true"><span>How it is</span><span>Device</span><span>Why</span><span>Last day</span></div>${lines}` : `<p class="empty">${none}</p>`}</section>
        <section class="box pad patch-side" style="flex:3 1 320px" aria-live="polite">${pick ? this.detail(pick) : '<p class="empty">Press a line to see more.</p>'}</section></div>
      <p class="note">The dates are from the makers' own pages, last checked on ${esc(tooOld.checked_on)}.</p>`;
  },
  /** One line in full, and what to do about it. */
  detail(r) {
    const devices = r.devices.length > 1 ? `<h3>Which ones</h3><ul class="under-list">${r.devices.slice(0, 12).map((d) => `<li><a href="${deviceLink(d.id)}">${esc(d.name)}</a></li>`).join("")}${r.devices.length > 12 ? `<li class="s">and ${r.devices.length - 12} more</li>` : ""}</ul>` : "";
    const look = `https://duckduckgo.com/?q=${encodeURIComponent(`${r.what || r.name} end of support security updates`)}`;
    const how = r.state === "unknown" ? ["Look it up, on the maker's own page if you can. They call it *end of life*, *end of support* or *end of security updates*.", "Then press what you found, and Box Beacon remembers."] : r.state === "ok" ? [] : r.how.length ? r.how : ["Plan to replace it.", "Until then, keep it off the internet, and off the network that holds anything that matters."];
    const buttons = [r.link ? `<a class="btn" href="${esc(r.link)}" target="_blank" rel="noopener">${esc(r.maker)}'s own page</a>` : r.state === "ok" && !r.said ? "" : `<a class="btn${r.state === "unknown" ? " primary" : ""}" href="${esc(look)}" target="_blank" rel="noopener">Look it up</a>`];
    if (can.change) {
      if (r.said) buttons.push(`<button type="button" class="btn" data-old-says="" data-key="${esc(r.key)}">Take that answer back</button>`);
      else if (r.state !== "ok") buttons.push(`<button type="button" class="btn" data-old-ok="${esc(r.key)}">Still looked after</button>`, r.state === "unknown" ? `<button type="button" class="btn" data-old-says="old" data-key="${esc(r.key)}">Too old</button>` : "");
    }
    return `<div class="top"><div><span class="s">${esc(r.what ? r.name : plural(r.devices.length, "device"))}</span><h2>${esc(r.what || r.name)}</h2></div>${pill(OLD[r.state][3], OLD[r.state][4])}</div>
      <p class="plain">${esc(r.why)}${r.state === "soon" && r.ends ? ` That's in ${plural(r.days, "day")}.` : ""}</p>${devices}${how.length ? `<h3>What to do</h3><ol class="under-list">${how.map((s) => `<li>${starred(s)}</li>`).join("")}</ol>` : ""}
      <div class="buttons">${buttons.join("")}${r.devices.length === 1 ? `<a class="btn" href="${deviceLink(r.devices[0].id)}">Open the device</a>` : ""}</div>`;
  },
};

/** Send what a person found out. */
async function sayOld(key, body, done) {
  const answer = await ask("PUT", `/api/too-old/${encodeURIComponent(key)}`, body);
  tooOld = answer;
  say(done);
  render();
  refresh();
}
FORMS.lookedAfter = (form) => sayOld(form.dataset.key, { says: "ok", until: form.until.value }, "Saved");

document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const tile = on("old-tile"), line = on("old"), fine = on("old-ok"), says = on("old-says");
  if (tile) { oldTile = oldTile === tile.dataset.oldTile ? "" : tile.dataset.oldTile; render(); return; }
  if (line) { oldPick = line.dataset.old; render(); return; }
  if (fine) {
    const row = tooOld.rows.find((r) => r.key === fine.dataset.oldOk);
    openWindow(`${row.name} is still looked after`, `<form class="form" data-form="lookedAfter" data-key="${esc(row.key)}"><label>Until when?<input type="month" class="in" name="until" pattern="20[0-9][0-9]-(0[1-9]|1[0-2])" placeholder="2029-06"><small>The month its security updates end. Leave it empty if the maker doesn't say, and Box Beacon asks again in a year.</small></label>
      <div class="buttons"><button class="btn primary">Save</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
    return;
  }
  if (says) { try { await sayOld(says.dataset.key, { says: says.dataset.oldSays }, says.dataset.oldSays ? "Saved" : "Taken back"); } catch (err) { say(err.message, true); } }
});
