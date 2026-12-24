/*
  Box Beacon dashboard - the page a sticker opens: what's wrong with this one?

  What it does: says how the device is now and what's already known, so nobody
  reports the same thing twice, then takes a few words about what's wrong. That
  becomes an issue, and whoever gets alerts is told. Made for a phone.
  What uses it: app/static/index.html. Its address is #report/ and the device's id.
  What it needs: app.js, and the server's /api/reported. Anyone who can sign in
  may use it, readers included.
*/
"use strict";

let scannedOne = null; // the device that was scanned, from /api/reported
let thanked = null;    // once it's been sent: the issue it went into, and whether anyone gets a message about it
const OFTEN = { printer: ["It won't print", "Paper is jammed", "Out of ink or toner"], printer3d: ["It won't print", "It stopped part way"], wifi: ["No Wi-Fi here", "The Wi-Fi is slow"], computer: ["It won't start", "It's very slow", "No internet on it"],
  camera: ["No picture", "It's pointing the wrong way"], phone: ["No dial tone", "The sound is bad"], tv: ["No picture", "No sound"] };
const USUALLY = ["It's not working", "It's slow", "It's making a noise"];

PAGES.report = {
  async load(id) {
    if (scannedOne?.id !== id) thanked = null;
    try { scannedOne = await ask("GET", `/api/reported/${encodeURIComponent(id)}`); } catch (err) { scannedOne = { id, gone: err.message }; }
  },
  draw(id) {
    const d = scannedOne?.id === id ? scannedOne : null;
    if (!d) return '<p class="empty">Loading…</p>';
    if (d.gone) return `<header class="head"><div><h1>That sticker is out of date</h1><p>${esc(d.gone)}</p></div></header><a class="btn" href="#overview">See everything</a>`;
    if (thanked) return `<div class="scanned"><section class="box empty"><h2>Thank you</h2>It's on the list, as issue ${thanked.issue}.${thanked.told ? " Whoever looks after it is being told now." : ""}<div class="buttons" style="justify-content:center;margin-top:16px"><a class="btn primary" href="#issues/${thanked.issue}">See what happens to it</a><button type="button" class="btn" data-more-wrong>Something else</button></div></section></div>`;
    const known = d.known.map((k) => `<li>${dot("warn")}<span>${esc(k.what)}<span class="s">Since ${whenInside(k.since)}. ${k.owner ? `${esc(k.owner)} is looking after it.` : "Nobody has taken it yet."}</span></span></li>`).join("");
    return `<div class="scanned"><header class="head"><div><h1>What's wrong with ${esc(d.name)}?</h1><p>${d.place ? `${esc(d.place)}. ` : ""}${pill(d.stage)}</p></div></header>
      ${known ? `<section class="box says"><div class="title"><h2>Already known</h2></div><ul>${known}</ul></section>` : ""}
      <section class="box pad"><form class="form" data-form="report" data-id="${esc(d.id)}"><div class="chips" role="group" aria-label="What happens most often">${(OFTEN[d.type] || USUALLY).map((words) => `<button type="button" class="btn" data-wrong="${esc(words)}">${esc(words)}</button>`).join("")}</div>
        <label>${known ? "Something else?" : "In your own words"}<textarea name="what" rows="3" maxlength="500" required></textarea></label><div class="buttons"><button class="btn primary">Tell someone</button></div></form></section></div>`;
  },
};
FORMS.report = async (form) => {
  thanked = await ask("POST", "/api/reported", { device: form.dataset.id, what: form.what.value });
  delete form.dataset.changed;
  render();
};
document.addEventListener("click", (ev) => {
  const words = ev.target.closest?.("[data-wrong]");
  if (words) { const box = document.querySelector('[data-form="report"] textarea'); box.value = `${words.dataset.wrong}. `; box.focus(); box.dispatchEvent(new Event("input", { bubbles: true })); }
  if (ev.target.closest?.("[data-more-wrong]")) { thanked = null; render(); }
});
