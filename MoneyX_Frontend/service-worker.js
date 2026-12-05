"use strict";

const CACHE_NAME = "moneyx-shell-v1";
const APP_SHELL = [
  "index.html",
  "dashboard.html",
  "groups.html",
  "group-details.html",
  "expenses.html",
  "savings.html",
  "reports.html",
  "settings.html",
  "login.html",
  "register.html",
  "forgot-password.html",
  "reset-password.html",
  "verify-email.html",
  "css/style.css",
  "js/config.js",
  "js/api.js",
  "js/app.js",
  "manifest.json",
  "assets/moneyx-logo.svg",
  "assets/icon-192.png",
  "assets/icon-512.png",
  "assets/icon-maskable-512.png",
  "assets/apple-touch-icon.png",
];

function isPrivateApiRequest(url) {
  return /\/(api|auth|groups|expenses|savings|budgets|invitations)(\/|$)/.test(
    url.pathname,
  );
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE_NAME);
      const files = APP_SHELL.map((file) => new URL(file, self.registration.scope).href);
      await cache.addAll(files);
      await self.skipWaiting();
    })(),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const cacheNames = await caches.keys();
      await Promise.all(
        cacheNames
          .filter((name) => name.startsWith("moneyx-shell-") && name !== CACHE_NAME)
          .map((name) => caches.delete(name)),
      );
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);

  if (
    request.method !== "GET" ||
    url.origin !== self.location.origin ||
    isPrivateApiRequest(url)
  ) {
    return;
  }

  if (request.mode === "navigate") {
    event.respondWith(
      fetch(request).catch(async () => {
        const pageUrl = new URL(request.url);
        pageUrl.search = "";
        const cache = await caches.open(CACHE_NAME);
        return (
          (await cache.match(pageUrl.href)) ||
          (await cache.match(new URL("index.html", self.registration.scope).href)) ||
          new Response("MoneyX is unavailable offline. Reconnect to continue.", {
            status: 503,
            headers: { "Content-Type": "text/plain; charset=utf-8" },
          })
        );
      }),
    );
    return;
  }

  event.respondWith(
    caches.open(CACHE_NAME).then(async (cache) => {
      const cached = await cache.match(request, { ignoreSearch: true });
      return cached || fetch(request);
    }),
  );
});
