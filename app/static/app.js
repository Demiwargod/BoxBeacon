/*
  Box Beacon dashboard - the menu, the everyday pages, and what every page shares.

  What it does: asks the server for the latest state every few seconds and
  redraws the open page. This file has the Overview's searching and filtering
  (front.js draws it, and the wall screen with it), a page for each area
  (Network, Hardware...) and the page for one device, with its graphs. Plain
  JavaScript, no build step.

  The address after # says which page is open, so Back, bookmarks and links in
  emails work: #overview, #hardware, #hardware/server, #device/agent:pi5,
  #network/switch/switch:core, #issues/12, #cloud/costs, #settings/history.

  What uses it: app/static/index.html.
  What it needs: circle.js and front.js, loaded before it. The others, loaded
  after it, add their own pages to PAGES. The server's /api/state, /api/events
  and /api/history, all behind the login.
*/
"use strict";

// The stages' words, colours and order, esc(), lasted(), clock(), until() and the circle come from circle.js;
// status labels, plural(), the 24-hour bars and the front page's boxes from front.js.

// Simple line pictures for the menu, the areas and the types (drawn here, no brand logos).
const PICTURES = {
  overview: '<circle cx="12" cy="12" r="9"/><circle cx="9" cy="10" r="2"/><circle cx="15" cy="9" r="1.4"/><circle cx="14" cy="15" r="2.6"/><circle cx="8.5" cy="15.5" r="1.2"/>',
  router: '<rect x="3" y="12" width="18" height="7" rx="2"/><path d="M7 12V5M17 12V5"/><circle cx="7.5" cy="15.5" r=".8"/><circle cx="10.5" cy="15.5" r=".8"/>',
  firewall: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
  switch: '<rect x="2.5" y="7" width="19" height="10" rx="2"/><path d="M6 13v-2M9 13v-2M12 13v-2M15 13v-2M18 13v-2"/>',
  map: '<circle cx="12" cy="12" r="2.6"/><circle cx="12" cy="3.8" r="1.6"/><circle cx="19.5" cy="8" r="1.6"/><circle cx="18" cy="18.5" r="1.6"/><circle cx="6" cy="18.5" r="1.6"/><circle cx="4.5" cy="8" r="1.6"/><path d="M12 9.4V5.4M14.3 10.7l3.7-2M13.9 13.9l3 3.4M10.1 13.9l-3 3.4M9.7 10.7L6 8.7"/>',
  pen: '<path d="M4 20l1-4.5L16 4.5l3.5 3.5L8.5 19z"/><path d="M13.5 7l3.5 3.5"/>',
  wifi: '<path d="M2.5 9a14 14 0 0 1 19 0M5.5 12.5a9.5 9.5 0 0 1 13 0M8.6 16a5 5 0 0 1 6.8 0"/><circle cx="12" cy="19" r="1.2"/>',
  storage: '<ellipse cx="12" cy="5.5" rx="8" ry="2.8"/><path d="M4 5.5v13c0 1.5 3.6 2.8 8 2.8s8-1.3 8-2.8v-13"/><path d="M4 12c0 1.5 3.6 2.8 8 2.8s8-1.3 8-2.8"/>',
  computer: '<rect x="2.5" y="4" width="19" height="12.5" rx="2"/><path d="M8.5 20.5h7M12 16.5v4"/>',
  server: '<rect x="3.5" y="3.5" width="17" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="17" height="7" rx="1.5"/><circle cx="7.5" cy="7" r=".9"/><circle cx="7.5" cy="17" r=".9"/><path d="M12 7h5M12 17h5"/>',
  camera: '<path d="M3 8h12v8H3z"/><path d="M15 11l6-3v8l-6-3"/><circle cx="7" cy="12" r="1.6"/>',
  recorder: '<rect x="2.5" y="10" width="19" height="9" rx="2"/><circle cx="7" cy="14.5" r="1.6"/><path d="M11.5 14.5h6"/><path d="M8 10l2-5h4l2 5"/>',
  ups: '<rect x="3" y="6" width="16" height="13" rx="2"/><path d="M19 10.5h2v4h-2"/><path d="M11.5 8.5L8.5 13h4l-3 4.5"/>',
  mobile: '<rect x="7" y="2.5" width="10" height="19" rx="2.2"/><path d="M10.5 18.5h3"/>',
  tablet: '<rect x="4.5" y="2.5" width="15" height="19" rx="2"/><path d="M10.5 18.5h3"/>',
  phone: '<path d="M3 10.6c0-7.4 18-7.4 18 0v1.9h-4.6V9.8a14 14 0 0 0-8.8 0v2.7H3z"/><path d="M8 12.5h8l2.4 8H5.6z"/><circle cx="12" cy="16.5" r="1.7"/>',
  printer: '<path d="M7 9V3.5h10V9"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M7 14h10v6.5H7z"/>',
  printer3d: '<path d="M4 3.5h16v17H4zM4 8h16M12 8v2.5"/><path d="M10.2 10.5h3.6L12 13.3z"/><path d="M8 17.3h8"/>',
  plug: '<path d="M8.5 3v5M15.5 3v5M6 8h12v3.5a6 6 0 0 1-12 0zM12 17.5V21"/>',
  smartswitch: '<rect x="4.5" y="3" width="15" height="18" rx="2"/><rect x="9" y="7" width="6" height="10" rx="1.2"/><path d="M9 12h6"/>',
  light: '<path d="M8.7 14.6a6.3 6.3 0 1 1 6.6 0v2.9H8.7zM10 20.7h4"/>',
  doorbell: '<rect x="7" y="2.5" width="10" height="19" rx="3"/><circle cx="12" cy="8" r="2"/><circle cx="12" cy="15.8" r="1.8"/>',
  alarm: '<path d="M6.5 10a5.5 5.5 0 0 1 11 0c0 4 1.5 5.5 1.5 5.5H5S6.5 14 6.5 10zM10 19a2.2 2.2 0 0 0 4 0"/>',
  heating: '<path d="M10 13.8V5a2 2 0 0 1 4 0v8.8a4 4 0 1 1-4 0zM12 9v7"/>',
  energy: '<path d="M13 2.5L5 13.5h6L10 21.5l8-11h-6z"/>',
  speaker: '<rect x="5.5" y="2.5" width="13" height="19" rx="2"/><circle cx="12" cy="14.5" r="3.6"/><circle cx="12" cy="6.8" r="1.2"/>',
  tv: '<rect x="2.5" y="4.5" width="19" height="13" rx="1.5"/><path d="M7 20.5h10"/>',
  hub: '<circle cx="12" cy="12" r="2.2"/><path d="M7.6 7.6a6.2 6.2 0 0 0 0 8.8M16.4 7.6a6.2 6.2 0 0 1 0 8.8M4.8 4.8a10.2 10.2 0 0 0 0 14.4M19.2 4.8a10.2 10.2 0 0 1 0 14.4"/>',
  appliance: '<rect x="4" y="2.5" width="16" height="19" rx="2"/><circle cx="12" cy="13.5" r="4.6"/><path d="M7.5 6h3"/><circle cx="16.2" cy="6" r=".8"/>',
  smart: '<rect x="7" y="7" width="10" height="10" rx="1.6"/><path d="M10 7V4M14 7V4M10 20v-3M14 20v-3M7 10H4M7 14H4M20 10h-3M20 14h-3"/>',
  container: '<path d="M12 3l8 4.3v9.4L12 21l-8-4.3V7.3z"/><path d="M4 7.3l8 4.3 8-4.3M12 11.6V21"/>',
  internet: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"/>',
  web: '<rect x="2.5" y="4" width="19" height="16" rx="2"/><path d="M2.5 8.5h19"/><path d="M7 14l2-2-2-2M11 15h5"/>',
  building: '<rect x="4.5" y="3" width="15" height="18" rx="1.5"/><path d="M8.5 7h2M13.5 7h2M8.5 11h2M13.5 11h2M8.5 15h2M13.5 15h2"/><path d="M10.5 21v-3h3v3"/>',
  apps: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.6"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.6"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.6"/>',
  backup: '<path d="M20 12a8 8 0 1 1-2.3-5.6"/><path d="M20 4v4h-4"/><path d="M12 8v4l3 2"/>',
  cloud: '<path d="M7 18.5a4.5 4.5 0 0 1-.6-9A6 6 0 0 1 18 10.6a4 4 0 0 1-.6 7.9z"/>',
  other: '<circle cx="5.5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="18.5" cy="12" r="1.6"/>',
  issues: '<path d="M4 5h16a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 20 17h-9l-4.5 4v-4H4a1.5 1.5 0 0 1-1.5-1.5v-9A1.5 1.5 0 0 1 4 5z"/><path d="M12 8v3.5M12 14v.1"/>',
  maintenance: '<rect x="3" y="4.5" width="18" height="16" rx="2"/><path d="M3 9.5h18M8 2.5v4M16 2.5v4M12 12.5v3l2 1.2"/>',
  new: '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
  report: '<path d="M6 2.8h8.5L19 7.3v13.9H6z"/><path d="M14 3v5h5M9 12.5h7M9 16.5h5"/>',
  certificate: '<path d="M12 3l8 3v5.5c0 4.8-3.3 8-8 9.7-4.7-1.7-8-4.9-8-9.7V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
  settings: '<path d="M3 7h9M18 7h3M3 17h3M12 17h9"/><circle cx="15" cy="7" r="2.6"/><circle cx="9" cy="17" r="2.6"/>',
  mute: '<path d="M6.5 10a5.5 5.5 0 0 1 11 0c0 4 1.5 5.5 1.5 5.5H5S6.5 14 6.5 10zM10 19a2.2 2.2 0 0 0 4 0M4 4l16 16"/>',
  find: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L20.5 20.5"/>',
  lock: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
  back: '<path d="M14.5 5.5L8 12l6.5 6.5"/>',
  fold: '<path d="M9 5.5l6.5 6.5L9 18.5"/>',
};

// What to do when an area is empty.
const HELP = {
  network: "Connect your UniFi network in Settings, or find printers, switches and more in New devices.",
  hardware: "Add Windows PCs, Macs, Pis and printers in New devices, or a QNAP in Settings.",
  phones: "Add phones and tablets in New devices.",
  cctv: "Add cameras and recorders in New devices.",
  iot: "Smart plugs, doorbells, alarms and the rest turn up here once Box Beacon has looked at your network.",
  internet: "Connect UniFi for internet health, or add a website in Certificates.",
  software: "Connect Home Assistant in Settings. Docker containers appear by themselves, from the agent on each Pi or Linux machine.",
  other: "Devices Box Beacon couldn't place. Choose their type in Settings, Device types.",
};

let state = null;         // the latest answer from /api/state
let events = [];          // the latest changes
let pageVersion = null;   // the version this page was loaded from; if the server's changes, an update has finished
let timer = null;
let searchText = "";
let stageFilter = "";     // the Overview tile that's pressed: "", "down", "crit", "warn", "ok" or "offline"
let showAll = false;      // true when the Overview lists every problem, not just the worst few
let areaShow = "all";     // an area's list: "all", "problems" or "offline"
let popOpen = "";         // which Mute button has its little window open
const unfolded = new Set(); // the groups in lists that have been opened, e.g. "iot|Meross smart plugs"

/** Every page by the first part of its address. Each has draw(parts), and perhaps load(parts) and after(parts). */
const PAGES = {};

// ------------------------------------------------------------------ small helpers used everywhere
/** A line picture, e.g. picture("storage"). */
const picture = (name, size = 18) =>
  `<svg class="icon" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
     stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PICTURES[name] || PICTURES.other}</svg>`;

/** "Today 10:42", "Yesterday 17:20" or "21 Dec", with the time for anything this week. */
function when(ts) {
  const d = new Date(ts * 1000), time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86400000);
  if (days === 0) return `Today ${time}`;
  if (days === 1) return `Yesterday ${time}`;
  const date = d.toLocaleDateString([], { day: "numeric", month: "short", ...(Math.abs(days) > 300 ? { year: "numeric" } : {}) });
  return days > 1 && days < 7 ? `${date} ${time}` : date;
}
/** The same, for the middle of a sentence: "today 14:02", but still "25 Dec". */
const whenInside = (ts) => when(ts).replace(/^(Today|Yesterday)/, (word) => word.toLowerCase());

/** Turn a time (seconds since 1970) into "5m ago" style text. */
function ago(ts) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

/** Bytes as "172 MB". */
function bytes(n) {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1000 && i < units.length - 1) { n /= 1024; i += 1; }
  return `${n >= 100 || i < 2 ? Math.round(n) : n.toFixed(1)} ${units[i]}`;
}

/** What the person signed in may do. The server checks too: this only decides which buttons to show. */
const can = {
  /** Admins: Settings, and adding things. */
  get admin() { return state?.user?.role === "admin"; },
  /** Admins and power users: issues, mutes and maintenance. */
  get change() { return can.admin || state?.user?.role === "power"; },
};

/** Ask the server for something, or send it a change. Throws with the server's own words if it says no. */
async function ask(method, url, body) {
  const reply = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  if (reply.status === 401) location.reload(); // signed out: reloading goes to the sign-in page
  const answer = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(answer.detail || `Box Beacon answered with error ${reply.status}`);
  return answer;
}

let sayTimer = null;
/** A short message at the bottom of the screen, read out by screen readers. */
function say(text, wrong = false) {
  const box = document.getElementById("said");
  box.textContent = text;
  box.className = wrong ? "said crit" : "said";
  box.hidden = false;
  clearTimeout(sayTimer);
  sayTimer = setTimeout(() => { box.hidden = true; }, wrong ? 9000 : 4500);
}

/** Do something that might be refused, and say how it went. Returns the answer, or null. */
async function tryTo(method, url, body, done) {
  try {
    const answer = await ask(method, url, body);
    if (done) say(done);
    return answer;
  } catch (err) {
    say(err.message, true);
    return null;
  }
}

/** Open the window with a form in it. */
function openWindow(title, body) {
  const box = document.getElementById("window");
  document.getElementById("window-body").innerHTML = `<h2 id="window-title">${esc(title)}</h2>${body}`;
  if (!box.open) box.showModal();
}
const closeWindow = () => document.getElementById("window").close();
/** Show what's wrong inside the open window. */
function windowProblem(text) {
  const body = document.getElementById("window-body");
  body.querySelector(".wrong")?.remove();
  body.querySelector(".form .buttons:last-child")?.insertAdjacentHTML("beforebegin", `<p class="wrong" role="alert">${esc(text)}</p>`);
}

/** Copy text, even on a plain http:// address where the browser's clipboard isn't allowed. */
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const box = document.createElement("textarea");
    box.value = text;
    box.setAttribute("readonly", "");
    box.style.cssText = "position:fixed;opacity:0";
    (document.querySelector("dialog[open]") || document.body).append(box);
    box.select();
    const copied = document.execCommand("copy");
    box.remove();
    return copied;
  }
}
/** A line to paste somewhere else, with a Copy button. */
const codeLine = (text) => `<span class="line-of-code"><code>${esc(text)}</code><button type="button" class="btn" data-copy>Copy</button></span>`;

/** The Mute button and its little window. `kind` and `id` say what it mutes; `quiet` is why it's quiet now, if it is. */
function muteButton(kind, id, quiet) {
  if (!can.change) return quiet ? pill("info", `Quiet until ${until(quiet.until)}`) : "";
  if (quiet?.how === "maintenance") return `<a class="btn" href="#maintenance">${picture("maintenance", 16)}In maintenance until ${until(quiet.until)}</a>`;
  if (quiet) return `<button type="button" class="btn" aria-pressed="true" data-unmute="${quiet.id}">${picture("mute", 16)}Muted until ${until(quiet.until)}. Unmute</button>`;
  const key = `${kind}:${id}`, open = popOpen === key;
  const sheet = open ? `<div class="sheet" data-key="${esc(key)}"><h3>Mute alerts for</h3>
      <div class="hours">${[1, 2, 4, 8].map((h) => `<button type="button" class="btn" data-mute-hours="${h}" data-kind="${esc(kind)}" data-id="${esc(id)}">${h} h</button>`).join("")}</div>
      <p class="note">8 hours at most. If it's still wrong then, the alert comes back by itself.</p></div>` : "";
  return `<div class="pop"><button type="button" class="btn" id="mute-button" aria-expanded="${open}" data-pop="${esc(key)}">${picture("mute", 16)}Mute</button>${sheet}</div>`;
}

/** A list sorted into groups: a Map from each group's name to what's in it, in the order they were found. */
function groupBy(list, nameOf) {
  const groups = new Map();
  for (const item of list) { const name = nameOf(item); groups.set(name, [...(groups.get(name) || []), item]); }
  return groups;
}
/** A group's name in a list. Pressing it shows or hides what's in it. */
const foldButton = (key, name, count) =>
  `<button type="button" class="fold" data-fold="${esc(key)}" aria-expanded="${unfolded.has(key)}">${picture("fold", 14)}<span>${esc(name)}</span><b>${count}</b></button>`;

/** A search box. */
const searchBox = (label) => `<label class="find">${picture("find", 16)}<span class="sr">${esc(label)}</span>
    <input type="search" id="search" placeholder="${esc(label)}" value="${esc(searchText)}" autocomplete="off" spellcheck="false"></label>`;
/** True when a device matches what's typed in the search box (name, type, problem, address...). */
function matchesSearch(d) {
  if (!searchText) return true;
  const text = [d.name, d.type_label, d.summary, d.address, ...Object.values(d.info || {})].join(" ").toLowerCase();
  return searchText.toLowerCase().split(/\s+/).every((word) => text.includes(word));
}

// ------------------------------------------------------------------ getting around
/** Part of an address as plain text. One that was cut short when it was copied is used as it is. */
function plain(text) {
  try { return decodeURIComponent(text); } catch { return text; }
}
/** The parts of the address after #, e.g. ["hardware", "server"] or ["device", "agent:pi5"]. */
function parts() {
  const [first, ...rest] = location.hash.replace(/^#\/?/, "").split("/");
  // Older links could end in the name of a tab. Everything about a device is on one page now.
  if (first === "device" && rest.length > 1 && ["connected", "running", "containers"].includes(rest.at(-1))) rest.pop();
  return [first || "overview", rest.map(plain).join("/")];
}
/** The address of a device's own page. */
const deviceLink = (id) => `#device/${encodeURIComponent(id)}`;
/** Pages of their own that live under an area in the menu, by the start of their address. */
const INSIDE = { "network/switch": "switches", "network/find": "findSwitches", "software/containers": "containers", "maintenance/": "patches", "maintenance/updates": "patches", "maintenance/downtime": "downtime", "maintenance/old": "tooOld", "internet/connection": "connection" };
/** The page to draw: an area by its own name, or one from PAGES. */
function pageFor(first) {
  const inside = PAGES[INSIDE[`${first}/${parts()[1].split("/")[0]}`]];
  if (inside && (first !== "network" || can.admin || !parts()[1].startsWith("find"))) return inside;
  if (state && menuAreas().some((a) => a.key === first)) return PAGES.area;
  if (first === "software") return PAGES.containers; // containers are the only software there is
  if (first === "settings" && !can.admin) return PAGES.overview;
  return PAGES[first] || PAGES.overview;
}
/** The page to show at an address: the one it's for or, if that needs a licence and there isn't one, a page that says so (licence.js). */
function pageAt(first) {
  return state && lockedBy(first, parts()[1]) ? PAGES.locked : pageFor(first);
}

/**
 * The areas in the menu, in order, each with its types: whatever has something watched in it, and also phones, cameras and
 * smart devices that have been found but aren't watched yet. IoT is there from the start for admins, like Cloud.
 */
function menuAreas() {
  return state.headings.map((heading) => {
    const area = state.areas.find((a) => a.key === heading.key), lately = state.menu.found.filter((f) => f.area === heading.key);
    const count = (t) => area?.types.find((x) => x.key === t.key)?.count || 0;
    return { ...heading, shown: area || lately.length || (heading.key === "iot" && can.admin) || (heading.key === "software" && state.menu.containers.hosts),
      types: state.types.filter((t) => t.area === heading.key && (count(t) || lately.some((f) => f.type === t.key))).map((t) => ({ ...t, count: count(t) })) };
  }).filter((area) => area.shown);
}

/**
 * What's under an area in the menu, as [key, name, how many have problems, how bad, what's under that]: everything in
 * it, then each type with its own devices. With only one type, "All" would be the same list again, so it's left out.
 * Other has no types to choose from. The menu never goes deeper than this.
 */
function insideArea(area) {
  // There's one internet connection, so Connection is its page and not a list of one.
  const types = area.types.filter((t) => t.key !== area.key).map((t) => [t.key, t.label, ...problemsIn((d) => d.type === t.key), t.key === "connection" && t.count === 1 ? [] : area.key === "iot" ? makersUnder(t) : devicesUnder(area.key, t)]);
  // Switches is there from the start for admins, as it's the way to add the first one.
  if (area.key === "network" && can.admin && !types.some(([key]) => key === "switch")) types.push(["switch", "Switches", 0, "", []]);
  const { hosts: machines, bad, worst, machines: each } = state.menu.containers;
  if (area.key === "software" && machines) types.push(["containers", "Containers", bad, worst, each.map((h) => [`software/containers/${encodeURIComponent(h.id)}`, h.name, h.worst])]);
  return types.length > 1 ? [["all", "All", 0, "", []], ...types] : types;
}
const MOST_IN_MENU = 10;
const NO_MAKER = "Other makes"; // for things whose maker isn't known
/** Smart devices of one type, for the menu, a line for each maker: [address, name, how bad, "", how many]. One on its own goes by its name. */
function makersUnder(type) {
  const makers = groupBy(state.devices.filter((d) => d.type === type.key), (d) => d.maker || NO_MAKER), lately = state.menu.found.filter((f) => f.type === type.key);
  for (const f of lately) if (!makers.has(f.maker || NO_MAKER)) makers.set(f.maker || NO_MAKER, []);
  return [...makers].sort(([a], [b]) => (a === NO_MAKER) - (b === NO_MAKER) || a.localeCompare(b)).map(([maker, own]) => {
    const more = lately.find((f) => (f.maker || NO_MAKER) === maker), bad = own.filter(isProblem), link = `iot/${type.key}/${encodeURIComponent(maker)}`;
    if (own.length + (more?.count || 0) === 1) return own.length ? [pageOf(own[0]), own[0].name, bad.length ? (worstOf(bad) === "warn" ? "warn" : "crit") : ""] : [link, more.name, "", "", "+1", "found, not watched yet"];
    const counted = [own.length ? `${own.length} watched` : "", more ? `${more.count} found, not watched yet` : ""].filter(Boolean).join(", ");
    return [link, maker, bad.length ? (worstOf(bad) === "warn" ? "warn" : "crit") : "", "", [own.length || "", more ? `+${more.count}` : ""].join(" ").trim(), counted];
  });
}
/** Every device of one type, for the menu, as [address, name, how bad]. With a lot of them, only the first ones, and always those with a problem. */
function devicesUnder(areaKey, type) {
  const all = state.devices.filter((d) => d.type === type.key), order = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" });
  all.sort(order);
  let show = all;
  if (all.length > MOST_IN_MENU + 1) {
    const bad = all.filter(isProblem).slice(0, MOST_IN_MENU);
    show = [...bad, ...all.filter((d) => !bad.includes(d)).slice(0, MOST_IN_MENU - bad.length)].sort(order);
  }
  const rows = show.map((d) => [pageOf(d), d.name, isProblem(d) ? (worstOf([d]) === "warn" ? "warn" : "crit") : ""]);
  const lately = state.menu.found.filter((f) => f.type === type.key).reduce((sum, f) => sum + f.count, 0);
  if (lately) rows.push([`${areaKey}/${type.key}`, `${lately} ${all.length ? "more " : ""}found`, "", "more"]);
  return show.length < all.length ? [...rows, [`${areaKey}/${type.key}`, `Show all ${all.length}`, "", "more"]] : rows;
}
/** The address of a device's page, without the #. A switch's page has its ports, so it's with the other switches. */
const pageOf = (d) => (d.type === "switch" ? `network/switch/${encodeURIComponent(d.id)}` : `device/${encodeURIComponent(d.id)}`);
/** How many of these devices have a problem, and the colour for the worst: [2, "crit"]. */
function problemsIn(which) {
  const bad = state.devices.filter((d) => which(d) && isProblem(d));
  return [bad.length, worstOf(bad) === "warn" ? "warn" : "crit"];
}

/** The menu: areas with how many have problems, then the pages for dealing with them. */
function drawMenu() {
  const m = state.menu;
  const badge = (count, kind, words) => (count ? `<b class="${esc(kind)}" title="${esc(words)}">${count}<span class="sr"> ${esc(words)}</span></b>` : "");
  const entry = (key, label, icon, count = "", kind = "", words = "") =>
    `<a class="nav" href="#${esc(key)}">${picture(icon)}<span class="t">${esc(label)}</span>${badge(count, kind, words)}</a>`;
  // An entry with pages of its own. They're always there, folded away until it's open.
  const group = (key, label, icon, pages, count, kind, words) => (!pages.length ? entry(key, label, icon, count, kind, words)
    : `<div class="part" data-part="${esc(key)}">${entry(key, label, icon, count, kind, words)}<div class="under"><div>${pages.map((page) => second(key, page, words)).join("")}</div></div></div>`);
  // The second level, and the third under it: each device of that type by name, in gold.
  const second = (key, [page, name, bad, worst, own], words) => {
    const locked = lockedBy(key, page) ? `<span class="many" title="Needs a licence">${picture("lock", 15)}<span class="sr"> needs a licence</span></span>` : "";
    const line = `<a class="nav sub" href="#${esc(key)}/${esc(page)}"><span class="t">${esc(name)}</span>${locked || badge(bad, worst, words)}</a>`;
    return !own?.length ? line : `<div class="branch">${line}<div class="under"><div class="leaves">${own.map(([address, called, how, more, many, counted]) =>
      `<a class="nav leaf${more ? " more" : ""}" href="#${esc(address)}" title="${esc(called)}"><span class="t">${esc(called)}</span>${how ? `<b class="${how}"><span aria-hidden="true">!</span><span class="sr"> has a problem</span></b>` : many ? `<span class="many" title="${esc(counted)}">${esc(many)}<span class="sr"> ${esc(counted)}</span></span>` : ""}</a>`).join("")}</div></div></div>`;
  };
  const areas = menuAreas().map((a) => group(a.key, a.label, a.icon, insideArea(a), ...problemsIn((d) => d.area === a.key), "with problems"));
  // Without a cloud connected, only admins see Cloud: they can connect one.
  const cloud = !m.cloud_on && !can.admin ? "" : group("cloud", "Cloud", "cloud", [["storage", "Storage"], ["costs", "Costs"]], m.cloud, "warn", "needs attention");
  const html = [entry("overview", "Overview", "overview"), entry("map", "Map", "map", can.admin ? m.map || "" : "", "", "to check"), ...areas, cloud, '<span class="gap" aria-hidden="true"></span>',
    entry("issues", "Issues", "issues", m.issues.open || "", "", "open"), group("maintenance", "Maintenance", "maintenance", [["updates", "Updates", m.security, "warn"], ["downtime", "Downtime"], ["old", "Too old", m.old, "warn"]], m.security + m.old, "warn", "for security"),
    m.arrivals ? entry("new", "New devices", "new", m.arrivals, "warn", "just joined") : entry("new", "New devices", "new", m.new_devices || "", "", "found"),
    entry("certificates", "Certificates", "certificate", m.certificates || "", m.certificates_worst, "running out"),
    group("reports", "Reports", "report", Object.entries(REPORTS).filter(([, one]) => !one[3]).map(([key, [name]]) => [key, name])),
    '<span class="fill"></span>', can.admin ? entry("settings", "Settings", "settings") : ""].join("");
  const menu = document.getElementById("menu");
  if (menu.dataset.html !== html) { keepFocus(menu, () => { menu.innerHTML = html; }); menu.dataset.html = html; }
  markMenu(menu);
  const user = state.user || {};
  const who = document.getElementById("who"), about = `<span title="${esc(user.name)}">${esc(user.name)}</span>
    ${user.via === "password" ? '<button type="button" data-window="signin">Sign-in</button>' : ""}<a href="/auth/signout">Sign out</a>`;
  // Only when it's different, or every refresh would take the keyboard off these two.
  if (who.dataset.html !== about) { who.innerHTML = about; who.dataset.html = about; }
}

/** Mark the open page in the menu, and unfold the entries it's in. Nothing is redrawn, so one list slides open as the other slides shut. */
function markMenu(menu) {
  const [first, second] = parts(), [page, ...rest] = second.split("/"), id = first === "device" ? second : rest.join("/");
  const device = id ? state.devices.find((d) => d.id === id || id.startsWith(`${d.id}/`)) : null; // its area opens, at its type
  const on = first === "device" && device ? device.area : first, inside = first === "device" && device ? device.type : page.replace(/^find$/, "switch");
  let now = menu.querySelector(`:scope > a[href="#${CSS.escape(on)}"]`);
  menu.querySelectorAll(".part").forEach((part) => {
    const open = part.dataset.part === on, pages = [...part.querySelectorAll(".sub")];
    part.classList.toggle("open", open);
    part.firstElementChild.setAttribute("aria-expanded", open);
    // The first, unless another is chosen. A report that isn't in the menu, like port labels, only lights up its heading.
    if (open) now = pages.find((one) => one.getAttribute("href") === `#${on}/${inside}`) || (on === "reports" && inside in REPORTS ? part.firstElementChild : pages[0]);
  });
  menu.querySelectorAll(".branch").forEach((branch) => {
    const open = branch.contains(now);
    branch.classList.toggle("open", open);
    branch.firstElementChild.setAttribute("aria-expanded", open);
    // The device that's open, or for smart devices the maker it's listed under.
    const wanted = !open ? [] : device ? [`#${first === "software" ? `software/containers/${encodeURIComponent(device.id)}` : pageOf(device)}`, `#iot/${device.type}/${encodeURIComponent(device.maker || NO_MAKER)}`] : [`#${on}/${page}/${encodeURIComponent(id)}`];
    const own = [...branch.querySelectorAll(".leaf")].find((leaf) => wanted.includes(leaf.getAttribute("href")));
    if (own) now = own;
  });
  menu.querySelector("[aria-current]")?.removeAttribute("aria-current");
  now?.setAttribute("aria-current", "page");
}
/** Bring the open page's name into view: on a phone the menu is a strip that slides sideways. */
function showInMenu() {
  document.querySelector("#menu [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });
}

/** Redraw something without losing the button or box the keyboard is on. */
function keepFocus(inside, redraw) {
  const now = document.activeElement;
  let find = null;
  if (now && inside.contains(now)) {
    const name = ["id", "href", "data-device", "data-reading", "data-span", "data-tile", "data-show", "data-port", "data-found", "data-spot", "data-why", "data-patch", "data-patch-kind", "data-fold", "data-add", "data-place"].find((n) => now.getAttribute(n));
    if (name) find = `[${name}="${CSS.escape(now.getAttribute(name))}"]`;
  }
  redraw();
  if (find) inside.querySelector(find)?.focus({ preventScroll: true });
}

/** True while someone is typing or has changed something, so a redraw would lose it. */
function busy() {
  const now = document.activeElement, main = document.getElementById("main");
  const typing = main.contains(now) && now.matches("input:not([type=checkbox]):not([type=radio]), textarea, select") && now.id !== "search";
  return typing || Boolean(main.querySelector("[data-changed]"));
}

let drawn = "";
/** Draw the open page. `quietly` is for the regular refresh: it never interrupts anyone. */
function render(quietly = false) {
  if (!state) return;
  drawMenu();
  if (quietly && busy()) return;
  const [first, second] = parts(), page = pageAt(first), main = document.getElementById("main");
  const html = page.draw(second, first);
  if (html !== drawn || !quietly) {
    keepFocus(main, () => { main.innerHTML = html; });
    drawn = html;
  }
  page.after?.(second);
  document.title = `${main.querySelector("h1")?.textContent || "Overview"} · ${state.title}`;
}

/** Fetch what the open page needs beyond the state, then draw it again. */
async function loadPage(quietly = false) {
  const here = location.hash, page = pageAt(parts()[0]);
  if (page.load) {
    try { await page.load(parts()[1]); } catch (err) { if (!quietly) say(err.message, true); return; }
    if (location.hash === here) render(quietly);
  }
}

/** Fetch the latest state, redraw, then wait and do it again. A page nobody can see waits until it's looked at. */
async function refresh() {
  clearTimeout(timer);
  if (document.hidden && state) return;
  const lost = document.getElementById("lost");
  try {
    const [s, e] = await Promise.all([fetch("/api/state"), fetch("/api/events?limit=25")]);
    if (s.status === 401) { location.reload(); return; }
    if (!s.ok) throw new Error(`error ${s.status}`);
    const first = !state;
    state = await s.json();
    // After an update, load the page again so the new version's look and features appear.
    pageVersion ??= state.version;
    if (state.version !== pageVersion) { location.reload(); return; }
    events = e.ok ? await e.json() : [];
    lost.hidden = true;
    document.getElementById("title").textContent = state.title;
    document.getElementById("version").textContent = `v${state.version}`;
    render(!first);
    if (first) showInMenu(); // opened by a link or a bookmark, further down the menu than fits
    loadPage(!first);
  } catch (err) {
    lost.textContent = `Can't reach Box Beacon (${err.message}). ${state ? `This is how things were at ${clock(state.generated)}. ` : ""}It keeps trying by itself.`;
    lost.hidden = false;
  }
  timer = setTimeout(refresh, (state?.refresh_seconds || 15) * 1000);
}

// ------------------------------------------------------------------ Overview

/** The circle with a bubble for every device (drawn by circle.js). Bubbles are buttons: they open that device. */
function circle(chosen = "", all = false) {
  const wanted = TILE_STAGES[stageFilter];
  return drawCircle(state.devices, {
    idOf: (d) => d.id,
    spotOf: (d) => d.key,
    dimmed: (d) => !all && !((!wanted || wanted.includes(d.stage)) && matchesSearch(d)),
    describe: (d) => d.summary,
    buttons: true,
    chosen,
  });
}

PAGES.overview = {
  /** The front page (front.js draws it), with whatever is being searched for or filtered. */
  draw() {
    const head = `<header class="head"><div><h1>Overview</h1><p>Updated ${clock(state.generated)}, every ${state.refresh_seconds} seconds</p></div>${searchBox("Search devices")}</header>`;
    if (!state.devices.length) {
      return `${head}<section class="box empty"><h2>Nothing is being watched yet</h2>${can.admin
        ? `<p>Add your computers and Pis in <a href="#new">New devices</a>, or connect UniFi, Home Assistant or a QNAP in <a href="#settings/connections">Settings</a>.</p>`
        : "<p>Ask a Box Beacon admin to add some devices.</p>"}</section>`;
    }
    const wanted = TILE_STAGES[stageFilter], choosing = Boolean(stageFilter || searchText);
    const show = state.devices.filter((d) => (wanted ? wanted.includes(d.stage) : searchText ? true : isProblem(d)) && matchesSearch(d)).sort(byWorst);
    const most = choosing || showAll ? show.length : 6; // as many as sit beside the circle; the rest are in Issues
    const list = !show.length ? `<div class="empty">${choosing ? "Nothing matches." : "Everything is fine. Nothing needs attention."}</div>`
      : `${deviceList(show.slice(0, most), true)}${show.length > most ? `<p class="foot-note">And ${show.length - most} more. <button type="button" class="text" data-all>Show them all</button></p>` : ""}`;
    const needs = { title: choosing ? `${plural(show.length, "device")} found` : "Needs attention", list,
      side: choosing ? `<button type="button" class="text" data-tile="">Show everything</button>` : `<a href="#issues">Open in Issues</a>` };
    const changes = events.map((e) => ({ id: e.id, ts: e.ts, name: e.device_name, stage: e.new_status, summary: e.summary }));
    const view = { ...state, muted: state.devices.filter((d) => isProblem(d) && d.quiet).length, changes };
    return head + licenceLine() + frontPage(view, { circle: circle(), needs, pressed: stageFilter });
  },
};

// ------------------------------------------------------------------ an area: Network, Hardware and so on
/** The readings a list can have a column for. Each finds the worst one on a device. */
const COLUMNS = [
  { label: "CPU", of: (d) => d.gauges.find((g) => g.label === "CPU") },
  { label: "Memory", of: (d) => d.gauges.find((g) => g.label === "Memory") },
  { label: "Fullest disk", of: (d) => fullest(d.gauges.filter((g) => /^(Disk|Volume|Pool) /.test(g.label))) },
  { label: "Response", of: (d) => d.gauges.find((g) => g.label === "Latency") },
  { label: "Hottest", of: (d) => fullest(d.gauges.filter((g) => /temp/i.test(g.label))) },
  { label: "Lowest toner or ink", of: (d) => (d.type === "printer" ? d.gauges.filter((g) => / (toner|ink)$/.test(g.label)).sort((a, b) => a.value - b.value)[0] : null) },
];
const fullest = (gauges) => gauges.reduce((most, g) => (!most || g.value > most.value ? g : most), null);
const reading = (g) => `${Math.round(g.value)}${g.unit.trim() === "%" ? "%" : ` ${g.unit.trim()}`}`;
const share = (g) => `${Math.max(2, Math.min(100, (g.value / (g.max || 100)) * 100)).toFixed(0)}%`;

/** A line for several of the same sort of thing, and their own lines under it when it's open. The only group on a page is `always` open. */
function groupRows(key, name, members, wide, row, always) {
  const open = always || unfolded.has(key), away = members.filter(greyed).length, removable = members.filter((d) => d.removable && d.id.startsWith("watched:"));
  const stop = can.admin && open && removable.length === members.length ? `<button type="button" class="text" data-stop-all="${esc(members.map((d) => d.id).join(" "))}" data-name="${esc(name)}">Stop watching all of these</button>` : "";
  return `<tr class="group-line"><th scope="row" colspan="${wide}"><span class="group-row">${always ? `<b>${esc(name)}</b>` : foldButton(key, name, members.length)}<span class="s">${away ? `${away} offline` : "All answering"}</span>${stop}</span></th></tr>${open ? members.map(row).join("") : ""}`;
}

PAGES.area = {
  /** What's been found and isn't watched yet, where there is any. */
  async load() { if (state.menu.found.some((f) => f.area === parts()[0])) found = await ask("GET", "/api/scan"); },
  /** One list, worst first: everything in an area, or only the type chosen in the menu, or only one maker's. */
  draw(second, areaKey) {
    const [typeKey, ...rest] = second.split("/"), area = menuAreas().find((a) => a.key === areaKey), type = area.types.find((t) => t.key === typeKey), maker = type ? rest.join("/") : "";
    const here = state.devices.filter((d) => d.area === area.key && (!type || d.type === type.key) && (!maker || (d.maker || NO_MAKER) === maker));
    const lately = foundUnder(area.key, type?.key, maker), called = !maker ? (type || area).label : here[0]?.group || lately[0]?.group || `${maker} ${type.label.toLowerCase()}`;
    const bad = here.filter(isProblem).length;
    const wanted = { all: () => true, problems: isProblem, offline: greyed }[areaShow];
    const show = here.filter((d) => wanted(d) && matchesSearch(d)).sort((a, b) => byWorst(a, b) * (isProblem(a) || isProblem(b) ? 1 : 0) || RANK[b.stage] - RANK[a.stage]);
    const button = (key, label) => `<button type="button" class="btn small" data-show="${key}" aria-pressed="${areaShow === key}">${label}</button>`;
    // The three readings most of these devices have, in their usual order.
    const having = (c) => here.filter((d) => c.of(d)).length;
    const columns = [...COLUMNS].filter(having).sort((a, b) => having(b) - having(a)).slice(0, 3).sort((a, b) => COLUMNS.indexOf(a) - COLUMNS.indexOf(b));
    const cell = (d, c) => {
      const g = greyed(d) || d.stage === "down" ? null : c.of(d); // an old reading would look like a live one
      return `<td class="c-num">${g ? `<span class="meter ${esc(g.status)}"><i style="--v:${share(g)}"></i><span>${esc(reading(g))}</span></span>` : ""}</td>`;
    };
    const row = (d) => `<tr class="opens${d.stage === "down" ? " is-down" : greyed(d) ? ` is-${d.stage}` : ""}" data-device="${esc(d.id)}">
        <td class="c-status">${pill(d.stage)}</td>
        <th scope="row" class="c-name"><a href="${deviceLink(d.id)}">${esc(d.name)}</a><span class="s">${esc([oneOf(d.type_label), d.address].filter(Boolean).join(" · "))}</span></th>
        <td class="c-what">${d.stage === "ok" ? "" : esc(d.summary)}</td><td class="nowrap c-for">${(isProblem(d) || d.stage === "offline") && d.since ? lasted(d.since) : ""}</td>
        ${columns.map((c) => cell(d, c)).join("")}<td class="c-day">${dayBar(d.history, d.name)}</td></tr>`;
    // There can be dozens of the same smart plug. The ones with nothing wrong are kept together, a line for each maker, which opens to show them.
    const together = area.key === "iot" && areaShow === "all" && !searchText, order = state.types.map((t) => t.key);
    const groups = together ? [...groupBy(show.filter((d) => !isProblem(d)), (d) => d.group)].sort((a, b) => order.indexOf(a[1][0].type) - order.indexOf(b[1][0].type)) : [];
    const alone = groups.length === 1 && groups[0][1].length === show.length; // the only group there is doesn't need to be opened first
    const folds = ([name, members]) => members.length > 2 && `${area.key}|${name}`;
    const rows = (together ? show.filter(isProblem) : show).map(row).join("") + groups.map((group) => (folds(group) ? groupRows(folds(group), ...group, columns.length + 5, row, alone) : group[1].map(row).join(""))).join("");
    const allFolded = groups.length && !alone && groups.every((group) => folds(group) && !unfolded.has(folds(group))) && !show.some(isProblem); // nothing under the headings yet
    const list = show.length
      ? `<div class="scroll"><table class="list-table"><thead${allFolded ? " hidden" : ""}><tr><th scope="col">Status</th><th scope="col">Device</th><th scope="col">What's happening</th><th scope="col">For</th>
          ${columns.map((c) => `<th scope="col" class="r">${c.label}</th>`).join("")}<th scope="col">Last 24 hours</th></tr></thead><tbody>${rows}</tbody></table></div>`
      : `<div class="empty">${searchText || areaShow !== "all" || type ? "Nothing here matches." : esc(HELP[area.key] || "Nothing here yet.")}</div>`;
    const about = !here.length ? (lately.length ? `${lately.length} on your network, not watched yet` : "Nothing yet") : bad ? `${bad} of ${here.length} need${bad === 1 ? "s" : ""} attention` : `${plural(here.length, "device")}, nothing needs attention`;
    const head = `<header class="head"><div><h1>${esc(called)}</h1><p>${about}</p></div>${here.length ? sheetButton("devices") : ""}${here.length || lately.length ? searchBox("Name, address or problem") : ""}</header>`;
    if (!here.length) return `${head}${lately.length ? notWatched(area.key, lately) : `<section class="box empty"><h2>Nothing here yet</h2>${esc(HELP[area.key] || "")}${can.admin ? '<div class="buttons" style="justify-content:center;margin-top:16px"><a class="btn primary" href="#new">Look for them</a></div>' : ""}</section>`}`;
    return `${head}
      <section class="box"><div class="bar-row" role="group" aria-label="Show">${button("all", "Everything")}${button("problems", "Problems only")}${button("offline", "Offline only")}<span class="note">Worst first. Press a device to open it.</span></div>
        ${list}</section>${lately.length ? notWatched(area.key, lately) : ""}`;
  },
};

// ------------------------------------------------------------------ one device
let deviceEvents = [];                                    // the open device's own changes
let graph = { id: "", label: "", span: "day", data: null }; // the graph being shown
let models = null;                                         // the 3D printers to choose from, and what the open one's name says it is
const SPANS = { day: ["24 h", "last 24 hours"], week: ["7 days", "last 7 days"], month: ["30 days", "last 30 days"], year: ["1 year", "last year"] };

/** Choose the reading to graph first: the one that's wrong, or else the first one. */
function firstReading(d) {
  const bad = [...d.gauges].sort((a, b) => RANK[b.status] - RANK[a.status])[0];
  return bad && RANK[bad.status] >= RANK.warn ? bad.label : d.gauges[0]?.label || "";
}

/** The list of 3D printers, to say which one this is. Its name often says so already. */
function modelPicker(d) {
  if (!models) return esc(d.model);
  const lists = Object.entries(models.makes).map(([make, names]) => `<optgroup label="${esc(make)}">${names.map((name) => `<option value="${esc(`${make} ${name}`)}"${models.chosen === `${make} ${name}` ? " selected" : ""}>${esc(name)}</option>`).join("")}</optgroup>`).join("");
  return `<select class="pick" id="model" aria-label="Model"><option value="">${models.by_name ? `${esc(models.by_name)} (from its name)` : "Choose its model"}</option>${lists}</select>`;
}

/** Internet → Connection: the page of the one connection there is. */
PAGES.connection = {
  one: () => state.devices.find((d) => d.type === "connection"),
  async load() { const d = this.one(); if (d) await PAGES.device.load(d.id); },
  draw(second, first) { const d = this.one(); return d ? PAGES.device.draw(d.id) : PAGES.area.draw(second, first); },
  after() { const d = this.one(); if (d) PAGES.device.after(d.id); },
};

/** When a disk will be full, in words. */
const fullIn = (days) => (days < 1 ? "Full today at this rate" : `Full in about ${plural(days, "day")} at this rate`);

PAGES.device = {
  /** Fetch the open device's graph and its own changes, and what's connected to it or running on it. */
  async load(id, asSwitch = false) {
    const d = state.devices.find((x) => x.id === id);
    if (!d) return;
    if (d.type === "switch" && !asSwitch) { await PAGES.switches.load(`switch/${id}`); return; } // it has a page of its own kind
    if (d.type === "connection") await loadLine();
    if (!asSwitch) await loadConnected(d);
    if (d.type === "printer3d" && can.admin) models = await ask("GET", `/api/printers-3d?${new URLSearchParams({ device: id })}`);
    if (graph.id !== id) { graph = { id, label: firstReading(d), span: graph.span, data: null }; deviceEvents = []; }
    const wanted = `${graph.id} ${graph.label} ${graph.span}`;
    const [data, changes] = await Promise.all([
      graph.label ? ask("GET", `/api/history/${encodeURIComponent(id)}?${new URLSearchParams({ label: graph.label, span: graph.span })}`) : null,
      ask("GET", `/api/events?${new URLSearchParams({ device: id, limit: 40 })}`)]);
    if (wanted === `${graph.id} ${graph.label} ${graph.span}`) { graph.data = data; deviceEvents = changes; }
  },
  after(id) { if (state.devices.find((x) => x.id === id)?.type === "switch") PAGES.switches.after(); else drawGraph(); },
  /** The circle and problems down the side, and everything about the device beside them. Things that join others together have the whole width. */
  draw(id) {
    const d = state.devices.find((x) => x.id === id);
    if (d?.type === "switch") return PAGES.switches.draw(`switch/${id}`);
    if (!d) {
      return `<header class="head"><div><h1>That device isn't here</h1><p>It may have been removed, or hasn't been heard from since Box Beacon started.</p></div><a class="btn" href="#overview">Back to the Overview</a></header>`;
    }
    if (graph.id !== id) graph = { id, label: firstReading(d), span: graph.span, data: null };
    if (HUBS.includes(d.type)) return this.hub(d);
    if (d.type === "connection") return internetPage(d);
    const area = state.areas.find((a) => a.key === d.area), problems = state.devices.filter(isProblem).sort(byWorst);
    const items = problems.slice(0, 12).map((p) => `<a class="item" href="${deviceLink(p.id)}"${p.id === id ? ' aria-current="true"' : ""}>${dot(p.stage)}
        <span style="min-width:0"><b>${esc(p.name)}</b><span class="s">${esc(p.summary)}</span></span><span class="for ${esc(p.stage)}">${p.since ? lasted(p.since) : ""}</span></a>`).join("");
    return `<div class="device"><aside class="side" aria-label="Every device">${circle(id, true)}
        <div class="title"><h2>Needs attention</h2><span>${problems.length} of ${state.devices.length}</span></div><div>${items || '<p class="note" style="padding:0 10px">Nothing else needs attention.</p>'}</div></aside>
      <div class="main"><div><a class="back" href="#${esc(d.area)}">${picture("back", 15)}${esc(area?.label || "Back")}</a>
        <div class="head" style="align-items:flex-start"><div><h1 style="font-size:26px">${esc(d.name)}</h1><p class="lead">${this.lead(d)}</p></div>
          <div class="buttons">${this.buttons(d)}</div></div></div>
        ${this.properties(d, partsOf(d))}</div></div>`;
  },
  /** How the device is, in a sentence. */
  lead(d) {
    if (d.stage === "resting") return `<b>Not watched.</b> ${esc(d.summary.replace("Not watched. ", ""))}. ${can.admin ? '<a href="#settings/licence">Choose which are watched</a>' : "An admin can choose which."}`;
    return d.stage === "ok" ? `<b class="ok">OK.</b> All checks are fine.` : d.stage === "offline" ? `<b>Offline${d.since ? ` for ${lasted(d.since)}` : ""}.</b> ${esc(d.summary)}. ${["computer", "mobile", "tablet"].includes(d.type) ? "PCs and phones are" : "It's"} expected to come and go.`
      : `<b class="${esc(d.stage)}">${d.stage === "purple" ? WORD.crit : WORD[d.stage]}${d.since ? ` for ${lasted(d.since)}` : ""}.</b> ${esc(d.summary)}`;
  },
  /** Mute, and the issue that's open for it. */
  buttons(d) {
    const numbers = Object.values(d.issues);
    return `${muteButton("device", d.id, d.quiet)}${numbers.length ? `<a class="btn primary" href="#issues/${numbers[0]}">Open issue ${numbers[0]}</a>` : ""}`;
  },
  /** The top of a page with the whole width: where it is in the menu, its name and what can be done with it. */
  top(d, typeKey, more = "") {
    const area = state.areas.find((a) => a.key === d.area), type = state.types.find((t) => t.key === typeKey);
    return `<header class="head"><div><p class="crumb"><a href="#${esc(d.area)}">${esc(area?.label || "")}</a> › <a href="#${esc(d.area)}/${esc(typeKey)}">${esc(type?.label || "")}</a></p><h1 style="font-size:26px">${esc(d.name)}</h1></div>${more}<div class="buttons">${this.buttons(d)}</div></header>`;
  },
  /** An access point, firewall or router: what it is and how it's doing, then everything on it. */
  hub(d) {
    const figures = [...(d.connected === null ? [] : [[d.type === "wifi" ? "On its Wi-Fi" : "Connected", d.connected]]), ...d.gauges.slice(0, 4).map((g) => [g.label, reading(g)])];
    return `${this.top(d, d.type)}<section class="box switch-box"><div class="switch-head" style="padding-bottom:16px"><div class="name"><h2>${esc([d.maker, d.model].filter(Boolean).join(" ") || oneOf(d.type_label))}</h2>${pill(d.stage)}<span class="s">${d.stage === "ok" ? esc(d.address) : this.lead(d)}</span></div>
        <div class="switch-figs">${figures.map(([k, v]) => `<div><span class="s">${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}</div></div></section>
      ${partsOf(d)}${this.properties(d)}`;
  },
  /** Its readings and graph, then `more` about it, then its checks, changes and details. */
  properties(d, more = "") {
    const id = d.id, old = d.stage === "offline" || d.stage === "down";
    const readings = d.gauges.map((g) => `<button type="button" class="reading ${old ? "" : esc(g.status)}" data-reading="${esc(g.label)}" aria-pressed="${graph.label === g.label}">
        <span class="k" title="${esc(g.label)}">${esc(g.label)}</span><strong>${esc(reading(g))}</strong><i style="--v:${share(g)}"></i></button>`).join("");
    const spans = Object.entries(SPANS).map(([key, [label]]) => `<button type="button" class="btn small" data-span="${key}" aria-pressed="${graph.span === key}"${tooFarBack({ day: 1, week: 7, month: 30, year: 365 }[key])}>${label}</button>`).join("");
    const readingsBox = d.gauges.length ? `<section class="box" aria-label="Readings">${old ? `<p class="note" style="padding:12px 16px 0">These are the last readings it sent, ${ago(d.last_seen)}.</p>` : ""}
        <div class="readings" role="group" aria-label="Choose a reading to graph">${readings}</div>
        <div class="graph-part"><div class="head"><div><h2>${esc(graph.label)}, ${SPANS[graph.span][1]}</h2><span class="s">${graph.span === "year" ? "One average for each day" : "Every reading"}${graph.label in (d.full_in || {}) ? `. <b class="filling">${esc(fullIn(d.full_in[graph.label]))}</b>` : ""}</span></div>
          <div class="buttons" role="group" aria-label="How far back">${spans}<a class="btn small" href="/api/export/readings?${esc(new URLSearchParams({ device: id, label: graph.label, span: graph.span }))}" download title="These readings as a spreadsheet">Spreadsheet</a></div></div><div class="graph" id="graph"></div></div></section>` : "";
    const checks = d.checks.map((c) => `<tr><td style="width:1%">${pill(c.status)}</td><th scope="row">${esc(c.name)}</th><td>${esc(c.detail)}</td></tr>`).join("");
    const log = deviceEvents.map((e) => `<tr class="opens" data-event="${e.id}"><td class="nowrap muted">${when(e.ts)}</td><td>${pill(e.new_status in WORD ? e.new_status : "unknown")}</td><td><button type="button" class="text">${esc(e.new_status === "ok" ? "Back to normal" : e.summary)}</button></td></tr>`).join("");
    const through = state.devices.find((x) => x.id === d.behind);
    const found = state.devices.find((x) => x.id === d.link_found); // what UniFi says, used unless something else is chosen
    const choose = `<select class="pick" id="behind" data-of="${esc(id)}" aria-label="Connected through"><option value="">${found ? `${esc(found.name)} (worked out)` : "Not set"}</option>${state.devices.filter((x) => x.id !== id && ["network", "hardware"].includes(x.area))
      .sort((a, b) => a.name.localeCompare(b.name)).map((x) => `<option value="${esc(x.id)}"${x.id === d.behind && d.behind !== d.link_found ? " selected" : ""}>${esc(x.name)}</option>`).join("")}</select>`;
    const model = d.type === "printer3d" && can.admin ? modelPicker(d) : esc(d.model), extra = Object.entries(d.info).filter(([k]) => k !== "Make" && k !== "Model");
    const facts = [["Type", esc(oneOf(d.type_label))], ...(d.maker ? [["Make", esc(d.maker)]] : []), ...(model ? [["Model", model]] : []), ...(d.type === "connection" ? [] : [["Connected through", can.admin ? choose : esc(through?.name || "Not set")]]), ...extra.map(([k, v]) => [esc(k), esc(v)]), ["Last heard from", ago(d.last_seen)]];
    const watched = d.id.startsWith("watched:");
    const remove = can.admin && d.removable ? `<p class="foot-note"><button type="button" class="text" data-forget="${esc(d.id)}">${watched ? "Stop watching this" : "Forget this device"}</button></p>` : "";
    return `${readingsBox}${more}
        <div class="cols"><div style="flex:3 1 380px;min-width:0;display:flex;flex-direction:column;gap:16px">
            ${checks ? `<section class="box"><h2>Checks</h2><div class="scroll"><table><tbody>${checks}</tbody></table></div></section>` : ""}
            <section class="box"><div class="title"><h2>Errors and events</h2><span>Press one to see what it means</span></div>${log ? `<div class="scroll"><table><tbody>${log}</tbody></table></div>` : '<p class="empty">Nothing has changed yet.</p>'}</section></div>
          <section class="box" style="flex:2 1 270px"><h2>About</h2><dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>
            ${d.notes.length ? `<h2>Notes</h2><ul class="notes">${d.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}${writtenPart(d)}${remove}</section></div>`;
  },
};

// ------------------------------------------------------------------ the graph
/** A round number at or above n: 1, 2 or 5 followed by noughts. */
function roundUp(n) {
  const size = 10 ** Math.floor(Math.log10(Math.max(n, 0.001)));
  return [1, 2, 5, 10].map((m) => m * size).find((m) => m >= n - 1e-9);
}

/** The time under the graph, or in its little label, to suit how far back it goes. */
function graphTime(ts, span, full = false) {
  const d = new Date(ts * 1000), time = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (span === "day") return time;
  if (span === "year") return d.toLocaleDateString([], full ? { day: "numeric", month: "short", year: "numeric" } : { month: "short", year: "2-digit" });
  const date = d.toLocaleDateString([], { day: "numeric", month: "short" });
  return full ? `${date}, ${time}` : date;
}

/** Draw the graph to fit the space there is, so its words are always the same size as the rest of the page. */
function drawGraph() {
  const box = document.getElementById("graph");
  if (!box) return;
  const gauge = state.devices.find((d) => d.id === graph.id)?.gauges.find((g) => g.label === graph.label);
  const points = graph.data?.points || [];
  if (!graph.data) { box.innerHTML = `<p class="empty">Loading…</p>`; return; }
  if (points.length < 2 || !gauge) {
    box.innerHTML = `<p class="empty">Not enough readings yet. The graph starts to fill in within a few minutes.</p>`;
    return;
  }
  const unit = gauge.unit.trim(), W = Math.max(260, box.clientWidth), H = 236, L = 46, R = 8, T = 12, B = 24;
  const values = points.map((p) => p[1]), least = Math.min(...values), most = Math.max(...values);
  let low = 0, high = 100;
  if (unit !== "%") {
    high = roundUp(most * 1.1 || 1);
    if (/C$/.test(unit)) { low = Math.max(0, Math.floor((least - 5) / 10) * 10); high = Math.ceil((most + 5) / 10) * 10; }
  }
  const { from, to } = graph.data;
  const X = (t) => L + (Math.max(0, t - from) / (to - from)) * (W - L - R), Y = (v) => T + (1 - (v - low) / (high - low)) * (H - T - B);
  // Leave a gap where nothing was heard, instead of a straight line that looks like readings.
  const step = graph.span === "year" ? 86400 : (to - from) / 300, runs = [[]];
  points.forEach((p, i) => { if (i && p[0] - points[i - 1][0] > step * 3.5) runs.push([]); runs.at(-1).push(p); });
  const at = (p) => `${X(p[0]).toFixed(1)} ${Y(p[1]).toFixed(1)}`;
  const lines = runs.map((run) => (run.length === 1 ? `<circle cx="${X(run[0][0]).toFixed(1)}" cy="${Y(run[0][1]).toFixed(1)}" r="1.8" fill="#2458c6"/>`
    : `<path d="M${X(run[0][0]).toFixed(1)} ${Y(low)}L${run.map(at).join("L")}L${X(run.at(-1)[0]).toFixed(1)} ${Y(low)}Z" fill="#2458c6" fill-opacity=".08"/><path d="M${run.map(at).join("L")}" fill="none" stroke="#2458c6" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`)).join("");
  const grid = [low, (low + high) / 2, high].map((v) => `<path d="M${L} ${Y(v)}H${W - R}" stroke="#e4e9ef"/><text x="${L - 8}" y="${Y(v) + 4}" text-anchor="end">${+v.toFixed(1)}${unit === "%" ? "%" : ""}</text>`).join("");
  // The amber and red lines, when they're on this part of the scale. For batteries, low is bad, so none are drawn.
  const [amber, red] = gauge.limits && gauge.limits[0] <= gauge.limits[1] ? gauge.limits : [];
  const limit = (v, colour, ink, word) => (v > low && v < high ? `<path d="M${L} ${Y(v)}H${W - R}" stroke="${colour}" stroke-dasharray="4 4"/><text x="${L + 4}" y="${Y(v) - 5}" style="fill:${ink}">${word} from ${v}${unit === "%" ? "%" : ` ${unit}`}</text>` : "");
  const near = Math.abs(Y(amber) - Y(red)) < 16; // too close to label both
  const marks = W < 480 ? 3 : 5;
  const times = Array.from({ length: marks }, (_, i) => from + ((to - from) * i) / (marks - 1));
  const under = times.map((t, i) => `<text x="${X(t)}" y="${H - 6}" text-anchor="${i === 0 ? "start" : i === marks - 1 ? "end" : "middle"}">${i === marks - 1 ? "Now" : graphTime(t, graph.span)}</text>`).join("");
  const average = values.reduce((a, b) => a + b, 0) / values.length;
  const tidy = (n) => `${+n.toFixed(n < 10 ? 1 : 0)}${unit === "%" ? "%" : ` ${unit}`}`;
  const words = `${graph.label} over the ${SPANS[graph.span][1]}: lowest ${tidy(least)}, average ${tidy(average)}, highest ${tidy(most)}`;
  box.innerHTML = `<svg width="${W}" height="${H}" role="img" aria-label="${esc(words)}">${grid}${lines}${near ? "" : limit(amber, COLOUR.warn, "#7a5300", "Amber")}${limit(red, COLOUR.crit, "#a82722", "Red")}${under}
    <g id="cross" hidden><path stroke="#14202f" stroke-opacity=".35"/><circle r="4.5" fill="#2458c6" stroke="#fff" stroke-width="2"/></g></svg><div class="tip" hidden></div>
    <p class="s">Lowest ${esc(tidy(least))}, average ${esc(tidy(average))}, highest ${esc(tidy(most))}</p>`;
  const cross = box.querySelector("#cross"), tip = box.querySelector(".tip");
  const hide = () => { cross.setAttribute("hidden", ""); tip.hidden = true; };
  /** Show the reading nearest the pointer. */
  const point = (ev) => {
    const x = ev.clientX - box.getBoundingClientRect().left;
    const p = points.reduce((best, q) => (Math.abs(X(q[0]) - x) < Math.abs(X(best[0]) - x) ? q : best));
    cross.removeAttribute("hidden");
    cross.children[0].setAttribute("d", `M${X(p[0])} ${T}V${H - B}`);
    cross.children[1].setAttribute("cx", X(p[0])); cross.children[1].setAttribute("cy", Y(p[1]));
    tip.hidden = false;
    tip.innerHTML = `<b>${p[1]}${esc(unit === "%" ? "%" : ` ${unit}`)}</b> ${graph.span === "year" ? "average, " : ""}${graphTime(p[0], graph.span, true)}`;
    tip.style.top = `${Math.max(34, Y(p[1]) - 12)}px`;
    tip.style.left = `${Math.max(tip.offsetWidth / 2, Math.min(W - tip.offsetWidth / 2, X(p[0])))}px`;
  };
  box.onpointermove = point; box.onpointerdown = point; box.onpointerleave = hide;
}

// ------------------------------------------------------------------ what the buttons do
document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  // Pressing anywhere else puts the little Mute window away.
  if (popOpen && !ev.target.closest(".pop")) { popOpen = ""; render(); }
  const pop = on("pop");
  if (pop) { popOpen = popOpen === pop.dataset.pop ? "" : pop.dataset.pop; render(); return; }
  const mute = on("mute-hours");
  if (mute) {
    const hours = Number(mute.dataset.muteHours);
    popOpen = "";
    await tryTo("POST", "/api/mutes", { kind: mute.dataset.kind, id: mute.dataset.id, hours }, `Muted until ${until(Date.now() / 1000 + hours * 3600)}`);
    refresh();
    return;
  }
  const unmute = on("unmute");
  if (unmute) { await tryTo("DELETE", `/api/mutes/${unmute.dataset.unmute}`, null, "Alerts are back on"); refresh(); return; }
  const copy = on("copy");
  if (copy) { say((await copyText(copy.previousElementSibling.textContent)) ? "Copied" : "Couldn't copy. Select the text and copy it yourself."); return; }
  const tilePressed = on("tile");
  if (tilePressed) {
    const key = tilePressed.dataset.tile;
    stageFilter = key === stageFilter ? "" : key;
    if (!key) searchText = "";
    render();
    return;
  }
  if (on("all")) { showAll = true; render(); return; }
  const fold = on("fold");
  if (fold) { const key = fold.dataset.fold; if (!unfolded.delete(key)) unfolded.add(key); render(); return; }
  const show = on("show");
  if (show) { areaShow = show.dataset.show; render(); return; }
  const pick = on("reading") || on("span");
  if (pick) {
    if (pick.dataset.reading) graph.label = pick.dataset.reading; else graph.span = pick.dataset.span;
    graph.data = null;
    render();
    loadPage();
    return;
  }
  const forget = on("forget");
  if (forget) {
    const stop = forget.dataset.forget.startsWith("watched:");
    if (confirm(stop ? "Stop watching this? Its graphs and history go too." : "Forget this device? Its graphs and history go too. It comes back if it reports again.")) {
      if (await tryTo("DELETE", `/api/devices/${encodeURIComponent(forget.dataset.forget)}`, null, stop ? "Stopped watching it" : "Forgotten")) { location.hash = "overview"; refresh(); }
    }
    return;
  }
  const stopAll = on("stop-all");
  if (stopAll) {
    const ids = stopAll.dataset.stopAll.split(" ");
    if (confirm(`Stop watching all ${ids.length} ${stopAll.dataset.name}? Their graphs and history go too.`)) { await tryTo("POST", "/api/checks/stop", { devices: ids }, `Stopped watching ${ids.length}`); refresh(); }
    return;
  }
  if (on("window-close")) { closeWindow(); return; }
  // Anywhere on a device's row or bubble opens it, unless it's already a link or button being pressed.
  const device = on("device");
  if (device && !ev.target.closest("a, button")) location.hash = deviceLink(device.dataset.device);
});

// Bubbles are buttons too: Enter or Space opens the device. Escape puts the Mute window away.
document.addEventListener("keydown", (ev) => {
  const bubble = ev.target.closest?.(".b[data-device]");
  if (bubble && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); location.hash = deviceLink(bubble.dataset.device); }
  if (ev.key === "Escape" && popOpen) { popOpen = ""; render(); document.getElementById("mute-button")?.focus(); }
});

document.addEventListener("change", async (ev) => {
  if (ev.target.id === "behind") {
    await tryTo("PUT", `/api/joins/${encodeURIComponent(ev.target.dataset.of)}`, { to: ev.target.value }, "Saved");
    ev.target.blur();
    refresh();
  }
  if (ev.target.id === "model") {
    await tryTo("PUT", `/api/device-types/devices/${encodeURIComponent(parts()[1])}`, { model: ev.target.value }, "Saved");
    ev.target.blur();
    refresh();
  }
});

document.addEventListener("input", (ev) => {
  if (ev.target.id === "search") { searchText = ev.target.value.trim(); redrawSearch(); return; }
  // Remember that this form has been changed, so the regular refresh leaves it alone.
  const form = ev.target.closest("#main form");
  if (form) form.dataset.changed = "1";
});

/** Redraw while someone types in the search box, keeping the box and where they are in it. */
function redrawSearch() {
  const box = document.getElementById("search"), at = box.selectionStart, typed = box.value;
  render();
  const now = document.getElementById("search");
  if (now) { now.value = typed; now.focus(); now.setSelectionRange(at, at); }
}

/** What each form in the window does when it's sent. The other files add theirs. A refusal is shown in the window. */
const FORMS = {};
document.addEventListener("submit", async (ev) => {
  const name = ev.target.dataset.form;
  if (!name) return;
  ev.preventDefault();
  const button = ev.target.querySelector("button:not([type=button])");
  if (button) button.disabled = true; // so a double press doesn't send it twice
  try {
    await FORMS[name](ev.target, ev.submitter);
    if (ev.target.closest("dialog")) closeWindow();
  } catch (err) {
    if (ev.target.closest("dialog")) windowProblem(err.message); else say(err.message, true);
  } finally {
    if (button) button.disabled = false;
  }
});
document.getElementById("window").addEventListener("click", (ev) => { if (ev.target.id === "window") closeWindow(); });

window.addEventListener("hashchange", () => {
  if (document.getElementById("window").open) closeWindow();
  popOpen = "";
  showAll = false;
  if (!["overview", ...(state ? menuAreas().map((a) => a.key) : [])].includes(parts()[0]) || parts()[1] === "containers" || INSIDE[parts()[0] + "/" + parts()[1].split("/")[0]]) searchText = "";
  render();
  loadPage();
  window.scrollTo(0, 0);
  showInMenu();
});
// Once more when a list has finished sliding open, because until then its names have no size.
document.getElementById("menu").addEventListener("transitionend", (ev) => { if (ev.target.matches(".open > .under")) showInMenu(); });
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
let resizing = null;
window.addEventListener("resize", () => { clearTimeout(resizing); resizing = setTimeout(drawGraph, 150); });

// Start once the other files have added their pages.
window.addEventListener("DOMContentLoaded", refresh);
