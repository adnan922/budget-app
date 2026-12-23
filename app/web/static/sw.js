// Service worker: caches ONLY the static shell — NEVER financial data or authenticated HTML.
const CACHE_NAME = "budget-static-v1";
const STATIC_SHELL = [
  "/manifest.webmanifest",
  "/static/styles.css",
  "/static/app.js",
  "/static/waking.html",
  "/static/wake.js",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_SHELL))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Serve cached static assets (cache-first, fallback to network)
  if (url.pathname.startsWith("/static/") || url.pathname === "/manifest.webmanifest") {
    event.respondWith(
      caches.match(req).then((cached) => cached || fetch(req))
    );
    return;
  }

  // Never cache navigations or API responses; show waking.html on cold-start / network failure
  if (req.mode === "navigate") {
    event.respondWith(
      (async () => {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 8000);
        try {
          const resp = await fetch(req, { signal: controller.signal });
          clearTimeout(timer);
          if (resp.status === 502 || resp.status === 503 || resp.status === 504) {
            return (await caches.match("/static/waking.html")) || resp;
          }
          return resp;
        } catch (_err) {
          clearTimeout(timer);
          return (await caches.match("/static/waking.html")) || Response.error();
        }
      })()
    );
  }
});
