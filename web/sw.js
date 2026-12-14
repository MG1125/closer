// Service worker: lets the app open with no connection (same pattern as Home Budget).
// App files are network first, so a new deploy or a new data.js shows up as soon as
// you're online; the cached copy is the fallback offline.
const CACHE = "closer-shell-v4";
const SHELL = [
  "./", "index.html", "styles.css", "app.js", "odds.js", "data.js", "markets.js", "props.js", "manifest.webmanifest",
  "icons/apple-touch-icon-180.png", "icons/icon-192.png", "icons/icon-512.png", "icons/icon-maskable-512.png",
];
const NETWORK_WAIT_MS = 4000;

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) if (key !== CACHE) await caches.delete(key);
    await self.clients.claim();
  })());
});

async function networkFirst(request) {
  const fromCache = async () => (await caches.match(request, { ignoreSearch: true }))
    || (request.mode === "navigate" ? caches.match("index.html") : undefined);
  try {
    const res = await Promise.race([
      fetch(request),
      new Promise((_, reject) => setTimeout(() => reject(new Error("slow")), NETWORK_WAIT_MS)),
    ]);
    if (res.ok) (await caches.open(CACHE)).put(request, res.clone());
    return res;
  } catch (err) {
    const cached = await fromCache();
    if (cached) return cached;
    throw err;
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  if (new URL(request.url).origin === self.location.origin) event.respondWith(networkFirst(request));
});
