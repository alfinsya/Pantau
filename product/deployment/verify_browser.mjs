// TEST_ONLY browser over local production-mode HTTPS. Credentials only arrive on stdin.
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import path from "node:path";
const require = createRequire(import.meta.url);
let browser;
let stage = "initialize";
try {
  const input = JSON.parse(readFileSync(0, "utf8"));
  if (input.base_url !== "https://pantau.test") throw new Error();
  const { chromium } = require("../frontend/node_modules/@playwright/test");
  browser = await chromium.launch({ channel: "chrome", headless: true, args: ["--host-resolver-rules=MAP pantau.test 127.0.0.1"] });
  // The public CA chain is independently verified by Python. This exception is isolated to this
  // disposable browser context; no OS/browser trust store or production security setting changes.
  const context = await browser.newContext({ baseURL: input.base_url, ignoreHTTPSErrors: true });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", () => errors.push("pageerror"));
  stage = "production-login-page";
  await page.goto("/login");
  await page.getByRole("heading", {name: "Masuk ke Pantau", exact: true}).waitFor();
  if (await page.getByRole("link", {name: /pengembangan/i}).count()) throw new Error();
  stage = "account-login";
  await page.getByLabel("Username atau email").fill(input.username);
  await page.getByLabel("Password", {exact: true}).fill(input.password);
  await page.getByRole("button", {name: "Masuk ke Pantau", exact: true}).click();
  await page.getByRole("heading", {name: "Overview", exact: true, level: 1}).waitFor();
  const cookies = await context.cookies();
  if (!cookies.some(cookie => cookie.secure && cookie.httpOnly && cookie.sameSite === "Strict")) throw new Error();
  stage = "admin-permissions";
  await page.locator(".v2-sidebar").getByRole("button", {name: "User Management", exact: true}).click();
  await page.getByRole("heading", {name: "Provisioning akun", exact: true}).waitFor();
  const widths = [];
  for (const width of [1440, 768, 390]) {
    stage = "viewport-" + width;
    await page.setViewportSize({width, height: 900});
    if (!await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)) throw new Error();
    await page.screenshot({path: path.join(input.evidence_path, `production-admin-${width}-test-only.png`), fullPage: true});
    widths.push(width);
  }
  stage = "mobile-navigation";
  await page.getByRole("button", {name: "Buka navigasi", exact: true}).click();
  await page.locator(".v2-sidebar").getByRole("button", {name: "Profil Saya", exact: true}).click();
  await page.getByRole("heading", {name: "Profil Saya", exact: true, level: 1}).waitFor();
  stage = "social-analytics-production-bundle";
  if (!input.social_path?.startsWith("/app/v2/sentiment?workspace=")) throw new Error();
  await page.goto(input.social_path);
  const social = page.getByRole("region", {name: "Analisis percakapan dan perbandingan", exact: true});
  await social.locator(".v2-kpis article").first().filter({hasText: "Record periode aktif7"}).waitFor();
  await social.locator("canvas").first().waitFor({state: "visible"});
  if (!await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)) throw new Error();
  await page.screenshot({path: path.join(input.evidence_path, "production-social-390-test-only.png"), fullPage: true});
  stage = "logout-click";
  await page.getByRole("button", {name: "Keluar", exact: true}).click();
  stage = "logout-login-page";
  await page.getByRole("heading", {name: "Masuk ke Pantau", exact: true}).waitFor();
  stage = "logout-session-revoked";
  // APIRequestContext uses Node DNS rather than Chromium's test-only host resolver.
  // Exercise the actual browser origin, then replay the old TEST_ONLY cookie to
  // distinguish server-side revocation from merely clearing the browser cookie.
  const sessionStatus = () => page.evaluate(async () => (await fetch("/v1/workspaces", {credentials: "same-origin"})).status);
  if (await sessionStatus() !== 401) throw new Error();
  await context.addCookies(cookies);
  if (await sessionStatus() !== 401) throw new Error();
  await context.clearCookies();
  stage = "page-errors";
  if (errors.length) throw new Error();
  await browser.close();
  console.log(JSON.stringify({status: "PASS", scope: "TEST_ONLY local production browser", viewports: widths, social_analytics_bundle: true, secure_cookie: true, development_link_absent: true, logout_revocation: true, page_errors: errors.length, local_test_certificate_exception: true}));
} catch {
  if (browser) await browser.close().catch(() => {});
  // Never print Playwright call logs: a failing fill operation could contain input credentials.
  console.log(JSON.stringify({status: "FAIL", stage, private_error_withheld: true}));
  process.exitCode = 1;
}
