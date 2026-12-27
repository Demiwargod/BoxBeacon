/*
  Box Beacon dashboard - the Cloud pages, and Settings → Cloud.

  What it does: Storage (how much is in each Azure storage account and S3
  bucket, and how it's growing), Costs (each day, what it's spent on, and where
  the month is heading), and the settings that connect Azure and AWS.
  What uses it: app/static/index.html, after settings.js.
  What it needs: app.js for the shared helpers, secretBox() from settings.js,
  and the server's /api/cloud and /api/settings/cloud. Keys are never sent
  here: the server only says whether one is saved.
*/
"use strict";

let cloudStorage = null;  // the latest answer from /api/cloud/storage
let cloudCosts = null;    // the latest answer from /api/cloud/costs
let cloudPlace = "";      // the storage account or bucket being looked at
let costsOf = { connection: "", month: "" }; // what's chosen at the top of Costs
const CLOUD_NAMES = { azure: "Azure", aws: "AWS" };
// Four steps of one blue, dark to light: the longer it takes to get a file back, the paler it is.
const TIER_COLOURS = ["#1f4fae", "#5b86d9", "#9db7ea", "#cfdcf5"];
const TIER_WORDS = ["Hot or standard", "Cool or infrequent", "Cold", "Archive or Glacier"];

/** An amount of money, e.g. £141.20. `whole` leaves out the pence. */
function money(amount, currency, whole = false) {
  if (!currency) return amount.toFixed(whole ? 0 : 2);
  return new Intl.NumberFormat([], { style: "currency", currency, minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: whole ? 0 : 2 }).format(amount);
}
/** "2026-12" as "December", or "December 2026". */
const monthName = (month, year = false, short = false) => new Date(`${month}-15T12:00:00`).toLocaleDateString([], { month: short ? "short" : "long", ...(year ? { year: "numeric" } : {}) });
/** A size with a plus or minus, e.g. "+212 GB". */
const grown = (n) => (n === null ? "–" : `${n < 0 ? "−" : "+"}${bytes(Math.abs(n))}`);
/** A number with its label above and a note under it. */
const stat = (label, value, note) => `<div class="tile"><span class="k">${label}</span><strong>${value}</strong><span class="s">${note}</span></div>`;
/** When a cloud that was only busy is asked again, in words. Nothing if it isn't waiting. */
const askedAgain = (ts) => (!ts ? "" : ` Box Beacon asks again ${ts > Date.now() / 1000 ? `at about ${clock(ts)}` : "within a minute"}.`);
/** Anything the clouds said that people should know, red if it's a problem. */
const cloudNotes = (notes) => notes.map((n) => `<p class="${n.bad ? "wrong" : "note"}"><b>${esc(n.name)}:</b> ${esc(n.text)}${askedAgain(n.again)}</p>`).join("");
/** A bar split by tier. */
const tierBar = (place) => `<span class="tiers">${place.tiers.map(([, size, warmth]) => `<i style="flex:${size} 1 0;background:${TIER_COLOURS[warmth]}"></i>`).join("")}</span>`;

PAGES.cloud = {
  /** Fetch whichever of the two pages is open. */
  async load(second) {
    if (second === "costs") {
      const asked = JSON.stringify(costsOf), answer = await ask("GET", `/api/cloud/costs?${new URLSearchParams(costsOf)}`);
      if (asked === JSON.stringify(costsOf)) cloudCosts = answer; // something else may have been chosen while it was on its way
    } else cloudStorage = await ask("GET", "/api/cloud/storage");
  },
  draw(second) { return second === "costs" ? costsPage() : storagePage(); },
  after(second) { if (second === "costs") drawDays(); else drawGrowth(); },
};

/** What to show before anything is connected. */
const cloudEmpty = (title, words) => `<header class="head"><div><h1>${title}</h1><p>${words}</p></div></header><section class="box empty"><h2>No cloud is connected yet</h2>${can.admin
  ? `<p>Connect Azure or AWS in <a href="#settings/cloud">Settings, Cloud</a>. Box Beacon can only look: it can't change anything or open your files.</p>` : "<p>Ask a Box Beacon admin to connect Azure or AWS.</p>"}</section>`;

// ------------------------------------------------------------------ Storage
/** Every storage account and bucket on the left, the chosen one on the right. */
function storagePage() {
  const s = cloudStorage, about = "Azure Blob Storage and Amazon S3";
  if (!s) return `<header class="head"><div><h1>Cloud storage</h1><p>${about}</p></div></header><p class="empty">Loading…</p>`;
  if (!s.connected) return cloudEmpty("Cloud storage", about);
  const checked = s.busy ? "Checking now…" : s.checked ? `Checked ${whenInside(s.checked)}${s.next > Date.now() / 1000 ? `, next at ${until(s.next)}` : ""}` : "Not checked yet";
  const head = `<header class="head"><div><h1>Cloud storage</h1><p>${about}</p></div><span class="note">${checked}</span>${can.admin
    ? `<button type="button" class="btn" data-cloud-check ${s.busy ? "disabled" : ""}>${s.busy ? "Checking…" : "Check now"}</button>` : ""}</header>${cloudNotes(s.notes)}`;
  if (!s.rows.length) return `${head}<section class="box empty"><h2>Nothing stored yet</h2>Storage accounts and buckets appear here once they've been read.</section>`;
  const total = s.rows.reduce((sum, r) => sum + r.bytes, 0), measured = s.rows.filter((r) => r.grew !== null), added = measured.reduce((sum, r) => sum + r.grew, 0);
  const fastest = [...measured].sort((a, b) => b.grew - a.grew)[0], biggest = Math.max(...s.rows.map((r) => r.bytes), 1);
  const stats = `<div class="tiles three">${stat("Everything stored", bytes(total), plural(s.rows.length, "storage account or bucket", "storage accounts and buckets"))}
    ${stat("Change in 30 days", measured.length ? grown(added) : "–", measured.length && total - added > 0 ? `${Math.abs(added / (total - added) * 100).toFixed(0)}% ${added < 0 ? "less" : "more"} than before` : "Needs a second day of sizes")}
    ${stat("Fastest growing", fastest?.grew > 0 ? esc(fastest.name) : "–", fastest?.grew > 0 ? `${grown(fastest.grew)} in 30 days` : "Nothing has grown")}</div>`;
  const chosen = s.rows.find((r) => r.id === cloudPlace) || s.rows[0], several = new Set(s.rows.map((r) => r.conn)).size > 1;
  const rows = s.rows.map((r) => `<tr class="opens"${r === chosen ? ' aria-current="true"' : ""} data-place="${esc(r.id)}"><th scope="row"><button type="button" class="text" aria-pressed="${r === chosen}" data-place="${esc(r.id)}">${esc(r.name)}</button>
      <span class="s">${esc([several ? r.conn : CLOUD_NAMES[r.kind], r.where].filter(Boolean).join(" · "))}</span></th>
      <td class="wide-only"><span style="display:block;width:${Math.max(3, r.bytes / biggest * 100).toFixed(0)}%">${tierBar(r)}</span></td>
      <td class="r nowrap"><b>${r.days.length ? bytes(r.bytes) : "–"}</b></td><td class="r nowrap">${grown(r.grew)}</td></tr>`).join("");
  const legend = TIER_WORDS.map((word, i) => (s.rows.some((r) => r.tiers.some((t) => t[2] === i)) ? `<span class="key"><i style="background:${TIER_COLOURS[i]}"></i>${word}</span>` : "")).join("");
  const newest = Math.max(...s.rows.map((r) => r.measured));
  return `${head}${stats}<div class="cols"><section class="box" style="flex:3 1 460px"><div class="title"><h2>Storage accounts and buckets</h2><span class="keys">${legend}</span></div>
      <div class="scroll"><table><thead><tr><th scope="col">Name</th><th scope="col" class="wide-only" style="width:28%">Size by tier</th><th scope="col" class="r">Size</th><th scope="col" class="r">30 days</th></tr></thead><tbody>${rows}</tbody></table></div>
      <p class="foot-note">Azure works out sizes a few times a day and AWS once a day, so a figure can stay the same for hours.${newest ? ` The newest here was measured ${whenInside(newest)}.` : ""}</p></section>
    <section class="box pad place" style="flex:2 1 330px" aria-live="polite">${placeDetail(chosen)}</section></div>`;
}

/** One storage account or bucket: how big, how it's changed, and which tiers it's in. */
function placeDetail(r) {
  const tiers = r.tiers.map(([name, size, warmth]) => `<tr><th scope="row"><span class="key"><i style="background:${TIER_COLOURS[warmth]}"></i>${esc(name)}</span></th>
      <td class="r"><b>${bytes(size)}</b></td><td class="r muted">${(size / r.bytes * 100).toFixed(size / r.bytes < 0.1 ? 1 : 0)}%</td></tr>`).join("");
  const cost = r.cost !== null ? `<div><strong>${money(r.cost, r.currency)}</strong><span class="s">this month so far</span></div>` : "";
  return `<div><h2 style="font-size:17px;overflow-wrap:anywhere">${esc(r.name)}</h2><p class="note">${esc([CLOUD_NAMES[r.kind], r.where, r.note].filter(Boolean).join(" · "))}</p></div>
    <div class="figures"><div><strong>${r.days.length ? bytes(r.bytes) : "No size yet"}</strong><span class="s">${r.days.length ? `in ${r.files.toLocaleString([])} files` : "Measured within a day"}</span></div>${cost}</div>
    ${r.days.length > 1 ? `<div><h3>Last ${r.days.length > 28 ? 30 : r.days.length} days</h3><div class="graph short" id="growth"></div><p class="s">Zoomed in to show the change, so it doesn't start at zero.</p></div>` : ""}
    ${tiers ? `<div><h3 style="padding-bottom:8px">Where it sits</h3>${tierBar(r)}<table class="tight">${`<tbody>${tiers}</tbody>`}</table></div>` : ""}`;
}

/** The chosen one's size over the month, as a line. */
function drawGrowth() {
  const box = document.getElementById("growth"), r = cloudStorage?.rows.find((x) => x.id === cloudPlace) || cloudStorage?.rows[0];
  if (!box || !r) return;
  const W = Math.max(240, box.clientWidth), H = 158, L = 62, R = 8, T = 10, B = 22, sizes = r.days.map((d) => d[1]);
  const least = Math.min(...sizes), most = Math.max(...sizes), room = (most - least) * 0.25 || most * 0.02 || 1, low = Math.max(0, least - room), high = most + room;
  const X = (i) => L + (i / (sizes.length - 1)) * (W - L - R), Y = (v) => T + (1 - (v - low) / (high - low)) * (H - T - B);
  const fine = (n) => { const unit = [1024 ** 4, 1024 ** 3, 1024 ** 2, 1024].findIndex((u) => high >= u); return unit < 0 ? `${Math.round(n)} B` : `${(n / 1024 ** (4 - unit)).toFixed((high - low) / 1024 ** (4 - unit) < 0.2 ? 3 : (high - low) / 1024 ** (4 - unit) < 2 ? 2 : (high - low) / 1024 ** (4 - unit) < 20 ? 1 : 0)} ${["TB", "GB", "MB", "KB"][unit]}`; };
  const grid = [low, (low + high) / 2, high].map((v) => `<path d="M${L} ${Y(v)}H${W - R}" stroke="#e4e9ef"/><text x="${L - 8}" y="${Y(v) + 4}" text-anchor="end">${fine(v)}</text>`).join("");
  const day = (i) => new Date(r.days[i][0] * 1000).toLocaleDateString([], { day: "numeric", month: "short", timeZone: "UTC" });
  box.innerHTML = `<svg width="${W}" height="${H}" role="img" aria-label="Size of ${esc(r.name)}, from ${bytes(sizes[0])} on ${day(0)} to ${bytes(sizes.at(-1))} on ${day(sizes.length - 1)}">${grid}
    <polyline points="${sizes.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ")}" fill="none" stroke="#2458c6" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${X(sizes.length - 1)}" cy="${Y(sizes.at(-1))}" r="4" fill="#2458c6" stroke="#fff" stroke-width="2"/><text x="${L}" y="${H - 4}">${day(0)}</text><text x="${W - R}" y="${H - 4}" text-anchor="end">${day(sizes.length - 1)}</text></svg><div class="tip" hidden></div>`;
  const nearest = (x) => Math.max(0, Math.min(sizes.length - 1, Math.round((x - L) / (W - L - R) * (sizes.length - 1))));
  followPointer(box, (x) => { const i = nearest(x); return { x: X(i), y: Y(sizes[i]), html: `<b>${fine(sizes[i])}</b> ${day(i)}` }; });
}

/** Show a little label beside whatever is under the pointer. `find(x, y)` says where it goes and what it says, or null. */
function followPointer(box, find) {
  const tip = box.querySelector(".tip"), wide = box.clientWidth;
  const show = (ev) => {
    const here = box.getBoundingClientRect(), hit = find(ev.clientX - here.left, ev.clientY - here.top);
    tip.hidden = !hit;
    if (!hit) return;
    tip.innerHTML = hit.html;
    tip.style.top = `${Math.max(34, hit.y - 10)}px`;
    tip.style.left = `${Math.max(tip.offsetWidth / 2, Math.min(wide - tip.offsetWidth / 2, hit.x))}px`;
  };
  box.onpointermove = show; box.onpointerdown = show; box.onpointerleave = () => { tip.hidden = true; };
}

// ------------------------------------------------------------------ Costs
/** The month so far, where it's heading, each day, what it's spent on, and the months before. */
function costsPage() {
  const c = cloudCosts, about = "What Azure and AWS charge, updated once a day at 02:00";
  if (!c) return `<header class="head"><div><h1>Cloud costs</h1><p>${about}</p></div></header><p class="empty">Loading…</p>`;
  if (!c.connected) return cloudEmpty("Cloud costs", about);
  const option = (value, label, now) => `<option value="${esc(value)}"${value === now ? " selected" : ""}>${esc(label)}</option>`;
  const which = c.choices.length > 1 ? `<label><span class="sr">Account</span><select class="pick" id="costs-connection" style="width:auto">${c.choices.map((x) => option(x.id, x.name, c.chosen)).join("")}</select></label>` : "";
  const months = `<label><span class="sr">Month</span><select class="pick" id="costs-month" style="width:auto">${[...c.months].reverse().map((m) => option(m.month, monthName(m.month, true), c.month)).join("")}</select></label>`;
  const head = `<header class="head"><div><h1>Cloud costs</h1><p>${about}</p></div><span class="note">${c.busy ? "Reading them now…" : c.updated ? `Updated ${whenInside(c.updated)}` : ""}</span><div class="buttons">${which}${months}</div></header>${cloudNotes(c.notes)}
    ${c.mixed ? '<p class="note">Your accounts are billed in different currencies, so each is shown on its own.</p>' : ""}`;
  if (!c.days.length) return `${head}<section class="box empty"><h2>No costs ${c.updated ? `for ${monthName(c.month)}` : "yet"}</h2>${c.updated ? "Nothing was charged, or the cloud is still adding it up." : "They're read when you connect an account, and then at 02:00 every day."}</section>`;
  const show = (n, whole) => money(n, c.currency, whole), before = c.months.at(-2), last = c.days.at(-1)[0], name = monthName(c.month);
  const against = c.heading !== null && before && before.month !== c.month ? c.heading - before.total : null;
  const stats = c.current
    ? `${stat(`${name} so far`, show(c.total), `1 to ${last} ${name}`)}${stat("Heading for", c.heading === null ? "–" : show(c.heading, true), against === null ? "Needs a few days of costs" : `about ${show(Math.abs(against), true)} ${against < 0 ? "less" : "more"} than ${monthName(before.month)}`)}${budgetBox(c)}`
    : `${stat(name, show(c.total), "the whole month")}${stat("Most in a day", show(Math.max(...c.days.map((d) => d[1]))), `${c.days.reduce((a, b) => (b[1] > a[1] ? b : a))[0]} ${name}`)}${stat("Average day", show(c.total / c.length), `over ${c.length} days`)}`;
  const top = Math.max(...c.services.map((s) => s[1]), 0.01), all = c.services.reduce((sum, s) => sum + s[1], 0) || 1;
  const services = c.services.map(([service, cost]) => `<tr><th scope="row" style="font-weight:500">${esc(service)}</th><td class="wide-only" style="width:38%"><i class="amount" style="width:${Math.max(0, cost / top * 100).toFixed(0)}%"></i></td>
      <td class="r nowrap"><b>${show(cost)}</b></td><td class="r muted">${(cost / all * 100).toFixed(0)}%</td></tr>`).join("");
  const arriving = c.current && c.finished < last ? `<span class="key"><i style="background:${TIER_COLOURS[2]}"></i>Still being added up</span>` : "";
  const table = `<details class="more"><summary>Show as a table</summary><div class="scroll"><table class="tight"><thead><tr><th scope="col">Day</th><th scope="col" class="r">Cost</th></tr></thead>
      <tbody>${c.days.map(([d, cost]) => `<tr><th scope="row">${d} ${name}</th><td class="r">${show(cost)}</td></tr>`).join("")}</tbody></table></div></details>`;
  return `${head}<div class="tiles three">${stats}</div>
    <section class="box pad"><div class="title" style="padding:0 0 10px"><h2>Cost for each day</h2>${arriving}</div><div class="graph days" id="days"></div>${table}</section>
    <div class="cols even"><section class="box" style="flex:3 1 440px"><h2>What it's spent on</h2><div class="scroll"><table><tbody>${services}</tbody></table></div></section>
      <section class="box pad" style="flex:2 1 300px;display:flex;flex-direction:column;gap:14px"><div class="title" style="padding:0"><h2>Month by month</h2>${c.current && c.heading !== null ? "<span>dashed is still to come</span>" : ""}</div>${monthBars(c)}</section></div>`;
}

/** The budget: how much is spent, where it's heading, and where the line is. */
function budgetBox(c) {
  const edit = can.admin && c.chosen !== "all" ? `<button type="button" class="text" data-budget="${esc(c.chosen)}" data-now="${c.budget ?? ""}">${c.budget ? "Change" : "Set one"}</button>` : "";
  if (!c.budget) return `<div class="tile"><span class="k">Monthly budget</span><strong>None</strong><span class="s">${c.chosen === "all" ? "Set one for each account to see them together." : `Get a warning before the month goes over. ${edit}`}</span></div>`;
  const most = Math.max(c.budget, c.heading || 0, c.total) * 1.08, over = c.total > c.budget, heading = !over && (c.heading || 0) > c.budget;
  const words = over ? pill("crit", `${money(c.total - c.budget, c.currency, true)} over`) : heading ? pill("warn", `Heading ${money(c.heading - c.budget, c.currency, true)} over`) : pill("ok", "Within budget");
  return `<div class="tile"><span class="k" style="justify-content:space-between"><span>Monthly budget ${money(c.budget, c.currency, true)}</span>${edit}</span>
    <span class="budget"><i class="ahead" style="width:${Math.min(100, (c.heading || 0) / most * 100).toFixed(1)}%"></i><i style="width:${(c.total / most * 100).toFixed(1)}%"></i><b style="left:${(c.budget / most * 100).toFixed(1)}%"></b></span>
    <span class="buttons">${words}</span></div>`;
}

/** The last six months side by side. */
function monthBars(c) {
  const ahead = (m) => (c.current && m.month === c.month && c.heading !== null ? Math.max(0, c.heading - m.total) : 0);
  const most = Math.max(...c.months.map((m) => m.total + ahead(m)), 0.01), high = (n) => Math.round(n / most * 90);
  return `<div class="months">${c.months.map((m) => `<div><b>${money(m.total, c.currency, true)}</b><span class="stack">${ahead(m) ? `<i class="ahead" style="height:${high(ahead(m))}px"></i>` : ""}<i style="height:${Math.max(2, high(m.total))}px"></i></span><span class="muted">${monthName(m.month, false, true)}</span></div>`).join("")}</div>`;
}

/** A bar for each day of the month. */
function drawDays() {
  const box = document.getElementById("days"), c = cloudCosts;
  if (!box || !c) return;
  const W = Math.max(270, box.clientWidth), H = 216, T = 10, B = 24, L = 46, step = (W - L) / c.length, most = Math.max(...c.days.map((d) => d[1]), 0.01);
  const unit = roundUp(most / 4), top = Math.ceil(most / unit) * unit, Y = (v) => T + (1 - v / top) * (H - T - B), left = (d) => L + (d - 1) * step;
  const lines = Array.from({ length: Math.round(top / unit) + 1 }, (_, i) => i * unit).map((v) => `<path d="M${L} ${Y(v)}H${W}" stroke="#e4e9ef"/><text x="${L - 8}" y="${Y(v) + 4}" text-anchor="end">${money(v, c.currency, unit >= 1).replace(/^US/, "")}</text>`).join("");
  const width = Math.max(3, Math.min(26, step - 3)), name = monthName(c.month, false, true);
  const bars = c.days.filter((d) => d[1] > 0).map(([d, cost]) => { const h = Y(0) - Y(cost), r = Math.min(4, h, width / 2), x = left(d) + (step - width) / 2;
    return `<path d="M${x} ${Y(0)}V${Y(cost) + r}q0 ${-r} ${r} ${-r}H${x + width - r}q${r} 0 ${r} ${r}V${Y(0)}z" fill="${c.current && d > c.finished ? TIER_COLOURS[2] : "#2458c6"}"/>`; }).join("");
  const marks = (W < 480 ? [1, 10, 20, 30] : [1, 8, 15, 22, 29]).filter((d) => d <= c.length).map((d) => `<text x="${left(d) + step / 2}" y="${H - 6}" text-anchor="middle">${W < 480 ? d : `${d} ${name}`}</text>`).join("");
  box.innerHTML = `<svg width="${W}" height="${H}" role="img" aria-label="Cost for each day of ${monthName(c.month)}, up to ${money(most, c.currency)} a day. The same figures are in the table below.">${lines}${bars}${marks}</svg><div class="tip" hidden></div>`;
  followPointer(box, (x) => {
    const day = Math.floor((x - L) / step) + 1, hit = c.days.find((d) => d[0] === day);
    return hit ? { x: left(day) + step / 2, y: Y(Math.max(0, hit[1])), html: `<b>${money(hit[1], c.currency)}</b> ${day} ${name}${c.current && day > c.finished ? ", so far" : ""}` } : null;
  });
}

// ------------------------------------------------------------------ Settings → Cloud
let clouds = null;       // the latest answer from /api/settings/cloud
let cloudForm = null;    // the connection being added or changed: {kind, id?...}, or null

SETTINGS.splice(1, 0, ["cloud", "Cloud", "Connect Azure and AWS to see how much is stored and what it costs. Box Beacon can only look: it can't change anything or open your files.", ["cloud"], () => loadClouds()]);

/** Fetch and draw the cloud connections. */
async function loadClouds(message = "") {
  try { clouds = await ask("GET", "/api/settings/cloud"); } catch (err) { notLoaded("cloud", err); return; }
  drawClouds(message);
}

/** The connections, and the form for a new one or the one being changed. */
function drawClouds(message = "") {
  const box = document.getElementById("settings-cloud");
  if (!box) return;
  const part = (on, name, ok, problem, note, good, waiting) => (!on ? "" : waiting ? `<p class="note line">${pill("unknown", `${name}: waiting`)} <span>${esc(problem)}${askedAgain(waiting)}</span></p>`
    : problem ? `<p class="wrong"><b>${name}:</b> ${esc(problem)}</p>`
    : `<p class="note line">${pill(ok ? "ok" : "unknown", ok ? name : `${name}: waiting`)} <span>${ok ? good : "Not read yet"}${note ? ` ${esc(note)}` : ""}</span></p>`);
  const card = (c) => { const s = c.status; return `<div class="cloud-card"><div class="line" style="justify-content:space-between"><h3>${esc(c.name)} <span class="muted" style="font-weight:400">${CLOUD_NAMES[c.kind]}</span></h3>
      <span class="buttons">${hasPart("cloud") ? `<button type="button" class="btn small" data-cloud-edit="${esc(c.id)}">Change</button>` : ""}<button type="button" class="btn small danger" data-cloud-remove="${esc(c.id)}">Remove</button></span></div>
      ${part(c.storage, "Storage", s.storage_ok, s.storage_problem, s.storage_note, `${plural(s.places, c.kind === "aws" ? "bucket" : "storage account")}, checked ${whenInside(s.storage_ok)}.`, s.storage_waiting)}
      ${part(c.costs, "Costs", s.costs_ok, s.costs_problem, s.costs_note, `Read ${whenInside(s.costs_ok)}${s.currency ? `, in ${esc(s.currency)}` : ""}.${c.budget ? ` Budget ${money(c.budget, s.currency, true)} a month.` : ""}`, s.costs_waiting)}</div>`; };
  const list = clouds.connections.map((c) => (cloudForm?.id === c.id ? cloudEditor(c) : card(c))).join("");
  const add = !hasPart("cloud") ? "" : cloudForm && !cloudForm.id ? cloudEditor(cloudForm) : `<div><h3 style="padding-bottom:10px">${clouds.connections.length ? "Connect another" : "Connect a cloud"}</h3><div class="choices">
      <button type="button" class="choice-card" data-cloud-add="azure"><b>Azure</b><span class="note">Blob Storage sizes and what your subscriptions cost</span></button>
      <button type="button" class="choice-card" data-cloud-add="aws"><b>AWS</b><span class="note">S3 bucket sizes and what your account costs</span></button></div></div>`;
  box.innerHTML = `${message}${lockedNote("cloud", "Cloud needs a licence. What's set up is kept, but nothing is read.")}${list}${add}`;
}

/** The form for one connection, with what to do in the cloud first. */
function cloudEditor(c) {
  const azure = c.kind === "azure", same = azure && !c.id && clouds.signin_app ? clouds.signin_app : null, fresh = !c.id;
  const text = (name, label, value, note = "", more = "") => `<label>${label}<input type="text" name="${name}" value="${esc(value ?? "")}" autocapitalize="off" autocomplete="off" spellcheck="false" ${more}>${note ? `<small>${note}</small>` : ""}</label>`;
  const steps = azure ? [
    "<b>In Entra, open App registrations and press New registration</b><span class=\"s\">Name it Box Beacon. If you already made one for signing in or for email, use that.</span>",
    "<b>Open Certificates &amp; secrets and add a client secret</b><span class=\"s\">Copy its Value straight away: it's only shown once.</span>",
    "<b>Open your subscription, then Access control (IAM), then Add role assignment</b><span class=\"s\">Give the app <b>Monitoring Reader</b> for storage sizes. Do it again with <b>Cost Management Reader</b> for costs. Under Select members, type the app's name: it isn't listed until you do. Repeat for each subscription you want here.</span>",
  ] : [
    "<b>In IAM, create a user called box-beacon</b><span class=\"s\">It doesn't need access to the AWS console.</span>",
    `<b>On that user, add an inline policy: choose JSON and paste this</b>${codeLine(JSON.stringify(clouds.aws_policy))}<span class="s">It only lets Box Beacon read names, sizes and costs.</span>`,
    "<b>Open Security credentials and create an access key</b><span class=\"s\">Copy both parts straight away: the secret is only shown once.</span>",
    "<b>For costs: signed in as the root user, open Account and switch on IAM user and role access to Billing information</b><span class=\"s\">Then open Cost Explorer once. The first figures take about a day.</span>",
  ];
  const keys = azure
    ? `<div class="pair">${text("tenant", "Tenant ID", c.tenant || same?.tenant, "", 'placeholder="1a2b3c4d-…"')}${text("client_id", "Application ID", c.client_id || same?.client_id, "", 'placeholder="5e6f7a8b-…"')}</div>
       ${secretBox("Client secret", "secret", c.secret_saved || Boolean(same), "Its Value, not its Secret ID")}`
    : `${text("access_key", "Access key ID", c.access_key, "", 'placeholder="AKIA…"')}${secretBox("Secret access key", "secret_key", c.secret_saved, "Paste the secret access key")}`;
  return `<form class="form cloud-card" data-form="cloud" autocomplete="off"><h3>${fresh ? `Connect ${CLOUD_NAMES[c.kind]}` : `Change ${esc(c.name)}`}</h3>
    <input type="hidden" name="kind" value="${c.kind}"><input type="hidden" name="id" value="${esc(c.id || "")}">
    <details class="more"${fresh ? " open" : ""}><summary>What to do in ${CLOUD_NAMES[c.kind]} first</summary><ol class="steps">${steps.map((s) => `<li><div>${s}</div></li>`).join("")}</ol></details>
    ${text("name", "Name", c.name, "Shown on the Cloud pages.", `maxlength="60" placeholder="${azure ? "Company Azure" : "Company AWS"}"`)}${keys}
    <fieldset><legend>What to read</legend><label class="toggle"><input type="checkbox" name="storage" ${fresh || c.storage ? "checked" : ""}> Storage sizes, checked every hour</label>
      <label class="toggle"><input type="checkbox" name="costs" ${(fresh && azure) || c.costs ? "checked" : ""}> Costs, once a day at 02:00</label>
      ${azure ? "" : '<p class="note">Amazon charges your account $0.01 each time costs are asked for: about 30 cents a month, and a few cents more the first time. Sizes are free to read for most accounts.</p>'}</fieldset>
    <label>Monthly budget<span class="unit"><input type="number" name="budget" min="1" step="any" value="${c.budget ?? ""}" placeholder="None"></span><small>In the currency you're billed in. You get a warning when the month is heading over it. Leave empty for none.</small></label>
    <div class="buttons"><button class="btn primary">Save and check</button><button type="button" class="btn" data-cloud-cancel>Cancel</button></div></form>`;
}

FORMS.cloud = async (form) => {
  const button = form.querySelector(".btn.primary"), value = (name) => form.elements[name]?.value ?? "";
  button.textContent = "Checking…";
  try {
    clouds = await ask("PUT", "/api/settings/cloud", { id: value("id") || undefined, kind: value("kind"), name: value("name"), tenant: value("tenant"), client_id: value("client_id"), secret: value("secret"),
      access_key: value("access_key"), secret_key: value("secret_key"), storage: form.elements.storage.checked, costs: form.elements.costs.checked, budget: value("budget") });
  } finally { button.textContent = "Save and check"; }
  const s = clouds.connections.find((c) => c.id === clouds.saved).status;
  cloudForm = null;
  // A big account can take minutes the first time. It carries on by itself.
  drawClouds(s.busy ? '<p class="good" role="status">Saved. There\'s a lot to read, so it\'s still at it. Look at <a href="#cloud/storage">Storage</a> in a few minutes.</p>'
    : (s.storage_problem && !s.storage_waiting) || (s.costs_problem && !s.costs_waiting) ? '<p class="wrong" role="alert">Saved, but something still needs doing: see below.</p>'
    : '<p class="good" role="status">Connected. See <a href="#cloud/storage">Storage</a> and <a href="#cloud/costs">Costs</a>.</p>');
  refresh();
};
FORMS.budget = async (form) => {
  cloudCosts = await ask("PUT", `/api/cloud/budget/${encodeURIComponent(form.elements.id.value)}`, { budget: form.elements.budget.value });
  say("Saved");
  render();
};

// ------------------------------------------------------------------ what the buttons do
document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const place = on("place");
  if (place) {
    cloudPlace = place.dataset.place;
    render();
    // On a phone the details are under the list, so go to them.
    if (window.innerWidth <= 760) document.querySelector(".place").scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  if (on("cloud-check")) {
    cloudStorage = { ...cloudStorage, busy: true };
    render();
    cloudStorage = (await tryTo("POST", "/api/cloud/check", null, "Checked")) || { ...cloudStorage, busy: false };
    render();
    return;
  }
  const budget = on("budget");
  if (budget) {
    openWindow("Monthly budget", `<form class="form" data-form="budget"><input type="hidden" name="id" value="${esc(budget.dataset.budget)}"><label>Budget<span class="unit"><input type="number" name="budget" min="1" step="any" value="${esc(budget.dataset.now)}" placeholder="None">${esc(cloudCosts.currency)}</span>
      <small>You get a warning when the month is heading over it. Leave empty for none.</small></label><div class="buttons"><button class="btn primary">Save</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
    return;
  }
  const add = on("cloud-add"), edit = on("cloud-edit"), remove = on("cloud-remove");
  if (add) { cloudForm = { kind: add.dataset.cloudAdd }; drawClouds(); document.querySelector('[data-form="cloud"]').scrollIntoView({ block: "nearest" }); }
  if (edit) { cloudForm = clouds.connections.find((c) => c.id === edit.dataset.cloudEdit); drawClouds(); }
  if (on("cloud-cancel")) { cloudForm = null; drawClouds(); }
  if (remove && confirm("Remove this connection? Its sizes, costs and keys are deleted from Box Beacon. Nothing changes in the cloud.")) {
    const answer = await tryTo("DELETE", `/api/settings/cloud/${encodeURIComponent(remove.dataset.cloudRemove)}`, null, "Removed");
    if (answer) { clouds = answer; drawClouds(); refresh(); }
  }
});
document.addEventListener("change", (ev) => {
  if (ev.target.id !== "costs-connection" && ev.target.id !== "costs-month") return;
  costsOf = ev.target.id === "costs-connection" ? { connection: ev.target.value, month: "" } : { connection: cloudCosts.chosen, month: ev.target.value };
  ev.target.blur();
  loadPage();
});
window.addEventListener("resize", () => { clearTimeout(window.cloudResizing); window.cloudResizing = setTimeout(() => { drawGrowth(); drawDays(); }, 150); });
