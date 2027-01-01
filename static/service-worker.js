/* Cue Master Snooker Academy - Service Worker for Push Notifications */

const CACHE_NAME = "cue-master-v1";
const CORE_URLS = [
  "/",
  "/static/css/style.css",
  "/static/js/icons.js",
  "/static/js/push.js",
  "/static/service-worker.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(CORE_URLS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  // Let all API and POST requests go directly to network (no cache)
  if (event.request.method !== "GET" || url.pathname.startsWith("/owner/") || url.pathname.startsWith("/api/") || url.pathname.startsWith("/booking")) {
    event.respondWith(fetch(event.request));
    return;
  }
  event.respondWith(
    caches.match(event.request).then((cached) => cached || fetch(event.request))
  );
});

self.addEventListener("push", (event) => {
  const options = {
    body: "You have a new notification from Cue Master Snooker Academy.",
    icon: "/static/images/logo.jpeg",
    badge: "/static/images/logo.jpeg",
    vibrate: [100, 50, 100],
    data: {},
    requireInteraction: false,
    actions: [
      { action: "open", title: "View Bookings" },
      { action: "close", title: "Dismiss" },
    ],
  };

  if (event.data) {
    try {
      const payload = event.data.json();
      options.body = payload.body || options.body;
      options.title = payload.title || "Cue Master Snooker Academy";
      options.data = payload;
      options.requireInteraction = payload.requireInteraction || false;
      if (payload.url) {
        options.data.url = payload.url;
      }
    } catch (e) {
      options.body = event.data.text() || options.body;
    }
  }

  event.waitUntil(
    self.registration.showNotification(options.title || "Cue Master Snooker Academy", options)
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();

  const data = event.notification.data || {};
  const url = data.url || "/owner/dashboard";

  if (event.action === "close") {
    return;
  }

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      // If a window/tab is already open, focus it and navigate.
      for (const client of clients) {
        if (client.url.includes(self.location.origin)) {
          client.focus();
          client.postMessage({ type: "NAVIGATE", url });
          return;
        }
      }
      // Otherwise open a new window.
      return self.clients.openWindow(url);
    })
  );
});
