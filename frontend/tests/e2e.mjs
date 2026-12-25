/**
 * What a fan does, in a real browser, against a running server.
 *
 *   node tests/e2e.mjs http://127.0.0.1:8000 [part ...]
 *
 * BROWSER_CHANNEL=msedge or chrome uses an installed browser; otherwise Playwright's own Chromium
 * (`npx playwright-core install chromium`). ADMIN_EMAIL and ADMIN_PASSWORD add the admin's part.
 * Test messages only ever go to private rooms. The predictions part puts a test fan on the leaderboard, so
 * against the live site name the other parts: first laptop phone questions rooms slow offline accounts around proof
 * The part "asleep" needs a server on this machine.
 */
import { readFileSync } from "node:fs";
import http from "node:http";
import net from "node:net";
import { chromium } from "playwright-core";

const U = (process.argv[2] ?? "http://127.0.0.1:8000").replace(/\/$/, "");
const axe = readFileSync(new URL("../node_modules/axe-core/axe.min.js", import.meta.url), "utf8");
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, headless: true });
const failed = [],
  crashes = [];

const note = (ok, what) => {
  console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
  if (ok) return;
  failed.push(what);
  // On GitHub, put it on the summary page, where it can be read without digging through the log.
  if (process.env.GITHUB_ACTIONS) console.log(`::error title=Browser test::${String(what).replaceAll("\n", "%0A")}`);
};
const part = async (name, run) => {
  try {
    await run();
  } catch (e) {
    note(
      false,
      `${name}: ${String(e.message)
        .replace(/\x1b\[\d+m/g, "")
        .split("\n")
        .slice(0, 9)
        .join("\n       ")
        .slice(0, 900)}`,
    );
  }
};
const board = (p) => p.locator("section[aria-label=Scoreboard] h2");
const context = (options = {}) => browser.newContext({ viewport: { width: 1440, height: 900 }, ...options });
const phone = { viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 };
async function open(ctx, path = "/") {
  const p = await ctx.newPage();
  p.on("pageerror", (e) => crashes.push(e.message));
  await p.goto(U + path);
  await board(p).waitFor({ timeout: 90_000 }); // a free server may have to wake up first
  return p;
}
async function join(p, name) {
  await p.getByLabel("Display name").fill(name);
  await p.getByRole("button", { name: "Start playing" }).click();
}
const say = async (p, text) => {
  await p.getByLabel("Message", { exact: true }).fill(text);
  await p.keyboard.press("Enter");
};
async function newRoom(p, name, fan) {
  await p.getByText("Watch with friends in a private room").click();
  await p.getByLabel("New room").fill(name);
  await p.getByRole("button", { name: "Create room" }).click();
  await join(p, fan);
  await p.getByRole("heading", { name }).waitFor({ timeout: 8000 });
}
async function accessible(p, what) {
  await p.emulateMedia({ reducedMotion: "reduce" }); // a line that is still fading in has too little contrast for a moment
  await p.evaluate(axe);
  const { violations } = await p.evaluate(() =>
    globalThis.axe.run(document, {
      runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"],
    }),
  );
  note(
    violations.length === 0,
    `accessible: ${what}${violations.map((v) => `\n       ${v.id}: ${v.nodes[0].target.join(" ")}`).join("")}`,
  );
}
// Not innerWidth: on a phone that grows with a page that is too wide, and all would seem well.
const sideways = (p) => p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
/** Every section of the page on a screen of this width. */
async function fitsAt(p, width) {
  const wide = [];
  await p.setViewportSize({ width, height: 700 });
  for (const section of ["Scorecard", "Predict", "Match AI", "Watch room"]) {
    await p.getByRole("navigation", { name: "Sections" }).getByRole("button", { name: section }).click();
    await p.waitForTimeout(250);
    const why = await tooWide(p);
    if (why) wide.push(`\n       ${section} by ${why}`);
  }
  return wide;
}
/** Why the page can be scrolled sideways, or null. A window that is still being resized gets a second look. */
async function tooWide(p) {
  if ((await sideways(p)) <= 0) return null;
  await p.waitForTimeout(700);
  const by = await sideways(p);
  return by <= 0
    ? null
    : `${by} px: ${await p.evaluate(() => {
        const e = [...document.querySelectorAll("body *")]
          .filter((x) => x.getBoundingClientRect().right > document.documentElement.clientWidth + 0.5)
          .at(-1);
        return e ? `${e.tagName} ${e.className} "${e.textContent.slice(0, 60)}"` : "nothing visible";
      })}`;
}

/** A first visit on a slow line: what comes later must not push away what is there, and nothing is asked for twice. */
async function firstVisit() {
  for (const [name, options] of Object.entries({ phone, laptop: {} })) {
    const ctx = await context({ ...options, serviceWorkers: "block" }),
      asked = [];
    await ctx.addInitScript(() => {
      globalThis.jumps = 0;
      new PerformanceObserver((list) => {
        for (const e of list.getEntries()) if (!e.hadRecentInput) globalThis.jumps += e.value;
      }).observe({ type: "layout-shift", buffered: true });
    });
    await ctx.route("**/api/**", async (r) => {
      asked.push(new URL(r.request().url()).pathname);
      await new Promise((go) => setTimeout(go, 600));
      await r.continue().catch(() => null);
    });
    const p = await open(ctx);
    await p.waitForTimeout(1500);
    const jumps = await p.evaluate(() => globalThis.jumps);
    note(
      jumps < 0.05,
      `a ${name}: the page does not jump while it loads (${jumps.toFixed(3)}, up to 0.1 is called good)`,
    );
    const twice = asked.filter((u, i) => /\/(matches|demo|balls)$/.test(u) && asked.indexOf(u) !== i);
    note(!twice.length, `a ${name}: asks for nothing twice ${twice}`);
    await ctx.close();
  }
}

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
    const why = await tooWide(p);
    if (why) wide.push(`\n       at ${width} by ${why}`);
  }
  note(!wide.length, `no sideways scrolling from 320 to 1920 pixels ${wide}`);
}

async function onPhone() {
  const p = await open(await context(phone));
  for (const section of ["Scorecard", "Predict", "Match AI", "Watch room"]) {
    await p.getByRole("navigation", { name: "Sections" }).getByRole("button", { name: section }).click();
    await p.waitForTimeout(250);
    await accessible(p, `phone, ${section}`);
    const why = await tooWide(p);
    if (why) note(false, `phone, ${section}: scrolls sideways by ${why}`);
  }
  const wide = await fitsAt(p, 320);
  note(!wide.length, `every section fits a screen of 320 pixels ${wide}`);
  // The longest things the sticky score can have to show, on the narrowest phones.
  const cut = [];
  for (const width of [320, 360])
    for (const status of ["Live", "Reconnecting", "Checking every 3 s"]) {
      await p.setViewportSize({ width, height: 812 });
      const by = await p.evaluate((words) => {
        const bar = document.querySelector("section[aria-label=Score]"),
          [score, overs] = bar.querySelectorAll("p .num"),
          badge = bar.querySelector(".rounded-full .truncate");
        [score.textContent, overs.textContent, badge.textContent] = ["258/10", "19.5", words];
        return (
          Math.max(
            document.documentElement.scrollWidth,
            bar.querySelector(".rounded-full").getBoundingClientRect().right + 8,
          ) - innerWidth
        );
      }, status);
      if (by > 0) cut.push(`${status} at ${width}`);
    }
  note(!cut.length, `the sticky score fits the narrowest phones, whatever it shows ${cut}`);
  await p.reload(); // the page's own text again
  await p.setViewportSize(phone.viewport);
  await board(p).waitFor();
  await p.getByRole("button", { name: "Join" }).first().click();
  await accessible(p, "phone, join dialog");
  await p.keyboard.press("Escape");
  await p.waitForTimeout(150);
  note(!(await p.evaluate(() => document.querySelector("dialog").open)), "Escape closes the dialog");
}

async function predictions() {
  const c = await context(),
    p = await open(c);
  // The reply that lists our picks is slow, as on a bad network. It must not wipe out the newer pick.
  await p.route("**/predictions/me", async (r) => {
    const res = await r.fetch();
    await new Promise((x) => setTimeout(x, 500));
    await r.fulfill({ response: res });
  });
  const ranges = p.getByRole("group", { name: /Runs in over/ }).getByRole("button"),
    card = p.locator("section[aria-labelledby=predict-title]");
  note(
    (await card.getByText(/The model has made its pick/).isVisible()) &&
      !(await card.getByText(/The model says/).count()),
    "the model's pick is a secret until the fan has picked",
  );
  await card.getByText(/Locks in [3-6] balls/).waitFor({ timeout: 25_000 }); // an over that starts while we join would lock the pick
  await ranges.first().click();
  await join(p, "Test One");
  await p
    .getByText(/You're in with|you said/)
    .first()
    .waitFor({ timeout: 8000 });
  await p.waitForTimeout(1500);
  note(
    await p
      .getByText(/You're in with|you said/)
      .first()
      .isVisible(),
    "a pick made while joining is placed, and stays on screen",
  );
  await p.getByRole("group", { name: "Next ball" }).getByRole("button").first().click();
  await p.getByText(/Called it|Not this time/).waitFor({ timeout: 12_000 });
  note(true, "the next ball settles a call");
  await p.getByText(/Over \d+ went for/).waitFor({ timeout: 50_000 });
  await p.locator("section[aria-label=Leaderboard]").getByText("you", { exact: true }).waitFor({ timeout: 6000 });
  note(true, "the fan hears how the over went, and is on the leaderboard");
  await card.getByText(/lead the model by|model leads by|Level with the model/).waitFor({ timeout: 8000 });
  note(
    await p.locator("section[aria-label=Leaderboard]").getByText("The model to beat").first().isVisible(),
    "and is compared with the model on the overs both predicted",
  );
  const wide = await fitsAt(p, 320);
  note(!wide.length, `all of that fits a screen of 320 pixels ${wide}`);
}

/** The page where anybody can put the site to the test, on a phone, with all of it at once. */
async function proof() {
  const p = await open(await context(phone));
  await p.getByRole("link", { name: "Put this site to the test" }).click();
  await p.getByRole("heading", { name: "Put it to the test" }).waitFor();
  await accessible(p, "the test page");
  for (const name of [/Cut my connection/, /Send in 50 fans/, /Try to cheat/])
    await p.getByRole("button", { name }).click();
  const seen = (text) => p.getByText(text).waitFor({ timeout: 60_000 });
  await Promise.all([
    seen(/bowled while you were away, and all of them are here/),
    seen(/All three balls reached all 50 fans/),
    seen(/for the over that is being bowled: refused/),
    seen(/20 taps at once for the next over: 1 counted, 19 refused/),
    seen(/This server started/),
  ]);
  note(true, "a lost network, fifty fans and two ways to cheat: the test page finds the server right");
  await accessible(p, "the test page with its results");
  await p.setViewportSize({ width: 320, height: 700 });
  const why = await tooWide(p);
  note(!why, `the test page fits a screen of 320 pixels ${why ?? ""}`);

  // On a slow phone the page can be seen long before its scripts have arrived.
  const early = await (await context({ ...phone, serviceWorkers: "block" })).newPage();
  await early.route("**/_next/static/**/*.js", async (r) => {
    await new Promise((done) => setTimeout(done, 1500));
    await r.continue();
  });
  await early.goto(U + "/proof", { waitUntil: "commit" });
  await early.getByRole("button", { name: /Try to cheat/ }).click();
  await early.getByText(/for the over that is being bowled: refused/).waitFor({ timeout: 20_000 });
  note(true, "whoever is quicker than the page's scripts loses no click");
}

async function questions() {
  const c = await context();
  // A stand-in for the browser's speech recogniser: what it hears is up to us.
  await c.addInitScript(() => {
    globalThis.said = ["", "who won the toss"];
    globalThis.spoken = [];
    globalThis.SpeechRecognition = globalThis.webkitSpeechRecognition = class {
      start() {
        setTimeout(() => {
          const t = globalThis.said.shift();
          if (t) this.onresult({ results: [[{ transcript: t }]] });
          this.onend();
        }, 50);
      }
      stop() {}
    };
    globalThis.speechSynthesis.speak = (u) => globalThis.spoken.push(u.text);
  });
  const p = await open(c),
    panel = p.locator("section[aria-labelledby=ask-title]"),
    answers = panel.locator(".border-indigo p:first-child");
  const reply = async (n) => {
    await answers.nth(n).waitFor({ timeout: 12_000 });
    return answers.nth(n).textContent();
  };
  await panel.getByRole("button", { name: "Who is the top scorer?" }).click();
  note(/top scorer|scored a run/.test(await reply(0)), "answers a question about the match");
  await panel.getByLabel("Your question").fill("What is Virat Kohli's average?");
  await p.keyboard.press("Enter");
  note(/can't answer that/.test(await reply(1)), "refuses what the match data cannot say");
  await panel.getByRole("button", { name: "Ask by voice" }).click();
  await panel.getByText("Didn't catch that").waitFor({ timeout: 4000 });
  await panel.getByRole("button", { name: "Ask by voice" }).click();
  const written = await reply(2);
  await p.waitForFunction(() => globalThis.spoken.some((x) => /toss/.test(x)), null, { timeout: 4000 }); // it speaks a moment later
  note(/won the toss/.test(written), "a spoken question is answered on screen and out loud, and silence is explained");
}

async function rooms() {
  const c = await context({ permissions: ["clipboard-read", "clipboard-write"] }),
    p = await open(c),
    log = p.getByRole("log", { name: "Messages" });
  await newRoom(p, "Test room", "Test Two");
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
  const limit = p.getByText(/5 messages every 10 seconds/),
    box = p.getByLabel("Message", { exact: true });
  for (let i = 0; i < 7 && !(await limit.isVisible()); i++) {
    await say(p, `shot ${i}`);
    for (let n = 0; n < 40 && (await box.inputValue()) && !(await limit.isVisible()); n++) await p.waitForTimeout(100); // it is judged first
  }
  await limit.waitFor({ timeout: 8000 });
  note(true, "the limit of 5 messages in 10 seconds is explained");
  await p.getByRole("button", { name: "Everyone" }).click();
  await p.waitForTimeout(800);
  note(!(await log.getByText("hello from the phone").isVisible()), "room messages stay out of the public chat");
}

/** On a slow network a reply can arrive after newer news. It must not undo what is on the screen. */
async function slowNetwork() {
  const wait = (ms) => new Promise((x) => setTimeout(x, ms));
  const late = (p, path, ms) =>
    p.route(path, async (r) => {
      if (r.request().method() !== "GET") {
        await wait(300);
        return r.continue();
      }
      const res = await r.fetch();
      await wait(ms);
      await r.fulfill({ response: res }).catch(() => null); // the page may have moved on
    });
  const p = await open(await context()),
    room = (page) => page.getByRole("heading", { name: "Slow room" });
  await late(p, "**/api/rooms", 1200);
  await newRoom(p, "Slow room", "Test Five");
  await p.waitForTimeout(1500);
  note(await room(p).isVisible(), "a new room stays when an older list of rooms arrives");
  if (!(await room(p).isVisible())) return;

  const code = (await p.getByRole("button", { name: /Share the invite/ }).textContent()).slice(0, 6);
  const q = await (await context(phone)).newPage(),
    log = (page) => page.getByRole("log", { name: "Messages" });
  await late(q, "**/chat?room=*", 1500);
  await late(q, "**/api/rooms", 1500);
  await late(q, "**/api/rooms/join", 0);
  await q.goto(`${U}/?match=demo&room=${code}`);
  await join(q, "Test Six");
  await room(q).waitFor({ timeout: 8000 });
  await say(p, "good to see you");
  await log(q).getByText("good to see you").waitFor({ timeout: 6000 });
  await q.waitForTimeout(1800);
  note(
    (await room(q).isVisible()) && (await log(q).getByText("good to see you").isVisible()),
    "an invited friend stays in the room, and a message stays when an older list arrives",
  );

  await late(p, "**/api/matches/demo/chat", 1200);
  await p.getByRole("button", { name: "Everyone" }).click();
  await p.getByRole("button", { name: "Slow room", exact: true }).click();
  await p.waitForTimeout(1600);
  note(await log(p).getByText("good to see you").isVisible(), "a room never shows the messages of another");

  await p.route("**/leaderboard?*", async (r) => {
    const game = /game=balls/.test(r.request().url()) ? "Balls" : "Overs";
    if (game === "Overs") await wait(1200);
    await r
      .fulfill({
        json: {
          leaderboard: [
            { userId: game, name: `${game} fan`, points: 10, played: 1, accuracy: 100, streak: 1, rank: 1 },
          ],
          me: null,
        },
      })
      .catch(() => null);
  });
  const table = p.locator("section[aria-label=Leaderboard]").last();
  for (const game of ["Balls", "Overs", "Balls"]) await table.getByRole("button", { name: game }).click();
  await p.waitForTimeout(1600);
  note(await table.getByText("Balls fan").isVisible(), "the leaderboard shows the game that is chosen");

  await late(p, "**/api/auth/me", 2500);
  await p.reload();
  await myAccount(p, "Log out");
  await p.waitForTimeout(3000);
  note(
    await p.getByRole("button", { name: "Join", exact: true }).isVisible(),
    "logging out holds when the server confirms the sign-in late",
  );
}

/** A free host puts the server to sleep. Until it is up again, pages get the host's own loading page and everything else has to wait. */
async function sleepingServer() {
  const { hostname, port, protocol } = new URL(U);
  if (protocol !== "http:") return note(true, "a sleeping server: skipped, needs a local one");
  let awake = true;
  const waiting = [],
    sockets = new Set();
  const pass = (req, res) =>
    req.pipe(
      http
        .request({ hostname, port, path: req.url, method: req.method, headers: req.headers }, (r) => {
          res.writeHead(r.statusCode, r.headers);
          r.pipe(res);
        })
        .on("error", () => res.destroy()),
    );
  const host = http.createServer((req, res) => {
    if (awake) pass(req, res);
    else if (req.headers.accept?.includes("text/html"))
      res.writeHead(200, { "content-type": "text/html" }).end("<h1>Your service is starting</h1>");
    else waiting.push(() => pass(req, res));
  });
  host.on("upgrade", (req, socket, head) => {
    if (!awake) return socket.destroy();
    const up = net.connect(+port, hostname, () => {
      up.write(
        `${req.method} ${req.url} HTTP/1.1\r\n${Object.entries(req.headers)
          .map(([k, v]) => `${k}: ${v}`)
          .join("\r\n")}\r\n\r\n`,
      );
      up.write(head);
      up.pipe(socket).pipe(up);
    });
    for (const s of [up, socket]) {
      sockets.add(s);
      s.on("error", () => s.destroy()).on("close", () => {
        up.destroy();
        socket.destroy();
      });
    }
  });
  await new Promise((r) => host.listen(0, "127.0.0.1", r));
  const p = await (await context()).newPage(),
    at = `http://127.0.0.1:${host.address().port}/`;
  try {
    await p.goto(at);
    await p.waitForFunction(
      () => navigator.serviceWorker.controller && localStorage.getItem("cricpulse:match:demo"),
      null,
      { timeout: 30_000 },
    );
    awake = false;
    sockets.forEach((s) => s.destroy());
    await p.reload();
    await p.getByText(/Waking the server up.*as of/).waitFor({ timeout: 9000 });
    note(
      (await board(p).isVisible()) && !(await p.getByText("Your service is starting").count()),
      "while the server wakes up, a visitor sees the last score and why it stands still",
    );
    await accessible(p, "a sleeping server");
    awake = true;
    waiting.splice(0).forEach((go) => go());
    await p.getByText(/Waking the server up/).waitFor({ state: "detached", timeout: 9000 });
    await p.waitForFunction(
      () => /Live/.test(document.querySelector("section[aria-label=Scoreboard]")?.textContent ?? ""),
      null,
      { timeout: 9000 },
    );
    note(
      await p.evaluate(async () => (await (await caches.match("/")).text()).includes("/_next/static/")),
      "then it goes live by itself, and the host's page was never kept as ours",
    );
  } finally {
    host.close();
    host.closeAllConnections();
    sockets.forEach((s) => s.destroy());
  }
}

async function offline() {
  const c = await context(),
    p = await open(c);
  await p.evaluate(() => navigator.serviceWorker.ready.then(() => 0));
  await p.waitForTimeout(13_000); // the scorecard is saved every few balls
  await c.setOffline(true);
  await p.getByText(/You're offline/).waitFor({ timeout: 2000 });
  note(true, "a lost network is shown at once");
  await p.reload();
  await board(p).waitFor({ timeout: 6000 });
  await p.getByRole("tab", { name: "Scorecard" }).click();
  note(
    await p.getByRole("rowheader", { name: "Total" }).isVisible(),
    "with no network the app still opens, with the scorecard",
  );
  await c.setOffline(false);
  await p.waitForFunction(() => /Live/.test(document.querySelector("header")?.textContent ?? ""), null, {
    timeout: 45_000,
  });
  note(true, "and catches up by itself afterwards");
}

/** The name at the top opens everything about the account. */
async function myAccount(p, button) {
  await p.getByRole("button", { name: /your account/ }).click();
  await p.locator("dialog[open]").getByRole("button", { name: button }).click();
}

async function accounts() {
  const p = await open(await context()),
    email = `test-${Date.now()}@example.com`,
    box = p.locator("dialog[open]"),
    form = box.locator("form"),
    named = (n) => p.getByRole("button", { name: new RegExp(`${n}.*your account`) });
  const logIn = async (password) => {
    await p.getByRole("button", { name: "Join" }).click();
    await p.getByRole("button", { name: "Log in" }).first().click();
    await box.getByLabel("Email").fill(email);
    await box.getByLabel("Password").fill(password);
    await form.getByRole("button", { name: "Log in" }).click();
  };
  await p.getByRole("button", { name: "Join" }).click();
  await box.getByLabel("Display name").fill("Test Four");
  await form.getByRole("button", { name: "Start playing" }).click();
  await named("Test Four").waitFor({ timeout: 15_000 });
  const me = () => p.evaluate(() => JSON.parse(localStorage.getItem("cricpulse:session")).user),
    guest = await me();
  await named("Test Four").click();
  await accessible(p, "a guest's account");
  await p.getByRole("button", { name: "Sign up and keep your points" }).click();
  await box.getByLabel("Display name").fill("Test Five");
  await box.getByLabel("Email").fill(email);
  await box.getByLabel("Password").fill("password123");
  await form.getByRole("button", { name: "Create account" }).click();
  await named("Test Five").waitFor({ timeout: 15_000 });
  note((await me()).id === guest.id && !(await me()).guest, "a guest who signs up stays the same fan, points and all");

  await myAccount(p, "Log out");
  await logIn("not-the-password");
  await p.getByText("Email or password is wrong").waitFor({ timeout: 15_000 });
  await box.getByLabel("Password").fill("password123");
  await form.getByRole("button", { name: "Log in" }).click();
  await named("Test Five").waitFor({ timeout: 15_000 });
  note(true, "log out, a wrong password, log in");

  await myAccount(p, "Make a recovery code");
  await box.getByLabel("Your password").fill("password123");
  await form.getByRole("button", { name: "Show the code" }).click();
  const code = await box.locator(".select-all").innerText();
  await accessible(p, "a recovery code");
  await p.getByRole("button", { name: "I have it" }).click();
  await box.getByRole("button", { name: "Log out" }).click();
  await p.getByRole("button", { name: "Join" }).click();
  await p.getByRole("button", { name: "Log in" }).first().click();
  await p.getByRole("button", { name: "Use a recovery code" }).click();
  await box.getByLabel("Email").fill(email);
  await box.getByLabel("Recovery code").fill(code.toLowerCase());
  await box.getByLabel("New password").fill("password456");
  await form.getByRole("button", { name: "Set the new password" }).click();
  await named("Test Five").waitFor({ timeout: 15_000 });
  await myAccount(p, "Change password");
  await box.getByLabel("Current password").fill("password456");
  await box.getByLabel("New password").fill("password789");
  await form.getByRole("button", { name: "Change it" }).click();
  await p.getByText("Password changed").waitFor({ timeout: 15_000 });
  note(true, "a forgotten password is replaced with the recovery code, and then changed");

  const other = await open(await context());
  await other.evaluate(
    (s) => localStorage.setItem("cricpulse:session", s),
    await p.evaluate(() => localStorage.getItem("cricpulse:session")),
  );
  await other.reload();
  await other.getByRole("button", { name: /your account/ }).waitFor({ timeout: 8000 });
  // The other device hears of it at its next request. That is the reload, or an over that ends just before it.
  const told = other
    .getByText(/Your sign-in has ended/)
    .waitFor({ timeout: 25_000 })
    .then(
      () => true,
      () => false,
    );
  await myAccount(p, "Sign out on all other devices");
  await p.getByText("Every other device is signed out").waitFor({ timeout: 8000 });
  await other.reload();
  note(
    (await told) &&
      (await other.getByRole("button", { name: "Join" }).isVisible()) &&
      (await named("Test Five").isVisible()),
    "signing out everywhere else leads the other device back to joining, and not this one",
  );

  await myAccount(p, "Delete account");
  await accessible(p, "deleting an account");
  await box.getByLabel("Your password").fill("password789");
  await p.getByRole("button", { name: "Delete for good" }).click();
  await p.getByText(/everything in it is gone/).waitFor({ timeout: 8000 });
  await logIn("password789");
  await p.getByText("Email or password is wrong").waitFor({ timeout: 15_000 });
  note(true, "a deleted account is gone");

  await p.goto(`${U}/privacy`);
  await accessible(p, "the privacy page");
  note(
    (await p.getByRole("heading", { name: "What we keep and who sees it" }).isVisible()) && (await tooWide(p)) === null,
    "the privacy page says what is kept",
  );
  await p.evaluate(() => navigator.serviceWorker.ready.then(() => 0));
  await p.goto(U);
  note(
    await p.evaluate(async () => (await (await caches.match("/")).text()).includes("Skip to the match")),
    "and is never kept in place of the app",
  );
}

async function gettingAround() {
  const c = await context(),
    p = await open(c);
  await p.getByRole("navigation", { name: "Matches" }).getByRole("button").last().click();
  await board(p)
    .filter({ hasText: /England|New Zealand/ })
    .waitFor({ timeout: 8000 });
  await p.reload();
  await board(p)
    .filter({ hasText: /England|New Zealand/ })
    .waitFor({ timeout: 8000 });
  note(true, "switching match works and survives a reload");
  const live = () => /Live/.test(document.querySelector("header")?.textContent ?? "");
  await p.waitForFunction(live, null, { timeout: 15_000 });
  await p
    .getByRole("navigation", { name: "Matches" })
    .getByRole("button", { name: /IND v AUS|AUS v IND/ })
    .click();
  await board(p)
    .filter({ hasText: /India|Australia/ })
    .waitFor({ timeout: 8000 });
  await p.waitForFunction(live, null, { timeout: 15_000 });
  await p.waitForTimeout(1500);
  note(
    (await p.getByRole("status", { name: "While you were away" }).count()) === 0,
    "whoever comes back from the other match is not told that they were away",
  );
  const q = await c.newPage();
  await q.goto(`${U}/?match=nope`);
  await q.getByText("The match didn't load").waitFor({ timeout: 8000 });
  await q.getByRole("button", { name: /demo match/i }).click();
  await board(q).waitFor({ timeout: 8000 });
  note(
    (await q.goto(`${U}/nope`)).status() === 404 && (await q.getByText("There's no page here").isVisible()),
    "wrong links explain themselves and lead back",
  );

  // A deploy while the page is open: the next server serves another build.
  const r = await (await context()).newPage();
  let build = "yesterday",
    hangUp = () => {};
  await r.routeWebSocket(/\/ws\?/, (ws) => {
    const server = ws.connectToServer();
    hangUp = () => ws.close();
    server.onMessage((m) => ws.send(m.includes('"type":"hello"') ? JSON.stringify({ ...JSON.parse(m), build }) : m));
  });
  await r.goto(U);
  await board(r).waitFor({ timeout: 8000 });
  await r.waitForTimeout(800);
  const look = (state) =>
    r.evaluate((s) => {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => s });
      document.dispatchEvent(new Event("visibilitychange"));
    }, state);
  await r.evaluate(() => (window.same = true));
  build = "today";
  hangUp();
  await r.waitForTimeout(2500);
  const patient = await r.evaluate(() => window.same === true);
  await Promise.all([r.waitForEvent("load", { timeout: 8000 }), look("hidden")]);
  note(
    patient && !(await r.evaluate(() => window.same)),
    "after a deploy, an open page reloads itself once nobody is looking",
  );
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
  let six = false;
  for (let i = 0; i < 25 && !six; i++) {
    await p.waitForTimeout(200);
    const { balls } = await (await fetch(`${U}/api/matches/demo/balls?since=${before}`)).json();
    six = balls.some((b) => b.isSix);
  }
  note(six, "the admin can bowl a six");

  // At four times the speed, two overs are gone in eight seconds. Somebody else looks away for that long.
  const q = await open(await context());
  const look = (state) =>
    q.evaluate((s) => {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => s });
      document.dispatchEvent(new Event("visibilitychange"));
    }, state);
  // And a third fan loses the network for as long. Everything reaches them slowly, one message after the other, as from
  // the small live server: then the missed balls do not come in one go.
  const tunnel = await context(),
    r = await tunnel.newPage();
  let last = Promise.resolve();
  await r.routeWebSocket(/\/ws\?/, (ws) => {
    const server = ws.connectToServer();
    server.onMessage((m) => (last = last.then(() => new Promise((next) => setTimeout(() => next(ws.send(m)), 45)))));
  });
  await r.goto(U);
  await board(r).waitFor({ timeout: 8000 });

  await q.waitForTimeout(1500);
  await look("hidden");
  await tunnel.setOffline(true);
  await p.getByRole("button", { name: "4x" }).click();
  await q.waitForTimeout(10_000);
  await look("visible");
  await tunnel.setOffline(false);
  const alsoTold = r.getByRole("status", { name: "While you were away" });
  await alsoTold.waitFor({ timeout: 9000 });
  note(
    /You missed \d+ balls|A new match has begun/.test(await alsoTold.innerText()),
    "so does whoever had no network, also when the missed balls trickle in",
  );
  const card = q.getByRole("status", { name: "While you were away" });
  await card.waitFor({ timeout: 5000 });
  note(
    /You missed \d+ balls: \w+ runs?|A new match has begun/.test(await card.innerText()),
    "whoever comes back hears what happened in the meantime",
  );
  await p.getByRole("button", { name: "1x" }).click();
}

const started = Date.now();
const parts = {
    first: firstVisit,
    laptop,
    phone: onPhone,
    predictions,
    questions,
    proof,
    rooms,
    slow: slowNetwork,
    asleep: sleepingServer,
    offline,
    accounts,
    around: gettingAround,
    admin,
  },
  only = process.argv.slice(3);
await Promise.all(
  Object.entries(parts)
    .filter(([name]) => !only.length || only.includes(name))
    .map(([name, run]) => part(name, run)),
);
note(crashes.length === 0, `no script errors on any page ${[...new Set(crashes)]}`);
await browser.close();
console.log(
  `\n${failed.length ? `${failed.length} FAILED` : "ALL PASSED"} in ${Math.round((Date.now() - started) / 1000)} s`,
);
process.exit(failed.length ? 1 : 0);
