/*
  Box Beacon dashboard - the Building pages.

  What it does: a plan of each floor with everything on it, and beside it what
  was picked: whether it's on, since when, what it's using and what it did in
  the last day. "Not placed yet" asks about the things whose room Box Beacon
  could only guess at. Shape, where the plan is drawn, is in shape.js.

  The IoT pages (smart.js) use the same answer from the server and the same
  details for each thing.
  What uses it: app/static/index.html.
  What it needs: building.js and app.js, loaded before it, and /api/building.
*/
"use strict";

let building = null;          // the latest answer from /api/building
let planKind = "all";     // which sort of thing isn't faded: "all", or a key of KINDS
let planThing = "";       // what's picked on the plan
let planRoom = "";        // or which room
let planMoving = "";      // what's being moved: the next press on the plan says where to
let looseAll = false;     // true when "Not placed yet" lists everything, however long it is
let looseFloor = "";      // the floor that's drawn beside that list
const MOST_LOOSE = 40;    // on that page to start with
const MOST_LINES = 60;    // in the list beside the plan
const narrow = matchMedia("(max-width: 760px)"); // a phone: everything on the floor is listed under the plan, and opens in a window
const alone = matchMedia("(max-width: 1240px)");  // a screen where the plan has the whole width, and what's beside it goes under it

const KINDS = { smart: "Smart things", net: "Network and CCTV", kit: "Computers and printers" };

const loadPlan = async () => { building = await ask("GET", "/api/building"); };
const thingBy = (key) => building.things.find((t) => t.key === key);
const roomBy = (id) => { for (const floor of building.floors) { const room = floor.rooms.find((r) => r.id === id); if (room) return { ...room, floor: floor.name, floorId: floor.id }; } return null; };
/** A room's name, and its floor's too when there's another with that name. */
function roomCalled(id) {
  const room = roomBy(id), same = building.floors.flatMap((f) => f.rooms).filter((r) => r.name.toLowerCase() === room.name.toLowerCase());
  return same.length > 1 ? `${room.name}, ${room.floor}` : room.name;
}
const inRoom = (id) => building.things.filter((t) => t.at === id);
/** What sort of thing it is and who made it: "Smart plug · Meross". */
const kindOf = (t) => [oneOf(t.kind), t.maker].filter(Boolean).join(" · ");
/** Something's round picture, coloured like it is on the building. */
const thingIcon = (t, size = 20) => `<span class="p-icon ${howItIs(t)[0]}" aria-hidden="true">${picture(t.icon, size)}</span>`;
/** Watt-hours the way a bill has them: "640 Wh", "21.5 kWh". */
const energy = (wh) => (wh >= 1000 ? `${(wh / 1000).toFixed(1)} kWh` : `${Math.round(wh)} Wh`);
const sinceWords = (t) => (t.since ? whenInside(t.since) : "");

/** The last day of something: dark while it was on, red while it didn't answer. Something that's only watched has the usual coloured bar. */
function onBar(t) {
  if (!t.bars) return dayBar(state.devices.find((d) => d.id === t.device)?.history, t.name);
  const on = Math.round(t.bars.filter(([, , was]) => was === 1).reduce((sum, [, wide]) => sum + wide, 0)), words = `${t.name}, last 24 hours: on for ${on}% of it`;
  return `<span class="day" role="img" aria-label="${esc(words)}" title="${esc(words)}"><svg viewBox="0 0 100 1" preserveAspectRatio="none" aria-hidden="true"><rect width="100" height="1" fill="#dfe5ec"/>${t.bars.map(([x, wide, was]) =>
    `<rect x="${x}" width="${Math.max(wide, 0.4)}" height="1" fill="${was === 1 ? "#14202f" : "#e2908c"}"/>`).join("")}</svg></span>`;
}

// ------------------------------------------------------------------ one thing
/** What might be wrong with it, in words that say what to do. */
function thingNote(t) {
  if (t.left_on) return `In the last two weeks it's never been on for longer than ${t.left_on.most < 5400 ? plural(Math.round(t.left_on.most / 60), "minute") : plural(Math.round(t.left_on.most / 3600), "hour")}. Has somebody left it on?`;
  if (t.stage === "down" && t.group === "smart") return "It has stopped answering. Check it's plugged in, and that the Wi-Fi reaches it.";
  if (t.stage === "offline" && t.type === "light") return "It can't be reached. It may be switched off at the wall.";
  return t.says;
}

/** Everything about one thing, for beside the plan or in the window, which has its name at the top already. */
function thingDetails(t, inWindow = false) {
  const [look, words] = howItIs(t), room = roomBy(t.at), note = thingNote(t);
  const facts = [["Using now", t.watts === undefined ? "" : `${Math.round(t.watts).toLocaleString()} W`], ["Used today", t.today_wh === undefined ? "" : energy(t.today_wh)], ["Made by", [t.maker, t.model].filter(Boolean).join(" ")],
    ["Wi-Fi", t.wifi], ["Signal", t.signal], ["Address", t.address], ["Room", room ? `${room.name}, ${room.floor}` : ""], [room && t.why ? "Why there" : "", t.why]].filter(([k, v]) => k && v);
  const app = t.through && (t.through === "Home Assistant" ? "Home Assistant" : `the ${t.through} app`);
  const buttons = [t.device ? `<a class="btn" href="#${pageOf({ id: t.device, type: t.type })}">Open</a>` : "", can.change && building.floors.length ? `<button type="button" class="btn" data-plan-move="${esc(t.key)}">${t.at ? "Move it" : "Say where it is"}</button>` : "",
    can.change ? `<button type="button" class="btn" data-plan-rename="${esc(t.key)}">Rename</button>` : ""].join("");
  return `<div class="b-thing"><div class="b-name">${thingIcon(t, 22)}<div>${inWindow ? "" : `<h2>${esc(t.name)}</h2>`}<span class="s">${esc(kindOf(t))}</span></div></div>
    <div><p class="b-state ${look}">${esc(words)}</p>${t.since ? `<p class="s">Since ${sinceWords(t)}</p>` : ""}</div>
    ${note ? `<p class="hint ${look === "warn" ? "amber" : look === "down" || look === "purple" ? "red" : ""}">${esc(note)}</p>` : ""}
    ${t.bars || t.device ? `<div><div class="b-ends"><span>Last 24 hours</span>${t.bars ? "<span>Dark is on</span>" : ""}</div>${onBar(t)}</div>` : ""}
    <dl class="facts">${facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
    ${buttons ? `<div class="buttons">${buttons}</div>` : ""}
    ${app ? `<p class="note">Its name and state come from ${esc(app)}. Box Beacon only looks: to switch it, use ${esc(app)}.</p>` : ""}</div>`;
}

/** A line for one thing in a list beside or under the building. */
const thingLine = (t) => { const [look, words] = howItIs(t); return `<button type="button" class="b-line" data-thing="${esc(t.key)}">${thingIcon(t, 18)}<span><b>${esc(t.name)}</b><span class="s">${esc(kindOf(t))}</span></span><span class="b-says ${look}">${esc(words)}</span></button>`; };
/** What's worst first, then what's on, then the rest. */
const byLook = (a, b) => (isProblem(a) || isProblem(b) ? byWorst(a, b) : 0) || (b.on === true) - (a.on === true) || a.name.localeCompare(b.name, undefined, { numeric: true });

/** "19 things, 7 on, 2 need attention". */
function thingCount(list) {
  const on = list.filter((t) => t.on).length, bad = list.filter(isProblem).length;
  if (!list.length) return "Nothing here yet";
  return [plural(list.length, "thing"), on ? `${on} on` : "", bad ? `${bad} need${bad === 1 ? "s" : ""} attention` : "nothing needs attention"].filter(Boolean).join(", ");
}

// ------------------------------------------------------------------ a floor
PAGES.building = {
  load: loadPlan,
  /** About how wide a square of this floor will be, in pixels. */
  square(floor) { return (document.getElementById("main").clientWidth - (alone.matches ? 0 : 320) - (narrow.matches ? 22 : 38)) / spaceOf(floor)[2]; },
  /** The floor in the address, or the first one. */
  floor(second) { return building.floors.find((f) => f.id === second) || building.floors[0]; },
  draw(second) {
    if (!building) return `<header class="head"><div><h1>Building</h1><p>Loading…</p></div></header>`;
    const floor = this.floor(second);
    if (!floor) return this.empty();
    const square = floor.rooms.length ? this.square(floor) : 0, small = square / 16 < LEAST_SQUARE, things = floor.rooms.flatMap((r) => inRoom(r.id));
    const picked = things.find((t) => t.key === planThing), room = floor.rooms.find((r) => r.id === planRoom), moving = thingBy(planMoving);
    const has = Object.entries(KINDS).filter(([key]) => things.some((t) => t.group === key)), kind = has.some(([key]) => key === planKind) ? planKind : "all";
    const button = ([key, name]) => `<button type="button" class="btn small" data-plan-kind="${key}" aria-pressed="${kind === key}">${name}</button>`;
    const floors = building.floors.map((f) => `<a class="btn small" href="#building/${encodeURIComponent(f.id)}"${f === floor ? ' aria-current="page"' : ""}>${esc(f.name)}</a>`).join("");
    const drawing = floor.rooms.length ? drawPlan(floor, { thingOf: (spot) => thingBy(spot.id), inside: (r) => inRoom(r.id), small, square, press: true, chosen: picked?.key, room: room?.id, dim: (t) => kind !== "all" && t.group !== kind })
      : `<p class="empty">There are no rooms on this floor yet.</p>`;
    const loose = building.loose.length && can.change ? `<a class="btn" href="#building/place">${building.loose.length} not placed yet</a>` : "";
    return `<header class="head"><div><h1>${esc(floor.name)}</h1><p>${thingCount(things)}</p></div><div class="buttons">${loose}${can.admin ? '<a class="btn primary" href="#building/shape">Change the plan</a>' : ""}</div></header>
      ${building.draft ? `<p class="hint">Box Beacon made this plan from the names it found, so the rooms are only roughly right.${can.admin ? ' <a href="#building/shape">Draw it the way it is</a>, or leave it like this.' : ""}</p>` : ""}
      ${narrow.matches && building.floors.length > 1 ? `<nav class="chips" aria-label="Floors">${floors}</nav>` : ""}
      <div class="b-both"><section class="box b-plan${moving ? " moving" : ""}" aria-label="Plan of the ${esc(floor.name.toLowerCase())}">
        ${moving ? moveBar(moving) : narrow.matches ? "" : `<div class="bar-row" role="group" aria-label="Show">${has.length > 1 ? [["all", "Everything"], ...has].map(button).join("") : ""}<div class="p-key end">${planKey(small)}</div></div>`}
        <div class="b-sheet">${drawing}</div>${narrow.matches ? `<div class="p-key b-under">${planKey(small)}</div>` : ""}</section>
        <aside class="box b-side" aria-label="${picked ? "What you picked" : "What's here"}">${picked && !narrow.matches ? thingDetails(picked) : this.list(things, room)}</aside></div>`;
  },
  after() { settlePlan(document.getElementById("main")); },
  /** Beside the plan until something is picked: what's in a room, or what's worth knowing on the whole floor. */
  list(things, room) {
    const here = room ? things.filter((t) => t.at === room.id).sort(byLook) : narrow.matches ? [...things].sort(byLook) : [...things].filter((t) => isProblem(t) || t.on).sort(byLook);
    const title = room ? room.name : narrow.matches ? "Everything here" : "Needs attention, and what's on";
    const none = room ? "Nothing in here yet." : things.length ? "Nothing is on, and nothing needs attention." : "Nothing on this floor yet.";
    return `<div class="title"><h2>${esc(title)}</h2>${room ? '<button type="button" class="text" data-plan-all>Show the whole floor</button>' : ""}</div>${here.slice(0, MOST_LINES).map(thingLine).join("") || `<p class="empty">${none}</p>`}
      ${here.length > MOST_LINES ? `<p class="foot-note">And ${here.length - MOST_LINES} more. Press a room to see what's in it.</p>` : !room && !narrow.matches ? '<p class="foot-note">Press anything on the plan to see more about it, or a room to see what\'s in it.</p>' : ""}`;
  },
  /** Before there's a plan at all. */
  empty() {
    return `<header class="head"><div><h1>Building</h1><p>Where everything is, and whether it's on</p></div></header>
      <section class="box empty"><h2>There's no plan yet</h2>Box Beacon makes one by itself once it knows two rooms. It learns them from names, like "Kitchen radio" or "Stock room light", and from Home Assistant.
      ${can.admin ? `<div class="buttons" style="justify-content:center;margin-top:16px"><a class="btn primary" href="#building/shape">Draw it now</a><a class="btn" href="#iot/makes">See which names it can read</a></div>` : ""}</section>`;
  },
};

/** Every room, for choosing one. `now` is the room that's chosen already. */
const roomOptions = (now = "") => building.floors.map((f) => `<optgroup label="${esc(f.name)}">${f.rooms.map((r) => `<option value="${esc(r.id)}"${r.id === now ? " selected" : ""}>${esc(r.name)}</option>`).join("")}</optgroup>`).join("");

/** Above the plan while something is being moved. Choosing the room from the list does the same with a keyboard. */
function moveBar(t) {
  return `<div class="bar-row b-move"><b>Press where ${esc(t.name)} goes, or choose its room</b><select class="pick" id="plan-room" aria-label="The room ${esc(t.name)} is in"><option value="">Choose a room</option>${roomOptions()}</select>
    ${moveExtras(t)}<button type="button" class="btn small" data-plan-cancel>Cancel</button></div>`;
}
/** The other things that can be said about where something is. */
const moveExtras = (t) => `${t.by_hand ? `<button type="button" class="btn small" data-plan-auto="${esc(t.key)}">Let Box Beacon decide</button>` : ""}<button type="button" class="btn small" data-plan-off="${esc(t.key)}">Leave it off the plan</button>`;

/** Say where things are, and take in the answer. Returns whether it worked. */
async function putPlaces(places, done) {
  const answer = await tryTo("PUT", "/api/building/places", { places }, done);
  if (answer) building = answer;
  planMoving = "";
  render();
  refresh(); // the menu says how many are left
  return Boolean(answer);
}

/** A press on the plan while something is being moved: which room that is, and where in it. */
function placeAt(sheet, ev) {
  const floor = PAGES.building.floor(parts()[1]), [left, top, wide, high] = spaceOf(floor), box = sheet.getBoundingClientRect();
  const x = left + ((ev.clientX - box.left) / box.width) * wide, y = top + ((ev.clientY - box.top) / box.height) * high;
  const room = floor.rooms.find((r) => x >= r.x && x < r.x + r.w && y >= r.y && y < r.y + r.h), thing = thingBy(planMoving);
  if (!room) { say("That isn't inside a room. Press inside one.", true); return; }
  putPlaces([{ id: thing.key, room: room.id, x: x - room.x, y: y - room.y }], `${thing.name} is in ${room.name}`);
}

// ------------------------------------------------------------------ what hasn't got a room yet
PAGES.unplaced = {
  load: loadPlan,
  after() { settlePlan(document.getElementById("main")); },
  /** The floor with the most guesses on it, or the one that was pressed. A room with guesses in it has only those, each with a dashed ring. Everything else is faint. */
  sheet(guessed) {
    const on = (floor) => guessed.filter((t) => floor.rooms.some((r) => r.id === t.guess)), floors = building.floors.filter((f) => on(f).length).sort((a, b) => on(b).length - on(a).length);
    const floor = floors.find((f) => f.id === looseFloor) || floors[0], asked = new Map(floor.guesses.map((g) => [g.room, g]));
    const rooms = floor.rooms.map((r) => ({ ...r, ...(asked.has(r.id) ? { how: asked.get(r.id).how, more: asked.get(r.id).more } : {}) }));
    const spots = [...floor.spots.filter((s) => !asked.has(s.room)), ...floor.guesses.flatMap((g) => g.spots)];
    const guess = (t) => t.at ? howItIs(t) : ["guess", "Is it in here?"], button = (f) => `<button type="button" class="btn small" data-plan-floor="${esc(f.id)}" aria-pressed="${f === floor}">${esc(f.name)}</button>`;
    return `<section class="box b-plan" aria-label="Where they may be"><div class="bar-row">${floors.length > 1 ? floors.map(button).join("") : `<h2>${esc(floor.name)}</h2>`}<div class="p-key end"><span><i class="p-dot guess"></i>Best guess</span></div></div>
      <div class="b-sheet">${drawPlan({ ...floor, rooms, spots }, { thingOf: (spot) => thingBy(spot.id), inside: (r) => inRoom(r.id), dim: (t) => Boolean(t.at), look: guess })}</div></section>`;
  },
  draw() {
    if (!building) return `<header class="head"><div><h1>Not placed yet</h1><p>Loading…</p></div></header>`;
    const all = building.loose.map(thingBy), wants = all.filter((t) => t.wants), guessed = all.filter((t) => t.guess), rest = all.filter((t) => !t.wants && !t.guess);
    const off = building.off.map(thingBy), missing = [...groupBy(wants, (t) => t.wants)];
    const line = (t, does, two = "") => `<div class="b-ask ${two}">${thingIcon(t, 20)}<div><b>${esc(t.name)}</b><span class="s">${esc(kindOf(t))}${t.why ? `. ${esc(t.why)}.` : ""}</span></div><div class="buttons">${can.change ? does : ""}</div></div>`;
    const choose = (t, word) => `<select class="pick" data-plan-choose="${esc(t.key)}" aria-label="The room ${esc(t.name)} is in"><option value="">${word}</option>${roomOptions()}</select>`;
    const show = looseAll ? rest : rest.slice(0, MOST_LOOSE), box = (title, side, inside, note = "") => `<section class="box"><div class="title"><h2>${title}</h2>${side}</div>${note ? `<p class="note b-note">${note}</p>` : ""}${inside}</section>`;
    const html = [
      guessed.length ? box("Is this right?", can.change && guessed.length > 1 ? `<button type="button" class="btn small primary" data-plan-yes-all>Yes to all ${guessed.length}</button>` : "", guessed.map((t) => line(t, `<button type="button" class="btn small primary" data-plan-yes="${esc(t.key)}">Yes, ${esc(roomCalled(t.guess))}</button>${choose(t, "Another room")}`, "two")).join("")) : "",
      missing.length ? box("Rooms that aren't on the plan", "", missing.map(([room, things]) => `<div class="b-ask"><div><b>${esc(room)}</b><span class="s">${esc(things.slice(0, 4).map((t) => t.name).join(", "))}${things.length > 4 ? ` and ${things.length - 4} more` : ""}</span></div>
        <div class="buttons">${can.admin ? `<button type="button" class="btn small primary" data-plan-room-add="${esc(room)}">Put it on the plan</button>` : ""}</div></div>`).join("")) : "",
      rest.length ? box("Which room are these in?", can.change && rest.length > 1 ? `<button type="button" class="btn small" data-plan-off-all>Leave these ${rest.length} off the plan</button>` : "",
        `${show.map((t) => line(t, choose(t, "Choose a room"))).join("")}${show.length < rest.length ? `<p class="foot-note">And ${rest.length - show.length} more. <button type="button" class="text" data-plan-loose>Show them all</button></p>` : ""}`,
        "A name with the room in it, like \"Kitchen radio\", is placed by itself.") : "",
      off.length ? box("Left off the plan", "", off.map((t) => line(t, `<button type="button" class="btn small" data-plan-auto="${esc(t.key)}">Put it back</button>`)).join("")) : ""].join("");
    return `<header class="head"><div><p class="crumb"><a href="#building">Building</a></p><h1>Not placed yet</h1><p>${all.length ? `${plural(all.length, "thing")} without a room` : off.length ? "Nothing is waiting for a room" : "Everything has a room"}</p></div></header>
      ${!building.floors.length ? `<section class="box empty"><h2>There's no plan yet</h2>${can.admin ? '<a class="btn primary" href="#building/shape">Draw it now</a>' : ""}</section>` : !html ? '<section class="box empty"><h2>Nothing to place</h2>Something new turns up here only when nothing says which room it\'s in.</section>'
        : guessed.length && !narrow.matches ? `<div class="b-both b-ask-plan"><div class="b-stack b-side">${html}</div>${this.sheet(guessed)}</div>` : html}`;
  },
};

// ------------------------------------------------------------------ what the buttons do
/** Open the window with everything about one thing. On a phone, and from the list of smart things. */
const openThing = (t) => openWindow(t.name, `<div class="b-window">${thingDetails(t, true)}</div><div class="buttons b-close"><button type="button" class="btn" data-window-close>Close</button></div>`);

document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`), here = document.getElementById("main").contains(ev.target);
  const sheet = planMoving && here ? ev.target.closest(".plan") : null;
  if (sheet) { placeAt(sheet, ev); return; }
  const thing = on("thing");
  if (thing && building) {
    const t = thingBy(thing.dataset.thing);
    if (!t) return;
    if (narrow.matches || parts()[0] !== "building") { openThing(t); return; }
    planThing = planThing === t.key ? "" : t.key;
    render();
    return;
  }
  const room = here && on("room");
  if (room && parts()[0] === "building" && parts()[1] !== "shape") { planThing = ""; planRoom = planRoom === room.dataset.room ? "" : room.dataset.room; render(); return; }
  if (on("plan-all")) { planRoom = ""; render(); return; }
  const kind = on("plan-kind");
  if (kind) { planKind = kind.dataset.planKind; render(); return; }
  const move = on("plan-move");
  if (move) {
    const t = thingBy(move.dataset.planMove), floor = building.floors.find((f) => f.rooms.some((r) => r.id === t.at));
    if (narrow.matches || parts()[0] !== "building" || !floor) {
      openWindow(`Where is ${t.name}?`, `<form class="form" data-form="plan-room"><label>Room<select name="room" required><option value="">Choose a room</option>${roomOptions(t.at)}</select></label><input type="hidden" name="id" value="${esc(t.key)}">
        <div class="buttons"><button class="btn primary">Save</button>${moveExtras(t)}<button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
      return;
    }
    planMoving = t.key;
    render();
    document.getElementById("plan-room")?.focus();
    return;
  }
  if (on("plan-cancel")) { planMoving = ""; render(); return; }
  const rename = on("plan-rename");
  if (rename) {
    const t = thingBy(rename.dataset.planRename);
    openWindow(`Rename ${t.name}`, `<form class="form" data-form="plan-name"><label>Name<input type="text" name="name" value="${esc(t.name)}" maxlength="40" autocomplete="off"><small>Only Box Beacon uses this name. Leave it empty to go back to ${t.through ? "the one it came with" : "its own"}.</small></label>
      <input type="hidden" name="id" value="${esc(t.key)}"><div class="buttons"><button class="btn primary">Save</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
    return;
  }
  const auto = on("plan-auto"), off = on("plan-off");
  if (auto || off) {
    const t = thingBy(auto ? auto.dataset.planAuto : off.dataset.planOff), box = document.getElementById("window");
    if (box.open) closeWindow();
    putPlaces([auto ? { id: t.key, auto: true } : { id: t.key, room: "" }], auto ? "Box Beacon decides again" : `${t.name} is left off the plan`);
    return;
  }
  const yes = on("plan-yes");
  if (yes) { const t = thingBy(yes.dataset.planYes); putPlaces([{ id: t.key, room: t.guess }], `${t.name} is in ${roomCalled(t.guess)}`); return; }
  if (on("plan-yes-all")) { const all = building.loose.map(thingBy).filter((t) => t.guess); putPlaces(all.map((t) => ({ id: t.key, room: t.guess })), `${all.length} are on the plan`); return; }
  if (on("plan-off-all")) {
    const all = building.loose.map(thingBy).filter((t) => !t.guess && !t.wants);
    if (confirm(`Leave these ${all.length} off the plan? You can put any of them back from this page.`)) putPlaces(all.map((t) => ({ id: t.key, room: "" })), `${all.length} are left off the plan`);
    return;
  }
  if (on("plan-loose")) { looseAll = true; render(); return; }
  const floor = on("plan-floor");
  if (floor) { looseFloor = floor.dataset.planFloor; render(); return; }
  const add = on("plan-room-add");
  if (add) {
    const answer = await tryTo("POST", "/api/building/rooms", { name: add.dataset.planRoomAdd }, `${add.dataset.planRoomAdd} is on the building. Move it to where it is in Shape.`);
    if (answer) { building = answer; render(); refresh(); }
  }
});

document.addEventListener("change", (ev) => {
  const chosen = ev.target.dataset?.planChoose || (ev.target.id === "plan-room" && planMoving);
  if (chosen && ev.target.value) { const id = ev.target.value; ev.target.blur(); putPlaces([{ id: chosen, room: id }], `${thingBy(chosen).name} is in ${roomCalled(id)}`); }
});
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && planMoving) { planMoving = ""; render(); } });

FORMS["plan-room"] = async (form) => {
  const t = thingBy(form.elements.id.value);
  building = await ask("PUT", "/api/building/places", { places: [{ id: t.key, room: form.elements.room.value }] });
  say(`${t.name} is in ${roomCalled(form.elements.room.value)}`);
  render();
  refresh();
};
FORMS["plan-name"] = async (form) => {
  building = await ask("PUT", "/api/building/names", { id: form.elements.id.value, name: form.elements.name.value });
  say("Saved");
  render();
};

// Turning a phone on its side, or making the window wider, changes how a floor is drawn.
let widening = null;
window.addEventListener("resize", () => { clearTimeout(widening); widening = setTimeout(() => { if (parts()[0] === "building") render(true); }, 150); });
// Before the next page is drawn, forget what was picked on the last one.
window.addEventListener("hashchange", () => { planMoving = ""; planThing = ""; planRoom = ""; looseAll = false; looseFloor = ""; }, { capture: true });
