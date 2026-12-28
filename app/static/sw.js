self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  if (event.request.method !== "GET") return;
  const type = event.request.headers.get("content-type") || "";
  if (type.includes("multipart/form-data")) return;
  event.respondWith(fetch(event.request));
});
