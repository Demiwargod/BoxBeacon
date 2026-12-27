/*
  Box Beacon dashboard - Settings, Change log: who changed what, and who signed in.

  What it does: lists every change, newest first, with a search box and a
  spreadsheet to download.
  What uses it: app/static/settings.js, which draws the page this fills in.
  What it needs: app.js, and the server's /api/settings/changes.
*/
"use strict";

const changeLog = { search: "", rows: [], more: false };
const PAGE_OF_CHANGES = 200; // how many the server sends at a time

/** Fetch the newest, or the ones after those already shown, and draw them. */
async function loadChanges(further = false) {
  const box = document.getElementById("settings-changes");
  if (box && !hasPart("people")) { box.innerHTML = lockedNote("people", "The change log needs a licence. Changes are still written down, so they'll be here when there is one."); return; }
  const search = changeLog.search, before = further ? changeLog.rows.at(-1).id : 0;
  try {
    const { changes } = await ask("GET", `/api/settings/changes?search=${encodeURIComponent(search)}&before=${before}`);
    if (search !== changeLog.search) return; // something else has been typed since
    changeLog.rows = further ? [...changeLog.rows, ...changes] : changes;
    changeLog.more = changes.length === PAGE_OF_CHANGES;
  } catch (err) { notLoaded("changes", err); return; }
  drawChanges();
}
/** The search box, once, then the list under it. */
function drawChanges() {
  const box = document.getElementById("settings-changes");
  if (!box) return;
  if (!document.getElementById("changes-find")) {
    box.innerHTML = `<div class="line" style="justify-content:space-between"><label class="find">${picture("find", 16)}<span class="sr">Find a person or a change</span><input type="search" id="changes-find" placeholder="Find a person or a change" value="${esc(changeLog.search)}" autocomplete="off" spellcheck="false"></label>
      <a class="btn" href="/api/settings/changes/sheet" download>Spreadsheet</a></div><div id="changes-list"></div>
      <p class="note">Kept for as long as events are: Settings, History says how long. What was typed isn't kept, in case it was a password.</p>`;
  }
  const rows = changeLog.rows.map((c) => `<tr><td class="nowrap">${when(c.ts)}</td><th scope="row">${esc(c.who)}${c.how ? `<span class="s">${esc(c.how[0].toUpperCase() + c.how.slice(1))}</span>` : ""}</th>
      <td>${esc(c.what)}${c.about ? `<span class="s">${esc(c.about)}</span>` : ""}</td></tr>`).join("");
  document.getElementById("changes-list").innerHTML = rows ? `<div class="scroll wide-list"><table class="cards-on-phone"><thead><tr><th scope="col">When</th><th scope="col">Who</th><th scope="col">What</th></tr></thead><tbody>${rows}</tbody></table></div>${changeLog.more ? '<button type="button" class="btn" data-changes-more>Show older</button>' : ""}`
    : `<p class="empty">${changeLog.search ? "Nothing matches that." : "Nothing has been changed yet."}</p>`;
}

let changesTimer = null;
document.addEventListener("input", (ev) => {
  if (ev.target.id !== "changes-find") return;
  changeLog.search = ev.target.value.trim();
  clearTimeout(changesTimer);
  changesTimer = setTimeout(loadChanges, 300); // once they've stopped typing
});
document.addEventListener("click", (ev) => { if (ev.target.closest?.("[data-changes-more]")) loadChanges(true); });
