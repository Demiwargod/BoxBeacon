/*
  Box Beacon dashboard - Settings, Other programs: keys for whatever reads Box Beacon by itself.

  What it does: lists the keys, makes one and shows it once, and takes one
  away. Below them is what a key can read, with a line to try.
  What uses it: app/static/settings.js, which draws the page this fills in.
  What it needs: app.js (windows, FORMS, ask, codeLine), and the server's
  /api/settings/keys. What the addresses answer is in app/api_outside.py.
*/
"use strict";

let keys = null; // the latest answer from /api/settings/keys
const CAN_READ = [["summary", "How many devices are up, down or in trouble, and whether the internet is up"], ["devices", "Every device, its readings, and what it's plugged into"],
  ["issues", "What's wrong now. Add ?status=all for the last month"], ["switches", "Every switch, and what's in each port"], ["internet", "Dropouts and speed tests. Add ?days=30"]];

/** Fetch and draw the page. */
async function loadKeys() {
  try { keys = (await ask("GET", "/api/settings/keys")).keys; } catch (err) { notLoaded("keys", err); return; }
  drawKeys();
}
/** The keys, and what they're for. */
function drawKeys() {
  const box = document.getElementById("settings-keys");
  if (!box) return;
  const rows = keys.map((k) => `<tr><th scope="row">${esc(k.name)}<span class="s">Ends in ${esc(k.end)}. Made by ${esc(k.by)}, ${whenInside(k.made)}</span></th>
      <td class="muted">${k.used ? `Used ${ago(k.used)}` : "Not used since Box Beacon started"}</td><td class="r"><button type="button" class="btn small" data-key-remove="${esc(k.id)}" data-name="${esc(k.name)}">Remove</button></td></tr>`).join("");
  box.innerHTML = `<div class="line" style="justify-content:space-between"><h3>${keys.length ? plural(keys.length, "key") : "No keys yet"}</h3>${hasPart("keys") ? '<button type="button" class="btn primary" data-key-add>Make a key</button>' : ""}</div>${lockedNote("keys", `Keys need a licence.${keys.length ? " Until there is one, these don't work." : ""}`)}
    ${rows ? `<div class="scroll wide-list"><table class="cards-on-phone"><thead><tr><th scope="col">For</th><th scope="col">Last used</th><th scope="col"><span class="sr">Remove</span></th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
    <p class="note">For a dashboard, a help desk or a script. A key can only look, never change anything, and it isn't anyone's password.</p>
    <h3>What a key can read</h3>
    <ul class="addresses">${CAN_READ.map(([path, about]) => `<li><code>/api/v1/${path}</code><span>${about}</span></li>`).join("")}</ul>
    <p class="note">Send the key in a header called <code>X-Api-Key</code>. The answer is JSON. The README says what every part of it means.</p>`;
}
FORMS.key = async (form) => {
  const made = await ask("POST", "/api/settings/keys", { name: form.name.value });
  keys = made.keys;
  drawKeys();
  openWindow("Copy this key now", `<p style="margin-top:0">It isn't kept, so it <strong>won't be shown again</strong>. Treat it like a password.</p>${codeLine(made.key)}
    <p class="note" style="margin-top:14px">To try it, run this on a computer on your network:</p>${codeLine(`curl -H "X-Api-Key: ${made.key}" ${location.origin}/api/v1/summary`)}
    <div class="buttons"><button type="button" class="btn primary" data-window-close>I've copied it</button></div>`);
};

document.addEventListener("click", async (ev) => {
  if (ev.target.closest?.("[data-key-add]")) {
    openWindow("Make a key", `<form class="form" data-form="key" autocomplete="off"><label>What will use it?<input type="text" name="name" maxlength="40" required placeholder="Grafana"><small>One key for each program, so you can take one away without stopping the others.</small></label>
      <div class="buttons"><button class="btn primary">Make it</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
  }
  const gone = ev.target.closest?.("[data-key-remove]");
  if (gone && confirm(`Remove the key for ${gone.dataset.name}? Whatever uses it stops working straight away.`)) {
    const answer = await tryTo("DELETE", `/api/settings/keys/${encodeURIComponent(gone.dataset.keyRemove)}`, null, "Removed");
    if (answer) { keys = answer.keys; drawKeys(); }
  }
});
