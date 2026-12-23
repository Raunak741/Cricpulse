// Opens the app with no network. The scorecard itself is kept in localStorage by the page.
const CACHE = "cricpulse-v1";
const SHELL = ["/", "/manifest.json", "/icon.svg", "/icon-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE);
      await cache.addAll(SHELL);
      // Also keep every script, style and font the page needs, so the first visit is enough.
      const html = await (await cache.match("/")).text();
      const assets = [...new Set(html.match(/\/_next\/static\/[^"'\\\s)]+/g) || [])];
      await Promise.allSettled(assets.map((a) => cache.add(a)));
      await self.skipWaiting();
    })(),
  );
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    (async () => {
      for (const key of await caches.keys()) if (key !== CACHE) await caches.delete(key);
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (
    e.request.method !== "GET" ||
    url.origin !== location.origin ||
    url.pathname.startsWith("/api") ||
    url.pathname === "/ws"
  )
    return;
  const store = async (res, key) => {
    if (res.ok) {
      const copy = res.clone();
      (await caches.open(CACHE)).put(key, copy);
    }
    return res;
  };
  if (url.pathname.startsWith("/_next/static")) {
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request).then((r) => store(r, e.request))));
  } else {
    const page = e.request.mode === "navigate",
      key = page && url.pathname === "/" ? "/" : e.request; // "/?match=..." is the same page
    e.respondWith(
      fetch(e.request)
        .then(async (r) => {
          // While a sleeping server starts, its host answers with a page of its own. The app we have kept is of more use, and must not be replaced by it.
          if (page && r.headers.get("x-app") !== "cricpulse")
            return (await caches.match(key)) || (await caches.match("/")) || r;
          return store(r, key);
        })
        .catch(async () => (await caches.match(key)) || (page && (await caches.match("/"))) || Response.error()),
    );
  }
});

self.addEventListener("push", (e) => {
  const d = e.data ? e.data.json() : {};
  e.waitUntil(
    self.registration.showNotification(d.title || "Wicket!", {
      body: d.body,
      tag: d.tag,
      renotify: true,
      icon: "/icon-192.png",
      badge: "/icon-192.png",
      data: { url: d.url || "/" },
    }),
  );
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil(
    (async () => {
      const open = (await self.clients.matchAll({ type: "window" }))[0];
      return open ? open.focus() : self.clients.openWindow(e.notification.data.url);
    })(),
  );
});
