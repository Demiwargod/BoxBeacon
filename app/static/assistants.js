/*
  Box Beacon dashboard - Settings, AI assistants: which ones may look, and what they've looked at.

  What it does: gives the address to paste into an assistant, which then asks
  to sign in (app/assistant_sign_in.py has the page where that's allowed), or
  makes a key for one that wants a key, and shows it once. Each is connected for
  as long as was picked, and can be stopped, or connected again, whenever
  someone wants to. It also says what an assistant can ask, what it's never
  told, and what it asked.
  What uses it: app/static/settings.js, which draws the page this fills in.
  What it needs: app.js (windows, FORMS, ask, codeLine), and the server's
  /api/settings/assistants. What each question answers is in app/assistant_tools.py.
*/
"use strict";

let helpers = null; // the latest answer from /api/settings/assistants
const NEVER_TOLD = ["Passwords and keys", "The wall screen's address", "Hardware addresses, and your address on the internet", "The names and emails of people who sign in", "The notes you've written about a device"];

const HOW_LONG = { hour: "For an hour", day: "For a day", week: "For a week", always: "Until I stop it" };
/** The choice of how long one stays connected. */
const lookFor = () => `<select name="lasts">${Object.entries(HOW_LONG).map(([key, words]) => `<option value="${key}" ${key === "day" ? "selected" : ""}>${words}</option>`).join("")}</select>`;
/** A time that hasn't come yet: "19:47 today", or "Thu 7 January at 19:47". */
const lookUntil = (ts) => {
  const then = new Date(ts * 1000), time = then.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }), days = Math.round((new Date(then).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86400000);
  return days < 1 ? `${time} today` : days === 1 ? `${time} tomorrow` : `${then.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "long" })} at ${time}`;
};

/** Fetch and draw the page. */
async function loadAssistants() {
  try { helpers = await ask("GET", "/api/settings/assistants"); } catch (err) { notLoaded("assistants", err); return; }
  drawAssistants();
}
/** The ones that may look, what they can and can't know, and what they've asked. */
function drawAssistants() {
  const box = document.getElementById("settings-assistants");
  if (!box) return;
  const all = helpers.assistants, on = all.filter((a) => a.connected).length;
  const state = (a) => (a.connected ? `<span class="pill ok">${mark("ok")}Connected</span><span class="s">${a.until ? `Until ${lookUntil(a.until)}` : "Until you stop it"}. ${a.used ? `Last asked ${ago(a.used)}` : "Nothing asked yet"}</span>` : `<span class="pill offline">${mark("offline")}Not connected</span><span class="s">It can't look at anything</span>`);
  const buttons = (a) => { const one = `data-ident="${esc(a.id)}" data-name="${esc(a.name)}"`; return a.connected ? `<button type="button" class="btn small" data-assistant-stop ${one}>Stop</button>` : `<button type="button" class="btn small primary" data-assistant-connect ${one}>Connect</button> <button type="button" class="btn small" data-assistant-remove ${one}>Remove</button>`; };
  const rows = all.map((a) => `<tr><th scope="row">${esc(a.name)}<span class="s">${a.where ? `Signed in from ${esc(a.where)}. Allowed by ${esc(a.by)}` : `Key ends in ${esc(a.end)}. Made by ${esc(a.by)}`}, ${whenInside(a.made)}</span></th>
      <td>${state(a)}</td><td class="r nowrap">${buttons(a)}</td></tr>`).join("");
  const looked = helpers.looked.map((l) => `<tr><td class="nowrap">${when(l.ts)}</td><th scope="row">${esc(l.what)}${l.about ? `<span class="s">${esc(l.about)}</span>` : ""}</th><td class="muted">${esc(l.who)}${l.ok ? "" : ". It couldn't be answered"}</td></tr>`).join("");
  box.innerHTML = `<div class="line" style="justify-content:space-between"><h3>${on ? `${plural(on, "assistant")} connected now` : "No assistant is connected"}</h3><button type="button" class="btn primary" data-assistant-add>Add an assistant</button></div>
    ${rows ? `<div class="scroll wide-list"><table class="cards-on-phone stacked"><thead><tr><th scope="col">Assistant</th><th scope="col">Now</th><th scope="col"><span class="sr">Connect or stop it</span></th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}
    <p class="note">You choose when one is connected, and for how long. The rest of the time it can't see anything. While it is connected, it only looks when somebody asks it a question.</p>
    <p class="note">It can only look. It can't change, switch, restart or delete anything, here or on your devices, whatever it's told to do.</p>
    <h3>What it can ask about</h3>
    <ul class="can">${helpers.can_ask.map((name) => `<li>${esc(name)}</li>`).join("")}</ul>
    <h3>What it's never told</h3>
    <ul class="can not">${NEVER_TOLD.map((name) => `<li>${name}</li>`).join("")}</ul>
    <p class="note"><b>What it reads goes to the company that runs the assistant.</b> That includes the names of your devices, their addresses on your own network, and lines from their logs. Only connect one you'd trust with that.</p>
    ${looked ? `<h3>What it has looked at</h3><div class="scroll wide-list"><table class="cards-on-phone"><thead><tr><th scope="col">When</th><th scope="col">What</th><th scope="col">Who</th></tr></thead><tbody>${looked}</tbody></table></div><p class="note">The latest 30, since Box Beacon started.</p>` : ""}`;
}
/** Whether an assistant can be sent here to sign in: that needs https, at a name and not a number. */
const canSignIn = () => location.protocol === "https:" && !/^[\d.]+$|^\[/.test(location.hostname);
/** What stands in the way when people sign in to this Box Beacon through Cloudflare. */
const pastCloudflare = () => (helpers.through_cloudflare && location.protocol === "https:" ? `<p class="hint amber">You sign in here through Cloudflare, and it stops anything that hasn't. <a href="https://boxbeacon.co.uk/guide/assistants#through-cloudflare" target="_blank" rel="noopener">How to let an assistant past</a>. It takes two minutes, and you only do it once.</p>` : "");
/** The form that makes a key. */
const keyForm = () => `<form class="form" data-form="assistant" autocomplete="off"><label>What do you call it?<input type="text" name="name" maxlength="40" required placeholder="My assistant"><small>Each one gets a key of its own, so you can stop one without stopping the others.</small></label>
      <label>How long may it look?${lookFor()}<small>After that it can't see anything until you press Connect again. You won't have to paste the key again.</small></label>
      <div class="buttons"><button class="btn primary">Make its key</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`;

FORMS.assistant = async (form) => {
  helpers = await ask("POST", "/api/settings/assistants", { name: form.name.value, lasts: form.lasts.value });
  const address = location.origin + helpers.address, name = "box-beacon";
  drawAssistants();
  openWindow("Paste these into your assistant", `<p style="margin-top:0">Look for <strong>Add custom connector</strong> or <strong>Add MCP server</strong> in its settings. Where it asks how to sign in, choose <strong>API key</strong>.</p>
    <h3>The address</h3>${codeLine(address)}
    <h3>The key</h3>${codeLine(helpers.key)}
    <p class="note">The key isn't kept, so it <strong>won't be shown again</strong>. Treat it like a password.</p>
    ${pastCloudflare()}
    <details class="more"><summary>It wants a file, not a form</summary><p class="note">Some programs keep their list of MCP servers in a file. Add this to it:</p>${codeLine(JSON.stringify({ mcpServers: { [name]: { type: "http", url: address, headers: { Authorization: `Bearer ${helpers.key}` } } } }))}</details>
    <div class="buttons"><button type="button" class="btn primary" data-window-close>I've copied them</button></div>`);
};
FORMS.assistantAgain = async (form) => {
  helpers = await ask("POST", `/api/settings/assistants/${encodeURIComponent(form.dataset.ident)}/connect`, { lasts: form.lasts.value });
  drawAssistants();
};

document.addEventListener("click", async (ev) => {
  const near = (what) => ev.target.closest?.(`[data-assistant-${what}]`), stop = near("stop"), again = near("connect"), gone = near("remove");
  if (near("add") && canSignIn()) {
    openWindow("Add an assistant", `<p style="margin-top:0">In your assistant's settings, look for <strong>Add custom connector</strong> or <strong>Add MCP server</strong>, and paste this address:</p>
      ${codeLine(location.origin + helpers.address)}
      <p>It brings you back here to say yes, and for how long. If it asks how to sign in, choose <strong>OAuth</strong>.</p>
      ${pastCloudflare()}
      <div class="buttons"><button type="button" class="btn primary" data-window-close>I've copied it</button><button type="button" class="btn" data-assistant-key>It wants a key</button></div>`);
  } else if (near("add") || near("key")) {
    openWindow("Add an assistant", `${canSignIn() ? "" : `<p class="hint" style="margin-top:0">Only something on your own network can reach this address, and it needs a key. For an assistant that runs on the internet, such as an app on your phone, open Box Beacon at its https address and come back to this page.</p>`}${keyForm()}`);
  }
  if (again) {
    openWindow(`Connect ${again.dataset.name}`, `<form class="form" data-form="assistantAgain" data-ident="${esc(again.dataset.ident)}"><label>How long may it look?${lookFor()}<small>It starts now, and you can stop it sooner. Nothing has to be pasted again.</small></label>
      <div class="buttons"><button class="btn primary">Connect</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
  }
  let answer = null;
  if (stop) answer = await tryTo("POST", `/api/settings/assistants/${encodeURIComponent(stop.dataset.ident)}/stop`, {}, "Stopped. It can't look at anything now");
  if (gone && confirm(`Remove ${gone.dataset.name}? It would have to be added again.`)) answer = await tryTo("DELETE", `/api/settings/assistants/${encodeURIComponent(gone.dataset.ident)}`, null, "Removed");
  if (answer) { helpers = answer; drawAssistants(); }
});
