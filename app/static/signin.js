/*
  Box Beacon dashboard - how you sign in yourself: your password, and two-step sign-in.

  What it does: opens from "Sign-in" beside your name in the menu. Turning on
  two-step sign-in takes three windows: your password, a code to scan, then the
  recovery codes to keep. Turning it off takes your password.
  What uses it: app/static/index.html. Only for people who sign in with a
  password kept here: Microsoft and Cloudflare have a second step of their own.
  What it needs: app.js (windows, FORMS, ask), and the server's /api/me.
*/
"use strict";

const passwordBox = (label = "Your password") => `<label>${label}<input type="password" name="password" autocomplete="current-password" required></label>`;

/** The first window: whether it's on, and changing your password. */
async function signinWindow() {
  let mine;
  try { mine = await ask("GET", "/api/me/two-step"); } catch (err) { say(err.message, true); return; }
  const left = mine.recovery_left, few = left < 3 ? " Turn it off and on again for new ones." : "";
  const about = mine.on ? `You type a code from your phone as well as your password. You have ${left ? plural(left, "recovery code") : "no recovery codes"} left.${few}`
    : "Add a 6-digit code from your phone, so a stolen password isn't enough to get in. Any authenticator app works.";
  const paused = mine.paused ? `<p class="hint amber">Nobody is asked for a code now, because <code>BOXBEACON_TWO_STEP=off</code> is in the .env file.${mine.on ? " Turn yours off here, then take that line out." : ""}</p>` : "";
  const password = state.user.id === "main" ? `<p class="note">Yours is <code>UI_PASSWORD</code> in the .env file. Change it there, then restart Box Beacon.</p>`
    : `<form class="form" data-form="password"><label>Current password<input type="password" name="old" autocomplete="current-password" required></label>
      <label>New password<input type="password" name="new" autocomplete="new-password" minlength="12" required><small>12 characters or more. Three random words work well.</small></label>
      <div class="buttons"><button class="btn primary">Change it</button><button type="button" class="btn" data-window-close>Cancel</button></div></form>`;
  openWindow("How you sign in", `<div class="line sign-part"><h3>Two-step sign-in</h3>${mine.on ? pill("ok", "On") : pill("off", "Off")}</div><p class="note">${about}</p>${paused}
    <form class="form" data-form="${mine.on ? "twoStepOff" : "twoStepStart"}">${passwordBox()}<div class="buttons"><button class="btn ${mine.on ? "danger" : "primary"}">${mine.on ? "Turn it off" : "Turn it on"}</button></div></form>
    <div class="line sign-part"><h3>Password</h3></div>${password}`);
}

Object.assign(FORMS, {
  /** Change your own password. */
  async password(form) {
    await ask("PUT", "/api/me/password", { old: form.old.value, new: form.new.value });
    say("Your password has been changed. Other browsers have been signed out.");
  },
  /** The second window: scan the code, then show it worked by typing what the app says. */
  async twoStepStart(form) {
    const { code, secret } = await ask("POST", "/api/me/two-step/start", { password: form.password.value });
    openWindow("Turn on two-step sign-in", `<ol class="steps"><li><div><b>Open your authenticator app</b><span class="s">Microsoft Authenticator, Google Authenticator and most password managers all work. Choose to add an account.</span></div></li>
        <li><div><b>Scan this with it</b><div class="scan-code">${code}<p class="note">On that phone now? Choose to type a key in the app, and copy this one:</p></div>${codeLine(secret)}</div></li>
        <li><div><b>Type the 6 digits it shows</b><form class="form" data-form="twoStepConfirm"><label><span class="sr">Code</span><input type="text" name="code" class="six" inputmode="numeric" autocomplete="one-time-code" maxlength="7" required placeholder="123 456"></label>
          <div class="buttons"><button class="btn primary">Turn it on</button><button type="button" class="btn" data-window-close>Cancel</button></div></form></div></li></ol>`);
    document.querySelector("#window .six").focus();
  },
  /** The last window: the recovery codes, which are never shown again. */
  async twoStepConfirm(form) {
    const { recovery } = await ask("POST", "/api/me/two-step/confirm", { code: form.code.value });
    const words = `Box Beacon recovery codes for ${state.user.name}\nEach one signs you in once, without your phone.\n\n${recovery.join("\n")}\n`;
    openWindow("It's on. Now keep these codes", `<p style="margin-top:0">If you lose your phone, each of these gets you in once. <strong>They won't be shown again</strong>, so save them somewhere that isn't that phone: a password manager, or on paper.</p>
      <div class="kept-codes"><pre>${recovery.join("\n")}</pre></div>
      <div class="buttons"><a class="btn primary" download="box-beacon-recovery-codes.txt" href="data:text/plain;charset=utf-8,${encodeURIComponent(words)}">Save as a file</a><button type="button" class="btn" data-copy-codes>Copy</button><button type="button" class="btn" data-window-close>I've kept them</button></div>
      <p class="note">Every other browser you were signed in on will ask for a code. A program that signed in with your password needs a key instead: Settings, Other programs.</p>`);
  },
  async twoStepOff(form) {
    await ask("POST", "/api/me/two-step/off", { password: form.password.value });
    say("Two-step sign-in is off. Your password is enough again.");
  },
});

document.addEventListener("click", async (ev) => {
  if (ev.target.closest?.('[data-window="signin"]')) signinWindow();
  if (ev.target.closest?.("[data-copy-codes]")) say((await copyText(document.querySelector(".kept-codes pre").textContent)) ? "Copied" : "Couldn't copy. Select them and copy them yourself.");
});
