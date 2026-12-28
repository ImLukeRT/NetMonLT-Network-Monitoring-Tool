"use strict";
const buttons = document.querySelectorAll("button[data-choice]");
const error = document.getElementById("error");

for (const button of buttons) {
  button.addEventListener("click", async () => {
    error.textContent = "";
    for (const b of buttons) b.disabled = true;
    try {
      const { ok, body } = await send("POST", "/api/setup", { choice: button.dataset.choice });
      if (ok) { location.href = body.next; return; }
      error.textContent = body.detail;
    } catch (e) {
      error.textContent = e.message;
    }
    for (const b of buttons) b.disabled = false;
  });
}
