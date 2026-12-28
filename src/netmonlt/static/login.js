"use strict";
const $ = (id) => document.getElementById(id);

async function submit(form, work) {
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  $("status").textContent = "";
  try { await work(); } catch (e) { $("status").textContent = e.message; }
  button.disabled = false;
}

if ($("login-form")) {
  $("login-form").addEventListener("submit", (event) => {
    event.preventDefault();
    submit(event.target, async () => {
      const { ok, body } = await send("POST", "/api/login", { name: $("name").value, password: $("password").value });
      if (ok) { location.href = "/"; return; }
      $("status").textContent = body.detail;
      $("password").value = "";
      $("password").focus();
    });
  });
} else {
  $("sign-out").addEventListener("click", async () => {
    try {
      const { ok, body } = await send("POST", "/api/logout", {});
      if (ok) location.href = "/login"; else $("status").textContent = body.detail;
    } catch (e) { $("status").textContent = e.message; }
  });
  $("password-form").addEventListener("submit", (event) => {
    event.preventDefault();
    submit(event.target, async () => {
      for (const p of document.querySelectorAll(".error")) p.textContent = "";
      const { ok, body } = await send("POST", "/api/account/password", { current: $("current").value, new: $("password").value });
      if (ok) {
        // the old session has ended, so this page's token is out of date
        document.querySelector("main").replaceChildren(
          el("p", { role: "status" }, "Your password has been changed. Everywhere else you were signed in has been signed out."),
          el("p", {}, el("a", { href: "/" }, "Back to the dashboard")));
        return;
      }
      ($("err-" + body.field) || $("status")).textContent = body.detail;
    });
  });
}
