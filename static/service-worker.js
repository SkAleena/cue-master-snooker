/* Cue Master Snooker Academy - Service Worker for Push Notifications */

self.addEventListener("install", (event) => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

// Do NOT intercept fetch at all - let all requests go directly to network
// This prevents any interference with API calls like /owner/push/subscribe

self.addEventListener("push", (event) => {
  const options = {
    body: "You have a new notification from Cue Master Snooker Academy.",
    icon: "/static/images/logo.jpeg",
    badge: "/static/images/logo.jpeg",
    vibrate: [100, 50, 100],
    requireInteraction: false,
    data: {},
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
      for (const client of clients) {
        if (client.url.includes(self.location.origin)) {
          client.focus();
          client.postMessage({ type: "NAVIGATE", url });
          return;
        }
      }
      return self.clients.openWindow(url);
    })
  );
});
