/*
  Box Beacon dashboard - the network pages.

  What it does: Switches (a page for each one, with a picture of its front, a
  cable in every port that's in use and what's on the other end; the ones that
  can't be asked are drawn from what people have said), Find switches (which
  ones answer, and what to press on the ones that don't), and the Map (the
  whole network as a spider's web, with the questions only a person can
  answer). Also the windows for adding a switch by hand and for moving
  something on the map.
  What uses it: app/static/index.html, after app.js. Each page adds itself to
  PAGES, and each form to FORMS, both in app.js.
  What it needs: app.js for the shared helpers, and the server's /api/network,
  /api/switch-finder, /api/switches and /api/joins (app/api_network.py).
*/
"use strict";

/** A speed the way it's written on a box: 100 Mb, 1 Gb, 2.5 Gb. */
const speedWords = (mb) => (!mb ? "" : mb >= 1000 ? `${mb / 1000} Gb` : `${mb} Mb`);
/** Traffic in megabits a second, without needless decimals. */
const rate = (v) => (v == null ? "–" : v >= 100 ? Math.round(v) : v >= 10 ? v.toFixed(1) : v < 0.05 && v > 0 ? "<0.1" : String(Math.round(v * 10) / 10));
/** Puts port 2 before port 10, and 1/9 before 1/10. */
const portOrder = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true });
/** Steps from the server have *stars* round the words to look for on the switch's own screen. */
const starred = (text) => esc(text).replace(/\*([^*]+)\*/g, "<b>$1</b>");
const switchLink = (id, port = "") => `#network/switch/${encodeURIComponent(id)}${port ? `/${encodeURIComponent(port)}` : ""}`;
const mapLink = (id) => `#map/${encodeURIComponent(id)}`;

// ------------------------------------------------------------------ Switches
let network = null;               // the latest answer from /api/network/switches
let addPort = null;               // the port chosen in "Add something", until it's added. null follows the pressed port
let chosen = { id: "", port: "" }; // the switch shown large, and the port that's pressed on it
let traffic = null;               // the pressed port's last 24 hours: { key, down: [[time, value]], up: [...] }

/** Where things sit in the drawing of a block of ports, in the drawing's own units. */
const FRONT = { col: 32, top: 14, low: 59, end: 110, tag: 108, tagHigh: 62, high: 172 };
const CABLE = { ok: ["#4a86ee", "#1c3f7d"], bad: ["#f2b01e", "#8a6100"], filled: ["#9dbdf6", "#ffffff"] };
const DASHES = ' stroke-dasharray="6 5"'; // a cable that's only drawn there because nobody knows its port

/** A strip of empty sockets, notch up for the top row and down for the bottom, with an unlit light each side of the notch. */
function sockets(count, up, y) {
  const at = (i, x) => FRONT.col * i + x, n = [...Array(count).keys()];
  const holes = n.map((i) => (up ? `M${at(i, 6)} ${y + 10}h5v-4h10v4h5v15h-20z` : `M${at(i, 6)} ${y + 4}h20v15h-5v4h-10v-4h-5z`)).join("");
  const lights = n.map((i) => `M${at(i, 6)} ${y + (up ? 7 : 22)}h4M${at(i, 22)} ${y + (up ? 7 : 22)}h4`).join("");
  return `<rect y="${y}" width="${FRONT.col * count}" height="29" rx="3" fill="#dce6f2"/><path d="${holes}" fill="#0e1a2b"/><path d="${lights}" stroke="#a9b7c8" stroke-width="3"/>`;
}
/** A plug in a socket. */
function plug(x, y, up, colour) {
  const body = up ? 10.5 : 5, clip = up ? 5 : 16.5, boot = up ? 15 : 10;
  return `<g transform="translate(${x} ${y})"><rect x="12.5" y="${clip}" width="7" height="7" rx="1" fill="#eaf1fd"/><rect x="7" y="${body}" width="18" height="13.5" rx="2" fill="${colour}"/>
    <rect x="7" y="${body}" width="18" height="3.5" rx="1.7" fill="#fff" fill-opacity=".32"/><rect x="11.5" y="${boot}" width="9" height="9" rx="2.5" fill="#0e1a2b" fill-opacity=".36"/></g>`;
}

/**
 * Up to 12 ports: even numbers along the top and odd along the bottom, the way they are on a real switch, or
 * one row for a small one. Each port in use has a plug, and a cable with a label saying what's on the end.
 */
function block(row, ports, rows, labelled = true) {
  const two = rows === 2, cols = two ? Math.ceil(ports.length / 2) : ports.length, F = FRONT, end = labelled ? F.end : F.low + 48;
  const place = (i) => ({ up: two && i % 2 === 1, col: two ? Math.floor(i / 2) : i });
  let numbers = "", plugs = "", labels = "", lit = "", gold = "";
  const lines = { ok: "", bad: "", filled: "" }, told = row.kind === "told"; // nothing is known about the lights of one added by hand
  ports.forEach((p, i) => {
    const { up, col } = place(i), mid = F.col * col + F.col / 2, y = up ? F.top : F.low;
    numbers += `<text x="${mid}" y="${up ? 10 : 54}">${esc(p.number.split("/").pop())}</text>`;
    if (!p.up) return;
    const kind = p.bad ? "bad" : row.on[p.number]?.filled ? "filled" : "ok", x = mid + (up ? F.col / 2 : 0); // a top cable runs down the gap beside the port below it
    plugs += plug(F.col * col, y, up, CABLE[kind][0]);
    lines[kind] += up ? `M${mid} ${F.top + 20}C${mid} ${F.top + 28} ${x} ${F.top + 23} ${x} ${F.top + 34}V${end}` : `M${mid} ${F.low + 14}V${end}`;
    if (!told) lit += `M${F.col * col + 6} ${y + (up ? 7 : 22)}h4`;
    if (p.power) gold += `M${F.col * col + 22} ${y + (up ? 7 : 22)}h4`;
    if (!labelled) return;
    const on = row.on[p.number], text = on?.tag || "?", pressed = chosen.port === p.number, room = p.bad ? 40 : 58; // the ! takes some of the label
    labels += `<g class="tag-on${pressed ? " on" : ""}" transform="translate(${x} ${F.tag})"><rect x="-7.5" width="15" height="${F.tagHigh}" rx="2.5"${p.bad ? ' style="stroke:#d99a0c"' : on?.filled ? ' stroke-dasharray="3 2"' : ""}/>
      ${p.bad ? '<path d="M0 6v5.5M0 15v.1" stroke="#d99a0c" stroke-width="2.2" stroke-linecap="round"/>' : ""}<text transform="rotate(-90)" x="${p.bad ? -40 : -F.tagHigh / 2}" y="4"${text.length * 6.8 > room ? ` textLength="${room}" lengthAdjust="spacingAndGlyphs"` : ""}>${esc(text)}</text></g>`;
  });
  const cables = Object.entries(lines).filter(([, d]) => d);
  const buttons = ports.map((p, i) => {
    const { up, col } = place(i), on = row.on[p.number];
    const words = `Port ${p.number}: ${p.up ? `${on?.name || "in use"}${p.bad ? ", getting errors" : ""}` : "empty"}`;
    return `<button type="button" data-port="${esc(p.number)}" aria-label="${esc(words)}" title="${esc(words)}" aria-pressed="${chosen.port === p.number}" style="grid-area:${two && !up ? 4 : 2}/${col + 1}"></button>`;
  }).join("");
  const from = two ? 0 : F.low - F.top, high = (labelled ? F.high : end + 5) - from;
  if (!labelled) {
    return `<svg class="small-front" viewBox="-12 ${from - 8} ${F.col * cols + 24} ${high + 8}" style="max-width:${(F.col * cols + 24) * 1.05}px" role="img" aria-label="${ports.filter((p) => p.up).length} of ${ports.length} ports in use">
      <rect x="-12" y="${from - 8}" width="${F.col * cols + 24}" height="61" rx="9" fill="#0e1a2b"/>${sockets(cols, false, F.low)}<g class="num" style="font-size:12px">${numbers}</g><path d="${lit}" stroke="#1f9d58" stroke-width="3"/><path d="${gold}" stroke="#f5b400" stroke-width="3"/>${plugs}
      ${cables.map(([k, d]) => `<path class="cable-edge" stroke="${CABLE[k][1]}" stroke-linecap="round" d="${d}"/><path class="cable" stroke="${CABLE[k][0]}" stroke-linecap="round" d="${d}"/>`).join("")}</svg>`;
  }
  return `<div class="blk" style="--cols:${cols}">
    <svg viewBox="0 ${from} ${F.col * cols} ${high}" aria-hidden="true">${two ? sockets(cols, true, F.top) : ""}${sockets(cols, false, F.low)}<g class="num">${numbers}</g>
      ${lit ? `<path d="${lit}" stroke="#1f9d58" stroke-width="3"/>` : ""}${gold ? `<path d="${gold}" stroke="#f5b400" stroke-width="3"/>` : ""}${plugs}
      ${cables.map(([k, d]) => `<path class="cable-edge" stroke="${CABLE[k][1]}" d="${d}"/>`).join("")}${cables.map(([k, d]) => `<path class="cable" stroke="${CABLE[k][0]}" d="${d}"${k === "filled" ? DASHES : ""}/>`).join("")}${labels}</svg>
    <div class="hit${two ? "" : " one"}">${buttons}</div></div>`;
}

/** The ports that sit in a block of their own at the end, for fibre or uplinks, apart from the rest: [the rest, those]. */
function splitPorts(ports) {
  const fibre = ports.filter((p) => p.fibre);
  if (fibre.length && fibre.length < ports.length && fibre.length <= 8) return [ports.filter((p) => !p.fibre), fibre];
  const main = [48, 24, 16, 12, 8].find((n) => n <= ports.length);
  return main && ports.length > main && ports.length - main <= 6 ? [ports.slice(0, main), ports.slice(main)] : [ports, []];
}

/** The end block: fibre and uplink ports. */
function endPorts(row, ports, label, tall) {
  const cols = Math.ceil(ports.length / (ports.length > 4 ? 2 : 1)), rows = ports.length > 4 ? 2 : 1, wide = 36 * cols, F = FRONT;
  const at = (i) => ({ x: 36 * Math.floor(i / rows), y: rows === 2 && i % 2 === 1 ? F.top : F.low });
  const art = ports.map((p, i) => {
    const { x, y } = at(i), colour = p.bad ? CABLE.bad[0] : CABLE.ok[0];
    return `<path d="M${x + 5} ${y + 6}h26v17h-26z" fill="#0e1a2b"/><path d="M${x + 12} ${y + 23}h12" stroke="${p.up ? "#1f9d58" : "#8fa0b6"}" stroke-width="3"/>
      ${p.up ? `<rect x="${x + 8}" y="${y + 8}" width="20" height="13" rx="2" fill="${colour}"/>` : ""}<text x="${x + 18}" y="${y === F.top ? 10 : 54}">${esc(p.number.split("/").pop())}</text>`;
  }).join("");
  const buttons = ports.map((p, i) => {
    const words = `Port ${p.number}: ${p.up ? row.on[p.number]?.name || "in use" : "empty"}`;
    return `<button type="button" data-port="${esc(p.number)}" aria-label="${esc(words)}" title="${esc(words)}" aria-pressed="${chosen.port === p.number}" style="grid-area:${!tall || (rows === 2 && i % 2 === 1) ? 2 : 4}/${Math.floor(i / rows) + 1}"></button>`;
  }).join("");
  const from = tall ? 0 : F.low - F.top, high = F.high - from;
  return `<div class="blk ends" style="--cols:${cols * 1.125}"><svg viewBox="0 ${from} ${wide} ${high}" aria-hidden="true">
      ${rows === 2 ? `<rect y="${F.top}" width="${wide}" height="29" rx="3" fill="#dce6f2"/>` : ""}<rect y="${F.low}" width="${wide}" height="29" rx="3" fill="#dce6f2"/><g class="num">${art}${tall && rows === 1 ? `<text x="${wide / 2}" y="38" style="font-weight:500">${label}</text>` : ""}</g></svg>
    <div class="hit${tall ? "" : " one"}">${buttons}</div></div>`;
}

/** A switch's front: a dark case with its ports in blocks of 12. A stack has one for each switch in it. */
function front(row) {
  const units = [...new Set(row.ports.map((p) => p.unit))], told = row.kind === "told";
  return units.map((unit) => {
    // Nobody has said where the uplinks are on one added by hand, so they stay in line with the rest.
    const [main, ends] = told ? [row.ports, []] : splitPorts(row.ports.filter((p) => p.unit === unit)), rows = main.length > 10 ? 2 : 1;
    const blocks = [];
    for (let i = 0; i < main.length; i += rows === 2 ? 12 : 10) blocks.push(block(row, main.slice(i, i + (rows === 2 ? 12 : 10)), rows));
    const power = row.ports.filter((p) => p.power).length;
    const plate = `<div class="plate"><b title="${esc(row.name)}">${esc(units.length > 1 ? `Unit ${unit}` : row.name)}</b><span>${esc(units.length > 1 ? row.name : told ? plural(row.ports.length, "port") : row.model.split(" ").pop() || "")}</span>
      ${told ? '<span class="by-hand">Manually added</span></div>' : `<span class="lamps"><span><i style="background:${row.stage === "down" ? "#e2574f" : "#35c274"}"></i>${row.stage === "down" ? "Not answering" : "Running"}</span>
      ${power ? `<span><i style="background:#f5b400"></i>PoE on ${plural(power, "port")}</span>` : ""}</span></div>`}`;
    const end = ends.length ? endPorts(row, ends, ends.some((p) => p.fibre) ? "Fibre" : "Uplinks", rows === 2) : "";
    const halves = [];
    for (let i = 0; i < blocks.length; i += 2) halves.push(blocks.slice(i, i + 2));
    // Every port is drawn the same width, however many there are: the width left over, shared between all the columns.
    const each = rows === 2 ? 6 : Math.min(10, main.length), wide = Math.ceil(main.length / rows) + (ends.length ? Math.ceil(ends.length / (ends.length > 4 ? 2 : 1)) * 1.125 : 0);
    const wideName = rows === 1 ? 150 : 108; // a small switch has room for its name in one line
    const spare = wideName + 10 + 28 + 10 * (blocks.length - 1) + (ends.length ? 10 : 0) + 4;
    return `<div class="front${rows === 1 ? " short" : ""}" style="--plate:${wideName}px">${halves.map((half, i) => `<div class="half${i === 0 ? " first" : ""}${i === halves.length - 1 ? " last" : ""}" style="--all:${wide};--spare:${spare}px;--own:${each * half.length}">${i === 0 ? plate : ""}${half.join("")}${i === halves.length - 1 ? end : ""}</div>`).join("")}</div>`;
  }).join("");
}

/** A small picture for the other switches: one or two rows of ports, without labels. */
function smallFront(row) {
  const [main, ends] = splitPorts(row.ports.filter((p) => p.unit === row.ports[0]?.unit)), all = [...main, ...ends], rows = main.length > 12 ? 2 : 1;
  const cols = Math.ceil(main.length / rows), gap = ends.length ? 8 : 0, wide = (cols + Math.ceil(ends.length / rows)) * 14 + gap + 16;
  const dots = all.map((p, i) => {
    const end = i >= main.length, n = end ? i - main.length : i, col = Math.floor(n / rows) + (end ? cols : 0), up = rows === 2 && n % 2 === 1;
    return `<rect x="${8 + col * 14 + (end ? gap : 0)}" y="${rows === 1 ? 9 : up ? 7 : 21}" width="11" height="10" rx="2" fill="${p.bad ? "#f2b01e" : p.up ? "#4a86ee" : "#33435a"}"/>`;
  }).join("");
  const used = row.ports.filter((p) => p.up).length;
  return `<svg class="small-front" viewBox="0 0 ${wide} ${rows === 1 ? 28 : 38}" style="max-width:${wide * 1.5}px" role="img" aria-label="${used} of ${row.ports.length} ports in use"><rect width="${wide}" height="${rows === 1 ? 28 : 38}" rx="6" fill="#0e1a2b"/>${dots}</svg>`;
}

/** What's on a port, in a line: its address, or how many things are behind it. */
const portWords = (on) => (!on ? "Not seen yet" : on.behind ? plural(on.behind, "device") : on.address || on.model || "");
/** Where a switch is, e.g. "On port 40 of Core". */
function whereWords(where) {
  if (!where.to) return "Not placed yet";
  if (where.to === "internet") return "The way out";
  return where.port ? `On port ${where.port} of ${where.to_name}` : `${where.link === "wifi" ? "By Wi-Fi to" : "Joined to"} ${where.to_name}`;
}

/** The pressed port, in full. */
function portDetail(row) {
  const port = row.ports.find((p) => p.number === chosen.port), on = row.on[chosen.port], told = row.kind === "told";
  if (!port) return `<section class="box empty"><h2>Press a port</h2>Its device, speed and traffic appear here.</section>`;
  const title = !port.up ? on ? `${on.name}, unplugged` : "Nothing plugged in" : on?.name || "Not seen yet";
  const vlans = port.vlan ? `${port.vlan}${port.tagged.length ? `, with ${port.tagged.slice(0, 6).join(", ")}${port.tagged.length > 6 ? "…" : ""} tagged` : ""}` : "";
  const measured = told ? [] : [["Speed", port.up ? speedWords(port.speed) || "Not said" : "No link"], ["Power (PoE)", port.power ? "Giving power" : ""], ["VLANs", vlans],
    ["Errors in 24 hours", String(port.errors)], [port.up ? "Connected since" : "Empty since", port.since ? when(port.since) : ""]];
  const facts = [["Address", on?.address], ["MAC address", on?.mac], ...measured, ["Behind it", on?.behind ? on.names.slice(0, 4).join(", ") + (on.behind > 4 ? ` and ${on.behind - 4} more` : "") : ""],
    ["Named on the switch", port.note]].filter(([, v]) => v);
  const slow = !told && port.up && port.speed && port.speed < 1000 && ["wifi", "switch"].includes(on?.type);
  const note = port.bad ? `<p class="hint amber">This port is getting errors. It's nearly always the cable: try another one, or another port.</p>`
    : slow ? `<p class="hint">It's only running at ${speedWords(port.speed)}. Either the cable is damaged, or there's a slower switch in between.</p>`
    : on?.filled ? `<p class="hint">Nobody has said which port this is in, so it's drawn in the next free one.</p>`
    : port.up && !on ? `<p class="hint">Something is plugged in, but it hasn't said anything yet. Names appear within about 5 minutes. If it stays quiet, name it below.</p>` : "";
  const open = on?.device ? `<a class="btn" href="${deviceLink(on.device)}">Open this device</a>` : "";
  const buttons = `<div class="buttons">${open}${on?.id ? `<a class="btn" href="${mapLink(on.id)}">See it on the map</a>` : ""}${can.admin && port.up && !on?.way_out && !told ? `<button type="button" class="btn" data-add-switch="${esc(row.id)}|${esc(port.number)}">Add a switch here</button>` : ""}
    ${can.admin && on?.named ? `<button type="button" class="btn" data-unname="${esc(row.id)}|${esc(on.named)}">Take the name off</button>` : ""}</div>`;
  // Where it is can be put right here, unless the switch itself has seen it there.
  const movable = can.admin && on && (on.named && !on.id || told || on.filled) && (on.named || on.id);
  const place = movable ? `<label class="form-line">Which port is it in?<select data-place="${esc(row.id)}|${esc(on.id && !(on.named && !on.id) ? on.id : on.named)}"><option value="">I don't know</option>${row.ports.map((p) => `<option${!on.filled && p.number === port.number ? " selected" : ""}>${esc(p.number)}</option>`).join("")}</select></label>` : "";
  const state_ = told ? on?.filled ? pill("info", "Filled in") : on ? pill("info", "You said so") : pill("offline", "Empty") : port.up ? port.bad ? pill("warn", "Errors") : pill("ok", "Working") : pill("offline", "Empty");
  return `<section class="box pad port-box" aria-live="polite"><div class="top"><div><span class="s">Port ${esc(port.number)}</span><h2>${esc(title)}</h2></div>${state_}</div>
    ${note}${facts.length ? `<dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>` : ""}${place}${port.up && row.kind === "asked" ? trafficGraph(row, port) : ""}${buttons}</section>`;
}

/** Say what's plugged in, for anything Box Beacon can't see by itself. Without a port, it goes in the next free one. */
function addForm(row) {
  const port = row.ports.find((p) => p.number === chosen.port), on = row.on[chosen.port], wanted = addPort ?? (port && !on ? port.number : "");
  const free = row.ports.filter((p) => !row.on[p.number] || row.on[p.number].filled);
  return `<section class="box pad"><form class="form" data-form="add-to-switch" data-id="${esc(row.id)}"><h2 style="margin:0">Add something to this switch</h2>
    <div class="two uneven"><label>What is it?<input type="text" name="name" list="known-names" maxlength="60" autocomplete="off" required placeholder="Shed heater"></label>
      <label>Port<select name="port"><option value="">Don't know</option>${free.map((p) => `<option${p.number === wanted ? " selected" : ""}>${esc(p.number)}</option>`).join("")}</select></label></div>
    <datalist id="known-names">${network.known.map((name) => `<option value="${esc(name)}"></option>`).join("")}</datalist>
    <p class="note">Start typing to choose something Box Beacon knows. Anything else is kept as a name.</p><div class="buttons"><button class="btn primary">Add it</button></div></form></section>`;
}

/** What came down to the device above the line, and what went up from it below, over the last day. */
function trafficGraph(row, port) {
  if (!traffic || traffic.key !== `${row.id}|${port.number}`) return `<div class="traffic"><h3>Traffic, last 24 hours</h3><p class="note">Loading…</p></div>`;
  const { down, up, from, to } = traffic;
  if (down.length + up.length < 3) return `<div class="traffic"><h3>Traffic, last 24 hours</h3><p class="note">A graph appears once there are a few minutes to show. Now: ${rate(port.down)} down, ${rate(port.back)} up, in Mb/s.</p></div>`;
  const W = 400, H = 122, most = (points) => Math.max(0.1, ...points.map((p) => p[1])), D = most(down), U = most(up);
  // Both ways are drawn to the same scale, so the line between them sits wherever leaves room for the busiest moment of each.
  const middle = Math.min(H - 14, Math.max(14, 3 + ((H - 6) * D) / (D + U))), scale = Math.min((middle - 3) / D, (H - 3 - middle) / U);
  const X = (t) => (((t - from) / (to - from)) * W).toFixed(1);
  const line = (points, sign) => points.map(([t, v]) => `${X(t)} ${(middle + sign * v * scale).toFixed(1)}`).join("L");
  const half = (points, sign, color) => (points.length ? `<path d="M${X(points[0][0])} ${middle}L${line(points, sign)}L${X(points[points.length - 1][0])} ${middle}z" fill="${color}" fill-opacity=".16"/><path d="M${line(points, sign)}" fill="none" stroke="${color}" stroke-width="1.6" vector-effect="non-scaling-stroke"/>` : "");
  return `<div class="traffic" data-traffic><div class="top"><h3>Traffic, last 24 hours</h3><span class="s">Mb/s</span></div><span class="s" data-traffic-words>Down, up to ${rate(D)}</span>
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Down to the device, up to ${rate(D)} megabits a second. Up from it, up to ${rate(U)}." preserveAspectRatio="none">
      ${half(down, -1, "#2458c6")}${half(up, 1, "#56627a")}<path d="M0 ${middle}H${W}" stroke="#9aa7b8" vector-effect="non-scaling-stroke"/><path data-traffic-line d="" stroke="#14202f" vector-effect="non-scaling-stroke"/></svg>
    <span class="s">Up, up to ${rate(U)}</span><div class="top s"><span>${new Date(from * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} yesterday</span><span>Now</span></div></div>`;
}

/** The switch that the open address is about, or "" for the list of them all: "switch/told:s-1/3" is port 3 of told:s-1. */
const switchIn = (second) => (second || "").split("/")[1] || "";

PAGES.switches = {
  async load(second) {
    network = await ask("GET", "/api/network/switches");
    const [, id, ...port] = (second || "").split("/");
    if (id && this.asked !== second) { chosen = { id, port: port.join("/") }; this.asked = second; addPort = null; } // came here through a link: show what it's about, once
    const row = network.switches.find((s) => s.id === id), d = state.devices.find((x) => x.id === id);
    if (d) await PAGES.device.load(id, true);
    if (!row?.ports?.length) return;
    if (!row.ports.some((p) => p.number === chosen.port)) chosen.port = (row.ports.find((p) => p.bad) || row.ports.find((p) => p.up) || row.ports[0]).number;
    if (row.kind === "asked") await this.loadTraffic();
  },
  async loadTraffic() {
    const { id, port } = chosen;
    if (!port || network?.switches.find((s) => s.id === id)?.kind !== "asked") return;
    const get = (what) => ask("GET", `/api/history/${encodeURIComponent(`${id}/ports`)}?label=${encodeURIComponent(`${port} ${what}`)}&span=day`);
    const [down, up] = await Promise.all([get("down"), get("up")]);
    if (chosen.id === id && chosen.port === port) traffic = { key: `${id}|${port}`, down: down.points, up: up.points, from: down.from, to: down.to };
  },
  draw(second) {
    const id = switchIn(second);
    return id ? this.one(id) : this.list();
  },
  /** Every switch, each with a small picture that opens its own page. */
  list() {
    const find = `${network?.switches.length ? sheetButton("ports") : ""}${can.admin ? `<a class="btn" href="#network/find">Find switches</a>` : ""}`;
    const top = (words) => `<header class="head"><div><h1>Switches</h1><p>${words}</p></div>${network?.switches.length ? searchBox("Find what's plugged in") : ""}${find}</header>`;
    if (!network) return `${top("&nbsp;")}<p class="empty">Loading…</p>`;
    const { switches, hidden } = network, bad = switches.reduce((n, s) => n + (s.ports || []).filter((p) => p.bad).length, 0), text = searchText.toLowerCase();
    if (!switches.length) {
      return `${top("What's plugged in where")}<section class="box empty"><h2>No switches yet</h2><p>${can.admin ? "Box Beacon can show every port on your switches and what's plugged into it. Most managed switches of any make will answer." : "An admin can add them with Find switches."}</p>
        ${can.admin ? `<p><a class="btn primary" href="#network/find">Find switches</a></p>` : ""}</section>`;
    }
    const found = !text ? [] : switches.flatMap((s) => (s.ports || []).filter((p) => s.on[p.number] && this.about(s, p).includes(text)).map((p) => [s, p]));
    const cards = switches.map((s) => `<a class="box switch-card" href="${switchLink(s.id)}"><span class="top"><span><b>${esc(s.name)}</b><span class="s">${esc([s.model, whereWords(s.where)].filter(Boolean).join(" · "))}</span></span>${pill(s.stage)}</span>
        ${!s.ports?.length ? "" : s.ports.length <= 12 ? block(s, s.ports, 1, false) : smallFront(s)}<span>${s.ports?.length ? `${s.ports.filter((p) => p.up).length} of ${s.ports.length} in use` : "Its ports aren't known"}${s.behind ? `, ${plural(s.behind, "device")} behind it` : ""}${s.kind === "told" ? ". Manually added" : ""}</span></a>`).join("");
    const results = found.length ? `<section class="box"><div class="title"><h2>Found on ${plural(found.length, "port")}</h2></div><table class="cards-on-phone"><tbody>${found.slice(0, 40).map(([s, p]) => `<tr><th scope="row"><a href="${switchLink(s.id, p.number)}">${esc(s.on[p.number].name)}</a></th>
        <td data-label="Where">Port ${esc(p.number)} of ${esc(s.name)}</td><td data-label="Address">${esc(s.on[p.number].address || "")}</td></tr>`).join("")}</tbody></table></section>` : `<section class="box empty">Nothing on any switch matches.</section>`;
    return `${top(`${plural(switches.length + hidden.length, "switch", "switches")}${bad ? `, ${plural(bad, "port needs", "ports need")} a look` : ""}`)}${text ? results : `<div class="cards3">${cards}</div>${this.unnamed(hidden)}`}`;
  },
  /** What's searched for on a port, in small letters. */
  about(s, p) {
    const on = s.on[p.number];
    return `${p.number} ${on?.name || ""} ${on?.address || ""} ${on?.mac || ""} ${(on?.names || []).join(" ")} ${p.note}`.toLowerCase();
  },
  /** One switch, in full: its front, what's plugged in, the pressed port, then its readings, checks and changes. */
  one(id) {
    const row = network?.switches.find((s) => s.id === id), d = state.devices.find((x) => x.id === id);
    if (!network) return `<header class="head"><div><p class="crumb"><a href="#network">Network</a> › <a href="#network/switch">Switches</a></p><h1 style="font-size:26px">${esc(d?.name || "Switch")}</h1></div></header><p class="empty">Loading…</p>`;
    if (!row) return `<header class="head"><div><h1>That switch isn't here</h1><p>It may have been removed.</p></div><a class="btn" href="#network/switch">All switches</a></header>`;
    const search = row.ports?.length ? `<a class="btn" href="#reports/ports/${encodeURIComponent(id)}">Print port labels</a>${searchBox("Find what's plugged in")}` : "";
    const top = d ? PAGES.device.top({ ...d, name: row.name, area: "network" }, "switch", search) : `<header class="head"><div><p class="crumb"><a href="#network">Network</a> › <a href="#network/switch">Switches</a></p><h1 style="font-size:26px">${esc(row.name)}</h1></div>${search}</header>`;
    return `${top}${row.ports?.length ? this.large(row) : this.plainOne(row)}${!d ? "" : row.kind === "told" ? `<section class="box pad">${writtenPart(d)}</section>` : PAGES.device.properties(d)}`;
  },
  /** A switch's front, what's plugged into it and the pressed port. */
  large(row) {
    const told = row.kind === "told", used = row.ports.filter((p) => p.up), text = searchText.toLowerCase();
    const shown = used.filter((p) => !text || this.about(row, p).includes(text)).sort((a, b) => portOrder(a.number, b.number));
    const elsewhere = !text ? [] : network.switches.filter((s) => s !== row && s.ports).flatMap((s) => s.ports.filter((p) => p.up && this.about(s, p).includes(text)).map((p) => [s, p])).slice(0, 6);
    const figures = [["In use", `${used.length} of ${row.ports.length}`], ...Object.entries(row.gauges).map(([k, v]) => [k, `${Math.round(v)}%`]), ["Up for", row.up_for ? lasted(Date.now() / 1000 - row.up_for) : ""], ["Version", row.version]].filter(([, v]) => v);
    const line = (p) => {
      const on = row.on[p.number], open = chosen.port === p.number, how = on?.filled ? "Filled in for you" : on?.how === "worked out" ? "Worked it out" : "You said so";
      return `<tr${open ? ' class="on"' : ""}><td><button type="button" class="no${on?.filled ? " filled" : ""}" data-port="${esc(p.number)}" aria-pressed="${open}" aria-label="Port ${esc(p.number)}">${esc(p.number)}</button></td><th scope="row">${esc(on?.name || "Not seen yet")}</th><td data-label="Address">${esc(portWords(on))}</td>
        ${told ? `<td data-label="Speed">${how}</td>` : `<td data-label="Speed">${p.bad ? pill("warn", "Errors") : on?.filled ? "Port not known" : esc(speedWords(p.speed))}</td><td data-label="Down / up">${rate(p.down)} / ${rate(p.back)}</td>`}</tr>${open ? `<tr class="open-here"><td colspan="5">${portDetail(row)}</td></tr>` : ""}`;
    };
    const guesses = Object.values(row.on).some((on) => on.filled);
    const more = (row.spare || []).slice(0, 8).join(", ") + (row.spare?.length > 8 ? ` and ${row.spare.length - 8} more` : "");
    const quiet = row.has_list === false ? `<p class="hint">${row.kind === "unifi" ? "UniFi" : "This model"} says which ports are in use, but not what's on each one.${guesses ? " So what's plugged in is drawn in the ports in use, in name order." : ""}${!told && more ? ` Also somewhere on it: ${esc(more)}.` : ""}</p>` : "";
    const spare = !row.spare?.length || (!told && quiet) ? "" : told ? `<p class="hint amber">${plural(row.spare.length, "thing")} won't fit, because it only has ${plural(row.ports.length, "port")}: ${esc(more)}.</p>` : `<p class="hint">Also somewhere on this switch: ${esc(more)}.</p>`;
    const change = told && can.admin ? `<button type="button" class="text" data-change-switch="${esc(row.id)}">Change what you told us</button>` : "";
    const legend = [`<span><i class="bar" style="background:#4a86ee"></i>${told ? "You told us the port" : "Working"}</span>`, guesses ? '<span><i class="bar dashes"></i>Port not known, so it\'s in the next free one</span>' : "",
      ...(told ? [] : ['<span><i class="bar" style="background:#f2b01e"></i><b>!</b> Needs a look</span>', '<span><i style="background:#1f9d58"></i>Connected</span>', '<span><i style="background:#f5b400"></i>Giving power (PoE)</span>']), '<span class="end">Press a port to see what\'s on it</span>'].join("");
    // Beside the traffic graph a short list leaves room under it, so that's where the form goes.
    const add = can.admin ? addForm(row) : "", under = row.kind === "asked" && used.length <= 10;
    return `<section class="box switch-box"><div class="switch-head"><div class="name"><h2>${esc(row.model || row.name)}</h2>${told ? pill("info", "Manually added") : ""}${told && row.stage === "ok" ? "" : pill(row.stage)}<span class="s">${esc(row.stage === "ok" ? [row.address, whereWords(row.where)].filter(Boolean).join(", ") : row.summary)}</span></div>
        <div class="switch-figs">${figures.map(([k, v]) => `<div><span class="s">${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}</div></div>
        <div class="front-row">${front(row)}${told ? `<div class="cant-ask"><b>Box Beacon can't ask this switch</b><p class="note">So there's no speed, traffic or power to show. What's plugged in comes from you, and from what the switch above it can see.</p>${change}</div>` : ""}</div>
        <div class="legend">${legend}</div></section>
      <div class="cols even"><div class="port-column" style="flex:3 1 480px"><section class="box plugged"><div class="title"><h2>Plugged in to ${esc(row.name)}</h2><span>${told ? "From you, and the switch above it" : `Names come from ${esc(network.names_from)}`}</span></div>
          ${quiet}${spare}
          ${shown.length ? `<table class="ports${told ? " told" : ""}"><thead><tr><th scope="col">Port</th><th scope="col">Device</th><th scope="col">Address</th>${told ? '<th scope="col">How we know the port</th>' : '<th scope="col">Speed</th><th scope="col">Down / up, Mb/s</th>'}</tr></thead><tbody>${shown.map(line).join("")}</tbody></table>` : `<p class="empty">${text ? "Nothing on this switch matches." : "Nothing is plugged in."}</p>`}
          ${elsewhere.length ? `<p class="also">Also on ${elsewhere.map(([s, p]) => `<a href="${switchLink(s.id, p.number)}">${esc(s.name)}, port ${esc(p.number)}</a>`).join(", ")}</p>` : ""}</section>${under ? add : ""}</div>
        <div class="port-column" style="flex:2 1 320px"><div class="port-side">${portDetail(row)}</div>${under ? "" : add}</div></div>`;
  },
  /** One of UniFi's switches that hasn't said which of its ports are in use. */
  plainOne(row) {
    return `<section class="box switch-box"><div class="switch-head" style="padding-bottom:16px"><div class="name"><h2>${esc(row.model || row.name)}</h2>${pill(row.stage)}<span class="s">${esc([row.address, whereWords(row.where)].filter(Boolean).join(", "))}</span></div>
      <div class="switch-figs"><div><span class="s">Behind it</span><b>${plural(row.behind, "device")}</b></div></div></div><p class="note pad-side">It hasn't said which of its ports are in use yet.</p></section>`;
  },
  /** Switches nobody has named: several devices on one port give them away. */
  unnamed(hidden) {
    if (!hidden.length) return "";
    const rows = hidden.map((h) => `<tr><th scope="row">Not named yet</th><td data-label="Where">${esc(whereWords(h.where))}</td><td data-label="Behind it">${plural(h.behind, "device")}</td><td>${pill("warn", "What is it?")}</td>
        <td class="end">${can.admin ? `<button type="button" class="text" data-add-switch="${esc(h.where.to)}|${esc(h.where.port)}">Add it</button>` : ""}</td></tr>`).join("");
    return `<section class="box"><div class="title"><h2>Switches nobody has named</h2><span>Several devices share one port</span></div><p class="note pad-side">Say what it is once. It gets a page of its own, and what the switch above sees on that port goes on it.</p>
      <table class="cards-on-phone"><thead><tr><th scope="col">Switch</th><th scope="col">Where</th><th scope="col">Behind it</th><th scope="col">Status</th><th scope="col"><span class="sr">Change</span></th></tr></thead><tbody>${rows}</tbody></table></section>`;
  },
  /** Reading the traffic graph with a finger or the mouse. */
  after() {
    drawGraph();
    for (const box of document.querySelectorAll("[data-traffic]")) {
      const svg = box.querySelector("svg"), words = box.querySelector("[data-traffic-words]"), was = words.textContent, line = box.querySelector("[data-traffic-line]");
      const near = (points, t) => points.reduce((best, p) => (Math.abs(p[0] - t) < Math.abs(best[0] - t) ? p : best), points[0] || [t, 0]);
      svg.onpointermove = svg.onpointerdown = (ev) => {
        const r = svg.getBoundingClientRect(), share = Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width)), t = traffic.from + share * (traffic.to - traffic.from);
        const down = near(traffic.down, t), up = near(traffic.up, t);
        words.textContent = `${when(down[0])}: ${rate(down[1])} down, ${rate(up[1])} up`;
        line.setAttribute("d", `M${share * 400} 0V122`);
      };
      svg.onpointerleave = () => { words.textContent = was; line.setAttribute("d", ""); };
    }
  },
};

// ------------------------------------------------------------------ Find switches
let finder = null;        // the latest answer from /api/switch-finder
let finderPick = "";      // the line that's pressed

PAGES.findSwitches = {
  async load() {
    finder = await ask("GET", "/api/switch-finder");
    clearTimeout(this.again);
    if (finder.progress) this.again = setTimeout(() => { if (parts()[0] === "network" && parts()[1] === "find") loadPage(true); }, 1200);
  },
  /** Every line on the page, with the group it's in. */
  lines() {
    const f = finder;
    return [
      ...f.need.map((n) => ({ key: `need|${n.host}`, group: "need", name: n.name, kind: `${n.maker ? `${n.maker}, ` : ""}${n.host}`, words: "SNMP is switched off", art: pill("warn", "One thing to do"), item: n })),
      ...f.waiting.map((w) => ({ key: `wait|${w.id}`, group: "done", name: w.name, kind: w.address, words: "Waiting for its first answer", art: pill("unknown", "Starting"), item: w })),
      ...f.done.map((d) => ({ key: `done|${d.id}`, group: "done", name: d.name, kind: [d.model, d.address].filter(Boolean).join(", "), words: `${plural(d.ports, "port")}, ${d.used} in use`, art: d.stage === "down" ? pill("down", "Not answering") : pill("ok", "Set itself up"), item: d })),
      ...f.hidden.map((h) => ({ key: `hidden|${h.id}`, group: "hand", name: `A switch on port ${h.where.port}`, kind: `${plural(h.behind, "device")} on one port`, words: `Spotted by ${h.where.to_name}`, art: pill("warn", "What is it?"), item: h })),
      ...f.told.map((t) => ({ key: `told|${t.id}`, group: "hand", name: t.name, kind: [t.model, t.address].filter(Boolean).join(", ") || "Added by hand", words: t.address ? "Only has a web page" : "Has no address of its own", art: pill("info", "You told us"), item: t })),
    ];
  },
  draw() {
    const top = (busy) => `<header class="head"><div><a class="back" href="#network/switch">${picture("back", 15)}Switches</a><h1>Find switches</h1><p>Every switch that will answer sets itself up. Box Beacon only looks: it can't change a switch.</p></div>
      <div class="buttons"><button type="button" class="btn" data-window-add-switch>Add one by hand</button><button type="button" class="btn ${finder?.looked_at ? "" : "primary"}" data-look ${busy ? "disabled" : ""}>${busy ? "Looking…" : finder?.looked_at ? "Look again" : "Look for switches"}</button></div></header>`;
    if (!finder) return `${top(false)}<p class="empty">Loading…</p>`;
    const lines = this.lines(), f = finder;
    const pick = lines.find((l) => l.key === finderPick) || lines[0];
    finderPick = pick?.key || "";
    const group = (key, title, note) => {
      const inside = lines.filter((l) => l.group === key);
      return !inside.length ? "" : `<div class="group"><h2>${title}</h2><span class="s">${note}</span></div>${inside.map((l) => `<button type="button" class="found" data-found="${esc(l.key)}" aria-pressed="${l === pick}"><span><b>${esc(l.name)}</b><span class="s">${esc(l.kind)}</span></span><span class="s">${esc(l.words)}</span><span>${l.art}</span></button>${l === pick ? `<div class="found-here">${this.detail(l)}</div>` : ""}`).join("")}`;
    };
    const list = group("need", "Need one thing from you", "They're there, but not answering") + group("done", "Set themselves up", "Nothing to do") + group("hand", "Can't be asked", "You add these once");
    const [done, all] = f.progress || [0, 0];
    const kinds = [["switch", "Most managed switches", "Zyxel, Cisco, HP, D-Link, Netgear, TP-Link and many more all answer the same questions. One name, every make."],
      ["wifi", "UniFi", f.unifi ? `${plural(f.unifi, "switch", "switches")} came with your UniFi connection. There's nothing to do.` : "These come with your UniFi connection, in Settings."], ["pen", "Simple switches", "They have no way to answer. Add them once, and what's behind them sorts itself out."]];
    return `${top(Boolean(f.progress))}
      <section class="box pad name-box"><div><h2>Your read-only name</h2><span class="s">Box Beacon made this up for you. Paste it into each switch once. It works like a password, for looking only.</span></div>
        <div class="buttons"><span class="line-of-code"><code>${esc(f.name)}</code><button type="button" class="btn" data-copy>Copy</button></span><button type="button" class="btn" data-names>Change</button></div></section>
      ${f.progress ? `<div class="box pad"><p class="note" style="margin:0 0 8px">Asking ${all} addresses. ${done} done.</p><div class="progress"><i style="width:${all ? Math.round((100 * done) / all) : 0}%"></i></div></div>` : ""}
      <div class="cols"><section class="box find-list" style="flex:3 1 480px">${list || `<p class="empty"><b>${f.looked_at ? "Nothing answered" : "Press Look for switches"}</b><br>${f.looked_at ? "Switch SNMP on, on one of your switches, and paste your name. The steps for most makes are below." : `Box Beacon asks the ${f.addresses ? `${f.addresses} addresses it knows` : "addresses on your network"} one polite question each.`}</p>`}
          <form class="try" data-form="try-switch"><label for="try-host">Not here? Type its address</label><span><input id="try-host" name="host" placeholder="192.168.1.2" inputmode="decimal" autocomplete="off" required><button class="btn">Try it</button></span></form></section>
        <section class="box pad find-side" style="flex:2 1 320px">${pick ? this.detail(pick) : this.steps({ for: "most managed switches", steps: ["Sign in to the switch.", "Find *SNMP*. It's usually under Management, System or Maintenance.", "Switch SNMP on. If it asks which version, choose *v2c*.", "Add a community: paste your name and choose *read-only*. Remove *public* if it's there.", "Save the settings, then press Look for switches."] })}</section></div>
      <div class="cards3">${kinds.map(([icon, title, words]) => `<section class="box pad kind"><span class="badge">${picture(icon, 18)}</span><div><h2>${title}</h2><span class="s">${words}</span></div></section>`).join("")}</div>`;
  },
  /** Numbered steps for one make. */
  steps(s) { return `<ol class="steps">${s.steps.map((step) => `<li><span>${starred(step)}</span></li>`).join("")}</ol><p class="note">These are the steps for ${esc(s.for)}. The words can differ a little between models.</p>`; },
  /** The pressed line in full: what it needs, or what's known. */
  detail(line) {
    const i = line.item, head = `<div class="top"><div><h2>${esc(line.name)}</h2><span class="s">${esc(line.kind)}</span></div>${line.art}</div>`;
    const facts = (rows) => `<dl class="facts">${rows.filter(([, v]) => v).map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
    if (line.key.startsWith("need|")) {
      return `${head}<p class="hint amber">It's on your network, but not answering. That's how Box Beacon reads a switch, and it only takes a minute to switch on.</p>${this.steps(i)}
        <div class="buttons"><button type="button" class="btn primary" data-try="${esc(i.host)}">I've done it, look again</button><button type="button" class="btn" data-add-host="${esc(i.host)}|${esc(i.maker)}">It has no SNMP</button><button type="button" class="btn" data-not-switch="${esc(i.host)}">Not a switch</button></div>`;
    }
    if (line.key.startsWith("wait|")) return `${head}<p class="hint">It answered. Its ports appear within a minute.</p>`;
    if (line.key.startsWith("done|")) {
      return `${head}${i.guessable ? `<p class="hint amber">It answers to "public", which anyone on your network can guess. Paste your own read-only name into it, then remove public.</p>` : `<p class="hint green">Box Beacon asks it about its ports every minute, and what's plugged in every five.</p>`}
        ${facts([["Model", i.model], ["Address", i.address], ["Version", i.version], ["Ports", `${i.ports}, ${i.used} in use`], ["Says what's on each port", i.has_list ? "Yes" : "No"], ["Plugged into", whereWords(i.where)]])}
        <div class="buttons"><a class="btn primary" href="${switchLink(i.id)}">See its ports</a><button type="button" class="btn" data-rename="${esc(i.id)}|${esc(i.called || i.name)}">Rename</button><button type="button" class="btn" data-remove-switch="${esc(i.id)}|${esc(i.name)}">Stop watching</button></div>`;
    }
    if (line.key.startsWith("hidden|")) {
      return `${head}<p class="hint amber">${esc(i.where.to_name)} sees ${plural(i.behind, "device")} on that one port, so there's something in between: ${esc(i.names.slice(0, 5).join(", "))}${i.behind > 5 ? "…" : ""}</p>
        <div class="buttons"><button type="button" class="btn primary" data-add-switch="${esc(i.where.to)}|${esc(i.where.port)}">Tell us what it is</button><button type="button" class="btn" data-fine="${esc(i.where.to)}|${esc(i.where.port)}">It isn't a switch</button></div>`;
    }
    const t = i.told;
    return `${head}<p class="hint">Whatever is seen behind it goes under it by itself.</p>${facts([["Make", t.make], ["Ports", `${t.ports} at ${speedWords(t.speed)}`], ["Uplinks", t.uplinks ? `${t.uplinks} at ${speedWords(t.uplink_speed)}` : ""], ["Gives power", t.poe ? "Yes" : ""], ["Plugged into", whereWords(i.where)], ["Behind it", plural(i.behind, "device")]])}
      <div class="buttons"><button type="button" class="btn" data-change-switch="${esc(i.id)}">Change what you told us</button><a class="btn" href="${mapLink(i.id)}">See it on the map</a></div>`;
  },
};

// ------------------------------------------------------------------ the windows
const speedPicker = (name, value) => `<select name="${name}" aria-label="Speed">${(finder?.speeds || [100, 1000, 2500, 10000]).map((s) => `<option value="${s}"${s === value ? " selected" : ""}>${speedWords(s)}</option>`).join("")}</select>`;
/** A list to choose what something is plugged into: switches first, then access points and the rest. */
function placePicker(places, value, leaveOut = "") {
  const order = { switch: 0, gateway: 1, wifi: 2, device: 3 };
  return `<select name="to"><option value="">Not sure</option>${places.filter((p) => p.id !== leaveOut).sort((a, b) => order[a.kind] - order[b.kind] || a.name.localeCompare(b.name))
    .map((p) => `<option value="${esc(p.id)}"${p.id === value ? " selected" : ""}>${esc(p.name)}</option>`).join("")}</select>`;
}

/** Add a switch that can't be seen, or change what was said about one. `known` is whatever is already sure. */
async function switchWindow(known = {}, id = "") {
  try { finder = await ask("GET", "/api/switch-finder"); if (!webMap) webMap = await ask("GET", "/api/network/map"); } catch (err) { say(err.message, true); return; }
  const v = { make: "", model: "", name: "", ports: 8, speed: 1000, uplinks: 0, uplink_speed: 1000, poe: false, host: "", to: "", port: "", ...known };
  const makes = [...new Set(finder.models.map((m) => m.make))];
  openWindow(id ? "Change this switch" : "Add a switch", `<form class="form" data-form="told-switch" data-id="${esc(id)}"><p class="note" style="margin:0">${id ? "What you say here is used for the map and for alerts." : "This one can't be asked, so fill it in once."}</p>
    <div class="two"><label>Make<input type="text" name="make" value="${esc(v.make)}" list="makes" maxlength="40" autocomplete="off"></label><label>Model<input type="text" name="model" value="${esc(v.model)}" list="models" maxlength="40" autocomplete="off"><small>If we know the model, the ports fill in for you.</small></label></div>
    <datalist id="makes">${makes.map((m) => `<option value="${esc(m)}">`).join("")}</datalist><datalist id="models">${finder.models.map((m) => `<option value="${esc(m.model)}">${esc(m.make)}</option>`).join("")}</datalist>
    <label>What do you call it?<input type="text" name="name" value="${esc(v.name)}" maxlength="60" placeholder="Outdoor switch" autocomplete="off"></label>
    <fieldset class="ports-of"><legend>Its ports</legend><span><input name="ports" type="number" min="1" max="96" value="${v.ports}" aria-label="Number of ports" required> ports at ${speedPicker("speed", v.speed)}</span>
      <span><input name="uplinks" type="number" min="0" max="16" value="${v.uplinks}" aria-label="Number of uplinks"> uplinks at ${speedPicker("uplink_speed", v.uplink_speed)}</span></fieldset>
    <label class="toggle"><input type="checkbox" name="poe"${v.poe ? " checked" : ""}> Gives power to what's plugged in (PoE)</label>
    <div class="two"><label>Plugged into${placePicker(webMap.places, v.to, id)}</label><label>On its port<input type="text" name="port" value="${esc(v.port)}" maxlength="12" inputmode="numeric" autocomplete="off"></label></div>
    <label>Its address, if it has one<input type="text" name="host" value="${esc(v.host)}" placeholder="192.168.1.205" autocomplete="off"><small>Some have a web page. Then Box Beacon can check it's answering.</small></label>
    <div class="goes-under" hidden></div>
    <div class="buttons"><button class="btn primary">${id ? "Save" : "Add this switch"}</button><button type="button" class="btn" data-window-close>Cancel</button>${id ? `<button type="button" class="text danger" data-remove-switch="${esc(id)}|${esc(v.name)}">Remove it</button>` : ""}</div></form>`);
  goesUnder();
}
/** Under the form: what will go behind the switch by itself. */
async function goesUnder() {
  const form = document.querySelector("form[data-form=told-switch]"), box = form?.querySelector(".goes-under");
  if (!box || !form.to.value || !form.port.value) { if (box) box.hidden = true; return; }
  const { names } = await ask("GET", `/api/network/port?switch=${encodeURIComponent(form.to.value)}&port=${encodeURIComponent(form.port.value)}`).catch(() => ({ names: [] }));
  const others = names.filter((n) => n !== form.name.value);
  box.hidden = false;
  box.innerHTML = others.length ? `<b>These go under it by themselves</b><ul>${others.slice(0, 6).map((n) => `<li>${esc(n)}</li>`).join("")}${others.length > 6 ? `<li>and ${others.length - 6} more</li>` : ""}</ul>So will anything new that shows up on port ${esc(form.port.value)}.`
    : `Nothing has been seen on port ${esc(form.port.value)} yet. Anything that shows up there goes under this switch.`;
}

/** Say where something is plugged in. */
function moveWindow(id) {
  const a = webMap.about[id], told = a.where.how === "told";
  openWindow(`Where is ${a.name}?`, `<form class="form" data-form="move" data-id="${esc(id)}"><div class="two"><label>Plugged into${placePicker(webMap.places, a.where.to, id)}</label>
      <label>On its port<input type="text" name="port" value="${esc(a.where.port)}" maxlength="12" inputmode="numeric" autocomplete="off"><small>If you know it.</small></label></div>
    <p class="note" style="margin:0">Your answer wins over anything Box Beacon works out, and it's used for alerts too.</p>
    <div class="buttons"><button class="btn primary">Save</button><button type="button" class="btn" data-window-close>Cancel</button>${told ? `<button type="button" class="text" data-work-out="${esc(id)}">Work it out for me</button>` : ""}</div></form>`);
}

FORMS["told-switch"] = async (form) => {
  const id = form.dataset.id, body = Object.fromEntries(["make", "model", "name", "ports", "speed", "uplinks", "uplink_speed", "host", "to", "port"].map((n) => [n, form[n].value]));
  await ask(id ? "PUT" : "POST", id ? `/api/switches/${encodeURIComponent(id)}` : "/api/switches", { ...body, poe: form.poe.checked });
  say(id ? "Saved" : "Added. What's behind it goes under it by itself.");
  afterChange();
};
FORMS["add-to-switch"] = async (form) => {
  const { known } = await ask("POST", `/api/switches/${encodeURIComponent(form.dataset.id)}/ports`, { name: form.name.value, port: form.port.value });
  say(known ? "Moved here" : "Added");
  if (form.port.value) chosen.port = form.port.value;
  form.reset();
  addPort = null;
  document.activeElement?.blur();
  afterChange();
};
FORMS.move = async (form) => {
  await ask("PUT", `/api/joins/${encodeURIComponent(form.dataset.id)}`, { to: form.to.value, port: form.port.value });
  say("Moved");
  afterChange();
};
FORMS["try-switch"] = async (form) => { await tryAddress(form.host.value.trim()); };
FORMS["snmp-names"] = async (form) => {
  finder = await ask("PUT", "/api/switch-finder/names", { name: form.name.value, also: form.also.value });
  say("Saved");
  render();
};
FORMS["rename-switch"] = async (form) => {
  await ask("PUT", `/api/switches/${encodeURIComponent(form.dataset.id)}`, { name: form.name.value });
  say("Saved");
  afterChange();
};
/** Ask one address, and say what happened. */
async function tryAddress(host) {
  const answer = await ask("POST", "/api/switch-finder/try", { host });
  finder = answer;
  if (answer.tried.answered) { finderPick = ""; say("It answered. Its ports appear within a minute."); } else say(answer.tried.other ? "It answered, but it isn't a switch." : `Nothing from ${host}. Check SNMP is on and the name is exactly the same.`, true);
  afterChange();
}
/** Something about the network was changed here: fetch everything again. */
function afterChange() {
  webMap = null;
  delete document.querySelector("#main form[data-changed]")?.dataset.changed;
  refresh();
}

document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`), two = (el, key) => { const [a, ...b] = el.dataset[key].split("|"); return [a, b.join("|")]; };
  const port = on("port");
  if (port) {
    chosen.port = port.dataset.port;
    addPort = null;
    render();
    await PAGES.switches.loadTraffic().catch(() => null);
    if (switchIn(parts()[1]) || parts()[0] === "device") render();
    return;
  }
  const unname = on("unname");
  if (unname) { const [id, name] = two(unname, "unname"); if (await tryTo("DELETE", `/api/switches/${encodeURIComponent(id)}/ports/${encodeURIComponent(name)}`, null, "Taken off")) afterChange(); return; }
  const found = on("found");
  if (found) { finderPick = found.dataset.found; render(); return; }
  if (on("look")) { const answer = await tryTo("POST", "/api/switch-finder/look"); if (answer) { finder = answer; render(); loadPage(true); } return; }
  const again = on("try");
  if (again) { again.disabled = true; await tryAddress(again.dataset.try).catch((err) => say(err.message, true)); again.disabled = false; return; }
  const no = on("not-switch");
  if (no) { const answer = await tryTo("POST", "/api/switch-finder/ignore", { host: no.dataset.notSwitch }, "It won't be listed again"); if (answer) { finder = answer; render(); } return; }
  if (on("names")) {
    openWindow("Read-only names", `<form class="form" data-form="snmp-names"><label>Your read-only name<input type="text" name="name" value="${esc(finder.name)}" maxlength="32" autocomplete="off" required><small>Letters, numbers and signs, without spaces. Some switches allow no more than 20.</small></label>
      <label>Others to try<input type="text" name="also" value="${esc(finder.also.join(" "))}" autocomplete="off"><small>If your switches already have a read-only name, put it here. Leave a space between names.</small></label>
      <div class="buttons"><button class="btn primary">Save</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
    return;
  }
  const add = on("add-switch"), byHost = on("add-host"), change = on("change-switch"), rename = on("rename");
  if (add) { const [to, number] = two(add, "addSwitch"); switchWindow({ to, port: number }); return; }
  if (byHost) { const [host, make] = two(byHost, "addHost"); switchWindow({ host, make }); return; }
  if (on("window-add-switch")) { switchWindow(); return; }
  if (change) {
    network = await ask("GET", "/api/network/switches").catch(() => network);
    const row = network.switches.find((s) => s.id === change.dataset.changeSwitch);
    if (row) switchWindow({ ...row.told, to: row.where.to, port: row.where.port }, row.id);
    return;
  }
  if (rename) {
    const [id, name] = two(rename, "rename");
    openWindow("Rename this switch", `<form class="form" data-form="rename-switch" data-id="${esc(id)}"><label>What do you call it?<input type="text" name="name" value="${esc(name)}" maxlength="60" autocomplete="off"><small>Leave it empty to use the name it gives itself.</small></label>
      <div class="buttons"><button class="btn primary">Save</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
    return;
  }
  const remove = on("remove-switch");
  if (remove) {
    const [id, name] = two(remove, "removeSwitch");
    if (confirm(`Stop watching ${name}? Its graphs and history go too.`) && await tryTo("DELETE", `/api/switches/${encodeURIComponent(id)}`, null, "Stopped watching it")) { closeWindow(); finderPick = ""; afterChange(); }
    return;
  }
  const whole = on("map-all");
  if (whole) { mapAll = whole.dataset.mapAll; render(); return; }
  const fine = on("fine"), yes = on("yes"), move = on("move"), work = on("work-out"), spot = on("spot");
  if (fine) { const [id, number] = two(fine, "fine"); if (await tryTo("POST", "/api/joins/fine", { switch: id, port: number }, "All right. It won't ask again.")) { finderPick = ""; afterChange(); } return; }
  if (yes) { const [id, to] = two(yes, "yes"); if (await tryTo("PUT", `/api/joins/${encodeURIComponent(id)}`, { to }, "Thank you. That's settled.")) afterChange(); return; }
  if (move) { moveWindow(move.dataset.move); return; }
  if (work) { if (await tryTo("PUT", `/api/joins/${encodeURIComponent(work.dataset.workOut)}`, { to: "" }, "Box Beacon works it out again")) { closeWindow(); afterChange(); } return; }
  if (spot) { mapPick = spot.dataset.spot; if (searchText) searchText = ""; render(); }
});
document.addEventListener("change", async (ev) => {
  if (ev.target.matches?.("form[data-form=add-to-switch] [name=port]")) addPort = ev.target.value;
  if (ev.target.dataset?.place) {
    const [id, ...thing] = ev.target.dataset.place.split("|"), port = ev.target.value;
    if (await tryTo("PUT", `/api/switches/${encodeURIComponent(id)}/ports`, { thing: thing.join("|"), port }, port ? `Moved to port ${port}` : "It goes in the next free port")) { if (port) chosen.port = port; ev.target.blur(); afterChange(); }
    return;
  }
  const form = ev.target.closest?.("form[data-form=told-switch]");
  if (!form) return;
  if (ev.target.name === "model") {
    const known = finder.models.find((m) => m.model.toLowerCase() === ev.target.value.trim().toLowerCase());
    if (known) { for (const n of ["make", "ports", "speed", "uplinks", "uplink_speed"]) form[n].value = known[n]; form.poe.checked = known.poe; }
  }
  if (["to", "port"].includes(ev.target.name)) goesUnder();
});

// ------------------------------------------------------------------ the Map
let webMap = null;        // the latest answer from /api/network/map
let mapPick = "";         // what's pressed on it
let mapNarrow = null;     // whether the phone's version was asked for
let mapAll = "";          // the thing whose whole list is showing in the panel
const HOW_KNOWN = { "worked out": ["ok", "Worked it out"], told: ["pen", "You told us"], guess: ["guess", "Best guess"] };
const RINGS = { ok: "#2f9e5f", warn: "#e0a010", crit: "#cf3a34", down: "#cf3a34", purple: "#5f3dc4", offline: "#a7b2c1", resting: "#c9d1dc", unknown: "#8794a6", guess: "#d99a0c" };

/** The web behind everything: faint spokes, and threads that sag towards the middle like a real one. */
function threads(rings, spokes) {
  const at = (angle, far) => [far * Math.sin((angle * Math.PI) / 180), -far * Math.cos((angle * Math.PI) / 180)], n = (v) => v.toFixed(1), step = 360 / spokes;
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

PAGES.map = {
  async load(second) {
    const narrow = mapNarrow = window.innerWidth < 760;
    const answer = await ask("GET", `/api/network/map${narrow ? "?narrow=1" : ""}`);
    if (narrow !== mapNarrow) return;  // the window changed size while this was on its way, so another one is coming
    webMap = answer;
    if (second && this.asked !== second && webMap.about[second]) mapPick = second;
    this.asked = second;
    if (!webMap.about[mapPick]) mapPick = webMap.ask[0]?.id in webMap.about ? webMap.ask[0].id : webMap.centre;
  },
  draw() {
    const top = (words) => `<header class="head"><div><h1>Map</h1><p>${words}</p></div>${webMap?.spots.length ? searchBox("Find anything") : ""}</header>`;
    if (!webMap) return `${top("&nbsp;")}<p class="empty">Loading…</p>`;
    const m = webMap;
    if (!m.spots.length) {
      return `${top("Everything on your network, and how it's joined up")}<section class="box empty"><h2>Nothing to draw yet</h2><p>The map draws itself once Box Beacon can ask a switch, or your UniFi network, what's plugged in where.</p>
        ${can.admin ? `<p class="buttons" style="justify-content:center"><a class="btn primary" href="#network/find">Find switches</a><a class="btn" href="#settings/unifi">Connect UniFi</a></p>` : ""}</section>`;
    }
    // Without a switch to ask, everything on a cable looks as if it's plugged straight into the gateway.
    const blind = can.admin && !Object.values(m.about).some((a) => a.kind === "switch" && a.asked);
    const questions = m.ask.slice(0, 4).map((q) => this.question(q)).join("") + (blind ? `<section class="box question"><span class="mark">?</span><div><h2>Box Beacon can't ask any switches yet</h2><span class="s">This is what UniFi can see. Once your switches answer, the map shows what's really plugged into what.</span></div><div class="buttons"><a class="btn primary" href="#network/find">Find switches</a></div></section>` : "");
    const text = searchText.toLowerCase(), found = !text ? [] : Object.entries(m.about).filter(([, a]) => `${a.name} ${a.address} ${a.model} ${a.maker} ${a.mac}`.toLowerCase().includes(text)).slice(0, 12);
    const side = text ? `<div class="top"><h2>${found.length ? "Found" : "Nothing matches"}</h2></div>${found.map(([id, a]) => `<button type="button" class="found plain" data-spot="${esc(id)}"><span><b>${esc(a.name)}</b><span class="s">${esc(whereWords(a.where))}</span></span></button>`).join("")}` : this.detail(mapPick);
    const legend = [['<i class="node full"></i>', "Can be asked"], ['<i class="node"></i>', "Can't be asked"], ['<i class="bar" style="background:#4a86ee"></i>', "Cable"], ['<i class="dotted"></i>', "Wi-Fi"], ['<i class="dashed"></i>', "Best guess"],
      ...(m.containers || Object.values(m.about).some((a) => a.where.link === "inside") ? [['<i class="inside"></i>', "Runs on it"]] : []),
      ...(mapNarrow ? [] : [['<i class="small on"></i>', "On"], ['<i class="small"></i>', "Off"]])];
    const lost = m.unplaced.length ? `<section class="box"><div class="title"><h2>Not on the map yet</h2><span>${plural(m.unplaced.length, "device")}</span></div><p class="note pad-side">No switch has seen these, so Box Beacon can't tell where they're plugged in.</p>
      <div class="lost-list">${m.unplaced.slice(0, 30).map((id) => `<span>${esc(m.about[id].name)} <span class="muted">${esc(m.about[id].address || m.about[id].mac)}</span>${can.admin ? ` <button type="button" class="text" data-move="${esc(id)}">Say where</button>` : ""}</span>`).join("")}${m.unplaced.length > 30 ? `<span class="s">and ${m.unplaced.length - 30} more</span>` : ""}</div></section>` : "";
    return `${top(`${plural(m.count, "device")}${m.containers ? ` and ${plural(m.containers, "container")},` : ""} and how they're joined.${m.ask.length ? ` ${plural(m.ask.length, "join")} to check.` : ""}`)}
      ${questions ? `<div class="questions">${questions}</div>` : ""}
      <div class="cols"><section class="box web" style="flex:7 1 480px">${this.web(m)}<div class="legend">${legend.map(([art, words]) => `<span>${art}${words}</span>`).join("")}</div></section>
        <section class="box pad map-side" style="flex:3 1 300px" aria-live="polite">${side}</section></div>${lost}`;
  },
  /** Something only a person can settle. */
  question(q) {
    if (!can.admin) return "";
    const [title, words, buttons] = q.kind === "hidden"
      ? [`There's a switch on port ${esc(q.port)} that can't be seen`, `${esc(q.switch_name)} sees ${plural(q.count, "device")} on that one port${q.wifi ? ", and not all of them are on Wi-Fi" : ", and none of them is an access point"}.`,
        `<button type="button" class="btn primary" data-add-switch="${esc(q.switch)}|${esc(q.port)}">Add it</button><button type="button" class="btn" data-fine="${esc(q.switch)}|${esc(q.port)}">It isn't one</button>`]
      : [`Is ${esc(q.name)} plugged into ${esc(q.to_name)}?`, `Both show on port ${esc(q.port)}, so ${esc(q.switch_name)} can't tell which comes first.`,
        `<button type="button" class="btn primary" data-yes="${esc(q.id)}|${esc(q.to)}">Yes</button><button type="button" class="btn" data-move="${esc(q.id)}">No, move it</button>`];
    return `<section class="box question"><span class="mark">?</span><div><h2>${title}</h2><span class="s">${words}</span></div><div class="buttons">${buttons}</div></section>`;
  },
  /** The picture itself. */
  web(m) {
    const by = Object.fromEntries(m.spots.map((s) => [s.id, s])), icons = Object.fromEntries(state.areas.flatMap((a) => a.types.map((t) => [t.key, t.icon])));
    const lines = m.lines.map(([a, b]) => {
      const A = by[a], B = by[b], join = m.about[b]?.where.to === a ? m.about[b].where : m.about[a]?.where || {}, small = B.kind === "dot", bad = ["warn", "crit", "down", "purple"].includes(m.about[b]?.stage) && B.kind !== "middle";
      const look = join.link === "inside" ? 'stroke="#b3bdca"' : join.how === "guess" && !small ? 'stroke="#d99a0c" stroke-dasharray="7 6"' : join.link === "wifi" ? `stroke="${small ? "#a9b5c4" : "#8794a6"}" stroke-dasharray="0.1 ${small ? 4.5 : 6}"` : `stroke="${small ? "#9dbcf5" : bad ? "#d99a0c" : "#4a86ee"}"`;
      return `<path d="M${A.x} ${A.y}L${B.x} ${B.y}" ${look} stroke-width="${small ? 1.6 : B.kind === "leaf" ? 2.2 : 3.2}" stroke-linecap="round"/>`;
    }).join("");
    const nodes = m.spots.map((s) => {
      const a = m.about[s.id] || {}, press = `data-spot="${esc(s.id)}"`, title = `<title>${esc(a.name)}${a.address ? `, ${esc(a.address)}` : ""}</title>`, on = s.id === mapPick;
      if (s.kind === "dot") return `<circle class="dot-on" ${press} cx="${s.x}" cy="${s.y}" r="${on ? 8 : 6}" ${greyed(a) ? 'fill="#fff" stroke="#a7b2c1" stroke-width="2.4"' : `fill="${RINGS[a.stage]}"${on ? ' stroke="#0e1a2b" stroke-width="2.4"' : ""}`}>${title}</circle>`;
      const full = a.asked && s.kind !== "leaf" && a.kind !== "hidden", size = s.size * 1.18, ring = s.size > 30 ? 4 : s.size > 14 ? 3 : 2.6;
      const icon = a.kind === "hidden" ? '<path d="M8.3 9.2a3.8 3.8 0 1 1 5.6 3.3c-1.3.8-1.9 1.5-1.9 2.7M12 18.7v.1" stroke-width="2.4"/>' : PICTURES[a.kind === "internet" ? "internet" : a.kind === "gateway" ? "router" : icons[a.type] || a.type] || PICTURES[a.type === "website" ? "web" : a.kind] || PICTURES.other;
      const warn = ["warn", "crit", "down", "purple"].includes(a.stage) ? `<g transform="translate(${s.x + s.size * 0.72} ${s.y - s.size * 0.72})"><circle r="8" fill="${RINGS[a.stage]}" stroke="#fff" stroke-width="2"/><path d="M0-4V.8M0 3.9v.1" stroke="${a.stage === "warn" ? "#14202f" : "#fff"}" stroke-width="2" stroke-linecap="round"/></g>` : "";
      const count = s.count ? `<g transform="translate(${s.x - s.size * 0.9} ${s.y - s.size * 0.85})"><rect x="${-(9 + 6.6 * String(s.count).length) / 2}" y="-8" width="${9 + 6.6 * String(s.count).length}" height="16" rx="8" fill="#e6eefb" stroke="#fff" stroke-width="1.5"/><text y="4" text-anchor="middle" class="count">${s.count}</text></g>` : "";
      return `<g class="spot${a.stage === "down" ? " flash" : ""}" ${press} role="button" tabindex="0" aria-label="${esc(a.name)}" aria-pressed="${on}">${title}${on ? `<circle cx="${s.x}" cy="${s.y}" r="${s.size + 9}" fill="#14202f" fill-opacity=".1"/><circle cx="${s.x}" cy="${s.y}" r="${s.size + 5}" fill="#fff" stroke="#0e1a2b" stroke-width="2.6"/>` : ""}
        <circle cx="${s.x}" cy="${s.y}" r="${s.size}" fill="${full ? "#0e1a2b" : "#fff"}" stroke="${RINGS[a.stage] || RINGS.ok}" stroke-width="${ring}"${a.kind === "hidden" ? ' stroke-dasharray="5 4"' : ""}/>
        <svg x="${s.x - size / 2}" y="${s.y - size / 2}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="${full ? "#fff" : "#14202f"}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${icon}</svg>${warn}${count}</g>`;
    }).join("");
    const names = m.spots.filter((s) => s.words.length).map((s) => `<text text-anchor="${esc(s.anchor)}">${s.words.map((w, i) => `<tspan x="${s.word_x}" y="${s.word_y + i * m.words * 1.18}"${w.startsWith("port ") ? ` class="port" style="font-size:${m.small}px"` : ""}>${esc(w)}</tspan>`).join("")}</text>`).join("");
    return `<svg class="web-art" viewBox="${m.frame.join(" ")}" style="max-height:${Math.round(m.frame[3] * 1.15)}px" role="group" aria-label="Map of the network">${threads(m.rings, m.spokes)}<g fill="none">${lines}</g>${nodes}<g class="names" style="font-size:${m.words}px">${names}</g></svg>`;
  },
  /** The pressed thing in full. */
  detail(id) {
    const m = webMap, a = m.about[id];
    if (!a) return `<p class="empty">Press anything on the map.</p>`;
    const hidden = a.kind === "hidden", [how, words] = HOW_KNOWN[a.where.how] || ["", ""], type = state.types.find((t) => t.key === a.type)?.label;
    const known = how ? `<span class="how ${how}">${how === "pen" ? picture("pen", 14) : how === "ok" ? mark("ok", 13) : "?"} ${words}</span>` : "";
    const inside = a.where.link === "inside", container = a.kind === "container", all = mapAll === id, most = all ? a.under.length : 8;
    const under = a.under.slice(0, most).map(([name, one]) => `<li><button type="button" class="text" data-spot="${esc(one)}">${esc(name)}</button></li>`).join("");
    const rest = a.under.length + a.more - Math.min(most, a.under.length), full = state.devices.find((d) => d.id === a.device);
    // The whole list is on the device's own page. Something without a page, such as a switch nobody can see, opens its list here.
    const tab = full && (full.connected ? "connected" : full.containers ? "containers" : full.running ? "running" : "");
    const more = rest <= 0 ? "" : tab ? `<li><a href="${deviceLink(a.device)}/${tab}">and ${rest} more</a></li>` : all ? `<li class="s">and ${rest} more</li>` : `<li><button type="button" class="text" data-map-all="${esc(id)}">and ${rest} more</button></li>`;
    const facts = [[inside ? "Runs on" : a.where.link === "wifi" ? "Joined to" : "Plugged into", a.where.to ? `${a.where.to_name || "Internet"}${a.where.port ? `, port ${a.where.port}` : a.where.link === "wifi" ? ", by Wi-Fi" : ""}` : ""], ["How we know", inside ? "" : known, true],
      ["Speed", speedWords(a.speed)], ["Made by", a.model.includes(a.maker) ? "" : a.maker], ["Address", a.address], ["MAC address", a.mac]].filter(([, v]) => v);
    const slow = a.speed && a.speed < 1000 && a.kind === "wifi" ? `<p class="hint">It can do 1 Gb. Either the cable is damaged, or there's a slower switch in between.</p>` : "";
    const buttons = [a.device ? `<a class="btn" href="${deviceLink(a.device)}">Open it</a>` : "", a.kind === "switch" && a.asked && id.startsWith("switch:") ? `<a class="btn" href="${switchLink(id)}">See its ports</a>` : "",
      hidden && can.admin ? `<button type="button" class="btn primary" data-add-switch="${esc(a.where.to)}|${esc(a.where.port)}">Add it</button><button type="button" class="btn" data-fine="${esc(a.where.to)}|${esc(a.where.port)}">It isn't a switch</button>` : "",
      container ? `<a class="btn" href="#software/containers/${encodeURIComponent(a.host)}">See its machine's containers</a>` : "",
      can.admin && !hidden && !inside && !["internet", "outside", "gateway"].includes(a.kind) ? `<button type="button" class="btn" data-move="${esc(id)}">${picture("pen", 14)}Move it</button>` : ""].join("");
    return `<div class="top"><div><h2>${esc(a.name)}</h2><span class="s">${esc([container ? "Container" : type === "Other" ? "" : type && oneOf(type), a.model === a.name ? "" : a.model].filter(Boolean).join(" · "))}</span></div>${a.stage === "guess" ? pill("warn", "What is it?") : pill(a.stage, container ? a.summary : id.startsWith("mac:") ? (a.stage === "ok" ? "On" : "Off") : undefined)}</div>
      ${a.stage !== "ok" && a.device && a.summary ? `<p class="hint amber">${esc(a.summary)}</p>` : slow}
      <dl class="facts">${facts.map(([k, v, html]) => `<div><dt>${k}</dt><dd>${html ? v : esc(v)}</dd></div>`).join("")}</dl>
      ${under ? `<h3>${a.kind === "internet" ? "Joined to it" : tab === "containers" || tab === "running" ? "On it" : "Behind it"}</h3><ul class="under-list">${under}${more}</ul>` : ""}
      ${a.behind && a.kind !== "internet" ? `<p class="fails"><b>If it fails,</b> ${plural(a.behind, "device goes", "devices go")} with it. You get one alert, not one for each.</p>` : ""}<div class="buttons">${buttons}</div>`;
  },
};
// The map's circles are buttons: Enter or Space presses them.
document.addEventListener("keydown", (ev) => {
  const spot = ev.target.closest?.(".spot[data-spot]");
  if (spot && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); mapPick = spot.dataset.spot; render(); }
});
// Turning a phone round, or making the window much smaller, needs the other version of the map.
window.addEventListener("resize", () => { if (parts()[0] === "map" && mapNarrow !== null && mapNarrow !== window.innerWidth < 760) { mapNarrow = window.innerWidth < 760; loadPage(); } });
