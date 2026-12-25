/*
  Box Beacon - the bubble circle, and what the dashboard and the wall screen share.

  What it does: the stages' icons, words and colours, safe text, "how long"
  times, and the circle with a bubble for every device: placed at random but
  always in the same spot, bigger the longer a problem has lasted, down
  devices flashing in the middle.
  What uses it: app/static/app.js (the dashboard) and app/static/wall.js (the
  wall screen). Each page loads this file first.
  What it needs: nothing else.
*/
"use strict";

// How each stage is shown: always an icon and a word as well as a colour.
const ICON = { ok: "✓", warn: "!", crit: "✕", unknown: "?", purple: "◆", down: "↓", offline: "○", resting: "‖" };
const WORD = { ok: "OK", warn: "Warning", crit: "Critical", unknown: "Unknown", purple: "Over 8 h", down: "Down", offline: "Offline", resting: "Not watched" };
// Offline and resting (more devices than the licence covers) are last and below OK: neither is a problem. Keep them
// last, because the 24-hour bars look the others up by their place in this list.
const RANK = { ok: 0, unknown: 1, warn: 2, crit: 3, purple: 4, down: 5, offline: -1, resting: -2 };
const COLOUR = { ok: "#28824c", warn: "#f2b01e", crit: "#cf3a34", unknown: "#6b7686", purple: "#5f3dc4", down: "#cf3a34", offline: "#d3dae3", resting: "#e9edf3" };

/** Make text safe to put on the page: everything that came from a device goes through this. */
const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

/** How long since a time, as "2 h 04 m" or "18 m". */
function lasted(ts) {
  const minutes = Math.max(0, Math.floor((Date.now() / 1000 - ts) / 60));
  if (minutes < 60) return `${minutes} m`;
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? `${hours} h ${String(minutes % 60).padStart(2, "0")} m` : `${Math.floor(hours / 24)} d`;
}

/** Show a time as "21:40" if it was today, otherwise as "11 Dec". */
function clock(ts) {
  const d = new Date(ts * 1000);
  const today = new Date().toDateString() === d.toDateString();
  return today
    ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString([], { day: "numeric", month: "short" });
}

/** A time still to come: "21:40", "06:00 tomorrow", "Fri 06:00", or "3 Jan, 06:00" once it's a week away. */
function until(ts) {
  const then = new Date(ts * 1000), midnight = (d) => new Date(d).setHours(0, 0, 0, 0);
  const days = Math.round((midnight(then) - midnight(Date.now())) / 86400000);
  const time = then.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (days <= 0) return time;
  if (days === 1) return `${time} tomorrow`;
  return days < 7 ? `${then.toLocaleDateString([], { weekday: "short" })} ${time}` : `${then.toLocaleDateString([], { day: "numeric", month: "short" })}, ${time}`;
}

// ------------------------------------------------------------------ the circle
/** A number from text, always the same for the same text: places each bubble in its own spot. */
function hashOf(text) {
  let h = 2166136261;
  for (const ch of String(text)) { h ^= ch.charCodeAt(0); h = Math.imul(h, 16777619); }
  return h >>> 0;
}

/** A stream of "random" numbers between 0 and 1 that starts the same way every time for the same seed. */
function seeded(seed) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Where the bubbles of the devices that are down go, in the middle: [their size, [x, y] for each].
 * Up to 6 make one ring. More than that (a switch with a whole office behind it) are packed like
 * coins round a coin: 1, then 6 round it, then 12, and get smaller if they wouldn't fit otherwise.
 */
function middle(count, size, R) {
  if (count <= 6) {
    const ring = count < 2 ? 0 : size * 1.45 / Math.sin(Math.PI / count);
    return [size, Array.from({ length: count }, (_, i) => [ring * Math.cos(2 * Math.PI * i / count), ring * Math.sin(2 * Math.PI * i / count)])];
  }
  let rings = 1;
  while (1 + 3 * rings * (rings + 1) < count) rings++;
  // Each needs 18 more than its own width for the dashed ring round it.
  const r = Math.max(4, Math.min(size, (R - 12 - 18 * rings) / (2 * rings + 1))), spots = [[0, 0]];
  for (let ring = 1; spots.length < count; ring++) {
    const here = Math.min(6 * ring, count - spots.length), out = ring * (2 * r + 18);
    for (let i = 0; i < here; i++) spots.push([out * Math.cos(2 * Math.PI * i / here), out * Math.sin(2 * Math.PI * i / here)]);
  }
  return [r, spots];
}

/**
 * Where each bubble goes. Down devices go in the middle. Every other device has
 * its own fixed list of random spots and takes the first one that's free, so
 * bubbles stay put from one refresh to the next. Problems are placed first so
 * the big ones always find room.
 */
function layout(devices, R, idOf) {
  const area = devices.reduce((sum, d) => sum + d.scale * d.scale, 0) || 1;
  const base = Math.max(4, Math.min(15, R * Math.sqrt(0.3 / area)));
  const down = devices.filter((d) => d.stage === "down");
  const rest = devices.filter((d) => d.stage !== "down")
    .sort((a, b) => (RANK[b.stage] >= RANK.warn) - (RANK[a.stage] >= RANK.warn) || hashOf(idOf(a)) - hashOf(idOf(b)));
  const [size, spots] = middle(down.length, base * (down[0]?.scale || 1), R);
  const placed = down.map((d, i) => ({ d, r: size, x: spots[i][0], y: spots[i][1] }));
  for (const d of rest) {
    const r = base * d.scale;
    const random = seeded(hashOf(idOf(d)));
    let spot = null, room = -Infinity;
    // Take the first spot with room to spare, or the best there was when the circle is very full.
    for (let tries = 0; tries < 800 && room < 0; tries++) {
      const angle = random() * 2 * Math.PI;
      const dist = Math.sqrt(random()) * Math.max(0, R - r - 4);
      const x = dist * Math.cos(angle), y = dist * Math.sin(angle);
      let here = Infinity;
      for (const p of placed) {
        // Leave a little more room round a down device for its flashing ring.
        here = Math.min(here, Math.hypot(x - p.x, y - p.y) - r - p.r - 2 - (p.d.stage === "down" ? 10 : 0));
        if (here <= room) break; // no better than one already found
      }
      if (here > room) { room = here; spot = { x, y }; }
    }
    placed.push({ d, r, ...spot });
  }
  return { placed, base };
}

/** Text that fits inside a circle of radius r: the font size for this many characters. */
const fit = (r, chars, most) => Math.max(6, Math.min(most, (1.75 * r) / (0.62 * Math.max(chars, 1))));

/**
 * The circle itself, as SVG. Used by the dashboard and the wall screen.
 *   idOf(d)      which device it is, for when it's pressed
 *   spotOf(d)    what keeps each bubble in its own place: the same on the dashboard and the wall screen, so both circles match
 *   dimmed(d)    true to fade a bubble (filtered out)
 *   describe(d)  extra words for the bubble's tooltip
 *   buttons      true when bubbles can be pressed to open the device
 *   chosen       the id of a device to put a ring round (the one being looked at)
 */
function drawCircle(devices, { idOf, spotOf = idOf, dimmed = () => false, describe = () => "", buttons = false, chosen = "" }) {
  const R = 250;
  const { placed } = layout(devices, R, spotOf);
  const parts = [];
  for (const { d, r, x, y } of placed) {
    const colour = COLOUR[d.stage] || COLOUR.unknown;
    const halo = d.stage === "down"
      ? `<circle class="pulse" cx="${x}" cy="${y}" r="${r}" fill="none" stroke="${colour}" stroke-width="3"/>
         <circle cx="${x}" cy="${y}" r="${r + 8}" fill="none" stroke="${colour}" stroke-opacity=".5" stroke-width="2" stroke-dasharray="4 4"/>`
      : RANK[d.stage] >= RANK.warn ? `<circle cx="${x}" cy="${y}" r="${r + 5}" fill="${colour}" fill-opacity=".16"/>` : "";
    // Every bubble big enough to read shows its short name (up to 5 characters, see Settings → Device types).
    // Dark text on amber and on offline's light grey, white on the other colours, so it can always be read.
    const short = d.short || "";
    const ink = d.stage === "warn" ? "#14202f" : d.stage === "offline" ? "#445064" : d.stage === "resting" ? "#5b6779" : "#fff";
    let label = "";
    if (d.stage === "down") {
      label = `<text x="${x}" y="${y - r / 12}" text-anchor="middle" font-size="${(r / 3).toFixed(1)}" font-weight="800" fill="#fff">DOWN</text>
               <text x="${x}" y="${y + r / 2.6}" text-anchor="middle" font-size="${fit(r, short.length, r / 3.4).toFixed(1)}" font-weight="700" fill="#fff">${esc(short)}</text>`;
    } else if ((d.stage === "crit" || d.stage === "purple") && r >= 16) {
      const how = d.since ? lasted(d.since) : "";
      label = `<text x="${x}" y="${y - 1}" text-anchor="middle" font-size="${fit(r, short.length, r / 2.6).toFixed(1)}" font-weight="700" fill="#fff">${esc(short)}</text>
               <text x="${x}" y="${y + r / 3}" text-anchor="middle" font-size="${fit(r, how.length, r / 4.4).toFixed(1)}" fill="#fff" fill-opacity=".9">${esc(how)}</text>`;
    } else if (short && r >= 9) {
      const size = fit(r, short.length, r / 1.9);
      // In the smallest bubbles even the smallest readable size can be too wide for 5 bold letters,
      // so squeeze the letters to fit inside the bubble instead of spilling over its edge.
      const squeeze = 0.7 * size * short.length > 1.55 * r ? ` textLength="${(1.55 * r).toFixed(1)}" lengthAdjust="spacingAndGlyphs"` : "";
      label = `<text x="${x}" y="${y}" dy=".35em" text-anchor="middle" font-size="${size.toFixed(1)}" font-weight="700" fill="${ink}"${squeeze}>${esc(short)}</text>`;
    }
    const ring = chosen && idOf(d) === chosen ? `<circle cx="${x}" cy="${y}" r="${r + 7}" fill="none" stroke="#14202f" stroke-width="4"/>` : "";
    const problem = RANK[d.stage] >= RANK.warn || d.stage === "offline";
    const words = `${d.name}: ${WORD[d.stage]}${d.since && problem ? ` for ${lasted(d.since)}` : ""}. ${describe(d)}`.trim();
    const pressable = buttons ? `data-device="${esc(idOf(d))}" role="button" tabindex="0" aria-label="${esc(words)}"` : "";
    parts.push(`<g class="b${dimmed(d) ? " dim" : ""}" ${pressable}>
      <title>${esc(words)}</title>${halo}${ring}
      <circle class="fill${d.stage === "down" ? " flash" : ""}" cx="${x}" cy="${y}" r="${r}" fill="${colour}" stroke="#fff" stroke-width="1.5"/>${label}</g>`);
  }
  // Problems last, so they're drawn on top of their neighbours.
  return `<svg class="bubbles" viewBox="${-R - 14} ${-R - 14} ${2 * R + 28} ${2 * R + 28}" role="${buttons ? "group" : "img"}" aria-label="Every device as a bubble">
    <defs><radialGradient id="disc" cx="50%" cy="45%" r="60%"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#f6f8fb"/></radialGradient></defs>
    <circle r="${R}" fill="url(#disc)" stroke="#dde3ea" stroke-width="1.5"/>
    <circle r="${(R * 0.66).toFixed(0)}" fill="none" stroke="#dde3ea" stroke-dasharray="2 6"/>
    <circle r="${(R * 0.33).toFixed(0)}" fill="none" stroke="#dde3ea" stroke-dasharray="2 6"/>
    ${parts.reverse().join("")}</svg>`;
}
