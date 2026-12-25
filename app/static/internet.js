/*
  Box Beacon dashboard - the Internet page: every dropout, how fast it is, and
  a page to print for the provider.

  What it does: says whether the internet is there now, shows the last week,
  month, quarter or year day by day, lists every dropout with whether your own
  router was fine, and draws the speed tests against what was promised. An
  admin chooses how often to test. Print or save as PDF makes a page of it
  that can be sent to the provider.
  What uses it: app/static/app.js, for the device whose id ends ":internet".
  What it needs: app.js (windows, FORMS, ask, PAGES.device), and the server's
  /api/internet.
*/
"use strict";

let line = null;      // the latest answer from /api/internet
let lineDays = 30;    // how far back the page looks
const LINE_SPANS = { 7: "7 days", 30: "30 days", 90: "90 days", 365: "A year" };
/** A length of time in the fewest words that say enough: "45 s", "12 min", "3 h 12 min". */
const howLong = (s) => (s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`);
/** A speed: whole numbers from 10 up. */
const speed = (n) => (n == null ? "–" : !n ? "0" : n < 10 ? n.toFixed(1) : Math.round(n).toLocaleString());

async function loadLine() {
  if (!hasPart("history")) lineDays = state.licence.free_days;
  line = await ask("GET", `/api/internet?days=${lineDays}`);
}

/** The whole page, above the readings and checks every device has. */
function internetPage(d) {
  const top = PAGES.device.top(d, "connection", ` ${sheetButton("internet")}${hasPart("history") ? PRINT : ""}${can.change ? `<button type="button" class="btn primary" data-speed-now ${line?.testing || !line?.up ? "disabled" : ""}>${line?.testing ? "Testing…" : "Test the speed now"}</button>` : ""}`);
  if (!line) return `${top}<p class="empty">Loading…</p>`;
  const last = line.tests.find((t) => t.down != null), t = line.totals, provider = line.provider || line.provider_found;
  const figures = [[line.up ? "Up for" : "Down for", line.since ? lasted(line.since) : "–"], ["Response", line.response == null ? "–" : `${Math.round(line.response)} ms`],
    ["Down / up, Mb/s", last ? `${speed(last.down)} / ${speed(last.up)}` : "Not tested"], [`Up, last ${LINE_SPANS[lineDays].toLowerCase()}`, t.up_percent == null ? "–" : `${+t.up_percent.toFixed(2)}%`]];
  const from = line.days[0]?.day;
  return `${top}<p class="print-only">The internet connection from ${longDate(from)} to ${longDate(Date.now() / 1000)}${provider ? `, provided by ${esc(provider)}` : ""}. Checked every 30 seconds by Box Beacon.</p>
    <section class="box switch-box"><div class="switch-head" style="padding-bottom:16px"><div class="name"><h2>${esc(provider || "Internet connection")}</h2>${pill(d.stage)}<span class="s">${line.testing ? esc(line.testing) : line.up ? "" : "Nothing outside answers"}</span></div>
      <div class="switch-figs">${figures.map(([k, v]) => `<div><span class="s">${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}</div></div></section>
    ${dayByDay(t)}
    <div class="cols even">${speedBox(t)}${dropoutBox()}</div>
    <div class="no-print rest">${PAGES.device.properties(d)}</div>`;
}
const longDate = (ts) => new Date(ts * 1000).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" });

/** One block for each day, coloured by how long it was down, with the totals beside it. */
function dayByDay(t) {
  const kind = (d) => (!d.watched ? "none" : !d.seconds ? "ok" : d.seconds < 600 ? "warn" : "crit");
  const blocks = line.days.map((d) => `<i class="${kind(d)}" title="${esc(new Date(d.day * 1000).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }))}: ${!d.watched ? "not watched yet" : d.seconds ? `down for ${howLong(d.seconds)}` : "no dropouts"}"></i>`).join("");
  const spans = Object.entries(LINE_SPANS).map(([n, label]) => `<button type="button" class="btn small" data-line-days="${n}" aria-pressed="${lineDays === Number(n)}"${tooFarBack(Number(n))}>${label}</button>`).join("");
  const said = !t.count ? "No dropouts" : `${plural(t.count, "dropout")}, ${howLong(t.seconds)} in all. The longest was ${howLong(t.longest)}`;
  const young = line.watched_since && line.watched_since > line.days[0].day + 86400 ? ` It's been watched since ${when(line.watched_since)}.` : "";
  return `<section class="box pad line-days"><div class="line-head"><div><h2>${said}</h2><p class="note">One block a day, coloured by how long it was down.${young}</p></div><div class="buttons" role="group" aria-label="How far back">${spans}</div></div>
    <div class="day-blocks${lineDays > 90 ? " fine" : ""}" role="img" aria-label="${esc(said)}">${blocks}</div>
    <div class="day-ends"><span>${when(line.days[0].day)}</span><span class="day-key"><i class="ok"></i>None <i class="warn"></i>Under 10 min <i class="crit"></i>Longer</span><span>Today</span></div></section>`;
}

/** The speed tests as a graph, with what the provider promised, or how to switch them on. */
function speedBox(t) {
  const tests = line.tests.filter((x) => x.down != null).reverse(), wrong = line.tests[0]?.problem;
  const change = can.admin ? `<button type="button" class="text" data-line-settings>${line.tests_a_day ? `Tested ${line.tests_a_day === 1 ? "once" : `${line.tests_a_day} times`} a day` : "Test it regularly"}</button>` : "";
  const share = (got, promised) => (got && promised ? `, ${Math.round(got / promised * 100)}% of what was promised` : "");
  const words = !t.tests ? "" : `<p class="speed-words">Usually <b>${speed(t.down)} Mb/s</b> down${share(t.down, line.promised_down)}, and <b>${speed(t.up)}</b> up${share(t.up, line.promised_up)}.${t.evening && t.rest && t.evening < t.rest * 0.75
    ? ` <b>Evenings are slower:</b> ${speed(t.evening)} Mb/s from 18:00 to 23:00, against ${speed(t.rest)} the rest of the day.` : ""}</p>`;
  const empty = `<div class="empty-side"><p>${line.tests_a_day ? "The first test hasn't run yet." : "Speed isn't being tested."}</p><p class="note">Each test takes about 16 seconds, and uses up to 300 MB on a fast line.</p>${can.admin && !line.tests_a_day ? `<button type="button" class="btn" data-speed-often="4">Test it 4 times a day</button>` : ""}</div>`;
  return `<section class="box line-speed" style="flex:3 1 460px"><div class="title"><h2>Speed</h2>${change}</div>${wrong ? `<p class="hint amber">The last test didn't work: ${esc(wrong)}</p>` : ""}${tests.length ? `${words}${speedGraph(tests)}` : empty}</section>`;
}
/** Download and upload over time. Each dot is a test. The dashed line is what was promised. */
function speedGraph(tests) {
  const W = 640, H = 230, L = 46, R = 74, T = 14, B = 26, start = line.days[0].day, end = Date.now() / 1000;
  const top = nice(Math.max(...tests.flatMap((t) => [t.down, t.up]), line.promised_down || 0, line.promised_up || 0));
  const x = (ts) => L + (ts - start) / (end - start) * (W - L - R), y = (v) => T + (1 - v / top) * (H - T - B);
  const grid = [0, 0.5, 1].map((f) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(top * f)}" y2="${y(top * f)}"/><text class="tick" x="${L - 8}" y="${y(top * f) + 4}" text-anchor="end">${speed(top * f)}</text>`).join("");
  const one = (key, name, promised) => {
    const points = tests.map((t) => [x(t.ts), y(t[key]), t]), dots = points.length > 80 ? points.filter((_, i) => i % Math.ceil(points.length / 80) === 0) : points;
    return `${promised ? `<line class="promised ${key}" x1="${L}" x2="${W - R}" y1="${y(promised)}" y2="${y(promised)}"/>` : ""}<polyline class="${key}" points="${points.map(([a, b]) => `${a.toFixed(1)},${b.toFixed(1)}`).join(" ")}"/>
      ${dots.map(([a, b, t]) => `<circle class="${key}" cx="${a.toFixed(1)}" cy="${b.toFixed(1)}" r="3.5"><title>${when(t.ts)}: ${speed(t[key])} Mb/s ${name.toLowerCase()}</title></circle>`).join("")}`;
  };
  // The two names sit at the ends of their lines, kept apart when the lines are close.
  const ends = [["down", "Down"], ["up", "Up"]].map(([key, name]) => [key, name, y(tests.at(-1)[key]) + 4]).sort((a, b) => a[2] - b[2]);
  if (ends[1][2] - ends[0][2] < 16) ends[1][2] = ends[0][2] + 16;
  const names = ends.map(([key, name, at]) => `<text class="end ${key}" x="${W - R + 10}" y="${at}">${name}</text>`).join("");
  return `<svg class="speed-graph" viewBox="0 0 ${W} ${H}" role="img" aria-label="Speed tests, in Mb/s">${grid}<text class="tick" x="${L}" y="${H - 6}">${when(start)}</text><text class="tick" x="${W - R}" y="${H - 6}" text-anchor="end">Today</text>
    ${one("up", "Up", line.promised_up)}${one("down", "Down", line.promised_down)}${names}</svg>${line.promised_down || line.promised_up ? '<p class="note graph-key"><i class="dash"></i>What the provider promised</p>' : ""}`;
}
/** A round number at or above this one, for the top of a graph. */
function nice(n) {
  const size = 10 ** Math.floor(Math.log10(Math.max(n, 1)));
  return [1, 1.2, 1.5, 2, 3, 4, 5, 6, 8, 10].map((m) => m * size).find((m) => m >= n) || n;
}

/** Every dropout, and whether your own router was there. */
function dropoutBox() {
  const said = { fine: "It was fine", gone: "It was off too", "": "Not known" };
  const rows = line.dropouts.map((d) => `<tr><th scope="row" class="nowrap">${new Date(d.start * 1000).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })}<span class="s">${new Date(d.start * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}${d.end ? ` to ${new Date(d.end * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : ", and still down"}</span></th>
    <td class="nowrap">${howLong(d.seconds)}</td><td>${said[d.router] ?? ""}</td></tr>`).join("");
  return `<section class="box line-gone" style="flex:2 1 320px"><div class="title"><h2>Dropouts</h2><span>${line.dropouts.length || ""}</span></div>${rows ? `<div class="tall-list"><table><thead><tr><th scope="col">When</th><th scope="col">How long</th><th scope="col">Your router</th></tr></thead><tbody>${rows}</tbody></table></div>
      <p class="note pad">If your router was fine, it was the line or the provider.</p>` : `<div class="empty-side"><p>None in the last ${LINE_SPANS[lineDays].toLowerCase()}.</p></div>`}</section>`;
}

/** The window for how often to test and what the provider promised. */
function lineWindow() {
  const often = { 0: "Never", 1: "Once a day, at 20:00", 2: "Twice a day", 4: "4 times a day", 8: "8 times a day" };
  openWindow("Internet record", `<form class="form" data-form="line"><label>Provider<input type="text" name="provider" maxlength="60" value="${esc(line.provider || line.provider_found)}" placeholder="Your internet company"></label>
    <div class="pair"><label>Promised down<span class="unit"><input type="number" name="promised_down" min="0.1" step="any" value="${line.promised_down ?? ""}">Mb/s</span></label><label>Promised up<span class="unit"><input type="number" name="promised_up" min="0.1" step="any" value="${line.promised_up ?? ""}">Mb/s</span></label></div>
    <label>Test the speed<select name="tests_a_day">${Object.entries(often).map(([n, words]) => `<option value="${n}" ${line.tests_a_day === Number(n) ? "selected" : ""}>${words}</option>`).join("")}</select><small>Each test takes about 16 seconds and uses up to 300 MB on a fast line. It uses Cloudflare's speed test, which sees your internet address.</small></label>
    <label class="toggle"><input type="checkbox" name="on" ${line.on ? "checked" : ""}> Watch the internet connection</label>
    <p class="note">Every 30 seconds Box Beacon opens and closes a connection to Cloudflare, Google or Quad9. Nothing is sent.</p>
    <div class="buttons"><button class="btn primary">Save</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
}
FORMS.line = async (form) => {
  const off = !form.on.checked;
  line = await ask("PUT", "/api/internet", { provider: form.provider.value, promised_down: form.promised_down.value, promised_up: form.promised_up.value, tests_a_day: form.tests_a_day.value, on: form.on.checked });
  closeWindow();
  await refresh();
  if (off) { say("The internet isn't being watched any more. Switch it back on in Settings, Connections."); location.hash = "settings/connections"; } else render();
};

/** While a test runs, look every second, so the page says what it's doing. */
async function watchTest() {
  while (line?.testing) {
    await new Promise((done) => setTimeout(done, 1000));
    try { await loadLine(); } catch { return; }
    if (location.hash.endsWith("internet")) render(true);
  }
}

document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const days = on("line-days"), often = on("speed-often");
  if (days) { lineDays = Number(days.dataset.lineDays); await loadLine(); render(); return; }
  if (on("line-settings")) { lineWindow(); return; }
  if (often) { const answer = await tryTo("PUT", "/api/internet", { tests_a_day: Number(often.dataset.speedOften) }, "It'll be tested 4 times a day."); if (answer) { await loadLine(); render(); } return; }
  if (on("speed-now")) { const answer = await tryTo("POST", "/api/internet/test"); if (answer) { line.testing = answer.testing || "Starting…"; render(); watchTest(); } return; }
  if (on("print")) window.print();
});

/** The part of Settings, Connections about the internet. It's also the way back once it's been switched off. */
async function loadLinePart() {
  const box = document.getElementById("settings-line");
  try { await loadLine(); } catch (err) { notLoaded("line", err); return; }
  if (box) box.innerHTML = `<h3>Internet connection ${line.on ? pill("ok", "Watched") : pill("off", "Off")}</h3>
    <p class="note">Keeps a record of every dropout, and tests the speed as often as you like. There's nothing to set up. ${line.on && line.up !== null ? 'It has <a href="#internet/connection">a page of its own</a>, which can be printed for your provider.' : ""}</p>
    <div class="buttons"><button type="button" class="btn" data-line-settings>Change</button></div>`;
}
