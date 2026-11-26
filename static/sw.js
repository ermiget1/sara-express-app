const CACHE_NAME = 'settlement-app-cache-v20261113-offline';
const PRECACHE_URLS = [
  '/static/offline_app.html',
  '/static/style.css?v=tranware_fit_2026',
  '/static/offline_storage.js',
  '/static/logo.png',
  '/static/icon-192.png',
  '/static/icon-512.png',
  '/static/manifest.json'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return Promise.allSettled(
        PRECACHE_URLS.map((url) => cache.add(url).catch(() => null))
      );
    })
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k))
      );
    })
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;

  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;

  // Network-first with dynamic caching for non-API GET requests
  event.respondWith(
    fetch(event.request).then((response) => {
      if (response && response.ok && !url.pathname.startsWith('/api/')) {
        const copy = response.clone();
        caches.open(CACHE_NAME).then((cache) => {
          cache.put(event.request, copy).catch(() => {});
        });
      }
      return response;
    }).catch(async () => {
      const cached = await caches.match(event.request, { ignoreSearch: true });
      if (cached) return cached;

      // Offline fallback for page navigations (e.g. opening PWA from iPhone Home Screen in Airplane Mode)
      const acceptHeader = event.request.headers.get('accept') || '';
      if (event.request.mode === 'navigate' || acceptHeader.includes('text/html')) {
        const offlineShell = await caches.match('/static/offline_app.html', { ignoreSearch: true });
        if (offlineShell) return offlineShell;
      }

      return new Response('Offline - resource not cached', {
        status: 503,
        statusText: 'Offline',
        headers: { 'Content-Type': 'text/plain' }
      });
    })
  );
});
