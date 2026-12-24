/*
  Box Beacon dashboard - Maintenance, Updates.

  What it does: shows everything that's waiting to be updated, worst first:
  security holes, then things that only need a restart, then the rest. Each
  line opens to say what's in it, what happens when you do it, and how. From
  there you can plan the downtime, skip it, or say you've looked yourself.
  Box Beacon never installs anything.
  What uses it: app/static/index.html, after pages.js. The page adds itself to
  PAGES, in app.js.
  What it needs: app.js for the shared helpers, pages.js for the window that
  plans downtime, network.js for starred(), and the server's /api/patches and
  /api/maintenance.
*/
"use strict";

let patches = null;       // the latest answer from /api/patches
let patchWhy = "";        // the tile that's pressed: "", "security", "restart", "update", "ok" or "unknown"
let patchKind = "all";    // "all", "hardware" or "software"
let patchPick = "";       // the line that's pressed

const WHY = {
  security: ["Security", "#cf3a34", "Do these first", "lock"], restart: ["Restart", "#f2b01e", "To finish off", "again"], update: ["Updates", "#2458c6", "When it suits", "up"],
  ok: ["Up to date", "#28824c", "Nothing to do", "ok"], unknown: ["Can't tell", "#6b7686", "Look by hand", "unknown"],
};
const WHY_MARKS = { // drawn like the marks in app.js
  lock: '<path d="M8 2.2l4.8 1.700v3.600c0 2.7-2 4.9-4.8 5.7-2.8-.8-4.8-3-4.8-5.700V3.900z"/><path d="M8 5.700v2.400M8 10.200v.1"/>',
  again: '<path d="M12.5 8a4.5 4.5 0 1 1-1.4-3.200M12.6 2.700v2.600H10"/>', up: '<path d="M8 13V3.600M4 7.400l4-4 4 4"/>',
};
/** Why a line is on the page, with its mark and word. */
function whyPill(row, planned) {
  if (row.skipped) return pill("offline", "Skipped");
  if (planned) return pill("info", "Planned");
  if (row.why === "ok" || row.why === "unknown") return pill(row.why, WHY[row.why][0]);
  return `<span class="pill why-${esc(row.why)}"><svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${WHY_MARKS[WHY[row.why][3]]}</svg>${row.why === "update" ? "Update" : WHY[row.why][0]}</span>`;
}
/** How long something has been waiting, in days. */
function waited(since) {
  if (!since) return "";
  const days = Math.floor((Date.now() / 1000 - since) / 86400);
  return days < 1 ? "New today" : plural(days, "day");
}
/** The next planned downtime that covers a device by name, if there is one. */
const plannedFor = (id) => (plan?.windows || []).find((w) => w.next && w.repeat === "once" && w.targets.some((t) => t.kind === "device" && t.id === id));

PAGES.patches = {
  async load() { [patches, plan] = await Promise.all([ask("GET", "/api/patches"), ask("GET", "/api/maintenance")]); },
  /** The lines to show. What's up to date or can't tell stays out of the way until its tile is pressed or it's searched for. */
  shown() {
    const text = searchText.toLowerCase();
    return patches.rows.filter((r) => (patchWhy ? r.why === patchWhy : text || !["ok", "unknown"].includes(r.why)) && (patchKind === "all" || r.area === patchKind)
      && (!text || `${r.name} ${r.kind} ${r.title} ${r.now} ${r.names.join(" ")}`.toLowerCase().includes(text)));
  },
  draw() {
    const head = `<header class="head"><div><h1>Updates</h1><p>What's waiting on all your hardware and software. Box Beacon tells you; it never installs anything.</p></div>${sheetButton("updates")}${searchBox("Find a device or program")}</header>`;
    if (!patches) return `${head}<p class="empty">Loading…</p>`;
    const tiles = Object.entries(WHY).map(([key, [label, colour, note]]) => `<button type="button" class="tile" data-why="${key}" aria-pressed="${patchWhy === key}">
        <span class="k"><i class="sq" style="background:${colour}"></i>${label}</span><strong>${patches.counts[key]}</strong><span class="s">${note}</span></button>`).join("");
    const rows = this.shown(), pick = rows.find((r) => r.key === patchPick) || rows[0], left = rows.filter((r) => !r.skipped).length;
    const kinds = [["all", "Everything"], ["hardware", "Hardware"], ["software", "Software"]].map(([key, label]) => `<button type="button" class="btn" data-patch-kind="${key}" aria-pressed="${patchKind === key}">${label}</button>`).join("");
    const lines = rows.map((r) => `<button type="button" class="patch" data-patch="${esc(r.key)}" aria-pressed="${r === pick}"><span>${whyPill(r, plannedFor(r.device))}</span><span><b>${esc(r.name)}</b><span class="s">${esc(r.kind)}</span></span>
        <span>${esc(r.title)}<span class="s">${esc(r.now)}</span></span><span class="s">${esc(waited(r.since))}</span></button>${r === pick ? `<div class="patch-here">${this.detail(r)}</div>` : ""}`).join("");
    const none = patches.rows.length ? patchWhy || searchText || patchKind !== "all" ? "Nothing here matches." : "Everything that can say is up to date." : "Nothing to show yet. Add a PC, a Mac, a Pi or a switch first.";
    return `${head}<div class="tiles">${tiles}</div>
      <div class="cols"><section class="box" style="flex:5 1 520px"><div class="chips patch-kinds" role="group" aria-label="Show">${kinds}<span class="s">${plural(left, "thing")}${patchWhy || searchText ? "" : " waiting"}</span></div>
          ${rows.length ? `<div class="patch-head" aria-hidden="true"><span>Why</span><span>Device</span><span>What's new</span><span>Waiting</span></div>${lines}` : `<p class="empty">${none}</p>`}</section>
        <section class="box pad patch-side" style="flex:3 1 320px" aria-live="polite">${pick ? this.detail(pick) : `<p class="empty">Press a line to see what's in it.</p>`}</section></div>
      <p class="note">Newest switch firmware is from Box Beacon's own list, last checked on ${esc(patches.listed_on)}.</p>`;
  },
  /** One line in full. */
  detail(r) {
    const planned = plannedFor(r.device), waiting = ["security", "restart", "update"].includes(r.why) && !r.skipped, version = r.now.replace(/^You have /, "");
    const facts = [["You have", r.new || r.now.startsWith("You have") ? version : ""], ["Newest", r.new], ["Waiting for", waited(r.since)], ["You last looked", r.looked ? when(r.looked) : ""], ["How we know", r.source]].filter(([, v]) => v);
    const inside = r.names.length > 1 ? `<h3>What's waiting</h3><ul class="under-list">${r.names.slice(0, 8).map((n) => `<li>${esc(n)}</li>`).join("")}${r.count > 8 ? `<li class="s">and ${r.count - 8} more</li>` : ""}</ul>` : "";
    const effect = !waiting ? "" : r.behind ? `It restarts, and ${plural(r.behind, "device loses", "devices lose")} the network for a few minutes.` : r.why === "restart" ? "It's off for a few minutes while it restarts." : "";
    const steps = r.how.length && r.why !== "ok" ? `<h3>How to do it</h3><ol class="under-list">${r.how.map((s) => `<li>${starred(s)}</li>`).join("")}</ol>` : "";
    const buttons = !can.change ? "" : [
      waiting && !planned ? `<button type="button" class="btn primary" data-plan-for="${esc(r.device)}">Plan downtime</button>` : "",
      planned ? `<a class="btn" href="#maintenance/downtime">See it in Downtime</a>` : "",
      waiting && r.why !== "restart" ? `<button type="button" class="btn" data-skip="${esc(r.key)}">Skip this one</button>` : "",
      r.skipped ? `<button type="button" class="btn" data-skip="${esc(r.key)}" data-back="1">Stop skipping it</button>` : "",
      r.why === "unknown" ? `<button type="button" class="btn primary" data-looked="${esc(r.device)}">I've looked today</button>` : "",
    ].join("");
    return `<div class="top"><div><span class="s">${esc(r.name)}, ${esc(r.kind)}</span><h2>${esc(r.title)}</h2></div>${whyPill(r, planned)}</div>
      ${r.note ? `<p class="hint ${r.why === "security" ? "red" : ""}">${esc(r.note)}${r.link ? ` <a href="${esc(r.link)}" target="_blank" rel="noopener">Read the maker's notice</a>` : ""}</p>` : ""}${planned ? `<p class="hint green"><b>Planned:</b> ${esc(planned.when)}. Alerts stay quiet until it's done.</p>` : ""}${r.skipped ? `<p class="hint">Skipped. It comes back when there's something newer.</p>` : ""}
      <dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>${inside}${effect ? `<h3>When you do it</h3><p class="plain">${effect}</p>` : ""}${steps}
      <div class="buttons">${buttons}<a class="btn" href="${deviceLink(r.device)}">Open the device</a></div>`;
  },
};

document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const why = on("why"), kind = on("patch-kind"), line = on("patch"), skip = on("skip"), looked = on("looked"), book = on("plan-for");
  if (why) { patchWhy = patchWhy === why.dataset.why ? "" : why.dataset.why; render(); return; }
  if (kind) { patchKind = kind.dataset.patchKind; render(); return; }
  if (line) { patchPick = line.dataset.patch; render(); return; }
  if (skip) { const back = Boolean(skip.dataset.back), answer = await tryTo("POST", "/api/patches/skip", { key: skip.dataset.skip, skip: !back }, back ? "It's back on the list" : "Skipped until there's something newer"); if (answer) { patches = answer; render(); } return; }
  if (looked) { const answer = await tryTo("POST", "/api/patches/looked", { device: looked.dataset.looked, looked: true }, "Thank you. It counts as up to date for 3 months."); if (answer) { patches = answer; render(); } return; }
  if (book) {
    const row = patches.rows.find((r) => r.device === book.dataset.planFor), sunday = new Date();
    sunday.setDate(sunday.getDate() + (7 - sunday.getDay()));
    const date = `${sunday.getFullYear()}-${String(sunday.getMonth() + 1).padStart(2, "0")}-${String(sunday.getDate()).padStart(2, "0")}`;
    planWindow("", { name: `Update ${row.name}`.slice(0, 60), repeat: "once", date, start: "06:00", end: "06:30", days: [1], nth: 1, weekday: 0, targets: [{ kind: "device", id: row.device }] });
  }
});
