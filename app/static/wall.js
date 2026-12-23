/*
  Box Beacon wall screen - what makes the page work.

  What it does: asks Box Beacon for names and colours every few seconds and
  redraws the bubble circle, what needs attention and the last 24 hours, plus
  a clock. If Box Beacon can't be reached it keeps the last picture, faded,
  with a note saying so. If the wall screen is switched off or its address is
  replaced, it says how to get the new address. Nothing can be pressed.
  What uses it: app/static/wall.html.
  What it needs: circle.js loaded first, and the "state" address next to the
  page (app/wall.py).
*/
"use strict";

let last = null; // the last answer from Box Beacon, kept on screen if it goes quiet
let lastHeard = 0; // when that answer arrived (seconds since 1970)
let timer = null;
let wallVersion = null; // the version this page came from

const isProblem = (d) => RANK[d.stage] >= RANK.warn;
const worstOf = (devices) => devices.reduce((w, d) => (RANK[d.stage] > RANK[w] ? d.stage : w), "ok");
const pill = (stage, text) =>
  `<span class="pill ${esc(stage)}${stage === "down" ? " flash" : ""}">${ICON[stage] || "?"} ${esc(text ?? WORD[stage])}</span>`;
const dot = (stage) => `<span class="dot ${esc(stage)}${stage === "down" ? " flash" : ""}" aria-hidden="true">${ICON[stage] || "?"}</span>`;

/** The top bar: the worst thing going on, as an icon and words. */
function drawOverall(view) {
  const problems = view.devices.filter(isProblem);
  const worst = worstOf(view.devices);
  const overall = document.getElementById("overall");
  overall.className = `pill ${worst}${worst === "down" ? " flash" : ""}`;
  overall.textContent = !problems.length ? "✓ All good"
    : worst === "down" ? `↓ ${view.stages.down} down · ${problems.length} in all`
    : `${ICON[worst]} ${problems.length} need${problems.length === 1 ? "s" : ""} attention`;
}

/** What needs attention: down first, then the longest-waiting. Names, types and how long only. */
function drawProblems(view) {
  const problems = view.devices.filter(isProblem)
    .sort((a, b) => RANK[b.stage] - RANK[a.stage] || (a.since || 0) - (b.since || 0));
  document.getElementById("count").innerHTML = problems.length ? pill(worstOf(problems), String(problems.length)) : "";
  const list = document.getElementById("problems");
  if (!problems.length) {
    list.innerHTML = `<li class="all-good">${dot("ok")} Everything is OK</li>`;
    return;
  }
  const line = (d) => `<li>${dot(d.stage)}
      <span><span class="name">${esc(d.name)}</span><br><span class="kind">${esc(d.type_label)} · ${WORD[d.stage]}</span></span>
      <span class="when">${d.since ? lasted(d.since) : ""}</span></li>`;
  // Draw them all, then take lines off the end until the box needs no scrolling,
  // leaving room for a line saying how many more there are.
  const box = list.parentElement;
  let shown = problems.length;
  list.innerHTML = problems.map(line).join("");
  while (shown > 1 && box.scrollHeight > box.clientHeight) {
    shown -= 1;
    list.innerHTML = problems.slice(0, shown).map(line).join("") + `<li class="more">and ${problems.length - shown} more</li>`;
  }
}

/** One bar per area: a block for each half hour of the last day, coloured by the worst thing in it. */
function drawAreas(view) {
  const names = Object.keys(RANK);
  document.getElementById("areas").innerHTML = view.areas.map((a) => {
    const now = worstOf(view.devices.filter((d) => d.area === a.key));
    const slots = a.history.map((rank) => `<i class="${rank === null ? "" : names[rank]}"></i>`).join("");
    return `<div class="area-row"><b>${esc(a.label)}</b>
      <span class="slots" role="img" aria-label="${esc(a.label)}, last 24 hours">${slots}</span>
      <span class="area-now">${pill(now)}<small>${a.uptime === null ? "No data yet" : `${a.uptime}% OK`}</small></span></div>`;
  }).join("");
}

/** Redraw everything from the last answer. */
function draw() {
  if (!last) return;
  document.title = `${last.title} wall screen`;
  document.getElementById("title").textContent = last.title;
  drawOverall(last);
  document.getElementById("circle").innerHTML = drawCircle(last.devices, { idOf: (d) => d.key });
  drawAreas(last); // first: its height decides how much room the problem list has
  drawProblems(last);
  document.getElementById("updated").textContent = `Updated ${clock(lastHeard)} · Box Beacon v${last.version} · Produced by Demi War Gods Software`;
}

/** Shown instead of everything when the address no longer works. */
function gone() {
  clearTimeout(timer);
  document.getElementById("wall").remove();
  document.getElementById("banner").hidden = true;
  const overall = document.getElementById("overall");
  overall.className = "pill unknown";
  overall.textContent = "? Not connected";
  const note = document.createElement("section");
  note.className = "w-gone";
  note.innerHTML = `<div><h2>This wall screen has been switched off</h2>
    <p>Either the wall screen was switched off in Box Beacon, or its address was changed so older screens stop working.</p>
    <p>To show it here again, open <strong>Settings → Wall screen</strong> on the Box Beacon dashboard and open the address it shows on this screen.</p></div>`;
  document.body.insertBefore(note, document.querySelector(".w-foot"));
}

/** Ask Box Beacon for the latest, redraw, and ask again in a few seconds. A screen nobody can see waits until it's looked at. */
async function refresh() {
  clearTimeout(timer);
  if (document.hidden && last) return;
  const banner = document.getElementById("banner");
  try {
    const answer = await fetch("state", { cache: "no-store" });
    if (answer.status === 404) { gone(); return; }
    if (!answer.ok) throw new Error(`answer ${answer.status}`);
    last = await answer.json();
    // After an update, load the page again so the new version's look appears. Nobody is there to do it.
    wallVersion ??= last.version;
    if (last.version !== wallVersion) { location.reload(); return; }
    lastHeard = Date.now() / 1000;
    banner.hidden = true;
    document.getElementById("wall").classList.remove("stale");
    draw();
  } catch (problem) {
    // Keep the last picture, faded, and say how old it is.
    banner.hidden = false;
    banner.textContent = last
      ? `Can't reach Box Beacon. This is what it showed at ${clock(lastHeard)}. Check the Box Beacon machine is switched on and this screen is on your local network.`
      : "Can't reach Box Beacon. Check the Box Beacon machine is switched on and this screen is on your local network.";
    document.getElementById("wall").classList.add("stale");
  }
  timer = setTimeout(refresh, (last?.refresh_seconds || 15) * 1000);
}

/** The clock in the top corner. */
function tick() {
  document.getElementById("clock").textContent =
    new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

tick();
setInterval(tick, 5000);
// A screen turned round or resized fits a different number of lines.
let resizing = null;
window.addEventListener("resize", () => { clearTimeout(resizing); resizing = setTimeout(draw, 200); });
// So does the typeface: its lines are taller than those drawn while it was still on its way.
document.fonts.addEventListener("loadingdone", draw);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
refresh();
