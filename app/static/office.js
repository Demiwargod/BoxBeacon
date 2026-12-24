/*
  Box Beacon dashboard - three reports an office keeps: Cyber Essentials, what to
  do if it breaks when the person who knows isn't there, and a handover pack.

  What it does: adds them to Reports. Each is laid out to be printed, and to
  change by itself as the network does. What Box Beacon can't know, such as who
  to call, is typed in once by an admin.
  What uses it: app/static/index.html, after reports.js.
  What it needs: reports.js (REPORTS, PRINT), app.js, network.js (portOrder),
  and the server's /api/reports/cyber, away and handover.
*/
"use strict";

/** The top of a report: its name, a line about it, and its buttons. */
const reportTop = (name, about, buttons = "") => `<header class="head"><div><p class="crumb"><a href="#reports">Reports</a></p><h1>${esc(name)}</h1><p>${about}</p></div><div class="buttons">${buttons}${PRINT}</div></header>`;
/** Something typed over several lines. */
const paragraphs = (text) => esc(text).replace(/\n/g, "<br>");

// ------------------------------------------------------------------ Cyber Essentials
const READY = { fix: ["crit", "To put right"], look: ["warn", "To check"], ok: ["ok", "Looks right"] };
REPORTS.cyber = ["Cyber Essentials", () => ask("GET", "/api/reports/cyber"), (r) => {
  const box = (c) => `<section class="box control"><div class="title"><h2>${esc(c.name)}</h2>${pill(...READY[c.state])}</div><div class="control-parts"><div class="says"><h3>What Box Beacon sees</h3><ul>${c.found.map((f) => `<li>${dot(f.kind)}<span>${f.link ? `<a href="#${esc(f.link)}">${esc(f.text)}</a>` : esc(f.text)}</span></li>`).join("") || '<li class="muted"><span>Nothing. It can\'t see this from the network.</span></li>'}</ul></div>
      <div><h3>Check these yourself</h3><ul class="ticks">${c.yourself.map((text) => `<li>${esc(text)}</li>`).join("")}</ul></div></div></section>`;
  const list = (l) => `<div class="form-list"><h3>${esc(l.name)}</h3>${l.rows.length ? `<table><tbody>${l.rows.map(([what, many, who]) => `<tr><td class="r" style="width:1%"><b>${many}</b></td><th scope="row">${esc(what)}<span class="s">${esc(who.slice(0, 8).join(", "))}${who.length > 8 ? ` and ${who.length - 8} more` : ""}</span></th></tr>`).join("")}</tbody></table>` : '<p class="note">None that Box Beacon watches.</p>'}${l.note ? `<p class="note">${esc(l.note)}</p>` : ""}</div>`;
  return `${reportTop("Cyber Essentials", r.to_fix ? `${plural(r.to_fix, "thing")} to put right before you apply` : "Nothing Box Beacon can see would stop you")}
    <p class="hint">This isn't a certificate, and a good page here isn't a pass. It covers what can be seen from your network, against the scheme's requirements ${esc(r.version)}. You apply through <a href="https://iasme.co.uk/cyber-essentials/" target="_blank" rel="noopener">IASME</a>, who run it for the government.</p>
    ${r.controls.map(box).join("")}
    <section class="box pad"><h2>What the form asks you to list</h2><p class="note">Counted from what Box Beacon watches. Anything it doesn't watch has to be added by hand.</p><div class="form-lists">${r.lists.map(list).join("")}</div></section>`;
}];

// ------------------------------------------------------------------ if it breaks and I'm not here
let away = null; // the page as it was last fetched, for the window that changes it
const thing = (t) => `<li><b>${esc(t.name)}</b>${t.place ? `<span class="s">${esc(t.place)}</span>` : ""}</li>`;
REPORTS.away = ["If it breaks", () => ask("GET", "/api/reports/away"), (r) => {
  away = r;
  const steps = r.steps.map((s) => `<li><div><b>${esc(s.do)}</b><span>${esc(s.how)}</span>${s.things.length ? `<ul class="where-list">${s.things.map(thing).join("")}</ul>` : ""}</div></li>`).join("");
  const call = r.people.map((p) => `<li>${p.code}<div><b>${esc(p.name)}</b><a href="tel:${esc(p.phone.replace(/[^+\d]/g, ""))}">${esc(p.phone)}</a>${p.about ? `<span class="s">${esc(p.about)}</span>` : ""}</div></li>`).join("");
  const noPlaces = r.steps.some((s) => s.things.some((t) => !t.place && !t.name.startsWith("The box from")));
  return `${reportTop("If it breaks and I'm not here", `What to do about the network at ${esc(r.office === "Box Beacon" ? "the office" : r.office)}`, can.admin ? '<button type="button" class="btn primary" data-away>Who to call</button>' : "")}
    <div class="one-sheet">${r.first ? `<p class="read-first">${paragraphs(r.first)}</p>` : ""}
    ${can.admin && (!r.people.length || noPlaces) ? `<p class="hint no-print">${r.people.length ? "" : "Nobody is on it to call yet. Press <b>Who to call</b>. "}${noPlaces ? "It's more use with where things are: open a device and press <b>Write it down</b>, under About." : ""}</p>` : ""}
    <div class="cols"><section class="box pad" style="flex:3 1 420px"><h2>Try these, in order</h2><ol class="steps big">${steps}</ol></section>
      <div class="beside">${call ? `<section class="box pad"><h2>Who to call</h2><ul class="call-list">${call}</ul></section>` : ""}
        ${r.careful.length ? `<section class="box pad careful"><h2>Don't switch these off at the wall</h2><p class="note">They can lose files if the power goes while they're working. Call someone first.</p><ul class="where-list">${r.careful.map(thing).join("")}</ul></section>` : ""}
        ${r.wall_code ? `<section class="box pad"><h2>See what's wrong now</h2><div class="scan-code">${r.wall_code}<p class="note">Scan this with a phone on the office Wi-Fi. What's red is what's broken.</p></div></section>` : ""}</div></div></div>`;
}];
const personRow = (p = {}) => `<div class="call-row"><input type="text" class="in" data-call="name" maxlength="40" aria-label="Name" placeholder="Sam" value="${esc(p.name || "")}"><input type="tel" class="in" data-call="phone" maxlength="26" aria-label="Phone number" placeholder="020 7946 0000" value="${esc(p.phone || "")}">
    <input type="text" class="in" data-call="about" maxlength="80" aria-label="What they do" placeholder="Knows the network" value="${esc(p.about || "")}"><button type="button" class="btn icon" data-call-remove aria-label="Remove this person">✕</button></div>`;
FORMS.away = async (form) => {
  const people = [...form.querySelectorAll(".call-row")].map((row) => Object.fromEntries([...row.querySelectorAll("[data-call]")].map((box) => [box.dataset.call, box.value])));
  report.data = await ask("PUT", "/api/away", { people, provider_phone: form.provider_phone.value, first: form.first.value, wall: form.wall.checked });
  say("Saved. Print it again if it's on the wall.");
  render();
};

// ------------------------------------------------------------------ the handover pack
let pack = null;
REPORTS.handover = ["Handover pack", () => ask("GET", "/api/reports/handover"), (r) => {
  pack = r;
  const GETS_IT = { all: "Everything", critical: "Critical and down", down: "Down only", backup: "Only if nobody responds", none: "No alerts" }, HOW = { phone: "Phone", teams: "Teams", slack: "Slack", webhook: "Webhook", email: "Email" };
  const noted = r.devices.filter((d) => d.note), line = r.internet;
  const ports = (s) => s.ports.filter(([, name]) => name).map(([port, name, guess]) => `<li><b>${esc(port)}</b><span>${esc(name)}${guess ? ' <span class="s">(a guess)</span>' : ""}</span></li>`).join("");
  const areas = groupBy(r.devices, (d) => d.area);
  const rows = [...areas].map(([area, list]) => `<tr class="area-row"><th colspan="5" scope="colgroup">${esc(area)}</th></tr>${list.map((d) => `<tr><th scope="row">${esc(d.name)}<span class="s">${esc([d.make, d.system].filter(Boolean).join(", "))}</span></th><td>${esc(d.address)}<span class="s">${esc(d.mac)}</span></td><td>${esc(d.to ? `${d.to}${d.port ? `, port ${d.port}` : ""}` : "")}</td><td>${esc(d.place)}</td></tr>`).join("")}`).join("");
  const facts = [["Provider", line.provider], ["Their number", line.phone], ["Promised speed", line.down ? `${line.down} Mb/s down${line.up ? `, ${line.up} up` : ""}` : ""], ["This Box Beacon", r.link]].filter(([, v]) => v);
  return `${reportTop("Handover pack", `Everything the next person needs, as of ${dayOf(r.made)}`, can.admin ? '<button type="button" class="btn primary" data-handover>What they should know</button>' : "")}
    ${can.admin && !r.handover ? '<p class="hint no-print">The lists below fill themselves in. Press <b>What they should know</b> to add the things only you know.</p>' : ""}
    <div class="cols">${r.handover ? `<section class="box pad" style="flex:3 1 380px"><h2>Start here</h2><p class="plain">${paragraphs(r.handover)}</p></section>` : ""}
      <div class="beside"><section class="box pad"><h2>Where the passwords are</h2><p class="plain">${r.passwords ? paragraphs(r.passwords) : "Nobody has said yet."}</p><p class="note">This pack never holds a password.</p></section>
        ${facts.length ? `<section class="box pad"><h2>The internet</h2><dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl></section>` : ""}
        ${r.people.length ? `<section class="box pad"><h2>Who to call</h2><dl class="facts calls">${r.people.map((p) => `<div><dt>${esc(p.name)}${p.about ? `<span class="s">${esc(p.about)}</span>` : ""}</dt><dd>${esc(p.phone)}</dd></div>`).join("")}</dl></section>` : ""}</div></div>
    ${noted.length ? `<section class="box pad"><h2>What to know about each one</h2><dl class="to-know">${noted.map((d) => `<div><dt>${esc(d.name)}</dt><dd>${paragraphs(d.note)}</dd></div>`).join("")}</dl></section>` : ""}
    <section class="box"><div class="title"><h2>What's in each port</h2></div><div class="port-lists">${r.switches.map((s) => `<div class="port-list"><h3>${esc(s.name)}</h3><p class="s">${esc([s.model, s.address].filter(Boolean).join(", "))}</p>${ports(s) ? `<ul>${ports(s)}</ul>` : '<p class="muted">Nothing known</p>'}</div>`).join("") || '<p class="empty">No switches yet.</p>'}</div></section>
    <section class="box"><div class="title"><h2>Everything it watches</h2><span class="no-print">${sheetButton("devices")}</span></div><table class="cards-on-phone pack"><thead><tr><th scope="col">Device</th><th scope="col">Address</th><th scope="col">Plugged into</th><th scope="col">Where it is</th></tr></thead><tbody>${rows}</tbody></table></section>
    <div class="cols even"><section class="box" style="flex:1 1 340px"><h2>Certificates</h2>${r.certificates.length ? `<table class="cards-on-phone"><tbody>${r.certificates.map((c) => `<tr><th scope="row">${esc(c.name)}<span class="s">${esc(c.where)}</span></th><td class="r">${c.expires ? `Runs out ${new Date(c.expires * 1000).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" })}` : "Not read yet"}</td></tr>`).join("")}</tbody></table>` : '<p class="empty">None are watched.</p>'}</section>
      <section class="box" style="flex:1 1 340px"><h2>Who gets told</h2>${r.told.length ? `<table class="cards-on-phone"><tbody>${r.told.map((t) => `<tr><th scope="row">${esc(t.name)}<span class="s">${HOW[t.how]}</span></th><td class="r">${GETS_IT[t.gets]}</td></tr>`).join("")}</tbody></table>` : '<p class="empty">Nobody. Alerts aren\'t set up.</p>'}</section></div>`;
}];
FORMS.handover = async (form) => {
  report.data = await ask("PUT", "/api/handover", { handover: form.handover.value, passwords: form.passwords.value });
  say("Saved");
  render();
};

// ------------------------------------------------------------------ where a device is, and what to know about it
/** The part of a device's page for it, under About. */
function writtenPart(d) {
  const has = d.written;
  if (["internet", "software"].includes(d.area) || (!has.place && !has.note && !can.change)) return "";
  const change = can.change ? `<button type="button" class="text" data-note="${esc(d.id)}">${has.place || has.note ? "Change" : "Write it down"}</button>` : "";
  return `<div class="written"><h2>Where it is${has.note ? ", and what to know" : ""}</h2>${has.place ? `<p>${esc(has.place)}</p>` : ""}${has.note ? `<p>${paragraphs(has.note)}</p>` : ""}${has.place || has.note ? "" : '<p class="note">Nobody has said. It goes on the pages for when it breaks, and in the handover pack.</p>'}
    <p class="line">${change}<a href="#reports/stickers/${encodeURIComponent(d.id)}">Print a sticker for it</a></p></div>`;
}
FORMS.note = async (form) => {
  state.devices.find((d) => d.id === form.dataset.id).written = await ask("PUT", `/api/notes/${encodeURIComponent(form.dataset.id)}`, { place: form.place.value, note: form.note.value });
  say("Saved");
  render();
};

document.addEventListener("click", (ev) => {
  const on = (name) => ev.target.closest?.(`[data-${name}]`);
  const buttons = '<div class="buttons"><button class="btn primary">Save</button><button type="button" class="btn" data-window-close>Cancel</button></div>';
  const note = on("note");
  if (note) {
    const { name, written: has } = state.devices.find((d) => d.id === note.dataset.note);
    openWindow(name, `<form class="form" data-form="note" data-id="${esc(note.dataset.note)}"><label>Where is it?<input type="text" name="place" maxlength="80" value="${esc(has.place)}" placeholder="Comms cabinet, first floor"></label>
      <label>What should someone know about it?<textarea name="note" rows="4" maxlength="500" placeholder="Takes ten minutes to start. The spare is in the cupboard.">${esc(has.note)}</textarea><small>Everyone who signs in can read this, and it's printed. Never write a password here.</small></label>${buttons}</form>`);
  }
  if (on("away")) {
    openWindow("Who to call", `<form class="form" data-form="away"><fieldset><legend>People, in the order to try them</legend><div id="call-rows">${(away.people.length ? away.people : [{}]).map(personRow).join("")}</div><button type="button" class="btn small" data-call-add style="align-self:flex-start">Add someone</button></fieldset>
      <label>${esc(away.provider || "Your internet provider")}'s support number<input type="tel" class="in" name="provider_phone" maxlength="26" value="${esc(away.provider_phone)}"></label>
      <label>What should they read first?<textarea name="first" rows="3" maxlength="400" placeholder="Nothing here can be made worse by turning it off and on again, except the ones on the list.">${esc(away.first)}</textarea></label>
      <div><label class="toggle"><input type="checkbox" name="wall" ${away.wall ? "checked" : ""} ${away.wall_on || away.wall ? "" : "disabled"}> Put a code for the wall screen on it</label><p class="note indent">${away.wall_on || away.wall ? "Anyone holding the page can then see the wall screen, without signing in." : "Switch the wall screen on first, in Settings."}</p></div>${buttons}</form>`);
  }
  if (on("call-add")) { document.getElementById("call-rows").insertAdjacentHTML("beforeend", personRow()); document.querySelector("#call-rows .call-row:last-child input").focus(); }
  if (on("call-remove")) { const rows = document.getElementById("call-rows"), row = on("call-remove").closest(".call-row"); if (rows.children.length > 1) row.remove(); else row.querySelectorAll("input").forEach((box) => { box.value = ""; }); }
  if (on("handover")) {
    openWindow("What they should know", `<form class="form" data-form="handover"><label>Tell the next person<textarea name="handover" rows="8" maxlength="3000" placeholder="What's unusual here, what always goes wrong, and what you'd do next.">${esc(pack.handover)}</textarea></label>
      <label>Where are the passwords kept?<textarea name="passwords" rows="2" maxlength="300" placeholder="In the password manager, under Network. The office manager can open it.">${esc(pack.passwords)}</textarea><small>Say where. Never write one here.</small></label>${buttons}</form>`);
  }
});
