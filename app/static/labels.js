/*
  Box Beacon dashboard - things to print and stick on: a sticker for each
  device that anyone can scan to say it's broken, and a strip for a switch
  with what's in each port.

  What it does: adds Stickers to Reports, and a page of port labels opened from
  a switch. Both are drawn in millimetres, so they come out the right size as
  long as the printer is set to 100%.
  What uses it: app/static/index.html, after office.js and network.js.
  What it needs: reports.js (REPORTS, PRINT), office.js (reportTop), and the
  server's /api/reports/stickers and /api/network/switches.
*/
"use strict";

// ------------------------------------------------------------------ stickers
const STICKERS_ON_A_SHEET = 21; // 63.5 by 38.1 mm, 3 across and 7 down: the commonest sheet of address labels
/** What's in the address after #reports/stickers/: a type, or one device's id, which always has a colon in it. */
const stickersFor = (which) => (which?.includes(":") ? { device: which } : { type: which || mostOf() });
/** The type there's most of, to start with. */
const mostOf = () => [...groupBy(state.devices.filter((d) => ["printer", "computer", "wifi", "server"].includes(d.type)), (d) => d.type)].sort((a, b) => b[1].length - a[1].length)[0]?.[0] || "printer";
REPORTS.stickers = ["Stickers", (which) => ask("GET", `/api/reports/stickers?${new URLSearchParams(stickersFor(which))}`), (r, which) => {
  const { device, type } = stickersFor(which), kinds = state.types.filter((t) => !["internet", "software"].includes(t.area) && state.devices.some((d) => d.type === t.key));
  const choose = `<label class="find-type">For <select class="pick" id="sticker-type">${device ? `<option value="" selected>${esc(r.stickers[0]?.name || "this device")}</option>` : ""}${kinds.map((t) => `<option value="${esc(t.key)}"${t.key === type ? " selected" : ""}>${esc(t.label)}</option>`).join("")}</select></label>`;
  const top = reportTop("Stickers", "Scan one with a phone to say something's wrong with it", choose);
  if (!r.link) return `${top}<section class="box empty"><h2>First, Box Beacon's address</h2>A sticker opens a page on this Box Beacon, so it needs to know the address people's phones can reach.${can.admin ? '<div class="buttons" style="justify-content:center;margin-top:14px"><a class="btn primary" href="#settings/alerts">Set it in Settings, Alerts</a></div>' : ""}</section>`;
  const sheets = [];
  for (let i = 0; i < r.stickers.length; i += STICKERS_ON_A_SHEET) sheets.push(r.stickers.slice(i, i + STICKERS_ON_A_SHEET));
  return `${top}<p class="note no-print">Sized for sheets of 21 labels, 63.5 × 38.1 mm. Print at 100%, not “fit to page”. Whoever scans one signs in once on that phone, and can then say what's wrong. ${r.more ? `Only the first ${r.stickers.length} are here.` : ""}</p>
    ${sheets.map((sheet) => `<div class="sticker-sheet">${sheet.map((s) => `<div class="sticker">${s.code}<div><b>${esc(s.name)}</b>${s.place ? `<span>${esc(s.place)}</span>` : ""}<span class="ask">Something wrong? Scan this.</span></div></div>`).join("")}</div>`).join("") || '<section class="box empty">There are none of these.</section>'}`;
}];

// ------------------------------------------------------------------ port labels
let labelWide = 14; // mm between one socket and the next. Most rack switches are close to this
REPORTS.ports = ["Port labels", async (id) => ({ id, switches: (await ask("GET", "/api/network/switches")).switches.filter((s) => s.ports?.length) }), (r, id) => {
  const row = r.switches.find((s) => s.id === id) || r.switches[0];
  if (!row) return `${reportTop("Port labels", "")}<section class="box empty">There are no switches with ports to label yet.</section>`;
  const choose = `<label class="find-type">For <select class="pick" id="label-switch">${r.switches.map((s) => `<option value="${esc(s.id)}"${s === row ? " selected" : ""}>${esc(s.name)}</option>`).join("")}</select></label>
    <label class="find-type">Each port is <input type="number" class="pick" id="label-wide" min="8" max="40" step="0.5" value="${labelWide}"> mm wide</label>`;
  const [main, ends] = row.kind === "told" ? [row.ports, []] : splitPorts(row.ports), two = main.length > 10;
  const cell = (p) => `<div class="port-label"><b>${esc(p.number)}</b><span>${esc(row.on[p.number]?.name || "")}</span></div>`;
  /** One strip: the odd ports above and the even ones below, the way they are on the switch. */
  const strip = (ports, both) => `<div class="port-strip" style="--wide:${labelWide}mm;--cols:${both ? Math.ceil(ports.length / 2) : ports.length}">${(both ? [...ports.filter((_, i) => i % 2 === 0), ...ports.filter((_, i) => i % 2 === 1)] : ports).map(cell).join("")}</div>`;
  const most = Math.max(4, Math.floor(180 / labelWide)), step = two ? Math.min(most, 12) * 2 : most, strips = [];
  for (let i = 0; i < main.length; i += step) strips.push(strip(main.slice(i, i + step), two));
  if (ends.length) strips.push(strip(ends, false));
  return `${reportTop("Port labels", `${esc(row.name)}, to cut out and stick above or below its ports`, choose)}
    <p class="note no-print">Measure from the middle of one socket to the middle of the next. Print at 100%, not “fit to page”, then check the line: it should be 50 mm long.</p>
    <section class="box pad label-page"><p class="s">${esc(row.name)}${row.model ? `, ${esc(row.model)}` : ""}</p>${strips.join("")}<p class="ruler"><i></i> 50 mm</p></section>`;
}, true];

document.addEventListener("change", (ev) => {
  if (ev.target.id === "sticker-type" && ev.target.value) location.hash = `reports/stickers/${ev.target.value}`;
  if (ev.target.id === "label-switch") location.hash = `reports/ports/${encodeURIComponent(ev.target.value)}`;
  if (ev.target.id === "label-wide") { labelWide = Math.min(40, Math.max(8, Number(ev.target.value) || 14)); render(); }
});
