// Switching on messages and new-device alerts, then using them. Prints what it saw as JSON.
// Usage: node alerting_flow.js <base url> <chromium> <webhook address> [screenshot folder]
const { chromium } = require("playwright");
const [base, executablePath, webhook, shots] = process.argv.slice(2);

(async () => {
  let browser;
  try { browser = await chromium.launch({ executablePath }); }
  catch (e) { console.log("SKIP: " + e); process.exit(3); }
  const page = await browser.newPage({ viewport: { width: 1000, height: 900 } });
  const out = { errors: [], blocked: [] };
  page.on("console", (m) => { if (/Content Security Policy/i.test(m.text())) out.blocked.push(m.text()); });
  page.on("pageerror", (e) => out.errors.push(String(e)));
  const shot = async (name) => { if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true }); };
  const field = (id) => page.locator(`[id="${id}"]`);

  await page.goto(base);
  await page.waitForSelector("#rows tr");
  out.hiddenAtFirst = !(await page.locator("#nd-panel").isVisible()) && !(await page.locator("#nt-panel").isVisible());

  // ticking the box without an address is refused beside the box
  await page.goto(base + "/settings");
  await page.locator("#form").waitFor();
  await field("notify_discord").check();
  await field("new_devices_enabled").check();
  await page.locator("#save").click();
  await page.waitForFunction(() => document.getElementById("err-notify_discord").textContent);
  out.noAddress = await field("err-notify_discord").innerText();
  await shot("settings-alerts");

  // a bad address, then a good one
  const secret = page.locator(".device", { has: field("notify_discord") });
  const input = field("secret-NETMONLT_WEBHOOK_DISCORD");
  await input.fill("https://192.168.1.1/admin");
  await secret.getByRole("button", { name: "Save this one" }).click();
  await secret.getByText("full name").waitFor();
  await input.fill(webhook);
  await secret.getByRole("button", { name: "Save this one" }).click();
  await secret.getByText("Stored.").waitFor();
  out.addressLeftInPage = await input.inputValue();
  await page.locator("#save").click();
  await page.waitForURL(base + "/");

  // the new device: approve it, then undo
  const row = page.locator("#nd-rows tr").first();
  await row.waitFor();
  out.device = await row.innerText();
  await row.getByRole("button", { name: "Approve" }).click();
  await page.getByRole("button", { name: "Undo" }).waitFor();
  out.approved = await row.innerText();
  await page.getByRole("button", { name: "Undo" }).click();
  await page.getByRole("button", { name: "Approve" }).waitFor();
  await shot("dashboard-new-devices");

  // the test message
  await page.goto(base + "/settings");
  await page.locator("#form").waitFor();
  await page.getByRole("button", { name: "Send a test message" }).click();
  await page.getByText("Check that it arrived").waitFor();
  console.log(JSON.stringify(out));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
