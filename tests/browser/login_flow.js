// From no accounts to signing in as each role. Prints what it saw as JSON.
// Usage: node login_flow.js <base url> <chromium> <password> [screenshot folder]
const { chromium } = require("playwright");
const [base, executablePath, password, shots] = process.argv.slice(2);

(async () => {
  let browser;
  try { browser = await chromium.launch({ executablePath }); }
  catch (e) { console.log("SKIP: " + e); process.exit(3); }
  const page = await browser.newPage({ viewport: { width: 1000, height: 900 } });
  const out = { errors: [], blocked: [] };
  page.on("console", (m) => { if (/Content Security Policy/i.test(m.text())) out.blocked.push(m.text()); });
  page.on("pageerror", (e) => out.errors.push(String(e)));
  const shot = async (name) => { if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true }); };
  const text = (sel) => page.locator(sel).innerText();
  const signIn = async (name, secret) => {
    await page.locator("#name").fill(name);
    await page.locator("#password").fill(secret);
    await page.getByRole("button", { name: "Sign in" }).click();
  };

  // the first account, with a mistake first
  await page.goto(base + "/settings");
  await page.locator("#accounts-card").waitFor();
  await page.locator("#account-name").fill("luke");
  await page.locator("#account-password").fill("short");
  await page.locator("#account-add").click();
  await page.waitForFunction(() => document.getElementById("err-account-password").textContent);
  out.weak = await text("#err-account-password");
  await shot("settings-accounts");
  await page.locator("#account-password").fill(password);
  await page.locator("#account-password").press("Enter");
  await page.waitForURL("**/login");
  await shot("login");

  // the wrong password, then the right one
  await signIn("luke", "not the password");
  await page.waitForFunction(() => document.getElementById("status").textContent);
  out.wrong = await text("#status");
  await signIn("luke", password);
  await page.waitForURL(base + "/");
  await page.waitForSelector("#rows tr");
  out.who = await page.getByRole("link", { name: "luke" }).innerText();

  // add a viewer, then become them
  await page.goto(base + "/settings");
  await page.locator("#accounts-card").waitFor();
  await page.locator("#account-name").fill("guest");
  await page.locator("#account-password").fill(password);
  await page.locator("#account-role").selectOption("viewer");
  await page.locator("#account-add").click();
  await page.getByRole("button", { name: "Remove account guest" }).waitFor();
  await page.goto(base + "/login");
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.locator("#login-form").waitFor();
  await signIn("guest", password);
  await page.waitForURL(base + "/");
  await page.waitForSelector("#rows tr");
  out.viewerSettingsLinks = await page.getByRole("link", { name: "Settings" }).count();
  await page.waitForSelector("#nd-rows tr, #nd-empty:not([hidden])");
  out.viewerButtons = await page.locator("#nd-rows button").count();

  // the session ends elsewhere: the dashboard goes to the sign-in page by itself
  await page.context().clearCookies();
  await page.waitForURL("**/login", { timeout: 10000 });
  out.endedAt = new URL(page.url()).pathname;
  console.log(JSON.stringify(out));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
