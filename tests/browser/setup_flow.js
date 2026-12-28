// First run to monitoring, as a person would do it. Prints what it saw as JSON.
// Usage: node setup_flow.js <base url> <chromium> [screenshot folder]
const { chromium } = require("playwright");
const [base, executablePath, shots] = process.argv.slice(2);

(async () => {
  let browser;
  try { browser = await chromium.launch({ executablePath }); }
  catch (e) { console.log("SKIP: " + e); process.exit(3); }
  const page = await browser.newPage({ viewport: { width: 1000, height: 900 } });
  const out = { errors: [], failed: [], blocked: [] };
  page.on("console", (m) => { if (/Content Security Policy/i.test(m.text())) out.blocked.push(m.text()); });
  page.on("pageerror", (e) => out.errors.push(String(e)));
  page.on("response", (r) => { if (r.status() >= 500) out.failed.push(r.url()); });
  const shot = async (name) => { if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true }); };
  const text = (sel) => page.locator(sel).innerText();
  const field = (id) => page.locator(`[id="${id}"]`);

  await page.goto(base);
  out.firstPage = new URL(page.url()).pathname;
  await shot("setup");
  await page.getByRole("button", { name: "Add my devices" }).click();
  await page.waitForURL("**/settings");
  await page.locator("#form").waitFor();
  await shot("settings-empty");

  // save with nothing in it, then with mistakes
  await page.getByRole("button", { name: "Save and start monitoring" }).click();
  await page.waitForFunction(() => document.getElementById("err-devices").textContent);
  out.emptyError = await text("#err-devices");
  await page.getByRole("button", { name: "Add a device" }).click();
  await field("devices.0.name").fill("my router");
  await field("devices.0.address").fill("192.0.2.0/24");
  await field("devices.0.type").fill("router");
  await field("quality.latency_ms.good").fill("10");
  await page.locator("#save").click();
  await page.waitForFunction(() => document.getElementById("err-devices.0.name").textContent);
  out.fieldErrors = await page.evaluate(() => Object.fromEntries(
    [...document.querySelectorAll("#form .error")].filter((p) => p.textContent).map((p) => [p.id, p.textContent])));
  out.focused = await page.evaluate(() => document.activeElement.id);
  out.status = await text("#status");
  await shot("settings-errors");

  // put it right
  await field("devices.0.name").fill("router");
  await field("devices.0.address").fill("192.0.2.1");
  await field("devices.0.authorized").check();
  await field("quality.latency_ms.good").fill("80");
  await page.getByRole("button", { name: "Add this computer" }).click();
  await field("devices.1.authorized").check();
  await page.locator("#save").click();
  await page.waitForURL(base + "/");
  await page.waitForSelector("#rows tr");
  out.devices = await page.locator("#rows tr td:nth-child(2)").allInnerTexts();
  out.settingsLink = await page.getByRole("link", { name: "Settings" }).count();

  // remove one: it must say what is lost, and "no" must change nothing
  await page.getByRole("link", { name: "Settings" }).click();
  await page.locator("#form").waitFor();
  await page.getByRole("button", { name: "Remove this-computer" }).click();
  await page.locator("#save").click();
  await page.locator("#confirm").waitFor();
  out.confirmText = await text("#confirm-text");
  await shot("settings-confirm");
  await page.getByRole("button", { name: "No, go back" }).click();
  out.afterNo = await text("#status");
  await page.locator("#save").click();
  await page.getByRole("button", { name: "Yes, save" }).click();
  await page.waitForURL(base + "/");
  await page.waitForSelector("#rows tr");
  out.devicesAfter = await page.locator("#rows tr td:nth-child(2)").allInnerTexts();

  // a phone-sized window must not scroll sideways
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto(base + "/settings");
  await page.locator("#form").waitFor();
  out.sideways = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  await shot("settings-phone");

  // over to the demo
  await page.goto(base + "/setup");
  await page.getByRole("button", { name: "Try the demo" }).click();
  await page.waitForURL(base + "/");
  await page.waitForSelector("#rows tr");
  await page.waitForSelector("#chart path, #chart circle, #chart rect", { state: "attached" });
  await page.waitForTimeout(1500); // let every panel draw, so anything the policy blocks shows up
  out.demoBadge = await page.getByText("SIMULATED DATA").count();
  console.log(JSON.stringify(out));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
