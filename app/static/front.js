/*
  Box Beacon - the front page: the five boxes along the top, the circle, what
  needs attention, the last 24 hours and recent changes.

  What it does: draws the front page for both the Overview and the wall screen,
  so the two always look the same. Things to press, and the words that say
  what's wrong, are only there when the dashboard asks for them: the wall
  screen has no login. It also has the small things every page uses, such as
  status labels and their marks.

  Nothing here writes a style into the page: the wall screen's safety rules
  don't allow it. Colours come from classes in front.css, or from drawings.
  What uses it: app/static/app.js (the Overview, and every other page) and
  app/static/wall.js (the wall screen). To change the front page, change this
  file and front.css, and both screens follow.
  What it needs: circle.js, loaded before it.
*/
"use strict";

// The little marks inside a status label, on a 16 by 16 grid.
const MARKS = {
  ok: '<path d="M3.4 8.6l3 3 6.2-6.8"/>', warn: '<path d="M8 3v6.2M8 12.5v.1"/>', crit: '<path d="M4.2 4.2l7.6 7.6M11.8 4.2l-7.6 7.6"/>',
  down: '<path d="M8 3v9.5M4 8.7l4 4 4-4"/>', purple: '<circle cx="8" cy="8" r="5.5"/><path d="M8 5v3.2l2.1 1.2"/>',
  offline: '<circle cx="8" cy="8" r="4.5"/>', resting: '<path d="M5.8 4v8M10.2 4v8"/>', info: '<path d="M8 7.4v5.2M8 3.6v.1"/>', unknown: '<path d="M5.7 6.2a2.3 2.3 0 1 1 3.4 2c-.8.5-1.1.9-1.1 1.6M8 12.7v.1"/>',
};
/** The mark for a stage, e.g. a tick for OK. It's as tall as it says, or as the writing round it when it says nothing. */
const mark = (stage, size = "1.04em") =>
  `<svg width="${size}" height="${size}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"
     stroke-linejoin="round" aria-hidden="true">${MARKS[stage] || MARKS.unknown}</svg>`;
/** A status label with its mark and word, e.g. "✕ Critical". Down flashes. */
const pill = (stage, text) =>
  `<span class="pill ${esc(stage)}${stage === "down" ? " flash" : ""}">${stage === "info" || stage === "lock" || stage === "off" ? "" : mark(stage)}${esc(text ?? WORD[stage])}</span>`;
/** A small coloured square holding a status mark. */
const dot = (stage) => `<span class="dot ${esc(stage)}${stage === "down" ? " flash" : ""}" aria-hidden="true">${mark(stage, 14)}</span>`;

const isProblem = (d) => RANK[d.stage] >= RANK.warn;
/** Switched off, or more than the licence covers: shown in grey, and nothing to worry about. */
const greyed = (d) => d.stage === "offline" || d.stage === "resting";
const worstOf = (devices) => devices.reduce((w, d) => (RANK[d.stage] > RANK[w] ? d.stage : w), "ok");
const byWorst = (a, b) => RANK[b.stage] - RANK[a.stage] || (a.since || 0) - (b.since || 0);
const plural = (n, word, words = `${word}s`) => `${n} ${n === 1 ? word : words}`;
/** One of a type, e.g. "Servers" -> "Server". UPS, Wi-Fi and Storage stay as they are. */
const ONE_OF = { Switches: "Switch", "Smart switches": "Smart switch", "TVs and screens": "TV or screen", "Other smart devices": "Smart device" };
const oneOf = (label) => ONE_OF[label] || label.replace(/s$/, "");

// ------------------------------------------------------------------ the five boxes along the top
// Critical and over 8 hours share a box: one is just the other left longer.
const TILE_STAGES = { down: ["down"], crit: ["crit", "purple"], warn: ["warn"], ok: ["ok", "unknown"], offline: ["offline", "resting"] };
const TILE_COUNTS = { ...TILE_STAGES, offline: ["offline"] }; // the ones that aren't watched have words of their own
const TILE_NAMES = { down: "Down", crit: "Critical", warn: "Warnings", ok: "OK", offline: "Offline" };

/** Down, Critical, Warnings, OK and Offline, with how many of each. `pressed` is the one that's pressed in, or "". Without it they're only for looking at. */
function tiles(view, pressed) {
  const { stages, timing } = view, down = view.devices.filter((d) => d.stage === "down"), press = pressed !== undefined;
  const notes = {
    down: down.length ? `Longest ${lasted(Math.min(...down.map((d) => d.since || Infinity))).replaceAll(" ", "\u00a0")}` : "Nothing is down", // spaces that don't split the time over two lines
    crit: stages.purple ? `${stages.purple} for over ${timing.purple_hours} h` : `None over ${timing.purple_hours} h`,
    warn: view.muted ? `${view.muted} muted` : "None muted",
    ok: stages.unknown ? `${stages.unknown} not known` : "No action needed",
    offline: stages.resting ? `${stages.resting} not watched` : "Switched off or away",
  };
  return `<div class="tiles"${press ? ' role="group" aria-label="Show only"' : ""}>${Object.entries(TILE_NAMES).map(([key, name]) => {
    const inside = `<span class="k"><i class="sq ${key}"></i>${name}</span><strong>${TILE_COUNTS[key].reduce((sum, stage) => sum + (stages[stage] || 0), 0)}</strong><span class="s">${esc(notes[key])}</span>`;
    return press ? `<button type="button" class="tile" data-tile="${key}" aria-pressed="${pressed === key}">${inside}</button>` : `<div class="tile">${inside}</div>`;
  }).join("")}</div>`;
}

// ------------------------------------------------------------------ the boxes beside the circle
/** Devices one under another, in the order they're given. `open` adds what's happening to each, and lets it be pressed: for the dashboard only. */
function deviceList(devices, open = false) {
  const line = (d) => `<tr class="${open ? "opens" : ""}${greyed(d) ? ` is-${d.stage}` : ""}"${open ? ` data-device="${esc(d.id)}"` : ""}>
      <th scope="row" class="c-name">${open ? `<a href="#device/${encodeURIComponent(d.id)}">${esc(d.name)}</a>` : `<span>${esc(d.name)}</span>`}<span class="s">${esc(oneOf(d.type_label))}</span></th>
      <td class="c-status">${pill(d.stage)}</td>${open ? `<td class="c-what">${esc(d.summary)}${d.quiet ? `<span class="s">Quiet until ${until(d.quiet.until)}</span>` : ""}</td>` : ""}
      <td class="r nowrap c-for">${d.since ? lasted(d.since) : ""}</td></tr>`;
  return `<div class="scroll"><table class="list-table"><thead><tr><th scope="col">Device</th><th scope="col">Status</th>${open ? '<th scope="col">What\'s happening</th>' : ""}<th scope="col" class="r">For</th></tr></thead><tbody>${devices.map(line).join("")}</tbody></table></div>`;
}

const RANK_NAMES = Object.keys(RANK); // the stage for each number in the 24-hour bars
/** A 24-hour bar: 48 half hours, coloured by the worst in each. Runs of the same colour are joined, so it stays light to draw. */
function dayBar(slots, label) {
  if (!slots?.length) return "";
  const colours = slots.map((rank) => (rank === null || rank === undefined ? "#e4e9ef" : rank < 0 ? "#c3ccd8" : COLOUR[RANK_NAMES[rank]]));
  let parts = "";
  for (let i = 0; i < colours.length;) {
    let j = i;
    while (colours[j] === colours[i]) j += 1;
    parts += `<rect x="${i}" width="${j - i + 0.05}" height="1" fill="${colours[i]}"/>`; // a hair wider, or a thin line shows between two
    i = j;
  }
  const seen = slots.filter((rank) => rank !== null && rank !== undefined && rank >= 0);
  const good = seen.filter((rank) => rank < RANK.warn).length;
  const words = seen.length ? `${label}, last 24 hours: OK for ${Math.round(good / seen.length * 100)}% of the time it was seen` : `${label}: no data yet`;
  return `<span class="day" role="img" aria-label="${esc(words)}" title="${esc(words)}"><svg viewBox="0 0 ${colours.length} 1" preserveAspectRatio="none" aria-hidden="true">${parts}</svg></span>`;
}

/** One line for each area: its last 24 hours, and how much of that time nothing in it was critical. */
const lastDay = (areas) => `<div class="areas">${areas.map((a) => `<div class="area"><span>${esc(a.label)}</span>${dayBar(a.history, a.label)}<b>${a.uptime === null ? "–" : `${a.uptime}%`}</b></div>`).join("")}</div>`;

/** A change in words, e.g. "went offline". */
const changeWords = (stage) => ({ ok: "is OK again", offline: "went offline", warn: "has a warning", crit: "turned critical", unknown: "stopped giving data" }[stage] || esc(stage));
/** What has changed lately, newest first: as many as there's room for. One with a number can be pressed, to say what it means: for the dashboard only. */
const recentChanges = (changes) => (!changes.length ? `<p class="empty">No changes yet.</p>` : `<ul class="changes">${changes.map((c) => {
  const words = `<b>${esc(c.name)}</b> ${changeWords(c.stage)}`;
  return `<li><span class="muted">${clock(c.ts)}</span><i class="sq ${esc(c.stage)}"></i>${c.id ? `<button type="button" class="change" data-event="${c.id}" title="${esc(c.summary)}">${words}</button>` : `<span class="change">${words}</span>`}</li>`;
}).join("")}</ul>`);

/**
 * The whole front page.
 *   view      devices, stages, areas, timing, changes, and how many problems are muted
 *   circle    the circle, already drawn
 *   needs     { title, side, list }: the box of devices that need attention, and what goes at the end of its title
 *   pressed   the box along the top that's pressed in, or undefined when there's nothing to press
 */
function frontPage(view, { circle, needs, pressed }) {
  return `${tiles(view, pressed)}<div class="over">
    <section class="box circle-box" aria-labelledby="circle-title"><div class="title"><h2 id="circle-title">All ${plural(view.devices.length, "device")}</h2><span>bigger is waiting longer</span></div><div class="circle">${circle}</div></section>
    <div class="info"><section class="box needs" aria-labelledby="list-title"><div class="title"><h2 id="list-title">${needs.title}</h2>${needs.side}</div>${needs.list}</section>
      <section class="box" aria-labelledby="day-title"><h2 id="day-title">Last 24 hours</h2>${lastDay(view.areas)}</section>
      <section class="box changes-box" aria-labelledby="changes-title"><h2 id="changes-title">Recent changes</h2>${recentChanges(view.changes)}</section></div></div>`;
}
