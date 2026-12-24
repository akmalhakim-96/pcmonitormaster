// Service worker ringkas: membolehkan "Add to Home Screen" dan notifikasi.
const CACHE = "pcmm-v4";
const SHELL = ["/", "/static/style.css", "/static/app.js", "/static/logo-tinta.svg", "/static/manifest.json"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  // API & WebSocket sentiasa terus ke server; fail dashboard: rangkaian dulu, cache jika offline.
  if (e.request.method !== "GET" || url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws/")) return;
  e.respondWith(fetch(e.request).then((res) => {
    const copy = res.clone();
    if (res.ok && SHELL.includes(url.pathname)) caches.open(CACHE).then((c) => c.put(url.pathname, copy));
    return res;
  }).catch(() => caches.match(url.pathname)));
});
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: "window" }).then((list) =>
    list.length ? list[0].focus() : self.clients.openWindow("/")));
});
