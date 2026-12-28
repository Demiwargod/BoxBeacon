/*
  Box Beacon - the spider's web: what the Map and the wall screen share, and
  the whole of the wall screen's.

  What it does: draws the threads behind everything, and says which colour
  each thing's ring is. For the wall screen it draws the lines, the circles
  and the names too. The Map draws its own (network.js), because there
  everything can be pressed.

  Nothing here writes a style into the page: the wall screen's safety rules
  don't allow it. Sizes and colours are part of the drawing instead.
  What uses it: app/static/network.js (the Map) and app/static/wall.js.
  What it needs: circle.js and pictures.js, loaded before it. The server works
  out where everything goes (app/web_layout.py).
*/
"use strict";

const RINGS = { ok: "#2f9e5f", warn: "#e0a010", crit: "#cf3a34", down: "#cf3a34", purple: "#5f3dc4", offline: "#a7b2c1", unknown: "#8794a6", guess: "#d99a0c" };

/** The web behind everything: faint spokes, and threads that sag towards the middle like a real one. `stretch` is how much wider and taller than a circle it is. */
function threads(rings, spokes, [wider, taller] = [1, 1]) {
  const at = (angle, far) => [far * Math.sin((angle * Math.PI) / 180) * wider, -far * Math.cos((angle * Math.PI) / 180) * taller], n = (v) => v.toFixed(1), step = 360 / spokes;
  if (!rings.length) return "";
  let d = "";
  for (let i = 0; i < spokes; i++) { const a = at(i * step, rings[0] * 0.45), b = at(i * step, rings[rings.length - 1] + 8); d += `M${n(a[0])} ${n(a[1])}L${n(b[0])} ${n(b[1])}`; }
  for (const ring of rings) {
    const start = at(0, ring);
    d += `M${n(start[0])} ${n(start[1])}`;
    for (let i = 0; i < spokes; i++) { const m = at((i + 0.5) * step, ring * 0.915), e = at((i + 1) * step, ring); d += `Q${n(m[0])} ${n(m[1])} ${n(e[0])} ${n(e[1])}`; }
  }
  return `<path d="${d}" fill="none" stroke="#dfe5ed"/>`;
}

// ------------------------------------------------------------------ the wall screen's web
// What each kind of join looks like, on the way to something with a circle and on the way to a dot: colour, then dashes.
const JOINS = {
  cable: [["#4a86ee", ""], ["#9dbcf5", ""]], wifi: [["#8794a6", "0.1 6"], ["#a9b5c4", "0.1 4.5"]],
  inside: [["#b3bdca", ""], ["#b3bdca", ""]], guess: [["#a9b5c4", "7 6"], ["#c3ccd8", "5 5"]],
};
const JOIN_WORDS = { cable: "Cable", wifi: "Wi-Fi", guess: "Best guess" };

/** The line to something. It's red and broken when that has stopped answering. */
function webLine(from, to, how) {
  const dot = to.kind === "dot", [colour, dashes] = to.stage === "down" ? [COLOUR.down, "8 7"] : (JOINS[how] || JOINS.cable)[dot ? 1 : 0];
  return `<path d="M${from.x} ${from.y}L${to.x} ${to.y}" stroke="${colour}"${dashes ? ` stroke-dasharray="${dashes}"` : ""} stroke-width="${dot ? 1.6 : to.kind === "leaf" ? 2.4 : 3.2}"/>`;
}

/** One thing: a dot, or a circle with a picture in it. Anything with a problem is filled with its colour, and what's down flashes. */
function webSpot(s) {
  const ill = RANK[s.stage] >= RANK.warn, down = s.stage === "down", flash = down ? ' class="flash"' : "";
  if (s.kind === "dot") {
    return s.stage === "offline" ? `<circle cx="${s.x}" cy="${s.y}" r="${s.size}" fill="#fff" stroke="${RINGS.offline}" stroke-width="2.4"/>`
      : `<circle${flash} cx="${s.x}" cy="${s.y}" r="${s.size}" fill="${ill ? COLOUR[s.stage] : RINGS[s.stage]}"/>`;
  }
  const fill = ill ? COLOUR[s.stage] : s.full ? "#0e1a2b" : "#fff", ink = s.stage === "warn" || !(ill || s.full) ? "#14202f" : "#fff", size = s.size * 1.18;
  const halo = down ? `<circle class="pulse" cx="${s.x}" cy="${s.y}" r="${s.size}" fill="none" stroke="${fill}" stroke-width="3"/>` : ill ? `<circle cx="${s.x}" cy="${s.y}" r="${s.size + 6}" fill="${fill}" fill-opacity=".2"/>` : "";
  return `${halo}<g${flash}><circle cx="${s.x}" cy="${s.y}" r="${s.size}" fill="${fill}" stroke="${ill ? "#fff" : RINGS[s.stage]}" stroke-width="${s.size > 40 ? 4 : 3}"/>
    <svg x="${s.x - size / 2}" y="${s.y - size / 2}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="${ink}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${PICTURES[s.icon] || PICTURES.other}</svg></g>`;
}

/** The whole web, as SVG, from what the server sends the wall screen (app/wall_web.py). Names go on last, each with a white edge so a line behind it doesn't get in the way. */
function wallWeb(m) {
  const lines = m.lines.map(([a, b, how]) => webLine(m.spots[a], m.spots[b], how)).join("");
  const names = m.spots.filter((s) => s.words).map((s) => `<text text-anchor="${esc(s.anchor)}"${RANK[s.stage] >= RANK.warn ? ' font-weight="700"' : ""}>${s.words.map((line, i) =>
    `<tspan x="${s.word_x}" y="${(s.word_y + i * m.words * 1.18).toFixed(1)}">${esc(line)}</tspan>`).join("")}</text>`).join("");
  const ties = m.spots.filter((s) => s.joined).map((s) => `<path d="M${s.x} ${s.y}L${s.joined.join(" ")}"/>`).join(""); // from a circle to a name that had to go further out
  return `<svg viewBox="${m.frame.join(" ")}" role="img" aria-label="Everything on the network, and how it's joined up">${threads(m.rings, m.spokes, m.stretch)}
    <g fill="none" stroke-linecap="round">${lines}</g><g stroke="#14202f" stroke-width="1.5">${ties}</g>${m.spots.map(webSpot).join("")}
    <g font-size="${m.words}" font-weight="500" fill="#14202f" stroke="#fff" stroke-width="5" stroke-linejoin="round" paint-order="stroke">${names}</g></svg>`;
}

/** What the lines mean, for the ones that are there. */
function webKey(m) {
  const there = new Set(m.lines.map(([, , how]) => how));
  return Object.entries(JOIN_WORDS).filter(([how]) => there.has(how)).map(([how, words]) =>
    `<span><svg width="34" height="6" viewBox="0 0 34 6" aria-hidden="true"><path d="M3 3H31" stroke="${JOINS[how][0][0]}" stroke-width="4" stroke-linecap="round" stroke-dasharray="${JOINS[how][0][1] || "none"}"/></svg>${words}</span>`).join("");
}
