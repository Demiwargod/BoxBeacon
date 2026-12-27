/*
  Box Beacon dashboard - New devices: what the network scan found, and adding it.

  What it does: lists everything on the network that isn't watched yet, under
  the same headings as the menu. Things of the same sort from the same maker
  are one line, "Meross smart plugs", which opens to show each of them, and can
  be added or ignored all at once. Box Beacon works out what each one is, who
  made it and what to call it, so most need nothing typed. Beside the list are
  the steps for adding something: a line to paste on a computer, or a simple
  check for anything with nothing to install. At the top is anything that has
  only just joined, to say whether it's yours.

  Smart devices, phones and cameras that aren't watched yet are also on the
  page of their own heading in the menu, drawn by notWatched().

  What uses it: app/static/index.html, after pages.js.
  What it needs: app.js (menu, windows, groups, FORMS), and the server's
  /api/scan, /api/checks and /api/arrivals.
*/
"use strict";

let found = null;       // the latest answer from /api/scan
let adding = "";        // the address of the one being added, or a kind picked by hand ("windows", "mac", "linux", "watch")
let added = null;       // what the server gave back after adding: a line to paste, or that it's being watched
let showIgnored = false;
const STEPS = { windows: "Windows PC", mac: "Mac", linux: "Raspberry Pi or Linux machine", watch: "Something else" };

PAGES.new = {
  async load() { found = await ask("GET", "/api/scan"); },
  /** What the scan found, and the steps to add the one that's chosen. */
  draw() {
    if (!found) return `<header class="head"><div><h1>New devices</h1></div></header><p class="empty">Loading…</p>`;
    const busyNow = found.progress, networks = found.networks.join(", "), count = found.new.length;
    const looked = found.last_scan ? `Looked at ${networks} ${whenInside(found.last_scan)}${found.auto ? ", again every hour" : ""}` : networks ? "Not scanned yet" : "";
    const sub = count ? `${count} on your network that Box Beacon isn't watching yet` : found.last_scan ? "Everything that answered is being watched" : "Find what's on your network, and add it";
    const buttons = can.admin && networks ? `<button type="button" class="btn" data-scan-setup>Networks</button><button type="button" class="btn primary" data-scan-now ${busyNow ? "disabled" : ""}>${busyNow ? "Scanning…" : "Scan now"}</button>` : "";
    const head = `<header class="head"><div><h1>New devices</h1><p>${sub}</p></div><span class="note">${esc(looked)}</span><div class="buttons">${buttons}</div></header>`;
    const bar = busyNow ? `<div class="box pad"><p class="note" style="padding-bottom:8px">Looking at ${busyNow[1]} addresses. ${busyNow[1] > 600 ? "This takes a few minutes, and you can carry on with something else." : "This takes a minute or two."}</p><div class="progress"><i style="width:${Math.round(busyNow[0] / busyNow[1] * 100)}%"></i></div></div>` : "";
    const nothing = found.problem || (found.last_scan ? "Nothing new." : networks ? "Press Scan now to look." : can.admin ? "" : "An admin can start a scan.");
    const lists = can.admin && !networks ? `<section class="box">${scanSetup()}</section>` : count ? foundLists(found.new, false) : `<section class="box"><p class="empty">${esc(nothing)}</p></section>`;
    const warning = count && found.problem ? `<p class="hint amber">${esc(found.problem)}</p>` : "";
    const ignored = found.ignored.length ? `<p class="note">${found.ignored.length} ignored. <button type="button" class="text" data-ignored>${showIgnored ? "Hide them" : "Show them"}</button></p>${showIgnored ? foundLists(found.ignored, true) : ""}` : "";
    return `${head}${bar}${noRoomLeft()}${missedNetworks()}${whosThat()}<div class="cols"><div class="found-lists">${warning}${lists}${ignored}</div>${can.admin ? `<section class="box pad add-panel" aria-live="polite">${addPanel()}</section>` : ""}</div>`;
  },
};

// ------------------------------------------------------------------ who's that?
/** What has joined the network for the first time lately, and whether anyone knows it. */
function whosThat() {
  const lately = found.arrivals;
  if (!lately.length) return "";
  const rows = lately.map((a) => {
    const about = [a.maker || (a.hides ? "Hides its real address" : ""), a.type, a.address, a.mac].filter(Boolean).join(" · ");
    const place = a.where ? `On ${esc(a.where)}` : a.here ? "" : "Not here now", issue = a.unknown ? state.issues_by_hand?.[`stranger:${a.id}`] : null;
    const buttons = !can.change ? "" : `<button type="button" class="btn small" data-ours="${esc(a.id)}" data-yes="1" aria-label="${esc(a.name)} is ours">It's ours</button>${a.unknown ? "" : ` <button type="button" class="btn small" data-ours="${esc(a.id)}" data-yes="" aria-label="Nobody knows ${esc(a.name)}">Don't know it</button>`}`;
    return `<tr><th scope="row">${esc(a.name)}<span class="s">${esc(about)}</span></th><td class="muted">${place}<span class="s">Joined ${whenInside(a.at)}</span></td>
      <td>${a.unknown ? `${pill("warn", "Nobody knows it")}${issue ? ` <a class="s" href="#issues/${issue}">Issue ${issue}</a>` : ""}` : ""}</td><td class="r nowrap c-do">${buttons}</td></tr>`;
  }).join("");
  return `<section class="box whos-that"><div class="title"><h2>Who's that?</h2><span>New on your network in the last two weeks</span></div><table class="cards-on-phone"><tbody>${rows}</tbody></table></section>`;
}

// ------------------------------------------------------------------ the lists
/** Everything found, a box for each heading in the menu's order. In each, a line for every sort of thing from one maker. */
function foundLists(items, hidden) {
  const order = state.types.map((t) => t.key);
  return Object.entries(found.headings).map(([area, label]) => {
    const here = items.filter((i) => i.area === area);
    if (!here.length) return "";
    const groups = [...groupBy(here, (i) => i.group).values()].sort((a, b) => order.indexOf(a[0].suggested) - order.indexOf(b[0].suggested) || b.length - a.length || a[0].group.localeCompare(b[0].group));
    return `<section class="box"><div class="title"><h2>${esc(label)}</h2><span>${here.length}</span></div>
      <table class="found-table"><thead><tr><th scope="col">Found</th><th scope="col" class="c-kind">Looks like</th><th scope="col" class="c-seen">First seen</th><th scope="col" class="c-do"><span class="sr">Add or ignore</span></th></tr></thead>
      <tbody>${groups.map((group) => foundGroup(area, group, hidden)).join("")}</tbody></table></section>`;
  }).join("");
}

/** What has been found under one heading of the menu and isn't watched yet: all of it, one type, or one maker's. */
function foundUnder(area, type, maker) {
  const text = searchText.toLowerCase();
  return (found?.new || []).filter((i) => i.area === area && i.steps === "watch" && (!type || i.suggested === type) && (!maker || (i.maker || NO_MAKER) === maker)
    && (!text || `${i.name} ${i.maker} ${i.address} ${i.mac} ${i.kind_words}`.toLowerCase().includes(text)));
}
/** Those, on the page of that heading, each with a button to start watching it. */
function notWatched(area, items) {
  const groups = [...groupBy(items, (i) => i.group).values()].sort((a, b) => b.length - a.length || a[0].group.localeCompare(b[0].group)), one = groups.length === 1;
  const all = can.admin && items.length > 1 ? `<button type="button" class="btn small primary" data-add-all="${esc(items.map((i) => i.address).join(" "))}" data-count="${items.length}" data-name="${esc(one ? groups[0][0].group : "things")}">Watch all ${items.length}</button>` : `<span>${items.length}</span>`;
  return `<section class="box"><div class="title"><h2>On your network, not watched yet</h2>${all}</div>
    <table class="found-table"><thead><tr><th scope="col">Found</th><th scope="col" class="c-kind">Looks like</th><th scope="col" class="c-seen">First seen</th><th scope="col" class="c-do"><span class="sr">Watch or ignore</span></th></tr></thead>
    <tbody>${groups.map((group) => (one ? group.map((i) => foundLine(i, false, false, true)).join("") : foundGroup(area, group, false, true))).join("")}</tbody></table></section>`;
}

/** One sort of thing from one maker: a single line on its own, or a line that opens to show them all. `here` is for a heading's own page, where one press is enough. */
function foundGroup(area, group, hidden, here = false) {
  if (group.length === 1) return foundLine(group[0], hidden, false, here);
  const { group: name, steps } = group[0], key = `${hidden ? "ignored" : "new"}|${area}|${name}`, open = unfolded.has(key);
  const addresses = esc(group.flatMap((i) => [i.address, ...i.also]).join(" ")), several = `${group.length} ${esc(name)}`;
  const all = !can.admin ? "" : hidden ? `<button type="button" class="btn small" data-ignore="${addresses}" data-to="" aria-label="Bring back all ${several}">Bring back all</button>`
    : `${steps === "watch" ? `<button type="button" class="btn small" data-add-all="${addresses}" data-count="${group.length}" data-name="${esc(name)}" aria-label="${here ? "Watch" : "Add"} all ${several}">${here ? "Watch" : "Add"} all ${group.length}</button> ` : ""}<button type="button" class="btn small" data-ignore="${addresses}" data-to="1" aria-label="Ignore all ${several}">Ignore all</button>`;
  return `<tr class="group-line"><th scope="row" colspan="2">${foldButton(key, name, group.length)}</th><td class="nowrap muted c-seen">${when(Math.max(...group.map((i) => i.first_seen)))}</td><td class="r nowrap c-do">${all}</td></tr>
    ${open ? group.map((i) => foundLine(i, hidden, true, here)).join("") : ""}`;
}

/** One thing that was found. Inside a group, what it is and who made it have already been said. */
function foundLine(i, hidden, grouped = false, here = false) {
  const all = [i.address, ...i.also].join(" ");  // a NAS can have several sockets, and they're ignored together
  const about = [grouped ? "" : i.maker || (i.private ? "Private address" : ""), i.also.length ? `${i.address} and ${plural(i.also.length, "more address", "more addresses")}` : i.address, grouped ? i.mac : ""].filter(Boolean).join(" · ");
  const buttons = !can.admin ? "" : hidden ? `<button type="button" class="btn small" data-ignore="${esc(all)}" data-to="">Bring back</button>`
    : `${here ? `<button type="button" class="btn small" data-add-all="${esc(i.address)}" data-count="1" data-name="${esc(i.name)}" aria-label="Watch ${esc(i.name)}">Watch</button>` : `<button type="button" class="btn small" data-add="${esc(i.address)}" aria-pressed="${adding === i.address}" aria-label="Add ${esc(i.name)}">Add</button>`} <button type="button" class="btn small" data-ignore="${esc(all)}" data-to="1" aria-label="Ignore ${esc(i.name)}">Ignore</button>`;
  return `<tr class="${grouped ? "in-group" : ""}"><th scope="row">${esc(i.name)}<span class="s">${esc(about)}</span></th>
    <td class="c-kind">${grouped ? "" : esc(i.kind_words)}</td><td class="nowrap muted c-seen">${when(i.first_seen)}</td><td class="r nowrap c-do">${buttons}</td></tr>`;
}

// ------------------------------------------------------------------ which networks to look at
/** Networks UniFi knows about that aren't being looked at, with a button to look at them too. */
function missedNetworks() {
  const missed = found.not_scanned;
  if (!can.admin || !found.networks.length || !missed.length || found.progress) return "";
  const names = missed.map((n) => `${n.name ? `<b>${esc(n.name)}</b> (${esc(n.network)}, ${n.count} there)` : `<b>${esc(n.network)}</b> (${n.count} there)`}`);
  const last = names.pop(), words = names.length ? `${names.join(", ")} and ${last}` : last;
  return `<div class="hint missed"><span>UniFi also has ${words}, which ${missed.length > 1 ? "aren't" : "isn't"} being looked at yet.</span><button type="button" class="btn small" data-scan-more="${esc(missed.map((n) => n.network).join(","))}">Look there too</button></div>`;
}

/** Which networks to scan. The first time, it's filled in with every network UniFi knows, or a guess from the addresses already known. */
function scanSetup() {
  const seen = {};
  for (const d of state.devices) { const net = /^((?:10|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.[\d.]*)\.\d+/.exec(d.address || "")?.[1]; if (net) seen[net] = (seen[net] || 0) + 1; }
  const guess = Object.keys(seen).filter((n) => n.split(".").length === 3).sort((a, b) => seen[b] - seen[a])[0];
  const here = /^\d+\.\d+\.\d+\.\d+$/.test(location.hostname) ? location.hostname.split(".").slice(0, 3).join(".") : "";
  const known = found.not_scanned.map((n) => n.network).join(", ");
  const now = found.networks.join(", ") || known || (guess || here ? `${guess || here}.0/24` : "");
  const first = !found.networks.length;
  return `<form class="form pad" data-form="scan"><h2 style="padding:0">Which networks should it look at?</h2>
    <label>Networks<input type="text" name="networks" value="${esc(now)}" placeholder="192.168.1.0/24, 192.168.2.0/24" spellcheck="false" required><small>Put a comma between them to look at several. 192.168.1.0/24 means every address from 192.168.1.1 to 192.168.1.254.${first && known ? " These are the ones UniFi knows." : ""}</small></label>
    <label class="toggle"><input type="checkbox" name="auto" ${found.auto || first ? "checked" : ""}> Look again every hour</label>
    <p class="note">It knocks on each address and sees what answers. Printers are asked their make and model. Nothing is changed on any of them. Only scan networks you look after.</p>
    <div class="buttons"><button class="btn primary">Save and scan</button>${first ? "" : `<button type="button" class="btn" data-window-close>Cancel</button>`}</div></form>`;
}
/** Save the networks, then look at them straight away. */
async function scanThese(networks, auto) {
  await ask("PUT", "/api/scan", { networks, auto });
  found = await ask("POST", "/api/scan/start");
}
FORMS.scan = async (form) => {
  await scanThese(form.networks.value, form.auto.checked);
  delete form.dataset.changed;
  render();
  watchScan();
};
/** Keep the progress bar moving until the scan ends. */
async function watchScan() {
  while (parts()[0] === "new" && found?.progress) {
    await new Promise((done) => setTimeout(done, 1500));
    try { found = await ask("GET", "/api/scan"); } catch { return; }
    if (parts()[0] === "new") render(true);
  }
  refresh();
}

// ------------------------------------------------------------------ adding one
/** The steps to add whatever is chosen, or a choice of what to add. */
function addPanel() {
  const item = found.new.find((i) => i.address === adding), kind = item ? item.steps : STEPS[adding] ? adding : "";
  if (!kind) {
    return `<h2>Add a device</h2><p class="note">Press Add next to something in the list, or choose what you want to add:</p>
      <div class="choices">${Object.entries(STEPS).map(([key, label]) => `<button type="button" class="choice-card" data-add="${key}"><b>${label}</b></button>`).join("")}</div>`;
  }
  const words = kind === "watch" ? `Watch ${item ? item.name : "something"}` : `Add a ${STEPS[kind]}`;
  const other = `<button type="button" class="text" data-add="">Add something else</button>`;
  if (added?.line) return `<div class="title" style="padding:0"><h2>${esc(added.title)}</h2>${other}</div>${lineSteps(kind)}`;
  if (kind === "watch") return `<div class="title" style="padding:0"><h2>${esc(words)}</h2>${other}</div>${watchForm(item)}`;
  const need = kind === "windows" || kind === "mac" ? `<p class="note">It reports over an encrypted connection with its own certificate. Set up secure agents in <a href="#settings/agents">Settings</a> first if you haven't.</p>`
    : `<p class="note">For Raspberry Pi OS, Debian and Ubuntu.</p>`;
  return `<div class="title" style="padding:0"><h2>${esc(words)}</h2>${other}</div><form class="form" data-form="add-agent" data-kind="${kind}">
    <label>Give it a name<input type="text" name="name" maxlength="60" required value="${esc(item?.named ? item.name : "")}" placeholder="${{ windows: "Stock office PC", mac: "Design iMac", linux: "Door sign Pi" }[kind]}"></label>${need}
    <div class="buttons"><button class="btn primary">Next</button></div></form>`;
}

/** What to do on the computer itself, with its one-time line. */
function lineSteps(kind) {
  const once = `<span class="s">Works once, within an hour.</span>`;
  const steps = {
    windows: [`<b>On that PC, open Terminal as administrator</b><span class="s">Right-click the Start button, then Terminal (Admin).</span>`, `<b>Paste this line and press Enter</b>${codeLine(added.line)}${once}`,
      `<b>Check the two fingerprints match</b><span class="s">If they don't, the installer stops and installs nothing.</span>`],
    mac: [`<b>On that Mac, open Terminal</b><span class="s">Press Command and Space, type Terminal, press Return.</span>`, `<b>Paste this line and press Return</b>${codeLine(added.line)}${once}`,
      `<b>Type that Mac's password when it asks</b><span class="s">Nothing shows while you type. If it offers to install developer tools, choose Install, wait for it to finish, then paste the line again.</span>`],
    linux: [`<b>Connect to it</b><span class="s">From a computer on the same network: ssh, then the name and address you use for it.</span>`, `<b>Paste this line and press Enter</b>${codeLine(added.line)}${once}`],
  }[kind];
  // Once it reports, it turns up in the list of devices under the name just given.
  const here = state.devices.find((d) => d.name === added.name && Date.now() / 1000 - d.last_seen < 180);
  return `<ol class="steps">${steps.map((s) => `<li><div>${s}</div></li>`).join("")}</ol>${here
    ? `<p class="good">${esc(added.name)} is reporting. <a href="${deviceLink(here.id)}">Open it</a></p>` : `<div class="waiting"><i></i>Waiting for its first report. This page moves on by itself.</div>`}`;
}

/** Every type to choose from, under the menu's headings. */
function typesToChoose(chosen) {
  return Object.entries(found.headings).map(([area, label]) => {
    const types = state.types.filter((t) => t.area === area);
    return types.length ? `<optgroup label="${esc(label)}">${types.map((t) => `<option value="${esc(t.key)}" ${t.key === chosen ? "selected" : ""}>${esc(t.label)}</option>`).join("")}</optgroup>` : "";
  }).join("");
}

/** What's worth knowing before watching something of this type. */
function aboutWatching(type) {
  return { printer: "Box Beacon also asks it about paper and toner, every ten minutes. There's nothing to set up.",
    mobile: "Phones and tablets don't let an app watch them in the background, so Box Beacon can only say whether it's on the network. It goes grey when it's asleep or away.",
    tablet: "Phones and tablets don't let an app watch them in the background, so Box Beacon can only say whether it's on the network. It goes grey when it's asleep or away.",
    printer3d: "It goes grey when it's switched off. That isn't a fault." }[type] || "";
}

/** Watching something with nothing to install: a printer, a camera, an iPad. */
function watchForm(item) {
  const type = item?.suggested || "other", how = [["ping", "Is it answering?"], ["web", "Its web page"], ["port", "A port"]];
  return `<form class="form" data-form="watch"><label>Name<input type="text" name="name" maxlength="60" required value="${esc(item?.name || "")}" placeholder="Upstairs printer"></label>
    <div class="pair"><label>Type<select name="type">${typesToChoose(type)}</select></label><label>Address<input type="text" name="host" required value="${esc(item?.address || "")}" placeholder="192.168.1.33" spellcheck="false"></label></div>
    <fieldset><legend>How to check it</legend><div class="chips">${how.map(([k, label], i) => `<label class="toggle"><input type="radio" name="how" value="${k}" ${i ? "" : "checked"}> ${label}</label>`).join("")}</div></fieldset>
    <label data-port hidden>Port<input type="number" name="port" min="1" max="65535" value="${type === "printer" ? 9100 : ""}"></label><p class="note" data-port hidden>For a DNS server, such as AdGuard or Pi-hole, type 53. Box Beacon then asks it to look up a name.</p><p class="note" data-about-type>${esc(aboutWatching(type))}</p>
    <div class="buttons"><button class="btn primary">Start watching</button></div><p class="note">Nothing to install. It shows up within a minute.</p></form>`;
}
FORMS.watch = async (form) => {
  found = await ask("POST", "/api/checks", { name: form.name.value, type: form.type.value, how: form.how.value, host: form.host.value, port: form.port.value });
  say(`Watching ${form.name.value}. It shows up within a minute.`);
  adding = ""; added = null;
  render();
  refresh();
};
FORMS["add-agent"] = async (form) => {
  const kind = form.dataset.kind, name = form.name.value.trim();
  const answer = kind === "linux" ? await ask("POST", "/api/checks/linux", { name }) : (await ask("POST", "/api/agents/pcs", { name, system: kind })).added;
  added = { name, title: `Now on ${name}`, line: answer.line || answer.install_line };
  render();
};

// ------------------------------------------------------------------ what this file's buttons do
document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const every = on("add-all");
  if (every) {
    const addresses = every.dataset.addAll.split(" "), name = every.dataset.name;
    if (every.dataset.count > 1 && !confirm(`Start watching ${every.dataset.count} ${name}? You can stop watching them again whenever you like.`)) return;
    every.disabled = true;
    const answer = await tryTo("POST", "/api/checks/many", { addresses });
    if (answer) { found = answer; say(answer.added === 1 ? `Watching ${name}. It shows up within a minute.` : `Watching ${answer.added} more. They show up within a minute.`); refresh(); }
    render();
    return;
  }
  const add = on("add");
  if (add) {
    added = null;
    adding = add.dataset.add;
    render();
    if (adding) document.querySelector(".add-panel input")?.focus();
    return;
  }
  const ignore = on("ignore");
  if (ignore) {
    const answer = await tryTo("POST", "/api/scan/ignore", { addresses: ignore.dataset.ignore.split(" "), ignored: Boolean(ignore.dataset.to) });
    if (answer) { found = answer; render(); refresh(); }
    return;
  }
  const whose = on("ours");
  if (whose) {
    const ours = Boolean(whose.dataset.yes), answer = await tryTo("POST", "/api/arrivals", { id: whose.dataset.ours, ours }, ours ? "Good. It won't be asked about again." : "An issue has been opened, so somebody looks into it.");
    if (answer) { found = answer; await refresh(); render(); }
    return;
  }
  if (on("ignored")) { showIgnored = !showIgnored; render(); return; }
  if (on("scan-setup")) { openWindow("Network scan", scanSetup().replace("form pad", "form").replace(/<h2.*?<\/h2>/, "")); return; }
  const more = on("scan-more");
  if (more) {
    try { await scanThese([...found.networks, ...more.dataset.scanMore.split(",")].join(", "), found.auto); } catch (err) { say(err.message, true); return; }
    render();
    watchScan();
    return;
  }
  if (on("scan-now")) { const answer = await tryTo("POST", "/api/scan/start"); if (answer) { found = answer; render(); watchScan(); } }
});
document.addEventListener("change", (ev) => {
  const form = ev.target.form;
  if (ev.target.name === "how") form.querySelectorAll("[data-port]").forEach((part) => { part.hidden = ev.target.value !== "port"; });
  if (ev.target.name === "type" && form?.dataset.form === "watch") form.querySelector("[data-about-type]").textContent = aboutWatching(ev.target.value);
});
