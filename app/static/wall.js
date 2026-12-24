/*
  Box Beacon wall screen - what makes the page work.

  What it does: asks Box Beacon for names and colours every few seconds and
  draws the front page with them, the same one as the dashboard's (front.js),
  plus a clock. If there's more than fits, what needs attention comes first:
  recent changes make way for it, and it says how many more there are. If Box
  Beacon can't be reached it keeps the last picture, faded, with a note saying
  so. If the wall screen is switched off or its address is replaced, it says
  how to get the new address. Nothing can be pressed.
  What uses it: app/static/wall.html.
  What it needs: circle.js and front.js, loaded first, and the "state" address
  next to the page (app/wall.py).
*/
"use strict";

const FEWEST_CHANGES = 3; // recent changes are left out when there isn't room for this many

let last = null; // the last answer from Box Beacon, kept on screen if it goes quiet
let lastHeard = 0; // when that answer arrived (seconds since 1970)
let timer = null;
let wallVersion = null; // the version this page came from

/** The top bar: the worst thing going on, as an icon and words. */
function drawOverall(view) {
  const problems = view.devices.filter(isProblem), worst = worstOf(view.devices), overall = document.getElementById("overall");
  overall.className = `pill ${worst}${worst === "down" ? " flash" : ""}`;
  overall.innerHTML = mark(worst) + (!problems.length ? "All good"
    : worst === "down" ? `${view.stages.down} down, ${problems.length} in all`
    : `${problems.length} need${problems.length === 1 ? "s" : ""} attention`);
}

/** What needs attention, for the box beside the circle: the first `most` of them, and how many more there are. */
function needs(view, most) {
  const problems = view.devices.filter(isProblem).sort(byWorst), more = problems.length - most;
  return { title: "Needs attention", side: problems.length ? `<span>${problems.length} of ${view.devices.length}</span>` : "",
    list: problems.length ? deviceList(problems.slice(0, most)) + (more > 0 ? `<p class="more">and ${more} more</p>` : "") : `<p class="empty">Everything is fine. Nothing needs attention.</p>` };
}

/**
 * Take things away until nothing needs scrolling: first recent changes, when there isn't room for a few of
 * them, then problems from the end of the list. `put(most)` draws the page again with that many problems.
 */
function fitIn(problems, put) {
  if (getComputedStyle(document.body).overflowY !== "hidden") return; // a tall, narrow screen is scrolled instead
  const find = (name) => document.querySelector(name), line = find(".changes li")?.offsetHeight || 0;
  if (find(".changes-box").offsetHeight >= find("#changes-title").offsetHeight + FEWEST_CHANGES * line * 1.3) return;
  /** Whether it's still too tall for the space beside the circle, without recent changes. */
  const tooTall = () => {
    find(".changes-box").hidden = true;
    return find(".info").scrollHeight > find(".info").clientHeight + 1;
  };
  for (let most = problems; tooTall() && most > 1;) put(most -= 1);
  find(".needs").classList.add("fills");
}

/** Redraw everything from the last answer. */
function draw() {
  if (!last) return;
  document.title = `${last.title} wall screen`;
  document.getElementById("title").textContent = last.title;
  drawOverall(last);
  const circle = drawCircle(last.devices, { idOf: (d) => d.key }), problems = last.devices.filter(isProblem).length;
  const put = (most) => { document.getElementById("wall").innerHTML = frontPage(last, { circle, needs: needs(last, most) }); };
  put(problems);
  fitIn(problems, put);
  document.getElementById("updated").textContent = `Updated ${clock(lastHeard)} · Box Beacon v${last.version} · Produced by Demi War Gods Software`;
}

/** Shown instead of everything when the address no longer works. */
function gone() {
  clearTimeout(timer);
  document.getElementById("wall").remove();
  document.getElementById("banner").hidden = true;
  const overall = document.getElementById("overall");
  overall.className = "pill unknown";
  overall.innerHTML = `${mark("unknown")}Not connected`;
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
