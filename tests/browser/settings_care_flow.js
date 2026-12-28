// The settings page looks after what was typed, and accounts can be managed during the demo.
// Usage: node settings_care_flow.js <base url> <chromium> <webhook address>
const { chromium } = require("playwright");
const [base, executablePath, address] = process.argv.slice(2);

(async () => {
  let browser;
  try { browser = await chromium.launch({ executablePath }); }
  catch (e) { console.log("SKIP: " + e); process.exit(3); }
  const page = await browser.newPage({ viewport: { width: 1000, height: 900 } });
  const out = { errors: [], blocked: [], saves: 0 };
  page.on("console", (m) => { if (/Content Security Policy/i.test(m.text())) out.blocked.push(m.text()); });
  page.on("pageerror", (e) => out.errors.push(String(e)));
  page.on("request", (r) => { if (r.method() === "PUT" && r.url().endsWith("/api/settings")) out.saves++; });
  const box = page.locator("#secret-NETMONLT_WEBHOOK_URL");

  // saving the page with an address typed but not saved: it says so, and keeps the address
  await page.goto(base + "/settings");
  await box.fill(address);
  await page.locator("#save").click();
  await page.waitForFunction(() => document.getElementById("status").textContent);
  out.warning = await page.locator("#status").innerText();
  out.kept = (await box.inputValue()) === address;
  out.savesAfterWarning = out.saves;

  // Enter in that box saves that address, not the page
  await box.press("Enter");
  await page.waitForFunction(() => !document.getElementById("secret-NETMONLT_WEBHOOK_URL").value);
  out.stayed = new URL(page.url()).pathname;
  out.savesAfterEnter = out.saves;
  await page.locator("#save").click();
  await page.waitForURL(base + "/");

  // during the demo the devices cannot be edited, but people can still be managed
  await page.evaluate(() => fetch("/setup"));
  await page.goto(base + "/setup");
  await page.locator('[data-choice="demo"]').click();
  await page.waitForURL(base + "/");
  await page.goto(base + "/settings");
  await page.waitForFunction(() => document.getElementById("intro").textContent.includes("demo"));
  await page.waitForLoadState("networkidle");
  out.formDuringDemo = await page.locator("#form").isVisible();
  out.accountsDuringDemo = await page.locator("#accounts-card").isVisible();
  console.log(JSON.stringify(out));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
