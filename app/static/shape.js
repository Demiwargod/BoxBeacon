/*
  Box Beacon dashboard - Building, Shape: where the plan is drawn.

  What it does: a sheet of squares for each floor, with the rooms on it. A room
  is moved by dragging it and made bigger by its corner, or with the arrow keys
  (and Shift for its size). There are ready shapes to start from, rooms that
  were found in names to add, and a photo of a fire plan can be put faintly
  underneath to draw over. The photo stays in this browser: it isn't sent
  anywhere, not even to Box Beacon.

  Nothing is changed for anyone else until Save is pressed. What's been drawn
  so far is still there after looking at another page.
  What uses it: app/static/index.html.
  What it needs: building.js, loaded before it, and /api/building/floors.
*/
"use strict";

let sketch = null;        // what's being drawn: {floors, at: which floor, room: which is picked, before: [...] for Undo, start: how it was}
let sketchPhoto = "";     // the photo underneath, as text a picture can be made from
let dragging = null;      // the room under the finger or the mouse
const MOST_UNDO = 40, PHOTO_WIDE = 1400;
const METRES = [1, 2, 5]; // what one square can be
// The little drawing on each button.
const OUTLINES = { oblong: "M2 6h20v12H2z", l: "M4 3h7v10h10v8H4z", t: "M3 4h18v6h-5.5v11h-7V10H3z", u: "M3 3h6v11h6V3h6v18H3z", long: "M2 9h20v6H2z" };

const toHalf = (n) => Math.round(n * 2) / 2;
const between = (n, low, high) => Math.min(high, Math.max(low, n));
const copyOf = (floors) => JSON.parse(JSON.stringify(floors));
const newId = () => `r-${Math.random().toString(36).slice(2, 10)}`;
const floorNow = () => sketch.floors[sketch.at];
const roomNow = () => floorNow().rooms.find((r) => r.id === sketch.room);
/** Only what the server keeps about each floor and room. */
const bare = (floors) => floors.map((f) => ({ id: f.id, name: f.name, scale: f.scale, rooms: f.rooms.map(({ id, name, x, y, w, h }) => ({ id, name, x, y, w, h })) }));
const sketchChanged = () => JSON.stringify(sketch.floors) !== sketch.start;

/** Take a sheet out: the plan as it is, or an empty ground floor. */
function startSketch(second = "") {
  const floors = bare(building.floors.length ? building.floors : [{ id: "ground-floor", name: "Ground floor", scale: 1, rooms: [] }]);
  sketch = { floors, at: Math.max(0, floors.findIndex((f) => f.id === second)), room: "", before: [], start: JSON.stringify(floors) };
}

/** Change something, so that Undo can put it back. */
function sketchDo(change) {
  sketch.before = [...sketch.before.slice(1 - MOST_UNDO), JSON.stringify([sketch.floors, sketch.at, sketch.room])];
  change();
  render();
}

/** The rooms it has heard of that aren't on any of the sheets. */
function roomsLeft() {
  const there = new Set(sketch.floors.flatMap((f) => f.rooms.map((r) => r.name.toLowerCase())));
  return building.rooms_named.filter((name) => !there.has(name.toLowerCase()));
}
/** Names for the rooms of a floor that has none yet: the ones it has heard of, or the usual ones that aren't on another floor. */
function namesToStartWith() {
  const left = roomsLeft(), there = new Set(sketch.floors.flatMap((f) => f.rooms.map((r) => r.name)));
  if (left.length > 1) return left;
  const names = building.usual.filter((name) => !there.has(name));
  for (let n = 1; names.length < 6; n += 1) if (!there.has(`Room ${n}`)) names.push(`Room ${n}`);
  return names;
}

const inMetres = (squares) => +(squares * floorNow().scale).toFixed(1);
const sizeWords = (r) => `${inMetres(r.w)} × ${inMetres(r.h)} m`;

PAGES.shape = {
  /** Fetch the plan, unless somebody is in the middle of changing it. */
  async load() { if (!sketch || !(dragging || sketch.room || sketch.before.length || sketchChanged())) { await loadPlan(); startSketch(sketch ? floorNow().id : ""); } },
  draw() {
    if (!can.admin) return `<header class="head"><div><h1>Shape of the building</h1><p>Only an admin can change the plan.</p></div></header>`;
    if (!building || !sketch) return `<header class="head"><div><h1>Shape of the building</h1><p>Loading…</p></div></header>`;
    const [wide, high] = building.size, floor = floorNow(), room = roomNow(), changed = sketchChanged(), save = changed || building.draft; // saving a plan it made keeps it just as it is
    const known = roomsLeft(), full = floor.rooms.length >= building.most.rooms;
    const shapes = Object.entries(building.shapes).map(([key, name]) => `<button type="button" class="btn small" data-shape="${key}"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true"><path d="${OUTLINES[key] || OUTLINES.oblong}"/></svg>${esc(name)}</button>`).join("");
    const rooms = floor.rooms.map((r) => `<button type="button" class="s-room${r.id === sketch.room ? " picked" : ""}" data-sketch="${esc(r.id)}" style="${this.where(r)}" aria-pressed="${r.id === sketch.room}" aria-label="${esc(r.name)}, ${esc(sizeWords(r))}"><b>${esc(r.name)}</b><span>${esc(sizeWords(r))}</span></button>`).join("");
    const grip = room ? `<i class="s-grip" data-grip style="left:${((room.x + room.w) / wide) * 100}%;top:${((room.y + room.h) / high) * 100}%"></i>` : "";
    const photo = sketchPhoto ? `<img src="${esc(sketchPhoto)}" alt="Your photo, faint, under the rooms">` : "";
    const count = room ? building.things.filter((t) => t.at === room.id).length : 0;
    return `<header class="head"><div><p class="crumb"><a href="#building">Building</a></p><h1>Shape of the building</h1><p>Drag a room to move it, and its corner to make it bigger. Near enough is good enough.</p></div>
        <div class="buttons"><button type="button" class="btn" data-sketch-undo ${sketch.before.length ? "" : "disabled"}>Undo</button><button type="button" class="btn primary" data-sketch-save ${save ? "" : "disabled"}>${save || !building.floors.length ? "Save the plan" : "Saved"}</button></div></header>
      <section class="box bar-row" aria-label="Start with a shape"><b>Start with</b>${shapes}
        <label class="btn small">${picture("photo", 18)}${sketchPhoto ? "Another photo" : "Draw over a photo"}<input type="file" id="sketch-photo" accept="image/*" class="sr"></label>${sketchPhoto ? '<button type="button" class="btn small" data-sketch-no-photo>Take the photo away</button>' : ""}</section>
      <div class="b-both"${changed ? " data-changed" : ""}><section class="box b-plan" aria-label="The plan"><div class="bar-row">${sketch.floors.map((f, i) => `<button type="button" class="btn small" data-sketch-floor="${i}" aria-pressed="${i === sketch.at}">${esc(f.name)}</button>`).join("")}
          ${sketch.floors.length < building.most.floors ? '<button type="button" class="btn small dashed" data-sketch-new-floor>Add a floor</button>' : ""}<span class="note">Each square is ${plural(floor.scale, "metre")}</span></div>
        <div class="s-space"><div class="s-sheet" id="sketch" style="aspect-ratio:${wide} / ${high};background-size:${100 / wide}% ${100 / high}%">${photo}${rooms}${grip}</div></div>
        ${floor.rooms.length ? "" : `<p class="foot-note">No rooms yet. Press one of the shapes above, or add a room.</p>`}</section>
      <aside class="b-stack">${room ? `<section class="box pad b-stack"><h2>${esc(room.name)}</h2><div class="form"><label>Name<input type="text" id="sketch-name" value="${esc(room.name)}" maxlength="40" autocomplete="off"></label></div>
          <dl class="facts"><div><dt>Size</dt><dd>${esc(sizeWords(room))}</dd></div><div><dt>What's in it</dt><dd>${plural(count, "thing")}</dd></div></dl><button type="button" class="btn" data-sketch-away>Take this room away</button></section>` : ""}
        <section class="box pad b-stack"><h2>Rooms it knows about</h2><p class="note">${known.length ? "Box Beacon found these in what your things are called, or in Home Assistant. Press one to put it on the plan." : sketch.floors.some((f) => f.rooms.length) ? "Every room Box Beacon has heard of is on the plan." : "Box Beacon finds them in what your things are called, like \"Kitchen radio\", and in Home Assistant. There are none yet."}</p>
          <div class="chips">${full ? "" : `${known.map((name) => `<button type="button" class="btn small" data-sketch-add="${esc(name)}">+ ${esc(name)}</button>`).join("")}<button type="button" class="btn small dashed" data-sketch-add="">+ Another room</button>`}</div></section>
        <section class="box pad b-stack"><h2>This floor</h2><div class="form"><label>Name<input type="text" id="sketch-floor-name" value="${esc(floor.name)}" maxlength="40" autocomplete="off"></label>
          <label>Each square is<select id="sketch-scale">${METRES.map((m) => `<option value="${m}"${m === floor.scale ? " selected" : ""}>${plural(m, "metre")}</option>`).join("")}</select></label></div>
          ${sketch.floors.length > 1 ? '<button type="button" class="btn" data-sketch-floor-away>Take this floor away</button>' : ""}</section>
        <p class="note">Most offices have a fire plan on the wall. Take a photo of it, press "Draw over a photo", and put the rooms on top. The photo stays in this browser.</p>
        ${!building.draft && building.floors.length ? '<p class="note"><button type="button" class="text" data-sketch-again>Go back to the plan Box Beacon makes from names</button></p>' : ""}</aside></div>`;
  },
  /** Where a room is on the sheet, in hundredths of it. */
  where: (r) => `left:${(r.x / building.size[0]) * 100}%;top:${(r.y / building.size[1]) * 100}%;width:${(r.w / building.size[0]) * 100}%;height:${(r.h / building.size[1]) * 100}%`,
};

/** A room moved or resized by some squares, kept on the sheet. */
function shifted(r, across, down, sizing) {
  const [wide, high] = building.size;
  return sizing ? { ...r, w: between(toHalf(r.w + across), 1.5, wide - r.x), h: between(toHalf(r.h + down), 1.5, high - r.y) }
    : { ...r, x: between(toHalf(r.x + across), 0, wide - r.w), y: between(toHalf(r.y + down), 0, high - r.h) };
}
const swapRoom = (room) => { floorNow().rooms = floorNow().rooms.map((r) => (r.id === room.id ? room : r)); };

/** Somewhere for a new room: the first space that's big enough, or the middle when there's none. */
function spaceForRoom(rooms) {
  const [wide, high] = building.size;
  for (const [w, h] of [[6, 5], [5, 4], [4, 3], [3, 3]]) {
    for (let y = 0; y + h <= high; y += 1) for (let x = 0; x + w <= wide; x += 1) if (rooms.every((r) => x >= r.x + r.w || r.x >= x + w || y >= r.y + r.h || r.y >= y + h)) return { x, y, w, h };
  }
  return { x: (wide - 5) / 2, y: (high - 4) / 2, w: 5, h: 4 };
}

/** Make a photo small enough to draw with, here in the browser. */
async function readPhoto(file) {
  const text = await new Promise((done, failed) => { const reader = new FileReader(); reader.onload = () => done(reader.result); reader.onerror = failed; reader.readAsDataURL(file); });
  const image = new Image();
  await new Promise((done, failed) => { image.onload = done; image.onerror = failed; image.src = text; });
  const sheet = document.createElement("canvas"), size = Math.min(1, PHOTO_WIDE / image.naturalWidth);
  sheet.width = Math.max(1, Math.round(image.naturalWidth * size));
  sheet.height = Math.max(1, Math.round(image.naturalHeight * size));
  sheet.getContext("2d").drawImage(image, 0, 0, sheet.width, sheet.height);
  return sheet.toDataURL("image/jpeg", 0.8);
}

// ------------------------------------------------------------------ dragging
document.addEventListener("pointerdown", (ev) => {
  const sheet = ev.target.closest?.("#sketch"), grip = ev.target.closest?.("[data-grip]"), pressed = ev.target.closest?.("[data-sketch]");
  if (!sheet || ev.button || !(grip || pressed)) return;
  ev.preventDefault();
  const id = grip ? sketch.room : pressed.dataset.sketch, from = floorNow().rooms.find((r) => r.id === id);
  dragging = { id, from, now: from, sizing: Boolean(grip), x: ev.clientX, y: ev.clientY, square: sheet.getBoundingClientRect().width / building.size[0] };
  if (sketch.room !== id) { sketch.room = id; render(); }
  document.querySelector(`[data-sketch="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
});
document.addEventListener("pointermove", (ev) => {
  if (!dragging) return;
  const { from, square, sizing } = dragging, room = shifted(from, (ev.clientX - dragging.x) / square, (ev.clientY - dragging.y) / square, sizing);
  dragging.now = room;
  // Only the room itself is moved until it's let go: drawing the whole page again sixty times a second would stutter.
  const box = document.querySelector(`[data-sketch="${CSS.escape(room.id)}"]`), grip = document.querySelector("[data-grip]");
  if (box) { box.style.cssText = PAGES.shape.where(room); box.lastElementChild.textContent = sizeWords(room); }
  if (grip) { grip.style.left = `${((room.x + room.w) / building.size[0]) * 100}%`; grip.style.top = `${((room.y + room.h) / building.size[1]) * 100}%`; }
});
/** Let go of a room: that's where it is now. */
function letGo() {
  if (!dragging) return;
  const { from, now } = dragging;
  dragging = null;
  if (JSON.stringify(from) !== JSON.stringify(now)) sketchDo(() => swapRoom(now));
}
document.addEventListener("pointerup", letGo);
document.addEventListener("pointercancel", letGo);
document.addEventListener("touchmove", (ev) => { if (dragging) ev.preventDefault(); }, { passive: false }); // the page stays still under a finger that's moving a room

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && ["sketch-name", "sketch-floor-name"].includes(ev.target.id)) ev.target.blur(); // takes the name
  const step = { ArrowLeft: [-0.5, 0], ArrowRight: [0.5, 0], ArrowUp: [0, -0.5], ArrowDown: [0, 0.5] }[ev.key], pressed = ev.target.closest?.("[data-sketch]");
  if (!pressed) return;
  const room = floorNow().rooms.find((r) => r.id === pressed.dataset.sketch);
  if (step) { ev.preventDefault(); sketchDo(() => { sketch.room = room.id; swapRoom(shifted(room, ...step, ev.shiftKey)); }); }
  if (ev.key === "Delete" || ev.key === "Backspace") { ev.preventDefault(); sketchDo(() => { floorNow().rooms = floorNow().rooms.filter((r) => r !== room); sketch.room = ""; }); }
});

// ------------------------------------------------------------------ what the buttons do
document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  if (!sketch || parts()[0] !== "building" || parts()[1] !== "shape") return;
  const pressed = on("sketch"); // the keyboard's way of picking one: a finger or a mouse already has
  if (pressed) { if (sketch.room !== pressed.dataset.sketch) { sketch.room = pressed.dataset.sketch; render(); } return; }
  const shape = on("shape");
  if (shape) {
    const floor = floorNow(), names = floor.rooms.length ? floor.rooms.map((r) => r.name) : namesToStartWith();
    const answer = await tryTo("POST", "/api/building/shape", { shape: shape.dataset.shape, names });
    // A room that was there keeps its id, and so whatever was put in it.
    if (answer) sketchDo(() => { const ids = new Map(floor.rooms.map((r) => [r.name, r.id])); floor.rooms = answer.rooms.map((r) => ({ id: ids.get(r.name) || newId(), ...r })); sketch.room = ""; });
    return;
  }
  const floorButton = on("sketch-floor");
  if (floorButton) { sketch.at = Number(floorButton.dataset.sketchFloor); sketch.room = ""; render(); return; }
  if (on("sketch-new-floor")) {
    const names = ["Ground floor", "First floor", "Second floor", "Third floor", "Basement", "Outside"], name = names.find((n) => !sketch.floors.some((f) => f.name === n)) || `Floor ${sketch.floors.length + 1}`;
    sketchDo(() => { sketch.floors.push({ id: newId(), name, scale: floorNow().scale, rooms: [] }); sketch.at = sketch.floors.length - 1; sketch.room = ""; });
    return;
  }
  if (on("sketch-floor-away")) {
    if (floorNow().rooms.length && !confirm(`Take ${floorNow().name} away, with its ${plural(floorNow().rooms.length, "room")}?`)) return;
    sketchDo(() => { sketch.floors.splice(sketch.at, 1); sketch.at = 0; sketch.room = ""; });
    return;
  }
  const add = on("sketch-add");
  if (add) {
    sketchDo(() => { const room = { id: newId(), name: add.dataset.sketchAdd || "New room", ...spaceForRoom(floorNow().rooms) }; floorNow().rooms.push(room); sketch.room = room.id; });
    if (!add.dataset.sketchAdd) document.getElementById("sketch-name")?.select();
    return;
  }
  if (on("sketch-away")) { sketchDo(() => { floorNow().rooms = floorNow().rooms.filter((r) => r.id !== sketch.room); sketch.room = ""; }); return; }
  if (on("sketch-undo")) { [sketch.floors, sketch.at, sketch.room] = JSON.parse(sketch.before.pop()); render(); return; }
  if (on("sketch-no-photo")) { sketchPhoto = ""; render(); return; }
  if (on("sketch-again")) {
    if (!confirm("Go back to the plan made from names? The rooms you drew, and where you put things, are forgotten.")) return;
    const answer = await tryTo("DELETE", "/api/building/floors", null, "Back to the plan made from names");
    if (answer) { building = answer; startSketch(); render(); refresh(); }
    return;
  }
  if (on("sketch-save")) {
    const here = floorNow().id, answer = await tryTo("PUT", "/api/building/floors", { floors: bare(sketch.floors) }, "Saved");
    if (answer) { building = answer; sketch = null; location.hash = `building/${encodeURIComponent(here)}`; refresh(); }
  }
});

document.addEventListener("change", async (ev) => {
  if (!sketch) return;
  const { id, value } = ev.target;
  if (id === "sketch-name" && value.trim()) sketchDo(() => { roomNow().name = value.trim(); });
  if (id === "sketch-floor-name" && value.trim()) sketchDo(() => { floorNow().name = value.trim(); });
  if (id === "sketch-scale") sketchDo(() => { floorNow().scale = Number(value); });
  if (id === "sketch-photo" && ev.target.files[0]) {
    try { sketchPhoto = await readPhoto(ev.target.files[0]); render(); } catch { say("That isn't a picture this browser can open. Try a JPEG or PNG.", true); }
  }
});
// A sheet nothing was changed on is put away, so it's drawn from the latest plan next time.
window.addEventListener("hashchange", () => { if (sketch && !(parts()[0] === "building" && parts()[1] === "shape") && !sketchChanged()) sketch = null; }, { capture: true });
// Closing the page would lose what hasn't been saved, so the browser asks first.
window.addEventListener("beforeunload", (ev) => { if (sketch && sketchChanged()) ev.preventDefault(); });
