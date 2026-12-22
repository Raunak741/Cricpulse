/**
 * What a fan does, in a real browser, against a running server.
 *
 *   node tests/e2e.mjs http://127.0.0.1:8000 [part ...]
 *
 * BROWSER_CHANNEL=msedge or chrome uses an installed browser; otherwise Playwright's own Chromium
 * (`npx playwright-core install chromium`). ADMIN_EMAIL and ADMIN_PASSWORD add the admin's part.
 * Test messages only ever go to private rooms. The predictions part puts a test fan on the leaderboard, so
 * against the live site name the other parts: laptop phone questions rooms offline accounts around
 */
import { readFileSync } from "node:fs";
import { chromium } from "playwright-core";

const U = (process.argv[2] ?? "http://127.0.0.1:8000").replace(/\/$/, "");
const axe = readFileSync(new URL("../node_modules/axe-core/axe.min.js", import.meta.url), "utf8");
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, headless: true });
const failed = [], crashes = [];

const note = (ok, what) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}`); if (!ok) failed.push(what); };
const part = async (name, run) => { try { await run(); } catch (e) { note(false, `${name}: ${String(e.message).split("\n")[0].slice(0, 200)}`); } };
const board = (p) => p.locator("section[aria-label=Scoreboard] h2");
const context = (options = {}) => browser.newContext({ viewport: { width: 1440, height: 900 }, ...options });
const phone = { viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };
async function open(ctx, path = "/") {
  const p = await ctx.newPage();
  p.on("pageerror", (e) => crashes.push(e.message));
  await p.goto(U + path);
  await board(p).waitFor({ timeout: 90_000 });  // a free server may have to wake up first
  return p;
}
async function join(p, name) {
  await p.getByLabel("Display name").fill(name);
  await p.getByRole("button", { name: "Start playing" }).click();
}
async function accessible(p, what) {
  await p.evaluate(axe);
  const { violations } = await p.evaluate(() => globalThis.axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] }));
  note(violations.length === 0, `accessible: ${what}${violations.map((v) => `\n       ${v.id}: ${v.nodes[0].target.join(" ")}`).join("")}`);
}
const sideways = (p) => p.evaluate(() => document.documentElement.scrollWidth - innerWidth);

async function laptop() {
  const p = await open(await context());
  await accessible(p, "laptop");
  await p.getByRole("tab", { name: "Scorecard" }).click();
  await p.getByRole("button", { name: "Table" }).first().click();
  await accessible(p, "laptop, scorecard and runs table");
  const wide = [];
  for (const width of [320, 360, 414, 768, 1099, 1100, 1280, 1920]) {
    await p.setViewportSize({ width, height: 800 });
    await p.waitForTimeout(120);
    if (await sideways(p) > 0) wide.push(width);
  }
  note(!wide.length, `no sideways scrolling from 320 to 1920 pixels ${wide}`);
}

async function onPhone() {
  const p = await open(await context(phone));
  for (const section of ["Scorecard", "Predict", "Match AI", "Watch room"]) {
    await p.getByRole("navigation", { name: "Sections" }).getByRole("button", { name: section }).click();
    await p.waitForTimeout(250);
    await accessible(p, `phone, ${section}`);
    if (await sideways(p) > 0) note(false, `phone, ${section}: scrolls sideways`);
  }
  await p.getByRole("button", { name: "Join" }).first().click();
  await accessible(p, "phone, join dialog");
  await p.keyboard.press("Escape");
  await p.waitForTimeout(150);
  note(!(await p.evaluate(() => document.querySelector("dialog").open)), "Escape closes the dialog");
}

async function predictions() {
  const c = await context(), p = await open(c);
  // The reply that lists our picks is slow, as on a bad network. It must not wipe out the newer pick.
  await p.route("**/predictions/me", async (r) => { const res = await r.fetch(); await new Promise((x) => setTimeout(x, 500)); await r.fulfill({ response: res }); });
  const ranges = p.getByRole("group", { name: /Runs in over/ }).getByRole("button");
  await ranges.first().click();
  await join(p, "Test One");
  await p.getByText(/You're in with|you said/).first().waitFor({ timeout: 8000 });
  await p.waitForTimeout(1500);
  note(await p.getByText(/You're in with|you said/).first().isVisible(), "a pick made while joining is placed, and stays on screen");
  await p.getByRole("group", { name: "Next ball" }).getByRole("button").first().click();
  await p.getByText(/Called it|Not this time/).waitFor({ timeout: 12_000 });
  note(true, "the next ball settles a call");
  await p.getByText(/Over \d+ went for/).waitFor({ timeout: 50_000 });
  await p.locator("section[aria-label=Leaderboard]").getByText("Test One").waitFor({ timeout: 6000 });
  note(true, "the fan hears how the over went, and is on the leaderboard");
}

async function questions() {
  const c = await context();
  // A stand-in for the browser's speech recogniser: what it hears is up to us.
  await c.addInitScript(() => {
    globalThis.said = ["", "who won the toss"]; globalThis.spoken = [];
    globalThis.SpeechRecognition = globalThis.webkitSpeechRecognition = class {
      start() { setTimeout(() => { const t = globalThis.said.shift(); if (t) this.onresult({ results: [[{ transcript: t }]] }); this.onend(); }, 50); }
      stop() {}
    };
    globalThis.speechSynthesis.speak = (u) => globalThis.spoken.push(u.text);
  });
  const p = await open(c), panel = p.locator("section[aria-labelledby=ask-title]"), answers = panel.locator(".border-indigo p:first-child");
  const reply = async (n) => { await answers.nth(n).waitFor({ timeout: 12_000 }); return answers.nth(n).textContent(); };
  await panel.getByRole("button", { name: "Who is the top scorer?" }).click();
  note(/top scorer|scored a run/.test(await reply(0)), "answers a question about the match");
  await panel.getByLabel("Your question").fill("What is Virat Kohli's average?");
  await p.keyboard.press("Enter");
  note(/can't answer that/.test(await reply(1)), "refuses what the match data cannot say");
  await panel.getByRole("button", { name: "Ask by voice" }).click();
  await panel.getByText("Didn't catch that").waitFor({ timeout: 4000 });
  await panel.getByRole("button", { name: "Ask by voice" }).click();
  note(/won the toss/.test(await reply(2)) && (await p.evaluate(() => globalThis.spoken)).some((t) => /toss/.test(t)), "a spoken question is answered on screen and out loud, and silence is explained");
}

async function rooms() {
  const c = await context({ permissions: ["clipboard-read", "clipboard-write"] }), p = await open(c), log = p.getByRole("log", { name: "Messages" });
  const say = async (page, text) => { await page.getByLabel("Message", { exact: true }).fill(text); await page.keyboard.press("Enter"); };
  await p.getByText("Watch with friends in a private room").click();
  await p.getByLabel("New room").fill("Test room");
  await p.getByRole("button", { name: "Create room" }).click();
  await join(p, "Test Two");
  await p.getByRole("heading", { name: "Test room" }).waitFor({ timeout: 8000 });
  await p.getByRole("button", { name: /Share the invite/ }).click();
  await p.getByText("Invite link copied").waitFor();
  const link = await p.evaluate(() => navigator.clipboard.readText());
  const q = await (await context(phone)).newPage();
  await q.goto(link);
  await join(q, "Test Three");
  await q.getByRole("heading", { name: "Test room" }).waitFor({ timeout: 8000 });
  await say(q, "hello from the phone");
  await log.getByText("hello from the phone").waitFor({ timeout: 6000 });
  note(true, "a friend joins from the invite link, and their message arrives");
  await say(p, "you are a stupid idiot");
  await p.getByText(/Not sent. Keep it friendly/).waitFor({ timeout: 8000 });
  note(true, "abuse is refused, with the reason");
  const limit = p.getByText(/5 messages every 10 seconds/), box = p.getByLabel("Message", { exact: true });
  for (let i = 0; i < 7 && !(await limit.isVisible()); i++) {
    await say(p, `shot ${i}`);
    for (let n = 0; n < 40 && (await box.inputValue()) && !(await limit.isVisible()); n++) await p.waitForTimeout(100);  // it is judged first
  }
  await limit.waitFor({ timeout: 8000 });
  note(true, "the limit of 5 messages in 10 seconds is explained");
  await p.getByRole("button", { name: "Everyone" }).click();
  await p.waitForTimeout(800);
  note(!(await log.getByText("hello from the phone").isVisible()), "room messages stay out of the public chat");
}

async function offline() {
  const c = await context(), p = await open(c);
  await p.evaluate(() => navigator.serviceWorker.ready.then(() => 0));
  await p.waitForTimeout(13_000);  // the scorecard is saved every few balls
  await c.setOffline(true);
  await p.getByText(/You're offline/).waitFor({ timeout: 25_000 });
  await p.reload();
  await board(p).waitFor({ timeout: 6000 });
  await p.getByRole("tab", { name: "Scorecard" }).click();
  note(await p.getByRole("rowheader", { name: "Total" }).isVisible(), "with no network the app still opens, with the scorecard");
  await c.setOffline(false);
  await p.waitForFunction(() => /Live/.test(document.querySelector("header")?.textContent ?? ""), null, { timeout: 45_000 });
  note(true, "and catches up by itself afterwards");
}

async function accounts() {
  const p = await open(await context()), email = `test-${Date.now()}@example.com`, form = p.locator("dialog form");
  await p.getByRole("button", { name: "Join" }).click();
  await p.getByRole("button", { name: "Sign up" }).click();
  await p.getByLabel("Display name").fill("Test Four");
  await p.getByLabel("Email").fill(email);
  await p.getByLabel("Password").fill("password123");
  await form.getByRole("button", { name: "Create account" }).click();
  await p.getByText("Test Four").waitFor({ timeout: 15_000 });
  await p.getByRole("button", { name: "Log out" }).click();
  await p.getByRole("button", { name: "Join" }).click();
  await p.getByRole("button", { name: "Log in" }).first().click();
  await p.getByLabel("Email").fill(email);
  await p.getByLabel("Password").fill("not-the-password");
  await form.getByRole("button", { name: "Log in" }).click();
  await p.getByText("Email or password is wrong").waitFor({ timeout: 15_000 });
  await p.getByLabel("Password").fill("password123");
  await form.getByRole("button", { name: "Log in" }).click();
  await p.getByText("Test Four").waitFor({ timeout: 15_000 });
  note(true, "sign up, log out, a wrong password, log in");
  await p.route("**/api/**", (r) => { const headers = { ...r.request().headers() }; if (headers.authorization) headers.authorization = "Bearer ended"; return r.continue({ headers }); });
  await p.getByRole("group", { name: "Next ball" }).getByRole("button").first().click();
  await p.getByText(/Your sign-in has ended/).waitFor({ timeout: 8000 });
  note(await p.getByRole("button", { name: "Join" }).isVisible(), "a sign-in that ends while the page is open leads back to joining");
}

async function gettingAround() {
  const c = await context(), p = await open(c);
  await p.getByRole("navigation", { name: "Matches" }).getByRole("button").last().click();
  await board(p).filter({ hasText: /England|New Zealand/ }).waitFor({ timeout: 8000 });
  await p.reload();
  await board(p).filter({ hasText: /England|New Zealand/ }).waitFor({ timeout: 8000 });
  note(true, "switching match works and survives a reload");
  const q = await c.newPage();
  await q.goto(`${U}/?match=nope`);
  await q.getByText("The match didn't load").waitFor({ timeout: 8000 });
  await q.getByRole("button", { name: /demo match/i }).click();
  await board(q).waitFor({ timeout: 8000 });
  note((await q.goto(`${U}/nope`)).status() === 404 && await q.getByText("There's no page here").isVisible(), "wrong links explain themselves and lead back");
}

async function admin() {
  const { ADMIN_EMAIL: email, ADMIN_PASSWORD: password } = process.env;
  if (!email || !password) return console.log("     (no admin account given, skipping the admin's part)");
  const p = await open(await context());
  note(!(await p.getByText("Simulator controls").isVisible()), "fans do not see the simulator controls");
  await p.getByRole("button", { name: "Join" }).click();
  await p.getByRole("button", { name: "Log in" }).first().click();
  await p.getByLabel("Email").fill(email);
  await p.getByLabel("Password").fill(password);
  await p.locator("dialog form").getByRole("button", { name: "Log in" }).click();
  await p.getByText("Simulator controls").click();
  const seq = async () => (await (await fetch(`${U}/api/matches/demo`)).json()).match.lastSeq;
  const before = await seq();
  await p.getByRole("button", { name: "Bowl six" }).click();
  await p.waitForTimeout(700);
  const { balls } = await (await fetch(`${U}/api/matches/demo/balls?since=${before}`)).json();
  note(balls.some((b) => b.isSix), "the admin can bowl a six");
}

const started = Date.now();
const parts = { laptop, phone: onPhone, predictions, questions, rooms, offline, accounts, around: gettingAround, admin }, only = process.argv.slice(3);
await Promise.all(Object.entries(parts).filter(([name]) => !only.length || only.includes(name)).map(([name, run]) => part(name, run)));
note(crashes.length === 0, `no script errors on any page ${[...new Set(crashes)]}`);
await browser.close();
console.log(`\n${failed.length ? `${failed.length} FAILED` : "ALL PASSED"} in ${Math.round((Date.now() - started) / 1000)} s`);
process.exit(failed.length ? 1 : 0);
