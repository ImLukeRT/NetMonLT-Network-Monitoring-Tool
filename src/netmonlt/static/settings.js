"use strict";
const $ = (id) => document.getElementById(id);
const NUMBERS = ["poll_interval_s", "degraded_loss_pct", "degraded_latency_ms", "correlation_minutes",
                 "flapping_recurrences"];
const FIGURES = { latency_ms: "Latency (ms)", jitter_ms: "Jitter (ms)", loss_pct: "Loss (%)" };
const LEVELS = ["excellent", "good", "fair"];
const TICKS = ["operator_actions", "wifi_enabled", "notify_critical_only", "notify_recoveries",
               "new_devices_enabled"];
let revision = "", real = false, devices = [], confirmations = {};

// ---- building the form
function field(label, id, value, attrs) {
  const input = el("input", { type: "text", id, value, autocomplete: "off", spellcheck: false,
                              "aria-describedby": "err-" + id, ...attrs });
  return [el("div", {}, el("label", { for: id }, label), input,
             el("p", { class: "error", id: "err-" + id })), input];
}

function deviceCard(device, i) {
  const base = "devices." + i + ".";
  const [name, nameInput] = field("Name", base + "name", device.name, { maxLength: 64 });
  const [address, addressInput] = field("Address", base + "address", device.address, { maxLength: 253 });
  const [type, typeInput] = field("Kind of device", base + "type", device.type, { maxLength: 64, list: "types" });
  nameInput.addEventListener("input", () => { device.name = nameInput.value; });
  addressInput.addEventListener("input", () => { device.address = addressInput.value; });
  typeInput.addEventListener("input", () => { device.type = typeInput.value; });

  const left = el("div", {});
  if (real) {
    const box = el("input", { type: "checkbox", id: base + "authorized", checked: device.authorized,
                              "aria-describedby": "err-" + base + "authorized" });
    box.addEventListener("change", () => { device.authorized = box.checked; });
    left.append(el("label", { class: "check" }, box, el("span", {}, "I own or have permission to monitor this")),
                el("p", { class: "error", id: "err-" + base + "authorized" }));
  }
  if (device.extras && device.extras.length) {
    left.append(el("p", { class: "small muted" },
      device.extras.join(" and ") + " set up in the file for this device. It will be kept."));
  }
  const remove = el("button", { type: "button", class: "quiet",
                                "aria-label": "Remove " + (device.name || "this device") }, "Remove");
  remove.addEventListener("click", () => { devices.splice(i, 1); drawDevices(); $("add").focus(); });
  return el("div", { class: "device" }, el("div", { class: "row" }, name, address, type),
            el("div", { class: "device-foot" }, left, remove));
}

function drawDevices() {
  $("devices").replaceChildren(...devices.map(deviceCard));
  $("add-self").hidden = !real || devices.some((d) => d.address.trim() === "127.0.0.1");
}

function addDevice(device) {
  devices.push({ original_name: null, name: "", address: "", type: "", authorized: false, ...device });
  drawDevices();
  $("devices." + (devices.length - 1) + ".name").focus();
}

function drawQuality(values) {
  const cells = [el("span", { class: "corner" }), ...LEVELS.map((l) =>
    el("span", { class: "head" }, l[0].toUpperCase() + l.slice(1)))];
  for (const [figure, label] of Object.entries(FIGURES)) {
    cells.push(el("span", { class: "name" }, label));
    for (const level of LEVELS) {
      const id = "quality." + figure + "." + level;
      cells.push(el("div", {},
        el("input", { type: "text", inputMode: "decimal", id, value: values[figure][level],
                      "aria-label": label + ", " + level, "aria-describedby": "err-" + id }),
        el("p", { class: "error", id: "err-" + id })));
    }
  }
  $("quality").replaceChildren(...cells);
}

// Enter in a box with its own button presses that button, instead of saving the whole page.
function onEnter(input, button) {
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); button.click(); } });
}

// ---- secrets: each is saved on its own, and never comes back from the server
function secretRow(secret, store) {
  const id = "secret-" + secret.name;
  const input = el("input", { type: "password", id, autocomplete: "off", maxLength: 1024,
                              disabled: !store || secret.source === "environment" });
  const state = el("p", { class: "small muted" });
  const describe = (source, extra) => {
    state.textContent = (source === "environment" ? "Set by the environment variable " + secret.name + "."
      : source === "store" ? "Stored. Type a new one to replace it, or save it empty to remove it."
      : store ? "Not set yet." : "Not set. Set the environment variable " + secret.name + " before starting NetMonLT.")
      + (extra ? " " + extra : "");
  };
  describe(secret.source);
  const button = el("button", { type: "button", disabled: input.disabled }, "Save this one");
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const { ok, body } = await send("PUT", "/api/settings/secret", { name: secret.name, value: input.value });
      if (ok) { input.value = ""; describe(body.source, body.problem || ""); showProblem(body.problem); }
      else state.textContent = body.detail;
    } catch (e) { state.textContent = e.message; }
    button.disabled = false;
  });
  onEnter(input, button);
  return el("div", { class: "field" }, el("label", { for: id }, secret.label), input, state, button);
}

const HOW_TO_GET = {
  discord: "In Discord: open the channel's settings, then Integrations, then Webhooks, and choose Copy Webhook URL.",
  webhook: "Any service that accepts JSON over https, such as an automation tool. Not one on your own network.",
};

// One place messages can go: a tick box, its address (a secret), and a test button.
function webhookRow(hook, store, on) {
  const id = "notify_" + hook.channel;
  const box = el("input", { type: "checkbox", id, checked: on, "aria-describedby": "err-" + id });
  const address = secretRow({ name: hook.name, source: hook.source, label: "Address for " + hook.label }, store);
  const result = el("p", { class: "small muted", role: "status" });
  const test = el("button", { type: "button", hidden: !on || !real }, "Send a test message");
  test.addEventListener("click", async () => {
    test.disabled = true;
    result.textContent = "Sending…";
    try { result.textContent = (await send("POST", "/api/notifications/test", { channel: hook.channel })).body.detail; }
    catch (e) { result.textContent = e.message; }
    test.disabled = false;
  });
  return el("div", { class: "device" },
            el("label", { class: "check" }, box, el("span", {}, "Send alerts to " + hook.label)),
            el("p", { class: "error", id: "err-" + id }),
            el("p", { class: "small muted" }, HOW_TO_GET[hook.channel]), address, test, result);
}

function showProblem(problem) {
  $("problem").hidden = !problem;
  $("problem").textContent = problem ? "Monitoring is not running. " + problem : "";
}

// ---- accounts: each change is made at once, apart from the Save button
async function accountCall(method, path, body, done) {
  for (const f of ["name", "password", "role"]) $("err-account-" + f).textContent = "";
  $("account-status").textContent = "";
  try {
    const { ok, status, body: answer } = await send(method, "/api/accounts" + path, body);
    if (ok) { done(answer); return; }
    if (status === 401) { location.href = "/login"; return; }
    ((method === "POST" && $("err-account-" + answer.field)) || $("account-status")).textContent = answer.detail;
  } catch (e) { $("account-status").textContent = e.message; }
}

function accountRow(account, you, count) {
  const role = el("select", { "aria-label": "What " + account.name + " can do" },
    el("option", { value: "operator" }, "Look and make changes"), el("option", { value: "viewer" }, "Only look"));
  role.value = account.role;
  role.addEventListener("change", () => accountCall("PUT", "/" + account.id, { role: role.value }, () => {})
    .then(loadAccounts));
  const remove = el("button", { type: "button", class: "quiet", "aria-label": "Remove account " + account.name }, "Remove");
  let sure = false;
  remove.addEventListener("click", () => {
    if (!sure) {
      sure = true;
      remove.textContent = count === 1 ? "Really remove? Nobody will need to sign in" : "Really remove?";
      return;
    }
    accountCall("DELETE", "/" + account.id, {}, () => {
      if (account.id === you) location.href = "/"; else loadAccounts();
    });
  });
  return el("div", { class: "device device-foot" },
            el("span", {}, account.name + (account.id === you ? " (you)" : "")), role, remove);
}

async function loadAccounts() {
  const response = await fetch("/api/accounts", { cache: "no-store" });
  $("accounts-card").hidden = !response.ok;
  if (!response.ok) return;
  const { accounts, you } = await response.json();
  $("accounts-help").textContent = accounts.length
    ? "Everybody has to sign in, on this computer too. Accounts can only be changed on this computer."
    : "Nobody has to sign in, because NetMonLT only answers this computer. Add an account to require a "
      + "password. You will then be asked to sign in, so keep the password safe.";
  $("accounts").replaceChildren(...accounts.map((a) => accountRow(a, you, accounts.length)));
}

$("account-add").addEventListener("click", () => {
  accountCall("POST", "", { name: $("account-name").value, password: $("account-password").value,
                            role: $("account-role").value }, (answer) => {
    if (answer.sign_in) { location.href = "/login"; return; }
    $("account-name").value = $("account-password").value = "";
    $("account-status").textContent = "Added.";
    loadAccounts();
  });
});
for (const id of ["account-name", "account-password"]) onEnter($(id), $("account-add"));

// ---- errors
function clearErrors() {
  for (const p of document.querySelectorAll("#form .error")) p.textContent = "";
  for (const i of document.querySelectorAll("[aria-invalid]")) i.removeAttribute("aria-invalid");
}

function showErrors(errors) {
  let first = null, general = errors.form || "";
  for (const [id, message] of Object.entries(errors)) {
    const place = $("err-" + id), input = $(id);
    if (place) place.textContent = message; else if (id !== "form") general = message;
    if (input) { input.setAttribute("aria-invalid", "true"); first = first || input; }
  }
  const count = Object.keys(errors).length;
  $("status").textContent = general || (count === 1 ? "One thing needs fixing before this can be saved."
    : count + " things need fixing before this can be saved.");
  if (first) first.focus();
}

// ---- saving
function collect() {
  const quality = {};
  for (const figure of Object.keys(FIGURES)) {
    quality[figure] = {};
    for (const level of LEVELS) quality[figure][level] = $("quality." + figure + "." + level).value;
  }
  const form = { revision, quality, notify_discord: $("notify_discord").checked,
                 notify_webhook: $("notify_webhook").checked, ...confirmations,
                 devices: devices.map(({ original_name, name, address, type, authorized }) =>
                   ({ original_name, name, address, type, authorized })) };
  for (const id of NUMBERS) form[id] = $(id).value;
  for (const id of TICKS) form[id] = $(id).checked;
  return form;
}

function ask(text, extra) {
  $("confirm-text").textContent = text;
  $("confirm").hidden = false;
  $("status").textContent = "Please confirm.";
  $("confirm-yes").onclick = () => { Object.assign(confirmations, extra); $("confirm").hidden = true; save(); };
  $("confirm").scrollIntoView({ block: "center" });
  $("confirm").focus();
}

async function save() {
  clearErrors();
  $("confirm").hidden = true;
  const typed = [...document.querySelectorAll('input[type="password"]')].find((i) => i.value);
  if (typed) {  // saving leaves this page, and it would be lost
    $("status").textContent = typed.id === "account-password"
      ? "You started adding a person. Choose \"Add account\", or empty the password box."
      : "You typed a password or address that is not saved yet. Choose \"Save this one\" under it, or empty the box.";
    typed.focus();
    return;
  }
  $("save").disabled = true;
  $("status").textContent = "Saving…";
  try {
    const { ok, body } = await send("PUT", "/api/settings", collect());
    if (ok) { $("status").textContent = "Saved."; location.href = "/"; return; }
    if (body.code === "fields") showErrors(body.errors);
    else if (body.code === "confirm_remove") {
      ask(body.detail + " This affects: " + body.devices.join(", ") + ".", { confirm_remove: body.devices });
    } else if (body.code === "confirm_replace") ask(body.detail, { confirm_replace: true });
    else $("status").textContent = body.detail;
  } catch (e) {
    $("status").textContent = e.message;
  }
  $("save").disabled = false;
}

$("form").addEventListener("submit", (event) => { event.preventDefault(); confirmations = {}; save(); });
$("confirm-no").addEventListener("click", () => {
  confirmations = {}; $("confirm").hidden = true; $("status").textContent = "Nothing was saved."; $("save").focus();
});
$("add").addEventListener("click", () => addDevice({}));
$("add-self").addEventListener("click", () => addDevice(
  { name: "this-computer", address: "127.0.0.1", type: "computer" }));

// ---- loading
async function load() {
  let data;
  try {
    const response = await fetch("/api/settings", { cache: "no-store" });
    data = await response.json();
    if (!response.ok) throw new Error(data.detail);
  } catch (e) {
    $("intro").textContent = "";
    $("load-error").textContent = "The settings could not be loaded. " + (e.message || "");
    $("load-error").hidden = false;
    return;
  }
  $("back").hidden = !data.monitoring;
  if (data.accounts) loadAccounts();  // whatever is monitored, the demo included
  if (!data.editable) {
    $("intro").textContent = data.reason;
    return;
  }
  revision = data.revision;
  real = data.mode === "real";
  devices = data.devices;
  $("intro").textContent = !real ? "These devices are simulated: nothing on your network is contacted."
    : devices.length ? "NetMonLT only ever contacts the devices listed here."
    : "Add the first device you want to monitor. NetMonLT only ever contacts the devices you list here.";
  $("devices-help").textContent = "Give each device a short name and its address on your network, for "
    + "example 192.168.1.1. Your router's address is usually printed on its label.";
  $("types").replaceChildren(...data.facts.device_types.map((t) => el("option", { value: t })));
  $("alerts-help").textContent = "A device is reported as down or recovered after "
    + data.facts.confirm_checks + " checks in a row agree, so one lost reply does not raise an alert.";
  $("loss-help").textContent = "Each check asks " + data.facts.pings_per_check
    + " times, so one lost reply counts as " + Math.round(100 / data.facts.pings_per_check) + "%.";
  for (const id of NUMBERS) $(id).value = data[id];
  for (const id of TICKS) $(id).checked = data[id];
  $("notify-help").textContent = "Off unless you tick one. A message contains the device's name and what "
    + "happened, but not its address. The webhook address works like a password, so it is "
    + (data.secret_store ? "kept in " + data.secret_store + "." : "never kept in a file.");
  $("webhooks").replaceChildren(...data.webhooks.map((h) =>
    webhookRow(h, data.secret_store, data["notify_" + h.channel])));
  $("file").textContent = data.file;
  showProblem(data.problem);
  $("secrets-card").hidden = !data.secrets.length;
  $("secrets-help").textContent = data.secret_store
    ? "Kept in " + data.secret_store + ", not in any file, and never shown again."
    : "This computer has no protected place for NetMonLT to keep them.";
  $("secrets").replaceChildren(...data.secrets.map((s) => secretRow(s, data.secret_store)));
  drawQuality(data.quality);
  drawDevices();
  if (data.monitoring) $("save").textContent = "Save";
  $("form").hidden = false;
}
load();
