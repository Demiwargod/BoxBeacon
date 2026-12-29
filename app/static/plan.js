/*
  Box Beacon - a floor of the building, seen from above.

  What it does: draws the rooms as boxes, with a picture for everything in
  them, coloured by whether it's on, off, fine or in trouble. A room with a
  light on is yellow. The dashboard and the wall screen both use it, so a floor
  looks the same on each. On a phone there's only space for a dot for each
  thing.

  The server works out where everything goes (app/floor_plans.py), in squares.
  Nothing here writes a style into the page, because the wall screen's safety
  rules don't allow it: settlePlan() puts each thing in its place afterwards.
  What uses it: app/static/building.js and app/static/wall.js.
  What it needs: circle.js, pictures.js and front.js, loaded before it, and
  plan.css for the look.
*/
"use strict";

const BIGGEST_SQUARE = 46; // how wide a square of the plan gets on a page, in pixels. A building with one room shouldn't fill it
const USUAL_SQUARE = 1.95; // how wide one is when the writing on the plan is its usual size, as a share of that size
const LEAST_SQUARE = 1.35; // the same, when there's only just space for names. With less than this there are dots
const DOT = 15;            // pixels: a dot on a phone, with the space after it
const LOW = 2.6;           // squares: in a room lower than this, such as a hall, the dots go beside its name
const LETTER = 0.6;        // how wide a letter of a room's name is, as a share of its size
const LEAST_NAME = 10;     // pixels: no name on a phone is written smaller than this

/** Watts, the way they're said: "38 W", "1,920 W", "10.4 kW". Nothing for less than half a watt. */
const power = (watts) => (watts === undefined || watts === null || watts < 0.5 ? "" : watts >= 10000 ? `${(watts / 1000).toFixed(1)} kW` : `${Math.round(watts).toLocaleString()} W`);

/**
 * How something is, as [its look, its words]: ["on", "On · 38 W"], ["down", "Not answering"].
 * The looks are on, off, ok, warn, down, purple and away, and plan.css has their colours.
 */
function howItIs(thing) {
  const { stage, on } = thing;
  if (stage === "down" || stage === "offline") return [stage === "down" ? "down" : "away", thing.group === "smart" ? "Not answering" : WORD[stage]];
  if (stage === "unknown") return ["away", "Not known"];
  if (stage === "crit" || stage === "purple") return [stage === "crit" ? "down" : "purple", WORD[stage]];
  if (stage === "warn") return ["warn", thing.left_on ? `On for ${Math.floor(thing.left_on.for / 3600)} h` : thing.long ? "On too long" : WORD.warn];
  if (on === null || on === undefined) return ["ok", "OK"];
  return on ? ["on", ["On", power(thing.watts)].filter(Boolean).join(" · ")] : ["off", "Off"];
}

/** What something is called inside its own room: in the stock room, "Stock room light" is only "Light". */
function calledIn(room, name) {
  const rest = name.toLowerCase().startsWith(`${room.toLowerCase()} `) ? name.slice(room.length).trim() : "";
  return rest.length > 1 ? rest[0].toUpperCase() + rest.slice(1) : name;
}

/** The space a floor's rooms take up on its sheet, as [left, top, wide, high] in squares, so none of the page is wasted on what's empty. */
function spaceOf(floor) {
  const left = Math.min(...floor.rooms.map((r) => r.x)), top = Math.min(...floor.rooms.map((r) => r.y));
  return [left, top, Math.max(...floor.rooms.map((r) => r.x + r.w)) - left, Math.max(...floor.rooms.map((r) => r.y + r.h)) - top];
}

/**
 * One floor.
 *   thingOf(spot)  what's at a spot, or nothing when it says how many more there are
 *   inside(room)   everything in a room, for the dots on a phone
 *   small          a dot for each thing, instead of its picture and name. `square` is then how wide a square is, in pixels
 *   missing(room)  how many of them inside() leaves out
 *   press          rooms and things can be pressed
 *   chosen, room   what's picked
 *   dim(thing)     true for what's faded, because it isn't what someone asked to see
 *   look(thing)    its look and its words, when they aren't how it is
 */
function drawPlan(floor, { thingOf, inside, missing = () => 0, small = false, square = 14, press = false, chosen = "", room: picked = "", dim = () => false, look: lookOf = howItIs }) {
  const [left, top, wide, high] = spaceOf(floor), tag = press ? 'button type="button"' : "div", end = press ? "button" : "div";
  const at = (...where) => `data-at="${where.map((n) => +n.toFixed(2)).join(" ")}"`;
  const dots = (room) => {
    const across = Math.floor((room.w * square - 10) / DOT), lines = Math.ceil((room.name.length * 6.6) / Math.max(20, room.w * square - 10)), after = room.h < LOW ? Math.floor((room.name.length * 6.6) / DOT) + 1 : 0;
    const fits = Math.max(1, after ? across - after : across * Math.max(1, Math.floor((room.h * square - 5 - lines * 14) / DOT))); // there's always a row: a long name makes way for it
    const all = inside(room).sort((a, b) => isProblem(b) - isProblem(a)), show = all.length > fits || missing(room) ? all.slice(0, Math.max(1, fits - 2)) : all, more = all.length - show.length + missing(room); // the number needs the space of two
    return `<span class="p-dots">${show.map((t) => `<i class="p-dot ${howItIs(t)[0]}"></i>`).join("")}${more ? `+${more}` : ""}</span>`;
  };
  const rooms = floor.rooms.map((r) => `<${tag} class="p-room${r.lit ? " lit" : ""}${r.h < LOW ? " low" : ""}${picked === r.id ? " picked" : ""}" data-room="${esc(r.id)}" ${at(r.x - left, r.y - top, r.w, r.h)}><b>${esc(r.name)}</b>${small ? dots(r) : ""}</${end}>`).join("");
  const things = small ? "" : floor.spots.map((spot) => {
    const thing = thingOf(spot), room = floor.rooms.find((r) => r.id === spot.room), x = spot.x - left, y = spot.y - top;
    if (!thing) return `<${tag} class="p-more" data-room="${esc(room.id)}" ${at(x, y)} title="Everything in ${esc(room.name)}">+${room.more}</${end}>`;
    const [look, words] = lookOf(thing), full = `${thing.name}: ${words}`;
    return `<${tag} class="p-thing ${look} p-${esc(room.how)}${chosen && chosen === thing.key ? " picked" : ""}${dim(thing) ? " dim" : ""}" data-thing="${esc(thing.key)}" ${at(x, y, ...(room.how === "small" ? [] : [spot.w]))} title="${esc(full)}"${press ? ` aria-label="${esc(full)}"` : ""}>
      <i${thing.stage === "down" && thing.group !== "smart" ? ' class="flash"' : ""}>${picture(thing.icon)}</i><b>${esc(calledIn(room.name, thing.name))}</b><span>${esc(words)}</span></${end}>`;
  }).join("");
  return `<div class="plan${small ? " small" : ""}" data-size="${wide} ${high}">${rooms}${things}</div>`;
}

/** On a phone, make a room's name fit: a little smaller when its longest word is too wide, and cut short when the dots need the space. */
function fitName(room) {
  const name = room.firstElementChild, dots = room.querySelector(".p-dots"), around = parseFloat(getComputedStyle(room).paddingTop) * 2 + 2;
  name.style.fontSize = ""; // as it was, in case the phone has been turned round
  const longest = Math.max(...name.textContent.split(/\s+/).map((word) => word.length)), wide = room.clientWidth - parseFloat(getComputedStyle(room).paddingLeft) * 2;
  const size = Math.max(LEAST_NAME, Math.min(parseFloat(getComputedStyle(name).fontSize), wide / (longest * LETTER)));
  name.style.fontSize = `${size}px`;
  name.style.webkitLineClamp = Math.max(1, Math.floor((room.clientHeight - around - dots.offsetHeight) / parseFloat(getComputedStyle(name).lineHeight)));
}

/** Put every room and thing where it goes. With `fit` the whole floor fits in the box it's in; otherwise it's as wide as the box. */
function settlePlan(root, fit = false) {
  const writing = parseFloat(getComputedStyle(document.documentElement).fontSize);
  for (const plan of root.querySelectorAll(".plan")) {
    const [wide, high] = plan.dataset.size.split(" ").map(Number), box = plan.parentElement;
    plan.style.aspectRatio = `${wide} / ${high}`;
    plan.style.width = fit ? `${Math.floor(Math.min(box.clientWidth / wide, box.clientHeight / high) * wide)}px` : `min(100%, ${wide * BIGGEST_SQUARE}px)`;
    // The writing and the pictures grow with the plan, so names have the same space whatever the size of the screen.
    if (!plan.classList.contains("small")) plan.style.fontSize = `${Math.min(fit ? 2.2 : 1.2, plan.clientWidth / wide / writing / USUAL_SQUARE).toFixed(3)}rem`;
    for (const one of plan.querySelectorAll("[data-at]")) {
      const [x, y, w, h] = one.dataset.at.split(" ").map(Number);
      one.style.left = `${(x / wide) * 100}%`;
      one.style.top = `${(y / high) * 100}%`;
      if (w) one.style.width = `${(w / wide) * 100}%`;
      if (h) one.style.height = `${(h / high) * 100}%`;
    }
    if (plan.classList.contains("small")) plan.querySelectorAll(".p-room").forEach(fitName);
  }
}

/** What the colours mean, for beside the plan. */
const planKey = (small = false) => [["on", "On"], ["off", "Off"], ...(small ? [["ok", "OK"], ["warn", "Warning"], ["down", "Not answering"]] : [])].map(([look, word]) => `<span><i class="p-dot ${look}"></i>${word}</span>`).join("") + '<span><i class="p-lit"></i>Lights on</span>';
