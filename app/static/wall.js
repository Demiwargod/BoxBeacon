/*
  Box Beacon wall screen - what makes the page work.

  What it does: asks Box Beacon for names and colours every few seconds and
  draws them: the circle and the network as a web, each with its last 24 hours
  under it, and a clock. Current issues run along the bottom, worst first, and
  recent changes after them. When nothing is wrong the bottom line stands
  still and says so. If Box Beacon can't be reached it keeps the last picture,
  faded, with a note saying so. If the wall screen is switched off or its
  address is replaced, it says how to get the new address. Nothing can be
  pressed.

  When it's been set to take turns with the building, the middle shows that for
  a minute, then each floor for a minute, and round again.

  A screen stays on for months, so only what has changed is drawn again, and
  what's running along the bottom carries on from where it was.
  What uses it: app/static/wall.html.
  What it needs: circle.js, pictures.js, front.js, web.js and plan.js, loaded
  first, and the "state" address next to the page (app/wall.py).
*/
"use strict";

const MOST_ISSUES = 12;   // along the bottom, worst first. The circle shows every one of them
const PACE = 4;           // how fast that runs: this many times the size of the page's writing, each second
const TURN_EVERY = 6000;  // milliseconds between steps, on a screen that's set to show less movement
const SLOT = 1800;        // seconds in each block of a 24-hour bar
const TURN = 60000;       // milliseconds each picture is shown for, when it takes turns with the building
const calm = matchMedia("(prefers-reduced-motion: reduce)"); // a screen that's set to show less movement

let last = null; // the last answer from Box Beacon, kept on screen if it goes quiet
let lastHeard = 0; // when that answer arrived (seconds since 1970)
let timer = null;
let wallVersion = null; // the version this page came from
let askedAgain = false; // whether the web was just asked for a second time, in its other shape
let wasTall = false; // the shape the web's space was when it was last on the screen
const drawn = {}; // what's in each part of the page now, so it's only drawn again when it's different

const part = (id) => document.getElementById(id);
/** Put something in a part of the page, if it isn't there already. */
function put(id, html) {
  if (drawn[id] === html) return;
  drawn[id] = html;
  part(id).innerHTML = html;
}

// ------------------------------------------------------------------ the bar along the top
/** The worst thing going on, as an icon and words. */
function drawOverall(view) {
  const problems = view.devices.filter(isProblem), worst = view.devices.length ? worstOf(view.devices) : "unknown";
  part("overall").className = `pill ${worst}${worst === "down" ? " flash" : ""}`;
  put("overall", mark(worst) + (!view.devices.length ? "Nothing to watch yet" : !problems.length ? "All good"
    : worst === "down" ? `${view.stages.down} down, ${problems.length} in all`
    : `${problems.length} need${problems.length === 1 ? "s" : ""} attention`));
}

/** The clock in the top corner. */
function tick() {
  part("clock").textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

// ------------------------------------------------------------------ the two halves
/** How many are down, critical and so on, beside the circle. */
const counts = (stages) => Object.entries(TILE_NAMES).map(([key, name]) =>
  `<div><i class="sq ${key}"></i><b>${howMany(stages, key)}</b><span>${name}</span></div>`).join("");

/** 24-hour bars, with the time under them. `now` is when they were made. */
function days(rows, now) {
  if (!rows.length) return `<p class="empty">Nothing to show yet.</p>`;
  const start = (Math.floor(now / SLOT) - 47) * SLOT, time = (slots) => new Date((start + slots * SLOT) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return lastDay(rows, `<div class="w-times">${[0, 12, 24, 36].map((slots) => `<span>${time(slots)}</span>`).join("")}<span>now</span></div>`);
}

/** Whether the web's space is higher than it's wide, so it's laid out to suit. Until there's something on the page, that's a guess. */
function isTall() {
  if (!part("wall").hidden) wasTall = last ? part("web").clientHeight > part("web").clientWidth * .95 : window.innerWidth <= 500; // while a floor is shown it has no size
  return wasTall;
}

/** Redraw everything from the last answer. */
function draw() {
  if (!last) return;
  document.title = `${last.title} wall screen`;
  part("title").textContent = last.title;
  part("updated").textContent = `Updated ${clock(lastHeard)} · v${last.version} · Produced by Demi War Gods Software`;
  drawOverall(last);
  part("circle-title").textContent = last.devices.length > 1 ? `All ${last.devices.length} devices` : last.devices.length ? "1 device" : "No devices yet";
  put("counts", counts(last.stages));
  put("circle", drawCircle(last.devices, { idOf: (d) => d.key }));
  put("web", last.web ? wallWeb(last.web) : `<p class="empty">The web draws itself once Box Beacon is watching something on your network.</p>`);
  put("key", last.web ? webKey(last.web) : "");
  put("day", days(last.areas, last.generated));
  put("network", days(last.network, last.generated));
  drawTicker(last);
  turn(); // last, because the line along the bottom takes some of its space
}

// ------------------------------------------------------------------ taking turns with the building
/** Show the picture whose turn it is: the usual one, or a floor. It goes by the clock, so every screen turns at the same moment. */
function turn() {
  const floors = last?.building || [], now = Math.floor(Date.now() / TURN) % (floors.length + 1), floor = floors[now - 1];
  part("wall").hidden = Boolean(floor);
  part("floor").hidden = !floor;
  if (floor) drawFloor(floor);
}
/** One floor, as big as there's space for. */
function drawFloor(floor) {
  const count = [plural(floor.count, "thing"), floor.on ? `${floor.on} on` : "", floor.attention ? `${floor.attention} need${floor.attention === 1 ? "s" : ""} attention` : ""];
  const square = part("plan").clientWidth / spaceOf(floor)[2], small = square / parseFloat(getComputedStyle(document.documentElement).fontSize) < LEAST_SQUARE; // on a very small screen
  part("floor-title").textContent = floor.name;
  part("floor-about").textContent = count.filter(Boolean).join(", ");
  put("floor-key", planKey(small));
  put("plan", drawPlan(floor, { thingOf: (spot) => (spot.name ? spot : null), inside: (room) => floor.spots.filter((spot) => spot.name && spot.room === room.id), missing: (room) => room.more, small, square }));
  settlePlan(part("floor"), true);
}
/** Turn at the end of every minute. */
function keepTurning() {
  if (!part("wall")) return; // it's been switched off
  turn();
  setTimeout(keepTurning, TURN - (Date.now() % TURN) + 20);
}

// ------------------------------------------------------------------ along the bottom
let running = "";      // which issues are along the bottom now
let changesShown = ""; // and which recent changes
let turning = null;    // steps the line on, when it isn't to move by itself

/** One current issue: how bad, what, and for how long. The time is filled in by keepTime(). */
const issue = (d) => `<div class="w-item">${pill(d.stage)}<strong>${esc(d.name)}</strong><span>${esc(oneOf(d.type_label))}${d.since ? `, <time data-since="${d.since}"></time>` : ""}${d.muted ? ", muted" : ""}</span></div>`;
/** One recent change, e.g. "16:40 Office printer is OK again". */
const change = (c) => `<div class="w-item w-was"><time>${clock(c.ts)}</time><i class="sq ${esc(c.stage)}"></i><span><b>${esc(c.name)}</b> ${changeWords(c.stage)}</span></div>`;

/** Write how long each issue has lasted, without disturbing the line it's in. */
function keepTime() {
  for (const time of part("run").querySelectorAll("time[data-since]")) {
    const words = lasted(Number(time.dataset.since));
    if (time.textContent !== words) time.textContent = words;
  }
}

/** Current issues, then recent changes. New issues are shown at once; anything else waits until the line comes round again. */
function drawTicker(view) {
  const issues = view.devices.filter(isProblem).sort(byWorst), ticker = part("ticker"), first = ticker.hidden;
  const now = JSON.stringify(issues.map((d) => [d.key, d.name, d.stage, d.muted])), changes = JSON.stringify(view.changes);
  ticker.hidden = false;
  ticker.classList.toggle("fine", !issues.length && view.devices.length > 0);
  put("number", `<b>${issues.length}</b><span>current<br>issue${issues.length === 1 ? "" : "s"}</span>`);
  if (first || now !== running || (changes !== changesShown && !part("run").classList.contains("rolls"))) fill(issues, view.changes);
  running = now;
  keepTime();
}

/** Put the line together, and set it going if it's wider than the screen. */
function fill(issues, changes) {
  const run = part("run"), feed = run.parentElement, more = issues.length - MOST_ISSUES;
  clearInterval(turning);
  changesShown = JSON.stringify(changes);
  run.className = "w-run";
  run.innerHTML = (issues.length ? issues.slice(0, MOST_ISSUES).map(issue).join("") + (more > 0 ? `<div class="w-item"><strong>and ${more} more</strong></div>` : "")
    : last.devices.length ? `<div class="w-item">${pill("ok")}<strong>Everything is fine</strong></div>` : `<div class="w-item"><strong>Nothing is being watched yet</strong></div>`)
    + (changes.length ? `<div class="w-item w-name">Recent changes</div>${changes.map(change).join("")}` : "");
  keepTime();
  if (!issues.length || run.scrollWidth <= feed.clientWidth) { run.classList.add("stays"); return; }
  if (calm.matches) { turning = setInterval(() => run.append(run.firstElementChild), TURN_EVERY); return; }
  // A second copy follows the first, so the end runs into the beginning without a gap.
  const wide = run.scrollWidth;
  for (const item of [...run.children]) { const copy = item.cloneNode(true); copy.setAttribute("aria-hidden", "true"); run.append(copy); }
  run.style.animationDuration = `${(wide / (PACE * parseFloat(getComputedStyle(document.documentElement).fontSize))).toFixed(1)}s`;
  run.classList.add("rolls");
}

/** The line has come round to its beginning: the moment to bring in changes that were waiting. */
function cameRound() {
  if (last && JSON.stringify(last.changes) !== changesShown) fill(last.devices.filter(isProblem).sort(byWorst), last.changes);
}

/** The screen changed size or the typeface arrived, so what fits has changed too. */
function measureAgain() {
  if (last && part("run")) fill(last.devices.filter(isProblem).sort(byWorst), last.changes);
}

// ------------------------------------------------------------------ keeping it up to date
/** Shown instead of everything when the address no longer works. */
function gone() {
  clearTimeout(timer);
  clearInterval(turning);
  for (const id of ["wall", "floor", "ticker", "banner"]) part(id).remove();
  part("overall").className = "pill unknown";
  part("overall").innerHTML = `${mark("unknown")}Not connected`;
  part("updated").textContent = "Produced by Demi War Gods Software";
  const note = document.createElement("main");
  note.className = "w-gone";
  note.innerHTML = `<div><h2>This wall screen has been switched off</h2>
    <p>Either the wall screen was switched off in Box Beacon, or its address was changed so older screens stop working.</p>
    <p>To show it here again, open <strong>Settings → Wall screen</strong> on the Box Beacon dashboard and open the address it shows on this screen.</p></div>`;
  document.body.append(note);
}

/** Ask Box Beacon for the latest, redraw, and ask again in a few seconds. A screen nobody can see waits until it's looked at. */
async function refresh() {
  clearTimeout(timer);
  if ((document.hidden && last) || !part("wall")) return;
  const banner = part("banner"), tall = isTall();
  let wrongShape = false;
  try {
    const answer = await fetch(tall ? "state?tall=1" : "state", { cache: "no-store", signal: soon() });
    if (answer.status === 404) { gone(); return; }
    if (!answer.ok) throw new Error(`answer ${answer.status}`);
    last = await answer.json();
    // After an update, load the page again so the new version's look appears. Nobody is there to do it.
    wallVersion ??= last.version;
    if (last.version !== wallVersion) { location.reload(); return; }
    lastHeard = Date.now() / 1000;
    banner.hidden = true;
    document.body.classList.remove("stale");
    draw();
    wrongShape = isTall() !== tall && !askedAgain;
    askedAgain = wrongShape;
  } catch (problem) {
    // Keep the last picture, faded, and say how old it is.
    banner.hidden = false;
    banner.textContent = last
      ? `Can't reach Box Beacon. This is what it showed at ${clock(lastHeard)}. Check the Box Beacon machine is switched on and this screen is on your local network.`
      : "Can't reach Box Beacon. Check the Box Beacon machine is switched on and this screen is on your local network.";
    document.body.classList.add("stale");
    turn(); // the note takes some space too
  }
  // Once everything is on the page, the web's space may turn out to be the other shape: ask for that one, but only once.
  timer = setTimeout(refresh, wrongShape ? 0 : (last?.refresh_seconds || 15) * 1000);
}

tick();
setInterval(tick, 5000);
setInterval(() => document.body.classList.toggle("blink", !calm.matches && !document.body.classList.contains("blink")), 500);
part("run").addEventListener("animationiteration", (ev) => { if (ev.target === part("run")) cameRound(); });
let resizing = null;
window.addEventListener("resize", () => { clearTimeout(resizing); resizing = setTimeout(() => { measureAgain(); if (part("web")) { turn(); refresh(); } }, 200); });
document.fonts.addEventListener("loadingdone", measureAgain);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
refresh();
keepTurning();
