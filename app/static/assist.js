/*
  Box Beacon dashboard - Assist, Update controller.

  What it does: says when each machine is updated, what each is missing and
  when that goes in, how it went, and, when one fails, why. Its pages are the
  plan, the patch report, the updates, the results, why it stopped, the
  machines and their working hours. Only admins see them.
  What uses it: app/static/index.html, after app.js. The pages add themselves
  to PAGES and FORMS there.
  What it needs: app.js for the shared helpers, assist.css, and the server's
  /api/updates-plan.
*/
"use strict";

let duty = null;             // the latest answer from /api/updates-plan
let dutyMonth = null;        // the month on the plan, from /api/updates-plan/month
let dutyAhead = 0;           // how many months after this one that is
let dutyShow = "all";        // the tile that's pressed on the patch report
const dutyOpen = new Set();  // the machines and results that are unfolded

const DUTY_WEEKS = ["First week", "Second week", "Third week", "Fourth week"];
const DUTY_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const DUTY_ORDER = { bronze: "Goes first", silver: "Goes second", gold: "Goes third", platinum: "Goes last, one at a time" };
/** How a machine stands: the colour of its label, and the words. */
const DUTY_STATES = { failed: ["crit", "Needs you"], accepted: ["warn", "Left out"], "not allowed": ["unknown", "Not allowed yet"], quiet: ["warn", "Not heard from"], late: ["warn", "One would be late"], planned: ["info", "Planned"], held: ["offline", "Held"], none: ["ok", "Nothing missing"] };
/** The tiles on the patch report, and which machines each one shows. */
const DUTY_TILES = [["all", "Missing something", "On the machines below", ["failed", "accepted", "late", "planned", "held"]], ["planned", "Planned", "Everything has a date", ["planned"]], ["late", "Would be late", "After day 14", ["late"]],
  ["you", "Need you", "Nothing happens until you decide", ["failed", "accepted", "not allowed", "quiet"]], ["held", "Held", "Somebody stopped it", ["held"]]];

/** Which ones, as "curl, nano, zstd and 31 more". */
const someOf = (names, most = 6) => `${names.slice(0, most).join(", ")}${names.length > most ? ` and ${names.length - most} more` : ""}`;
/** "Bronze" in its colour, as a small square and a word. */
const teamMark = (team) => `<span class="team"><i class="sq team-${esc(team)}"></i>${esc(team[0].toUpperCase() + team.slice(1))}</span>`;
/** A moment, as "Wed 20 Jan, 19:07". */
const dutyTime = (seconds) => (seconds ? new Date(seconds * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");
/** A box to choose from. `what` says what changes, for the listener below. */
const pickOne = (label, what, options, chosen, more = "") => `<label class="one-pick"><span class="s">${esc(label)}</span><select class="pick" data-duty-set="${esc(what)}" ${more}>${options.map(([value, words]) => `<option value="${esc(value)}"${String(value) === String(chosen) ? " selected" : ""}>${esc(words)}</option>`).join("")}</select></label>`;
/** The number from a phone, if this person signs in with one. */
const codeBox = () => (!state.user?.two_step ? "" : `<label>The number from your phone<input type="text" name="code" required inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="6 numbers"></label>`);

/** Keep the latest answer. The red number in the menu goes by it too, or it would be a moment behind. */
function keepDuty(answer) {
  duty = answer;
  state.menu.assist.stopped = duty.block ? 1 : 0;
}

/** The line across the top of a page while everything is stopped. */
function dutyStopped() {
  if (duty.block) return `<section class="stopped" role="status"><p><b>All updates are paused.</b> ${esc(duty.block.name)} didn't pass: ${esc(duty.block.result.reason.problem)}. Nothing goes in, on any machine, until you decide.</p><a class="btn primary" href="#assist/blocked">See why, and decide</a></section>`;
  if (duty.paused) return `<section class="stopped amber" role="status"><p><b>${esc(duty.paused.by)} paused all updates</b>, ${esc(dutyTime(duty.paused.at))}. A machine that's part way through finishes. Nothing else starts.</p><button type="button" class="btn primary" data-duty-go>Carry on with updates</button></section>`;
  return "";
}

PAGES.assist = {
  async load() {
    if (!can.admin) return;
    const [now, month] = await Promise.all([ask("GET", "/api/updates-plan"), ask("GET", `/api/updates-plan/month?ahead=${dutyAhead}`)]);
    dutyMonth = month;
    keepDuty(now);
  },
  draw() {
    if (!can.admin) return `<header class="head"><div><h1>Update controller</h1><p>Only admins can see this.</p></div></header>`;
    if (!duty) return `<header class="head"><div><h1>Update controller</h1></div></header><p class="empty">Loading…</p>`;
    const page = parts()[1].split("/")[0];
    return `<div class="assist">` + this[["plan", "report", "updates", "results", "blocked", "machines", "hours"].includes(page) ? page : "plan"]() + "</div>";
  },
  /** The top of each page. */
  head(title, about, buttons = "") {
    return `<header class="head"><div><h1>${title}</h1><p>${about}</p></div>${buttons ? `<div class="buttons">${buttons}</div>` : ""}</header>`;
  },

  // ---------------------------------------------------------------- the plan
  plan() {
    const pause = duty.paused || duty.block ? "" : `<button type="button" class="btn danger" data-duty-pause>Pause all updates</button>`;
    const head = this.head("Update plan", duty.block || duty.paused ? "Nothing goes in for now." : duty.next ? `Next: ${esc(duty.next.group)}, on ${esc(duty.next.day)} at ${esc(duty.next.time)}` : "Which machines are updated, and when.", duty.next ? pause : "");
    const none = duty.groups.some((g) => g.machines.length) ? "" : `<section class="box pad"><h2>Nothing is updated yet</h2><p class="plain">Box Beacon only updates a machine once somebody has said yes on the machine itself. Choose one to start with. A quiet one is best: not the one you can least do without.</p><p><a class="btn primary" href="#assist/machines">Choose a machine</a></p></section>`;
    const hours = Array.from({ length: 24 }, (_, n) => [`${String(n).padStart(2, "0")}:00`, `${String(n).padStart(2, "0")}:00`]);
    const times = (now) => (hours.some(([h]) => h === now) ? hours : [...hours, [now, now]].sort());
    const cards = duty.groups.map((g) => `<section class="box team-box"><header class="team-top team-${g.id}"><h2>${esc(g.name)}</h2><span>${DUTY_ORDER[g.id]}</span></header><div class="pad">
        <div class="picks">${pickOne("Week", `group:${g.id}:week`, DUTY_WEEKS.map((w, n) => [n + 1, w]), g.week, `aria-label="${esc(g.name)}: week"`)}${pickOne("Day", `group:${g.id}:day`, DUTY_DAYS.map((d, n) => [n, d]), g.day, `aria-label="${esc(g.name)}: day"`)}
          ${pickOne("From", `group:${g.id}:from`, times(g.from), g.from, `aria-label="${esc(g.name)}: from"`)}${pickOne("Until", `group:${g.id}:until`, times(g.until), g.until, `aria-label="${esc(g.name)}: until"`)}</div>
        <p class="plain"><b>Every month</b><span class="s">${esc(g.dates.join(", "))}, and so on</span></p>
        ${g.again.length ? `<p class="plain"><b>And 2 weeks later: ${esc(g.again.join(", "))}</b><span class="s">${esc(g.again_dates.join(", "))}, and so on</span></p>` : ""}
        <p class="hint ${{ ok: "green", warn: "amber", bad: "red" }[g.says.level]}">${{ ok: "✓", warn: "!", bad: "!" }[g.says.level]} ${esc(g.says.text)}</p>
        <div class="team-list">${g.machines.map((m) => `<div><span><a href="${deviceLink(m.id)}"><b>${esc(m.name)}</b></a><span class="s">${esc(m.words)}${duty.places.length > 1 ? `, ${esc(m.place)}` : ""}</span></span>
            <select class="pick" data-duty-set="machine:${esc(m.id)}:group" aria-label="Which group ${esc(m.name)} is in">${duty.groups.map((o) => `<option value="${o.id}"${o.id === g.id ? " selected" : ""}>${esc(o.name)}</option>`).join("")}</select>
            <button type="button" class="btn small" data-duty-again="${esc(m.id)}" aria-pressed="${m.again}">${m.again ? "✓ Repeats 2 weeks later" : "Repeat 2 weeks later"}</button></div>`).join("") || `<p class="s">No machines yet</p>`}</div></div></section>`).join("");
    return `${head}${dutyStopped()}${none}<div class="teams">${cards}</div>${this.month()}
      <section class="box pad duty-rules"><p><b>Nothing starts in working hours.</b> Every time here is the machine's own. <a href="#assist/hours">Working hours</a></p><p><b>If one fails, everything stops.</b> You're told why, with its log entries, and nothing else goes in until you decide.</p><p><b>Off when its turn comes?</b> It goes the next night it's on, at its group's usual times.</p><p><b>Restarts stay inside the window.</b> Nothing new starts in the last 30 minutes, so there's time for one.</p></section>`;
  },
  /** The month, as weeks of days, and how long things wait. */
  month() {
    const words = (day) => { const turns = day.turns.map((t) => `${t.again ? "↻ " : ""}${t.group[0].toUpperCase()}${t.group.slice(1)}`); return turns.length ? turns.join(", ") : { patch: "Patch Tuesday", limit: "Day 14", wait: "Wait" }[day.note] || ""; };
    const look = (day) => (day.turns.length ? (day.turns.every((t) => t.again) ? `again team-${day.turns[0].group}` : `team-${day.turns.find((t) => !t.again).group}`) : day.note && `is-${day.note}`);
    const rows = dutyMonth.weeks.map((week) => `<tr><th scope="row">${esc(week.name)}</th>${week.days.map((day) => `<td class="${look(day)}${day.date === dutyMonth.today ? " today" : ""}"><span>${day.month === dutyMonth.month ? day.day : new Date(`${day.date}T12:00`).toLocaleDateString([], { day: "numeric", month: "short" })}</span><b>${esc(words(day))}</b>${day.turns.some((t) => t.again) ? '<i aria-hidden="true">↻</i>' : ""}</td>`).join("")}</tr>`).join("");
    const c = duty.covered, wide = !c.any ? "" : c.once.length ? `<p class="hint amber">! ${esc(c.once.join(", "))} only ${c.once.length > 1 ? "go" : "goes"} once a month. Security updates for a Pi or Linux can come out on any day, so one could be ${c.once_days} days old before it goes in. Cyber Essentials allows ${c.limit}.</p>`
      : `<p class="hint ${c.days > c.limit ? "amber" : "green"}">${c.days > c.limit ? "!" : "✓"} A security update for a Pi or Linux is never more than ${c.days} days old when it goes in, if the machine is on. Cyber Essentials allows ${c.limit}.</p>`;
    return `<section class="box pad" aria-label="The month"><div class="line duty-month"><h2 aria-live="polite">${esc(dutyMonth.name)}</h2><span class="buttons"><button type="button" class="btn" data-duty-month="-1"${dutyAhead ? "" : " disabled"}>Month before</button><button type="button" class="btn" data-duty-month="1">Month after</button></span></div>
      <div class="scroll"><table class="duty-weeks"><thead><tr><td></td>${DUTY_DAYS.map((d) => `<th scope="col">${d.slice(0, 3)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>
      <p class="duty-key" aria-hidden="true">${duty.groups.map((g) => teamMark(g.id)).join("")}</p>
      <p class="s">Weeks run Monday to Sunday. The first week is the one with the month's first Tuesday in it, so Patch Tuesday is always in the second. ↻ is the repeat, for the machines you've picked. In a month with five weeks it goes once more.</p>
      <div class="line"><label class="line">Wait before anything goes in ${`<select class="pick" data-duty-set="wait_days">${[...new Set([0, 3, 7, 10, 14, duty.wait_days])].sort((a, b) => a - b).map((n) => `<option value="${n}"${n === duty.wait_days ? " selected" : ""}>${n ? plural(n, "day") : "No wait"}</option>`).join("")}</select>`}</label><span class="s">Time for a bad update to show itself on other people's machines, and for you to hold it</span></div>
      <label class="toggle"><input type="checkbox" data-duty-set="quick"${duty.security_waits ? "" : " checked"}> Security updates don't wait on machines that repeat. Everything else does</label>${wide}</section>`;
  },

  // ---------------------------------------------------------------- the patch report
  report() {
    const head = this.head("Patch report", "What every machine is missing, and when it goes in.", `<button type="button" class="btn" data-duty-print>Print</button>`);
    const in_ = (keys) => duty.report.filter((m) => keys.includes(m.state));
    const tiles = DUTY_TILES.map(([key, name, about, keys]) => `<button type="button" class="tile" data-duty-show="${key}" aria-pressed="${dutyShow === key}"><span class="k">${name}</span><strong>${in_(keys).length}</strong><span class="s">${about}</span></button>`).join("");
    const keys = dutyShow === "all" ? null : DUTY_TILES.find(([key]) => key === dutyShow)[3], rows = duty.report.filter((m) => !keys || keys.includes(m.state));
    const goes = (g) => (g ? `<b>${esc(g.day)}</b><span class="s">${esc(g.time)}${g.again ? ", the repeat" : ""}</span>` : "");
    const why = (m, line) => (line.held ? `<b>Held by ${esc(line.held.by)}</b><span class="s">${esc(line.held.why || "No date until it's let go")}</span>` : line.goes ? `${goes(line.goes)}${line.late ? `<span class="s late">Late: after day 14. Send it early from <a href="#assist/updates">Updates</a></span>` : line.early ? '<span class="s">Sent early</span>' : ""}` : `<b>No date</b><span class="s">Its working hours leave no room for its window</span>`);
    const body = rows.map((m) => {
      const [level, words] = DUTY_STATES[m.state], open = dutyOpen.has(m.id) && m.missing.length;
      const first = m.state === "not allowed" ? `<b>No date</b><span class="s"><a href="#assist/machines">It has to say yes first</a></span>` : m.state === "quiet" ? `<b>No date</b><span class="s">${m.heard ? `Last heard from ${esc(dutyTime(m.heard))}` : "Its helper hasn't been in touch yet"}</span>` : goes(m.goes) || (m.missing.length ? "<b>No date</b>" : "");
      return `<tbody><tr class="${open ? "open" : ""}"><th scope="row">${m.missing.length ? `<button type="button" class="text" data-duty-open="${esc(m.id)}" aria-expanded="${Boolean(open)}"><span aria-hidden="true">${open ? "▾" : "▸"}</span> ${esc(m.name)}</button>` : `<b class="flat">${esc(m.name)}</b>`}<span class="s">${m.allowed ? `${esc(m.group[0].toUpperCase() + m.group.slice(1))}, ${esc(m.place)}` : esc(m.words)}</span></th>
          <td data-is="Missing">${m.count ? plural(m.count, "update") : m.allowed && m.state !== "quiet" ? "Nothing" : ""}<span class="s">${m.count ? `${m.security || "None"} for security` : m.last ? `${m.last.count} went in ${esc(dutyTime(m.last.ended))}` : ""}</span></td><td data-is="Waiting for">${m.missing.length ? plural(m.days, "day") : ""}</td><td data-is="Goes in">${first}</td><td>${pill(level, words)}</td></tr>
        ${open ? m.missing.map((line) => `<tr class="open inner"><td colspan="2"><b>${line.others ? `${line.count} other ${line.count === 1 ? "package" : "packages"}` : esc(line.name)}</b><span class="s">${line.security ? "Security" : "Ordinary"}${line.others ? `: ${esc(someOf(line.names))}` : line.new && `, ${esc(line.new)}`}</span></td><td data-is="Waiting for">${plural(line.days, "day")}</td><td colspan="2" data-is="Goes in">${why(m, line)}</td></tr>`).join("") : ""}</tbody>`;
    }).join("");
    const table = `<div class="scroll"><table class="duty-table" style="min-width:820px"><thead><tr><th scope="col">Machine</th><th scope="col">Missing</th><th scope="col">Waiting for</th><th scope="col">Goes in</th><th scope="col">How it stands</th></tr></thead>${body}</table></div>`;
    return `${head}<div class="tiles">${tiles}</div>${dutyStopped()}<section class="box">${rows.length ? table : `<p class="empty">${duty.report.length ? "Nothing here matches." : "No machine that can be updated has reported yet. Add a Windows PC, a Raspberry Pi or a Linux machine in New devices."}</p>`}</section>
      <p class="note">Each machine says what it's missing, and looks again every hour. The dates come from the plan.</p>`;
  },

  // ---------------------------------------------------------------- the updates
  updates() {
    const head = this.head("Updates", "What's come out, which machines are missing it, and anything you've held back.");
    const rows = duty.updates.map((u) => {
      const [level, words, more] = u.held ? ["offline", "Held", `By ${u.held.by}${u.held.why ? `. ${u.held.why}` : ""}`] : duty.block || duty.paused ? ["warn", "Paused", "With everything else"] : u.early ? ["crit", "Going early", u.goes ? `${u.goes.group[0].toUpperCase()}${u.goes.group.slice(1)} first, ${u.goes.day} at ${u.goes.time}` : ""]
        : u.late ? ["warn", "Would be late", "After day 14, on at least one machine"] : u.goes ? ["info", "Planned", `${u.goes.group[0].toUpperCase()}${u.goes.group.slice(1)} first, ${u.goes.day} at ${u.goes.time}`] : ["unknown", "No date", ""];
      const buttons = !u.name ? "" : `<button type="button" class="btn small" data-duty-hold="${esc(u.name)}"${u.held ? " data-off" : ""}>${u.held ? "Let it go" : "Hold it"}</button> ${u.held ? "" : `<button type="button" class="btn small" data-duty-early="${esc(u.name)}"${u.early ? " data-off" : ""}>${u.early ? "Back to the plan" : "Send it early"}</button>`}`;
      return `<tr><th scope="row"><b>${u.name ? esc(u.name) : `${u.count} other ${u.count === 1 ? "package" : "packages"}`}</b><span class="s">${u.security ? "Security" : "Ordinary"}${u.name ? "" : `: ${esc(someOf(u.names))}`}</span></th><td data-is="Waiting for">${plural(u.days, "day")}</td><td data-is="Missing on">${plural(u.machines.length, "machine")}<span class="s">${esc(someOf(u.machines, 4))}</span></td><td>${pill(level, words)}<span class="s">${esc(more)}</span></td><td class="r nowrap">${buttons}</td></tr>`;
    }).join("");
    return `${head}${dutyStopped()}<section class="box">${rows ? `<div class="scroll"><table class="duty-table" style="min-width:860px"><thead><tr><th scope="col">Update</th><th scope="col">Waiting for</th><th scope="col">Missing on</th><th scope="col">Now</th><th scope="col"><span class="sr">What you can do</span></th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="empty">Nothing is waiting on the machines Box Beacon updates.</p>'}</section>
      <div class="cols"><section class="box pad"><h2>Hold it</h2><p class="plain">Stops one update everywhere, while the others carry on. It stays held until you let it go.</p></section><section class="box pad"><h2>Send it early</h2><p class="plain">For a hole that's being attacked now. It skips the wait and goes the next night there's room, still Bronze first, and still with every check.</p></section></div>`;
  },

  // ---------------------------------------------------------------- how it went
  /** One of the checks, as a label and what was found. */
  check(check) {
    return check ? `${pill(check.ok ? "ok" : "crit", check.ok ? "Yes" : "No")}<span class="s">${esc(check.why)}</span>` : '<span class="s">Not looked at yet</span>';
  },
  /** What a machine sent back, in full. */
  proof(run) {
    if (run.status === "going") return `<p class="plain">Going in: ${esc(someOf(run.updates.map((u) => u.name), 20))}</p>`;
    const checks = run.checks || {}, items = checks.in?.rows || [], compare = checks.well?.rows || [];
    const went = items.length ? `<section><h3>What went in</h3><div class="scroll duty-long" tabindex="0" role="region" aria-label="What went in"><table class="duty-table"><thead><tr><th scope="col">Update</th><th scope="col">Before</th><th scope="col">Now</th></tr></thead><tbody>${items.map((i) => `<tr><td>${i.ok ? "" : "✕ "}${esc(i.name)}</td><td>${esc(i.before)}</td><td class="${i.ok ? "is-good" : "is-bad"}">${esc(i.after || "Not there")}</td></tr>`).join("")}</tbody></table></div></section>` : "";
    const beside = compare.length ? `<section><h3>Before and after</h3><table class="duty-table"><thead><tr><th scope="col">Looked at</th><th scope="col">Before</th><th scope="col">Afterwards</th></tr></thead><tbody>${compare.map((c) => `<tr><td>${esc(c.what)}</td><td>${esc(c.before)}</td><td class="${c.ok ? "is-good" : "is-bad"}">${esc(c.after)}</td></tr>`).join("")}</tbody></table></section>` : "";
    return `<div class="duty-proof">${went}${beside}</div>${this.log(run)}`;
  },
  /** The log entries, with the ones that matter in red. */
  log(run) {
    if (!run.log?.length) return "";
    return `<section class="duty-log" aria-label="Log entries"><div class="line"><h3>Log entries</h3>${run.has_log ? `<a class="btn small" href="/api/updates-plan/runs/${encodeURIComponent(run.id)}/log" download>Download the whole log</a>` : ""}</div><div class="scroll" tabindex="0"><table><thead class="sr"><tr><th scope="col">Time</th><th scope="col">From</th><th scope="col">What it says</th></tr></thead><tbody>${run.log.map((l) => `<tr class="${l.bad ? "is-bad" : ""}"><td>${esc(new Date(l.at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }))}</td><td>${esc(l.from)}</td><td>${l.bad ? '<span class="sr">Problem: </span>' : ""}${esc(l.text)}</td></tr>`).join("")}</tbody></table></div></section>`;
  },
  results() {
    const head = this.head("Did it work?", "Every machine that's had its turn, checked as soon as it was back, an hour later, and the next working morning.");
    const rows = duty.results.map((r) => {
      const open = dutyOpen.has(r.id), going = r.status === "going", c = r.checks || {}, name = `<span class="s">${esc(r.group_name)}, ${esc(dutyTime(r.started))}. ${plural(r.updates.length, "update")}</span>`;
      const decided = r.decision ? `<span class="s">${r.decision.how === "accepted" ? `${esc(r.decision.by)} accepted the risk: "${esc(r.decision.why)}"` : `${esc(r.decision.by)} cleared the block`}, ${esc(dutyTime(r.decision.at))}</span>` : "";
      return `<tbody><tr class="${open ? "open" : ""}"><th scope="row"><button type="button" class="text" data-duty-open="${esc(r.id)}" aria-expanded="${open}"><span aria-hidden="true">${open ? "▾" : "▸"}</span> ${esc(r.name)}</button>${name}${decided}</th>
        ${going ? `<td colspan="3">${pill("info", "Going on now")}<span class="s">It's installing, restarting or being checked</span></td>` : `<td data-is="1. Did it go in?">${this.check(c.in)}</td><td data-is="2. Did it come back?">${this.check(c.back)}</td><td data-is="3. Is it still well?">${this.check(c.well?.ok === false ? c.well : c.seen?.ok === false ? c.seen : c.well)}${c.seen?.ok && c.well?.ok ? `<span class="s">${esc(c.seen.why)}</span>` : ""}</td>`}</tr>
        ${open ? `<tr class="open"><td colspan="4">${this.proof(r)}</td></tr>` : ""}</tbody>`;
    }).join("");
    return `${head}${dutyStopped()}<section class="box">${rows ? `<div class="scroll"><table class="duty-table" style="min-width:860px"><thead><tr><th scope="col">Machine</th><th scope="col">1. Did it go in?</th><th scope="col">2. Did it come back?</th><th scope="col">3. Is it still well?</th></tr></thead>${rows}</table></div>` : '<p class="empty">No machine has had its turn yet. What happens will be here, and is kept for a year.</p>'}</section>`;
  },

  // ---------------------------------------------------------------- why it stopped
  blocked() {
    const b = duty.block;
    if (!b) return `${this.head("Nothing is stopping the updates", "If a machine fails, all updating stops, and this page says why.", `<a class="btn" href="#assist/results">See the results</a>`)}`;
    const run = b.result, reason = run.reason, same = b.one_off, failed = Object.entries(run.checks).find(([, c]) => !c.ok) || ["", { why: "" }];
    const facts = [["What went wrong", `${reason.problem[0].toUpperCase()}${reason.problem.slice(1)}`], ["The check it failed", { in: "1. Did it go in?", back: "2. Did it come back?", well: "3. Is it still well?", seen: "3. Is it still well? From across the network" }[failed[0]] || ""], ["What was found", failed[1].why], ["Its own reason", reason.code]].filter(([, v]) => v).map(([k, v]) => [k, esc(v)]);
    if (reason.fix) facts.push(["To put it right", starred(reason.fix)]);
    const marks = [same.passed.length ? ["✓", "is-good", `${same.passed.slice(0, 5).join(", ")} had some of the same updates, and passed`] : ["!", "is-bad", "No other machine has had these updates yet"], same.waiting.length ? ["!", "is-bad", `${plural(same.waiting.length, "machine is", "machines are")} waiting for some of the same: ${same.waiting.slice(0, 5).join(", ")}`] : ["✓", "is-good", "No other machine is waiting for these"],
      same.before ? [same.before_failed ? "!" : "✓", same.before_failed ? "is-bad" : "is-good", same.before_failed ? `${same.before_failed} of ${b.name}'s last ${same.before} turns failed too` : `${b.name}'s last ${same.before === 1 ? "turn" : `${same.before} turns`} went well`] : ["", "", `This was ${b.name}'s first turn`]];
    return `${this.head("All updates are paused", `Since ${esc(dutyTime(b.at))}. ${esc(b.name)}, in ${esc(run.group_name)}, didn't pass its checks.`, `<a class="btn" href="#assist/results">See all the checks</a>`)}
      <div class="cols"><section class="box pad duty-why"><h2>${esc(b.name)}: ${esc(reason.problem)}</h2>${reason.known ? "" : '<p class="hint amber">Box Beacon doesn\'t know this reason, so it won\'t guess.</p>'}<dl class="facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl></section>
        <section class="box pad"><h2>Is it a one-off?</h2><ul class="duty-marks">${marks.map(([mark, level, words]) => `<li><span class="${level}" aria-hidden="true">${mark}</span>${esc(words)}</li>`).join("")}</ul><p class="plain">Everybody who gets alerts was told ${esc(dutyTime(b.told))}. They're reminded every morning, and an hour before a group would have gone.</p></section></div>
      ${run.log?.length ? `<section class="box pad">${this.log(run)}</section>` : ""}
      <section class="box pad"><h2>What do you want to do?</h2><p class="plain">Until you decide, nothing is updated on any machine. ${b.limit ? `The oldest security update that's waiting ${b.limit * 1000 < Date.now() ? "reached" : "reaches"} day 14 on ${esc(new Date(b.limit * 1000).toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" }))}.` : ""} A group that misses its turn goes the next night after you've decided.</p>
        <div class="buttons"><button type="button" class="btn primary" data-duty-decide="clear">It's been put right</button><button type="button" class="btn" data-duty-decide="accept">It's a one-off: accept the risk</button></div></section>`;
  },

  // ---------------------------------------------------------------- the machines
  machines() {
    const yes = duty.report.filter((m) => m.allowed), no = duty.report.filter((m) => !m.allowed);
    const row = (m) => `<tr><th scope="row"><a href="${deviceLink(m.id)}"><b>${esc(m.name)}</b></a><span class="s">${esc(m.words)}</span></th><td>${m.allowed ? pill("ok", "Allowed") : pill("unknown", "Not allowed yet")}<span class="s">${m.allowed ? (m.heard ? `Heard from ${esc(dutyTime(m.heard))}` : "Not heard from yet") : ""}</span></td><td>${m.allowed ? teamMark(m.group) : ""}</td>
      <td class="r">${m.allowed ? `<button type="button" class="btn small" data-duty-back="${esc(m.id)}" data-name="${esc(m.name)}">Take it back</button>` : `<button type="button" class="btn small primary" data-duty-allow="${esc(m.id)}">Allow it</button>`}</td></tr>`;
    return `${this.head("Machines", "A machine only lets Box Beacon update it once somebody has said yes on the machine itself.")}${dutyStopped()}
      <div class="cols"><section class="box" style="flex:4 1 480px">${duty.report.length ? `<div class="scroll"><table class="duty-table" style="min-width:560px"><thead><tr><th scope="col">Machine</th><th scope="col">Now</th><th scope="col">Group</th><th scope="col"><span class="sr">What you can do</span></th></tr></thead><tbody>${[...no, ...yes].map(row).join("")}</tbody></table></div>` : '<p class="empty">No machine that can be updated has reported yet. Add a Windows PC, a Raspberry Pi, or a Linux machine that uses apt, in New devices.</p>'}</section>
        <section class="box pad" style="flex:3 1 340px"><h2>What saying yes does</h2><ul class="under-list"><li>Puts a small helper on the machine. It can install that machine's own updates and restart it, and nothing else.</li><li>Stops the machine updating itself at other times. Windows' virus lists still come every day. If it can't reach Box Beacon for 14 days, it goes back to updating itself.</li><li>Gives the machine a certificate of its own. What it says is encrypted, and it only answers to your Box Beacon.</li><li>Box Beacon never has a password for any of your machines, so there's none to steal.</li><li>The updates come from where they always do: Microsoft, Raspberry Pi, Debian or Ubuntu. Box Beacon never sends a program.</li></ul></section></div>`;
  },

  // ---------------------------------------------------------------- working hours
  hours() {
    const cards = duty.places.map((p) => `<section class="box pad"><div class="line"><h2>${esc(p.name)}</h2><span class="s">${esc(p.now)} there now</span></div>
        <p class="plain"><b>${p.days.length ? `${esc(p.open)} to ${esc(p.shut)}` : "Never open"}</b><span class="s">${p.days.length === 7 ? "Every day" : esc(p.days.map((d) => DUTY_DAYS[d].slice(0, 3)).join(", "))}. ${esc(p.zone.split("/").pop().replaceAll("_", " "))} time${duty.worked_out ? ", worked out from the machines' own clocks" : ""}</span></p>
        <p class="plain"><b>${plural(p.machines.length, "machine")}</b><span class="s">${esc(p.machines.join(", "))}</span></p>
        <p class="hint ${p.overlaps.length ? "amber" : "green"}">${p.overlaps.length ? `! These hours overlap the window for ${esc(p.overlaps.join(" and "))}. Updates only run in the part that's outside them.` : "✓ Every window is outside these hours"}</p>
        <div class="buttons"><button type="button" class="btn" data-duty-place="${esc(p.id)}">Change</button></div></section>`).join("");
    const moves = duty.places.length < 2 ? "" : `<section class="box pad"><h2>Which machine is where</h2><div class="duty-where">${duty.groups.flatMap((g) => g.machines).map((m) => `<label class="line"><span>${esc(m.name)}</span><select class="pick" data-duty-set="machine:${esc(m.id)}:place">${duty.places.map((p) => `<option value="${esc(p.id)}"${p.name === m.place ? " selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>`).join("")}</div></section>`;
    return `${this.head("Working hours", "Nothing starts, and nothing restarts, while people are working.", `<button type="button" class="btn primary" data-duty-place="">Add a place</button>`)}<p class="note">Put machines that keep the same hours together. The group, Bronze to Platinum, says in what order they go. The place says at what times.</p><div class="teams">${cards}</div>${moves}${this.delays()}`;
  },
  /** What somebody at a machine may do about it, and who has. */
  delays() {
    const d = duty.delay, c = duty.delay_choices, most = d.hours * d.times;
    const rows = duty.asking.map((m) => `<li><a href="${deviceLink(m.id)}"><b>${esc(m.name)}</b></a> ${m.used ? `has been put off ${m.used === 1 ? "once" : `${m.used} times`}. ${m.left ? `${m.left} left` : "It can't be again: it goes when working hours are over"}` : "has been asked"}${m.again ? `. It asks again ${esc(dutyTime(m.again))}` : ""}</li>`).join("");
    return `<section class="box pad"><h2>When somebody's using it</h2><p class="plain">A Windows PC asks first. In its window, it starts by itself if nobody answers in 15 minutes. A machine that nobody's signed in to has nobody to ask.</p>
      <div class="line"><span>They can put it off for</span><select class="pick" data-duty-set="delay:hours" aria-label="How long they can put it off">${c.hours.map((n) => `<option value="${n}"${n === d.hours ? " selected" : ""}>${plural(n, "hour")}</option>`).join("")}</select>
        <select class="pick" data-duty-set="delay:times" aria-label="How many times">${c.times.map((n) => `<option value="${n}"${n === d.times ? " selected" : ""}>${n ? (n === 1 ? "once" : `${n} times`) : "never"}</option>`).join("")}</select><span class="s">${most ? `That adds up to ${most < 48 ? plural(most, "hour") : plural(Math.round(most / 24), "day")}. After that it says it has to restart, and does when working hours are over.` : "It says so ten minutes before, and that's all."}</span></div>
      <div class="line"><span>If it's always off outside working hours</span><select class="pick" data-duty-set="delay:always_off" aria-label="If it's always off outside working hours"><option value="ask"${d.always_off === "ask" ? " selected" : ""}>keep asking, and tell me</option><option value="restart"${d.always_off === "restart" ? " selected" : ""}>restart it in working hours, with an hour's warning</option></select></div>
      ${rows ? `<h3>Asked, and not done yet</h3><ul class="under-list">${rows}</ul>` : ""}</section>`;
  },
};

// ------------------------------------------------------------------ changing things
/** Send a change, keep what comes back, and draw it. */
async function dutySend(method, url, body, done) {
  const answer = await tryTo(method, `/api/updates-plan${url}`, body, done);
  if (!answer) return render();
  keepDuty(answer);
  dutyMonth = await ask("GET", `/api/updates-plan/month?ahead=${dutyAhead}`);
  return render();
}
const groupsNow = () => Object.fromEntries(duty.groups.map((g) => [g.id, { week: g.week, day: g.day, from: g.from, until: g.until }]));

document.addEventListener("change", (ev) => {
  const what = ev.target.dataset?.dutySet;
  if (!what) return;
  const value = ev.target.value, [kind, ...more] = what.split(":"), name = more.pop(), id = more.join(":"); // a machine's id has a colon in it too
  if (kind === "group") { const groups = groupsNow(); groups[id][name] = ["week", "day"].includes(name) ? Number(value) : value; dutySend("PUT", "", { groups }, "Saved"); }
  else if (kind === "machine") dutySend("PUT", `/machines/${encodeURIComponent(id)}`, { [name]: value }, "Saved");
  else if (kind === "delay") dutySend("PUT", "", { delay: { ...duty.delay, [name]: name === "always_off" ? value : Number(value) } }, "Saved");
  else if (what === "wait_days") dutySend("PUT", "", { wait_days: Number(value) }, "Saved");
  else if (what === "quick") dutySend("PUT", "", { security_waits: !ev.target.checked }, "Saved");
});

document.addEventListener("click", async (ev) => {
  const on = (name) => ev.target.closest?.(`[data-duty-${name}]`);
  const again = on("again"), month = on("month"), show = on("show"), open = on("open"), hold = on("hold"), early = on("early"), decide = on("decide"), allow = on("allow"), back = on("back"), place = on("place");
  if (again) { dutySend("PUT", `/machines/${encodeURIComponent(again.dataset.dutyAgain)}`, { again: again.getAttribute("aria-pressed") !== "true" }, "Saved"); return; }
  if (month) { dutyAhead = Math.max(0, Math.min(24, dutyAhead + Number(month.dataset.dutyMonth))); dutyMonth = await ask("GET", `/api/updates-plan/month?ahead=${dutyAhead}`); render(); return; }
  if (show) { dutyShow = show.dataset.dutyShow; render(); return; }
  if (open) { const id = open.dataset.dutyOpen; if (!dutyOpen.delete(id)) dutyOpen.add(id); render(); return; }
  if (on("print")) { duty.report.forEach((m) => dutyOpen.add(m.id)); render(); window.print(); return; }
  if (on("pause")) { dutySend("POST", "/pause", { paused: true }, "All updates are paused"); return; }
  if (on("go")) { openWindow("Carry on with updates", `<form class="form" data-form="dutyGo"><p>Each group goes at its next turn. One that missed its turn goes the next night.</p>${codeBox()}<div class="buttons"><button class="btn primary">Carry on</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`); return; }
  if (hold) {
    if ("off" in hold.dataset) dutySend("POST", "/hold", { name: hold.dataset.dutyHold, hold: false }, "It goes in with the rest");
    else openWindow(`Hold ${hold.dataset.dutyHold}`, `<form class="form" data-form="dutyHold"><input type="hidden" name="name" value="${esc(hold.dataset.dutyHold)}"><p>It won't go in anywhere until you let it go. The others carry on.</p><label>Why? <input type="text" name="why" maxlength="200" placeholder="Breaks the accounts package"><small>So that whoever sees it next knows. You can leave it empty.</small></label><div class="buttons"><button class="btn primary">Hold it</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
    return;
  }
  if (early) {
    if ("off" in early.dataset) dutySend("POST", "/early", { name: early.dataset.dutyEarly, early: false }, "Back to the plan");
    else openWindow(`Send ${early.dataset.dutyEarly} early`, `<form class="form" data-form="dutyEarly"><input type="hidden" name="name" value="${esc(early.dataset.dutyEarly)}"><p>It skips the wait, and goes the next night there's room outside working hours. Bronze still goes first, and every check is still made.</p>${codeBox()}<div class="buttons"><button class="btn primary">Send it early</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
    return;
  }
  if (decide) {
    const accept = decide.dataset.dutyDecide === "accept", name = esc(duty.block.name);
    openWindow(accept ? "Accept the risk" : "It's been put right", accept
      ? `<form class="form" data-form="dutyAccept"><p>The rest carry on without ${name}. It stays "not updated" on the patch report until its next turn.</p><label>Why is it safe to carry on?<input type="text" name="why" required minlength="3" maxlength="300" placeholder="Only this one is short of space"><small>Kept with your name and the time.</small></label>${codeBox()}<div class="buttons"><button class="btn primary">Accept the risk and carry on</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`
      : `<form class="form" data-form="dutyClear"><p>${name} tries again first, the next night there's room. If it passes, the rest carry on. If it fails, everything stops again, and you're told.</p>${codeBox()}<div class="buttons"><button class="btn primary">Clear the block</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`);
    return;
  }
  if (allow) {
    let made;
    try { made = await ask("POST", `/api/updates-plan/machines/${encodeURIComponent(allow.dataset.dutyAllow)}/allow`, {}); } catch (err) {
      openWindow("One thing first", `<p>${esc(err.message)}</p><div class="buttons">${err.message.includes("Settings, Agents") ? '<a class="btn primary" href="#settings/agents">Open Settings, Agents</a>' : ""}<button type="button" class="btn" data-window-close>Close</button></div>`);
      return;
    }
    openWindow(`Allow ${made.name}`, `<p>On ${esc(made.name)}, ${made.system === "windows" ? "right-click Start, open <b>Terminal (Admin)</b> or <b>PowerShell (Admin)</b>, and paste this" : "paste this into a terminal"}:</p>${codeLine(made.line)}<p class="s">It works once, in the next hour. This page shows it as soon as it's joined. To take it back later, press Take it back here, or run <b>${made.system === "windows" ? "powershell -ExecutionPolicy Bypass -File &quot;C:\\Program Files\\Box Beacon Update Helper\\boxbeacon-updates.ps1&quot; -Uninstall" : "sudo python3 /opt/boxbeacon-updates/updates.py uninstall"}</b> on the machine.</p><div class="buttons"><button type="button" class="btn" data-window-close>Close</button></div>`);
    return;
  }
  if (back) {
    if (window.confirm(`Stop updating ${back.dataset.name}? It looks after its own updates again within a minute or two.`)) dutySend("DELETE", `/machines/${encodeURIComponent(back.dataset.dutyBack)}/allow`, null, "It looks after its own updates again");
    return;
  }
  if (place) placeWindow(place.dataset.dutyPlace);
});

/** The window for a place's hours. */
function placeWindow(id) {
  const p = duty.places.find((one) => one.id === id) || { name: "", days: [0, 1, 2, 3, 4], open: "08:00", shut: "18:00", zone: duty.places[0].zone, machines: [] };
  const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [p.zone];
  openWindow(id ? "Change a place" : "Add a place", `<form class="form" data-form="dutyPlace"><input type="hidden" name="id" value="${esc(id)}"><label>Name<input type="text" name="name" required maxlength="40" value="${esc(p.name)}" placeholder="Workshop"></label>
    <fieldset><legend>Working days</legend><div class="chips">${DUTY_DAYS.map((d, n) => `<label class="chip"><input type="checkbox" name="days" value="${n}"${p.days.includes(n) ? " checked" : ""}> ${d.slice(0, 3)}</label>`).join("")}</div></fieldset>
    <div class="pair"><label>Open from<input type="time" name="open" required value="${esc(p.open)}"></label><label>Until<input type="time" name="shut" required value="${esc(p.shut)}"><small>Earlier than the start means the next morning.</small></label></div>
    <label>Time zone<select name="zone">${[...new Set([p.zone, ...zones])].sort().map((z) => `<option${z === p.zone ? " selected" : ""}>${esc(z)}</option>`).join("")}</select></label>
    <div class="buttons"><button class="btn primary">Save</button><button type="button" class="btn" data-window-close>Cancel</button>${id && duty.places.length > 1 && !p.machines.length ? '<button type="submit" class="btn danger" name="remove" value="1">Remove</button>' : ""}</div></form>`);
}

/** What a form sends, and what's said when it worked. */
async function dutyForm(method, url, body, done) {
  keepDuty(await ask(method, `/api/updates-plan${url}`, body));
  closeWindow();
  say(done);
  render();
}
FORMS.dutyGo = (form) => dutyForm("POST", "/pause", { paused: false, code: form.code?.value }, "Updates carry on");
FORMS.dutyHold = (form) => dutyForm("POST", "/hold", { name: form.name.value, hold: true, why: form.why.value }, "Held");
FORMS.dutyEarly = (form) => dutyForm("POST", "/early", { name: form.name.value, early: true, code: form.code?.value }, "Sent early");
FORMS.dutyClear = (form) => dutyForm("POST", "/clear", { code: form.code?.value }, "The block is cleared");
FORMS.dutyAccept = (form) => dutyForm("POST", "/accept", { why: form.why.value, code: form.code?.value }, "Updates carry on");
FORMS.dutyPlace = (form, pressed) => {
  const places = Object.fromEntries(duty.places.map((p) => [p.id, { name: p.name, days: p.days, open: p.open, shut: p.shut, zone: p.zone }]));
  const id = form.id.value || `p${Date.now().toString(36)}`;
  if (pressed?.name === "remove") delete places[id];
  else places[id] = { name: form.name.value, days: [...form.querySelectorAll('[name="days"]:checked')].map((box) => Number(box.value)), open: form.open.value, shut: form.shut.value, zone: form.zone.value };
  return dutyForm("PUT", "", { places }, "Saved");
};
