/*
  Box Beacon dashboard - what's connected to a device, and the containers on a machine.

  What it does: the lists on a device's own page. "Connected to..." has
  everything plugged into it, joined to an access point or behind any other
  device. "Containers" has the programs running in Docker on a machine, the way
  a list of virtual machines shows what's on a host. "Running on it" is for
  virtual machines, and programs that are watched by themselves. The Containers
  page, under Software, has every machine's containers, or one machine's.

  What uses it: app/static/index.html, after app.js, which draws the rest of a
  device's page.
  What it needs: app.js for the shared helpers, and the server's
  /api/network/connected and /api/containers.
*/
"use strict";

let joinedTo = { id: "", data: null };   // the latest answer from /api/network/connected, and which device it's about
let hosts = null;                        // the latest answer from /api/containers

/** The types that are there to join other things together. */
const HUBS = ["wifi", "firewall", "router"];

/** Fetch what's connected to a device or running on it, if there's anything to show. */
async function loadConnected(d) {
  if (d.connected !== null || d.running) joinedTo = { id: d.id, data: await ask("GET", `/api/network/connected/${encodeURIComponent(d.id)}`) };
  if (d.containers !== null) hosts = (await ask("GET", "/api/containers")).hosts;
}
/** The lists on a device's page: what's connected to it, the containers on it and what else runs on it. */
const partsOf = (d) => [d.connected ? connectedList(d) : HUBS.includes(d.type) && d.connected === 0 ? connectedList(d) : "", d.containers !== null ? containersOn(d) : "", d.running ? connectedList(d, true) : ""].join("");

// ------------------------------------------------------------------ connected devices
/** Everything connected to a device, by port on a switch and by name on an access point. Or the programs and virtual machines `running` on it. */
function connectedList(d, running) {
  const data = joinedTo.id !== d.id ? null : running ? { ...joinedTo.data, rows: joinedTo.data.running } : joinedTo.data;
  if (!data) return `<section class="box"><p class="empty">Loading…</p></section>`;
  const nameOfType = Object.fromEntries(state.types.map((t) => [t.key, oneOf(t.label)])), ported = data.rows.some((r) => r.port), wifi = data.kind === "wifi";
  const text = searchText.toLowerCase(), rows = data.rows.filter((r) => `${r.name} ${r.address} ${r.mac} ${r.maker} ${nameOfType[r.type] || ""} port ${r.port}`.toLowerCase().includes(text));
  const up = data.where.to ? `<p class="note">${esc(d.name)} is ${data.where.link === "wifi" ? "joined to" : "plugged into"} ${state.devices.some((x) => x.id === data.where.to) ? `<a href="${deviceLink(data.where.to)}">${esc(data.where.to_name)}</a>` : esc(data.where.to_name || "the internet")}${data.where.port ? `, port ${esc(data.where.port)}` : ""}.</p>` : "";
  const line = (r) => {
    const about = [r.maker, nameOfType[r.type], r.unseen ? "through a switch that can't be seen" : ""].filter((v) => v && v !== "Other").join(" · ");
    // What's behind this one matters most when it's a switch or an access point: say how much, and lead to it.
    const more = r.behind ? `<span class="s">${r.device ? `<a href="${deviceLink(r.device)}">${plural(r.behind, "device")} behind it</a>` : `${plural(r.behind, "device")} behind it`}</span>` : "";
    return `<tr class="${r.device ? "opens" : ""}${r.stage === "offline" ? " is-offline" : ""}"${r.device ? ` data-device="${esc(r.device)}"` : ""}>${ported ? `<td class="c-port">${r.port ? `<span class="s only-small">Port</span>${esc(r.port)}` : ""}</td>` : ""}
      <th scope="row" class="c-name">${r.device ? `<a href="${deviceLink(r.device)}">${esc(r.name)}</a>` : esc(r.name)}<span class="s">${esc(about)}</span>${more}</th>
      <td class="c-address">${esc(r.address)}</td><td class="c-mac muted">${esc(r.mac)}</td>${ported ? `<td class="nowrap c-speed">${speedWords(r.speed)}</td>` : ""}
      <td class="c-status">${r.device ? pill(r.stage) : pill(r.stage === "offline" ? "offline" : "ok", r.stage === "offline" ? "Off" : "On")}</td></tr>`;
  };
  const table = rows.length ? `<div class="scroll"><table class="connected-table"><thead><tr>${ported ? '<th scope="col">Port</th>' : ""}<th scope="col">Device</th><th scope="col">Address</th><th scope="col">MAC address</th>${ported ? '<th scope="col">Speed</th>' : ""}<th scope="col">Status</th></tr></thead><tbody>${rows.map(line).join("")}</tbody></table></div>`
    : `<p class="empty">${text ? "Nothing here matches." : wifi ? "Nothing is using it at the moment." : "Nothing has been seen on it yet."}</p>`;
  return `<section class="box"><div class="title"><h2>${running ? `Running on ${esc(d.name)}` : `Connected to ${esc(d.name)}`}</h2><span>${plural(data.rows.length, "device")}</span></div>
    <div class="bar-row">${data.rows.length > 6 && !running ? searchBox("Name, address or maker") : ""}${running ? "" : up}<span class="buttons end"><a class="btn small" href="#map/${encodeURIComponent(d.id)}">See it on the Map</a></span></div>${table}</section>`;
}

// ------------------------------------------------------------------ containers
/** How a container is reached: its ports on the machine, an address of its own, or the machine's own network. */
function howReached(c) {
  if (c.on_host) return "Shares the machine's network";
  const own = c.addresses.length ? c.addresses.join(", ") : "", ports = c.ports.length ? `Port ${c.ports.map((p) => p.replace("/udp", " (UDP)")).join(", ")}` : "";
  return [own, ports].filter(Boolean).join(" · ") || (c.stage === "offline" ? "" : "Only by other containers");
}
/** One machine's containers, the ones that need a look first. */
function containerTable(host) {
  const text = searchText.toLowerCase(), rank = { crit: 0, warn: 1, unknown: 2, ok: 3, offline: 4 };
  const show = host.containers.filter((c) => `${c.name} ${c.image} ${c.group} ${c.ports.join(" ")} ${c.addresses.join(" ")} ${host.name}`.toLowerCase().includes(text));
  show.sort((a, b) => rank[a.stage] - rank[b.stage]); // sort() keeps the order of equals, so they stay by name
  if (!show.length) return "";
  const rows = show.map((c) => `<tr class="${c.stage === "offline" ? "is-offline" : ""}"><td class="c-status">${pill(c.stage, c.words)}</td>
    <th scope="row" class="c-name">${esc(c.name)}<span class="s">${esc(c.image)}${c.group ? ` · part of ${esc(c.group)}` : ""}</span></th>
    <td class="c-what">${esc(howReached(c))}${c.checks.length ? `<span class="s">Watched as ${c.checks.map((d) => `<a href="${deviceLink(d.id)}">${esc(d.name)}</a>`).join(", ")}</span>` : ""}</td>
    <td class="nowrap c-for">${c.since ? lasted(c.since) : ""}${c.restarts > 2 ? `<span class="s">${c.restarts} restarts</span>` : ""}</td></tr>`).join("");
  return `<div class="scroll"><table class="list-table container-table"><thead><tr><th scope="col">Status</th><th scope="col">Container</th><th scope="col">How it's reached</th><th scope="col">For</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
const CONTAINERS_NOTE = "Box Beacon asks Docker on every Raspberry Pi and Linux machine that has its agent. When a container fails, its machine shows the problem, so there's one alert and not two.";

/** The containers on a machine, on its own page. */
function containersOn(d) {
  const top = (words) => `<div class="title"><h2>Containers on ${esc(d.name)}</h2><span>${words}</span></div>`;
  if (!hosts) return `<section class="box">${top("")}<p class="empty">Loading…</p></section>`;
  const host = hosts.find((h) => h.id === d.id);
  if (!host?.containers.length) return `<section class="box">${top("")}<p class="empty">Docker is there, but no containers have been made on it yet.</p></section>`;
  return `<section class="box">${top(plural(host.containers.length, "container"))}${host.containers.length > 6 && d.connected === null ? `<div class="bar-row">${searchBox("Container, image or port")}</div>` : ""}${containerTable(host) || '<p class="empty">Nothing here matches.</p>'}<p class="foot-note">${CONTAINERS_NOTE}</p></section>`;
}

PAGES.containers = {
  async load() { hosts = (await ask("GET", "/api/containers")).hosts; },
  /** Every machine with Docker and what's running on it, or just the one chosen in the menu. */
  draw(second) {
    const only = (second || "").split("/").slice(1).join("/"), listed = hosts?.filter((h) => !only || h.id === only) || [], one = only && listed[0];
    const count = listed.reduce((sum, h) => sum + h.containers.length, 0);
    const head = `<header class="head"><div>${one ? '<p class="crumb"><a href="#software">Software</a> › <a href="#software/containers">Containers</a></p>' : ""}<h1>${one ? esc(one.name) : "Containers"}</h1><p>${!hosts ? "&nbsp;" : one ? plural(count, "container") : `${plural(count, "container")} on ${plural(hosts.length, "machine")}`}</p></div>${count ? searchBox("Container, image or machine") : ""}</header>`;
    if (!hosts) return `${head}<p class="empty">Loading…</p>`;
    const boxes = listed.map((h) => {
      const table = containerTable(h), bad = h.containers.filter((c) => ["warn", "crit"].includes(c.stage)).length;
      if (!table && searchText) return "";
      return `<section class="box"><div class="title host-title"><h2><a href="${deviceLink(h.id)}">${esc(h.name)}</a>${pill(h.stage)}</h2><span>${esc([h.address, h.os].filter(Boolean).join(" · "))}</span>
        <span class="end">${h.stage === "down" || h.stage === "offline" ? `Not heard from since ${when(h.heard)}` : bad ? `${bad} of ${h.containers.length} need${bad === 1 ? "s" : ""} a look` : plural(h.containers.length, "container")}</span></div>${table || '<p class="empty">No containers on it yet.</p>'}</section>`;
    }).join("");
    return `${head}${boxes || `<section class="box empty">${searchText ? "Nothing matches." : "No machine with Docker has reported yet."}</section>`}<p class="note">${CONTAINERS_NOTE}</p>`;
  },
};
