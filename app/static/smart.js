/*
  Box Beacon dashboard - the IoT pages.

  What it does: a list of every smart thing, with whether it's on, which room
  it's in, what it's using and what it did in the last day. Something that's
  only watched, like a doorbell, is in the same list with its usual status.
  Makes is where Box Beacon is allowed to read the names: some makes tell
  anyone, one wants its button pressed, and others want their owner's sign-in.
  What uses it: app/static/index.html.
  What it needs: building.js and new-devices.js, loaded before it, and
  /api/building and /api/makes.
*/
"use strict";

let smartShow = "all";    // the list: "all", "on", "off" or "problems"
let smartAll = false;     // true when the whole of a long list is shown
let makes = null;         // the latest answer from /api/makes
let makeOpen = "";        // which make's sign-in is open
let hueWaiting = false;   // true while the button on a Hue Bridge is waited for
const MOST_ROWS = 80;     // in the list to start with
const MOST_NAMES = 6;     // of each make, on the Makes page
const HUE_TRIES = 15;     // one every two seconds: about as long as the bridge listens

// ------------------------------------------------------------------ the list
/** A label like the other status labels, with On and Off as well. */
function statePill(t) {
  const [look, words] = howItIs(t), mark = { on: '<path d="M8 2.5v5M4.6 4.6a5 5 0 1 0 6.8 0"/>', off: '<circle cx="8" cy="8" r="5"/>' }[look];
  if (!mark) return look === "warn" && t.left_on ? pill("warn", "On too long") : pill(t.stage, t.stage === "ok" ? "OK" : words);
  return `<span class="pill is-${look}"><svg width="1.04em" height="1.04em" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">${mark}</svg>${look === "on" ? "On" : "Off"}</span>`;
}

/** True when something matches what's typed in the search box. */
function thingMatches(t) {
  const room = roomBy(t.at), text = [t.name, t.kind, t.maker, t.model, t.address, room?.name, room?.floor].join(" ").toLowerCase();
  return !searchText || searchText.toLowerCase().split(/\s+/).every((word) => text.includes(word));
}

/** Things that would say what they're called if somebody signed in, or pressed a button, once. Nothing when there aren't any. */
function namesWaiting() {
  if (!can.admin || !makes?.on) return "";
  const { meross, tplink, hue } = Object.fromEntries(makes.makes.map((one) => [one.key, one])), newer = tplink.found - tplink.older, bridges = hue.bridges.filter((one) => !one.connected).length;
  const who = [meross.found && !meross.connected ? `${meross.found} Meross` : "", newer > 0 && !tplink.connected ? `${newer} Tapo or Kasa` : "", bridges ? plural(bridges, "Hue Bridge", "Hue Bridges") : ""].filter(Boolean);
  const words = who.join(", ");
  return !who.length || leftAlone() === words ? "" : `<p class="hint"><b>${words}</b> could tell Box Beacon what everything is called, and whether it's on. You only have to say yes once: <a href="#iot/makes">get the names</a>, or <button type="button" class="text" data-names-later="${words}">leave them</button>.</p>`;
}
/** The ones somebody said to leave, in this browser. When there are more of them, it's worth saying again. */
function leftAlone() {
  try { return localStorage.getItem("names-later"); } catch { return ""; } // a browser that's set to keep nothing
}

PAGES.smart = {
  async load() { await Promise.all([loadPlan(), PAGES.area.load(), PAGES.makes.load()]); },
  /** Everything under IoT, or only one type, or only one maker's. */
  draw(second) {
    if (!building) return `<header class="head"><div><h1>IoT</h1><p>Loading…</p></div></header>`;
    const [typeKey, ...rest] = second.split("/"), area = menuAreas().find((a) => a.key === "iot"), type = area?.types.find((t) => t.key === typeKey), maker = type ? rest.join("/") : "";
    const here = building.things.filter((t) => t.group === "smart" && (!type || t.type === type.key) && (!maker || (t.maker || NO_MAKER) === maker));
    if (!here.length) return PAGES.area.draw(second, "iot").replace("</header>", `</header>${namesWaiting()}`); // nothing here but what's been found and isn't watched yet
    const lately = foundUnder("iot", type?.key, maker), wanted = { all: () => true, on: (t) => t.on, off: (t) => t.on === false, problems: isProblem }[smartShow];
    const all = here.filter((t) => wanted(t) && thingMatches(t)).sort(byLook), show = smartAll ? all : all.slice(0, MOST_ROWS);
    const title = maker ? `${maker === NO_MAKER ? "Other" : maker} ${type.label.toLowerCase()}` : (type || area).label;
    const button = ([key, name]) => `<button type="button" class="btn small" data-smart-show="${key}" aria-pressed="${smartShow === key}">${name}</button>`;
    const row = (t) => {
      const room = roomBy(t.at), gone = t.stage === "offline" || t.stage === "unknown";
      return `<tr class="opens${t.stage === "down" ? " is-down" : gone ? " is-offline" : ""}" data-thing="${esc(t.key)}"><td class="c-status">${statePill(t)}</td>
        <th scope="row" class="c-name"><button type="button" class="text" data-thing="${esc(t.key)}">${esc(t.name)}</button><span class="s">${esc(kindOf(t))}</span></th>
        <td class="c-what">${room ? `${esc(room.name)}<span class="s">${esc(room.floor)}</span>` : ""}</td><td class="c-num r">${t.watts === undefined ? "" : `${Math.round(t.watts).toLocaleString()} W`}</td>
        <td class="nowrap c-for">${t.since ? when(t.since) : ""}</td><td class="c-day">${onBar(t)}</td></tr>`;
    };
    // Things added from New devices can be let go of together, when a maker's own page is open.
    const own = here.filter((t) => t.device?.startsWith("watched:")).map((t) => t.device), stop = can.admin && maker && own.length > 1 && own.length === here.length
      ? `<p class="foot-note"><button type="button" class="text" data-stop-all="${esc(own.join(" "))}" data-name="${esc(title)}">Stop watching all of these</button></p>` : "";
    return `<header class="head"><div><h1>${esc(title)}</h1><p>${thingCount(here)}</p></div>${building.floors.length ? '<a class="btn" href="#building">See it on the plan</a>' : ""}${sheetButton("smart")}${searchBox("Name, room or maker")}</header>${namesWaiting()}
      <section class="box"><div class="bar-row" role="group" aria-label="Show">${[["all", "Everything"], ["on", "On now"], ["off", "Off"], ["problems", "Problems only"]].map(button).join("")}<span class="note">Press one to see more about it.</span></div>
        ${show.length ? `<div class="scroll"><table class="list-table smart-table"><thead><tr><th scope="col">State</th><th scope="col">Name</th><th scope="col">Where</th><th scope="col" class="r">Using now</th><th scope="col">Since</th><th scope="col">Last 24 hours, dark is on</th></tr></thead><tbody>${show.map(row).join("")}</tbody></table></div>` : `<p class="empty">Nothing here matches.</p>`}
        ${show.length < all.length ? `<p class="foot-note">And ${all.length - show.length} more. <button type="button" class="text" data-smart-all>Show them all</button></p>` : ""}${stop}</section>${lately.length ? notWatched("iot", lately) : ""}`;
  },
};

/** On the page of something that's watched: whether it's on, for those that say so. */
function smartBox(d) {
  const t = d.area === "iot" && building?.things.find((one) => one.device === d.id);
  if (!t?.through) return "";
  const room = roomBy(t.at), facts = [["Since", t.since ? when(t.since) : ""], ["Using now", t.watts === undefined ? "" : `${Math.round(t.watts).toLocaleString()} W`], ["Used today", t.today_wh === undefined ? "" : energy(t.today_wh)], ["Room", room ? `${room.name}, ${room.floor}` : ""]].filter(([, v]) => v);
  return `<section class="box"><div class="title"><h2>Is it on?</h2>${room ? `<a href="#building/${encodeURIComponent(room.floorId)}">See it on the plan</a>` : ""}</div><div class="b-own"><div>${statePill(t)}</div><div class="b-day"><div class="b-ends"><span>Last 24 hours</span><span>Dark is on</span></div>${onBar(t)}</div></div>
    <dl class="facts">${facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>${t.left_on ? `<p class="foot-note">${esc(thingNote(t))}</p>` : ""}</section>`;
}

// ------------------------------------------------------------------ the makes
/** A line for one make: its name, how many there are, what it needs, and a button or how it's going. `more` goes under it. */
const makeRow = (name, count, needs, does, more = "") => `<div class="m-row"><div class="m-name"><b>${esc(name)}</b><span class="s">${esc(count)}</span></div><p>${needs}</p><div class="m-does">${does}</div></div>${more}`;
const makeGroup = (title, note, rows) => `<section class="box"><div class="title m-title"><h2>${title}</h2><span>${note}</span></div>${rows}</section>`;
const beingRead = (n) => (n > 0 ? pill("ok", `Reading ${n}`) : "");
const forgetMake = (key, words) => `<button type="button" class="text" data-make-forget="${key}">${words}</button>`;
/** "8 found, 3 through Home Assistant". */
const makeCount = (found, home = 0) => [found > 0 ? `${found} found` : home ? "" : "None here", home ? `${home} through Home Assistant` : ""].filter(Boolean).join(", ");
/** What's wrong with a whole make, when there's something of it here to read. */
const makeProblem = (make) => (make.problem && make.found ? `<p class="hint amber b-note">${esc(make.problem)}</p>` : "");
/** Those of a make that won't answer, each with what to do about it. The same reason is only given once. */
function lockedOnes(locked) {
  const why = [...groupBy(locked, (one) => one.why)], names = (ones) => ones.slice(0, 5).map((one) => one.name).join(", ") + (ones.length > 5 ? ` and ${ones.length - 5} more` : "");
  return why.length ? `<ul class="m-locked">${why.map(([reason, ones]) => `<li><b>${esc(names(ones))}</b> ${esc(reason)}</li>`).join("")}</ul>` : "";
}
/** The boxes for a maker's sign-in. */
const signInForm = (form, name, words, button, more = "") => `<form class="form m-form" data-form="${form}" autocomplete="off"><div class="pair"><label>${name} email<input type="email" name="email" required maxlength="200" autocomplete="off" placeholder="you@example.com"></label>
  <label>${name} password<input type="password" name="password" required maxlength="200" autocomplete="new-password"></label>${more}</div><p class="note">${words}</p><div class="buttons"><button class="btn primary">${button}</button></div></form>`;

PAGES.makes = {
  async load() { if (can.admin) makes = await ask("GET", "/api/makes"); },
  draw() {
    const look = makes?.on && can.admin ? '<button type="button" class="btn" data-makes-look>Look again now</button>' : "";
    const head = (words) => `<header class="head"><div><p class="crumb"><a href="#iot">IoT</a></p><h1>Names, and what's on</h1><p>${words}</p></div>${look}</header>`;
    if (!can.admin) return head("Only an admin can change what Box Beacon reads.");
    if (!makes) return head("Loading…");
    if (!makes.on) return head("Box Beacon is leaving smart things alone.") + this.onOrOff();
    const make = Object.fromEntries(makes.makes.map((one) => [one.key, one]));
    return `${head("Some makes tell Box Beacon straight away. Others need you to say yes once.")}${this.home(makes.home)}
      <div class="b-both"><div class="b-stack">${this.nothingToDo(make)}${this.pressOnce(make.hue)}${makeGroup("Sign in once", "Their makers keep the names or the key", this.meross(make.meross) + this.tplink(make.tplink))}${this.onOrOff()}</div>
        <aside class="b-stack">${makes.makes.map((one) => this.names(one)).join("")}</aside></div>`;
  },
  /** Home Assistant knows all of this already, so it comes first. */
  home({ connected, read, problem }) {
    const words = !connected ? "<b>Got Home Assistant?</b> Connect it, and Box Beacon takes the names, rooms and what's on from there. Then you can skip most of this page."
      : `<b>Home Assistant is connected.</b> ${problem ? esc(problem) : read ? `It gives Box Beacon ${plural(read, "thing")}, with their names, rooms and whether they're on. Anything it doesn't have is read from the makers below.` : "It has nothing here that can be on or off, so names are read from the makers below."}`;
    const link = connected && !problem ? "" : `<a class="btn" href="#settings/connections">${connected ? "Check the connection" : "Connect Home Assistant"}</a>`;
    return `<section class="m-home"><p>${words}</p>${link}</section>`;
  },
  /** The makes that tell anyone who asks. */
  nothingToDo({ shelly, tplink }) {
    return makeGroup("Nothing to do", "They tell anyone on your network", makeRow("Shelly", makeCount(shelly.found, shelly.through_home), "It asks, they answer: name, on or off, and power.", beingRead(shelly.read), lockedOnes(shelly.locked) + makeProblem(shelly))
      + makeRow("Kasa, older ones", makeCount(tplink.older), "The same.", beingRead(tplink.older)));
  },
  /** Philips Hue: its lights are behind a bridge, which wants its round button pressed. */
  pressOnce(hue) {
    const { bridges } = hue, all = bridges.length && bridges.every((one) => one.connected), waiting = bridges.some((one) => !one.connected) || hue.locked.length;
    const count = bridges.length ? [plural(bridges.length, "bridge"), hue.read ? plural(hue.read, "light") : ""].filter(Boolean).join(", ") : makeCount(0, hue.through_home);
    const needs = all ? `Their names and rooms come from the Hue app. ${forgetMake("hue", "Forget the bridge")}` : bridges.length ? "Press Connect here, then the round button on the bridge." : "Its lights are read through the Hue Bridge.";
    const button = waiting ? `<button type="button" class="btn" data-hue ${hueWaiting ? "disabled" : ""}>${hueWaiting ? "Press it now…" : "Connect"}</button>` : "";
    return makeGroup("Press a button once", "So the bridge knows you're in the building", makeRow("Philips Hue", count, needs, beingRead(hue.read) + button, makeProblem(hue)));
  },
  /** Meross: the names, and the key its plugs want, are in the owner's account. */
  meross(make) {
    const open = make.found && !make.connected ? true : makeOpen === "meross";
    const needs = make.connected ? `If you change a name in the Meross app, get the names again, or rename it here. ${forgetMake("meross", "Forget the names")}` : "The names you gave them are in your Meross account.";
    const does = make.connected ? `${beingRead(make.read)}<button type="button" class="btn small" data-make-open="meross" aria-expanded="${open}">Get the names again</button>` : beingRead(make.read) || (make.found ? '<b class="m-wait">Names not known yet</b>' : "");
    const form = signInForm("meross", "Meross", "Sent to Meross once, to fetch your plugs' names and their key. Box Beacon keeps the key and forgets the password. After that it asks the plugs directly, and Meross isn't involved.", "Get the names",
      '<label>Code <input type="text" name="code" inputmode="numeric" maxlength="12" autocomplete="off" placeholder="Only for two-step"></label>');
    return makeRow("Meross", makeCount(make.found, make.through_home), needs, does, lockedOnes(make.locked) + makeProblem(make) + (open ? form : ""));
  },
  /** TP-Link: Tapo, and Kasa since its later software. They want to know their owner's sign-in each time. */
  tplink(make) {
    const newer = make.found - make.older, open = newer > 0 && !make.connected ? true : makeOpen === "tplink";
    const needs = make.connected ? `Box Beacon keeps a scrambled copy of your sign-in, as they ask for it every time. ${forgetMake("tplink", "Forget it")}` : "They ask for your TP-Link sign-in every time, so Box Beacon keeps a scrambled copy.";
    const again = newer > 0 && make.connected ? `<button type="button" class="btn small" data-make-open="tplink" aria-expanded="${open}">Sign in again</button>` : "";
    const locked = make.connected ? make.locked : make.locked.filter((one) => !one.why.startsWith("Sign in")); // the form says that already
    const form = signInForm("tplink", "TP-Link", `The one for the Tapo or Kasa app, with the same capital letters. It isn't sent anywhere, and the copy that's kept works for the plugs but not for signing in to TP-Link.
      The plugs also need <b>Third-Party Compatibility</b> turned on in that app: it's under Me, then Third-Party Services in Tapo, or Settings in Kasa.`, "Sign in");
    return makeRow("Tapo and newer Kasa", makeCount(newer, make.through_home), needs, beingRead(make.read - make.older) + again, lockedOnes(locked) + makeProblem(make) + (open ? form : ""));
  },
  /** What a make's things are called, so it's easy to see that it worked. */
  names({ name, names }) {
    const line = (t) => { const [look, words] = howItIs({ ...t, group: "smart" }); return `<div class="b-line"><span class="p-icon ${look}" aria-hidden="true">${picture(t.icon, 18)}</span><span><b>${esc(t.name)}</b></span><span class="b-says ${look}">${esc(words)}</span></div>`; };
    return !names.length ? "" : `<section class="box"><div class="title"><h2>${esc(name)}</h2><span>${names.length}</span></div>${names.slice(0, MOST_NAMES).map(line).join("")}
      ${names.length > MOST_NAMES ? `<p class="foot-note">And ${names.length - MOST_NAMES} more, in <a href="#iot">IoT</a>.</p>` : ""}</section>`;
  },
  /** The switch that stops all of it. */
  onOrOff() {
    return `<section class="box pad"><div class="with-switch"><button type="button" class="switch" role="switch" id="makes-on" aria-checked="${makes.on}" aria-label="Read smart things"><i></i></button><div><h2>${makes.on ? "It only looks" : "Read smart things"}</h2>
      <p class="note">${makes.on ? "Every half a minute, Box Beacon asks what's on. It never switches anything: that stays in the maker's app. Turn this off to leave them all alone." : "Turn this on to see their names and whether they're on, here and on the plan of the building."}</p></div></div></section>`;
  },
};

// ------------------------------------------------------------------ what the buttons do
/** Do something on the Makes page, and show how that left it. */
async function makesDo(method, url, body, done) {
  const answer = await tryTo(method, url, body, done);
  if (answer) { makes = answer; render(); refresh(); }
  return answer;
}

/** Keep asking the bridge for a key while somebody walks over to it. */
async function waitForHue() {
  hueWaiting = true;
  render();
  let why = "";
  for (let i = 0; i < HUE_TRIES && hueWaiting; i += 1) {
    try { makes = await ask("POST", "/api/makes/hue", {}); hueWaiting = false; say("The Hue Bridge is connected"); refresh(); break; } catch (err) { why = err.message; if (!/round button/.test(why)) break; }
    await new Promise((done) => { setTimeout(done, 2000); });
  }
  if (hueWaiting) say(/round button/.test(why) ? "Its button wasn't pressed in time. Press Connect, then the round button on the bridge." : why, true);
  hueWaiting = false;
  render();
}

document.addEventListener("click", (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const show = on("smart-show");
  if (show) { smartShow = show.dataset.smartShow; render(); return; }
  if (on("smart-all")) { smartAll = true; render(); return; }
  const later = on("names-later");
  if (later) { try { localStorage.setItem("names-later", later.dataset.namesLater); } catch { /* it's only asked again */ } makes = null; render(); return; }
  if (on("makes-look")) { makesDo("POST", "/api/makes/look", {}, "Looked again"); return; }
  if (on("hue") && !hueWaiting) { waitForHue(); return; }
  const open = on("make-open");
  if (open) { makeOpen = makeOpen === open.dataset.makeOpen ? "" : open.dataset.makeOpen; render(); return; }
  const forget = on("make-forget");
  if (forget && confirm("Forget what's kept for these? Their names go from Box Beacon until you connect them again.")) { makesDo("DELETE", `/api/makes/${forget.dataset.makeForget}`, null, "Forgotten"); return; }
  if (ev.target.closest?.("#makes-on")) makesDo("PUT", "/api/makes", { on: !makes.on }, makes.on ? "Smart things are left alone" : "Reading smart things");
});
window.addEventListener("hashchange", () => { smartAll = false; makeOpen = ""; hueWaiting = false; }, { capture: true });

/** Sign in, then draw the page again: the boxes are emptied, so a password isn't left on the screen. `done(make)` is what to say. */
const signInWith = (key, done) => async (form) => {
  const body = Object.fromEntries(new FormData(form));
  makes = await ask("POST", `/api/makes/${key}`, body);
  makeOpen = "";
  document.activeElement?.blur();
  form.reset();
  delete form.dataset.changed;
  say(done(makes.makes.find((one) => one.key === key)));
  render();
  refresh();
};
FORMS.meross = signInWith("meross", () => "The names are here");
FORMS.tplink = signInWith("tplink", (make) => (make.locked.length ? "Kept, but some of them still don't answer. The page says why." : "They answer now"));
