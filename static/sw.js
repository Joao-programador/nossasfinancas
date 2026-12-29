"use strict";

var CACHE_PREFIX = "nosso-caderninho-static-";
var CACHE_NAME = CACHE_PREFIX + "v1";

var OFFLINE_HTML =
  '<!DOCTYPE html>' +
  '<html lang="pt-BR">' +
  '<head>' +
  '<meta charset="utf-8">' +
  '<meta name="viewport" content="width=device-width,initial-scale=1">' +
  '<title>Nosso Caderninho Offline</title>' +
  '<style>' +
  'body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:1.25rem;background:#faf0ec;color:#2a191c;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;line-height:1.5;}' +
  '.card{max-width:420px;width:100%;background:#fffcfb;border:1px solid #e3c8c5;border-radius:16px;padding:1.5rem 1.4rem;text-align:center;box-shadow:0 12px 32px -12px rgba(42,25,28,.16);}' +
  'h1{margin:.6rem 0 .45rem;font-size:1.35rem;color:#2a191c;}' +
  'p{margin:0 0 1rem;color:#63464b;font-size:.95rem;}' +
  'code{display:block;padding:.55rem .75rem;border-radius:8px;background:#fbeaf0;border:1px solid #e5b5c6;color:#9e2650;font-size:.86rem;font-weight:600;word-break:break-word;}' +
  'button{margin-top:1rem;min-height:44px;padding:.55rem 1.1rem;border-radius:8px;border:0;background:#b5305e;color:#fffcfb;font-size:.92rem;font-weight:600;cursor:pointer;}' +
  'button:hover{background:#97234b;}' +
  '</style>' +
  '</head>' +
  '<body>' +
  '<main class="card">' +
  '<svg width="48" height="48" viewBox="0 0 64 64" aria-hidden="true">' +
  '<path d="M32 14C27 23 23 31 20.5 39M32 14C37 23 41 31 43.5 40" fill="none" stroke="#1b664a" stroke-width="4.5" stroke-linecap="round"/>' +
  '<path d="M32 14.5C36 7 43 5 49 7.2C45.5 13.8 39 16.5 32 14.5Z" fill="#2b8a65"/>' +
  '<circle cx="20.5" cy="43.5" r="11.5" fill="#ae2335"/>' +
  '<circle cx="43.5" cy="45" r="11.5" fill="#b5305e"/>' +
  '</svg>' +
  '<h1>Caderninho fora do ar</h1>' +
  '<p>Servidor local parado. Rode uvicorn app:app --port 8000 e tente novamente.</p>' +
  '<code>uvicorn app:app --port 8000</code>' +
  '<button type="button" onclick="location.reload()">Tentar novamente</button>' +
  '</main>' +
  '</body>' +
  '</html>';

function isStaticAsset(request, url) {
  if (request.method !== "GET") return false;
  if (url.origin !== self.location.origin) return false;
  if (!url.pathname.startsWith("/static/")) return false;
  if (url.pathname === "/static/sw.js") return false;
  return true;
}

self.addEventListener("install", function () {
  self.skipWaiting();
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches
      .keys()
      .then(function (keys) {
        return Promise.all(
          keys
            .filter(function (key) {
              return key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME;
            })
            .map(function (key) {
              return caches.delete(key);
            })
        );
      })
      .then(function () {
        return self.clients.claim();
      })
  );
});

self.addEventListener("fetch", function (event) {
  var request = event.request;
  var url = new URL(request.url);

  if (isStaticAsset(request, url)) {
    event.respondWith(
      caches.open(CACHE_NAME).then(function (cache) {
        return cache.match(request).then(function (cached) {
          if (cached) return cached;
          return fetch(request).then(function (response) {
            if (response && response.ok && response.type === "basic") {
              cache.put(request, response.clone());
            }
            return response;
          });
        });
      })
    );
    return;
  }

  // Network-Only absoluto para HTML, APIs, rotas pessoais/financeiras e mutacoes.
  event.respondWith(
    fetch(request).catch(function () {
      if (request.mode === "navigate") {
        return new Response(OFFLINE_HTML, {
          status: 503,
          statusText: "Service Unavailable",
          headers: {
            "Content-Type": "text/html; charset=utf-8",
            "Cache-Control": "no-store"
          }
        });
      }
      return new Response("Servidor local indisponivel.", {
        status: 503,
        statusText: "Service Unavailable",
        headers: {
          "Content-Type": "text/plain; charset=utf-8",
          "Cache-Control": "no-store"
        }
      });
    })
  );
});
