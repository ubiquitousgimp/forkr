// Forkr service worker: precache the app shell, network-first for API, cache-first for images.
const VERSION = 'forkr-__V__';
const SHELL = [
  '/', '/index.html?v=__V__', '/styles.css?v=__V__', '/manifest.webmanifest?v=__V__',
  '/js/app.js?v=__V__', '/js/api.js?v=__V__', '/js/util.js?v=__V__', '/js/library.js?v=__V__', '/js/recipe.js?v=__V__', '/js/cook.js?v=__V__',
  '/js/deck.js?v=__V__', '/js/plan.js?v=__V__', '/js/grocery.js?v=__V__', '/js/add.js?v=__V__', '/js/settings.js?v=__V__', '/js/pull.js?v=__V__', '/js/paste.js?v=__V__', '/js/boot.js?v=__V__',
  '/vendor/htm-preact-standalone.module.js?v=__V__',
  '/icons/icon-192.png?v=__V__', '/icons/icon-512.png?v=__V__',
];
// Only the server's own answer for the address asked is ever saved. A response that was redirected is the
// sign-in page standing in for something else (the session ended), and must never be kept under that name.
const keepable = (r) => r.ok && r.type === 'basic' && !r.redirected;
// Signed out: a 401, or the page being sent to the sign-in page (a page load that is being redirected
// arrives here as an 'opaqueredirect'; the app's own page never redirects while signed in).
const signedOut = (r) => r.status === 401 || r.type === 'opaqueredirect' || (r.redirected && new URL(r.url).pathname === '/login');
// What was saved for offline use belongs to whoever was signed in: recipes, plan, lists and photos.
const forgetPrivate = () => Promise.all(['forkr-api', 'forkr-img'].map((k) => caches.delete(k))).catch(() => {});
self.addEventListener('install', (e) => {
  // Not addAll(): it would follow a redirect and save the sign-in page as the app's own files.
  e.waitUntil(caches.open(VERSION).then((c) => Promise.all(SHELL.map((u) => fetch(u, { credentials: 'same-origin' }).then((r) => {
    if (!keepable(r)) throw new Error('not installable while signed out: ' + u);
    return c.put(u, r);
  })))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  // Keep this shell version plus the unversioned image/API caches; everything else (old shells) goes.
  const KEEP = new Set([VERSION, 'forkr-img', 'forkr-api']);
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => !KEEP.has(k)).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname === '/login') return;
  if (url.pathname.startsWith('/api/')) {
    // network first; fall back to the last cached copy (grocery list, plan) when offline
    if (url.pathname.startsWith('/api/events') || url.pathname.startsWith('/api/export/') || url.pathname.startsWith('/api/upstream/thumb/') || url.pathname.endsWith('/pdf') || url.pathname.endsWith('/export')) return;
    e.respondWith(fetch(e.request).then((r) => {
      if (signedOut(r)) return forgetPrivate().then(() => r);
      if (keepable(r)) { const copy = r.clone(); e.waitUntil(caches.open('forkr-api').then((c) => c.put(e.request, copy))); }
      return r;
    }).catch(() => caches.match(e.request)));
    return;
  }
  if (url.pathname.startsWith('/images/')) {
    // Image URLs carry ?v= and are served immutable, so the browser's own HTTP cache is the fast path.
    // The worker cache is only the offline fallback and is written behind the response — never awaited:
    // Safari's Cache Storage writes are slow and serialised, and awaiting them made every photo take
    // ~250 ms (a Library page of 40 thumbnails ≈ 10 s) after the URL change emptied the cache.
    e.respondWith(fetch(e.request).then((r) => {
      if (signedOut(r)) return forgetPrivate().then(() => r);
      if (keepable(r)) { const copy = r.clone(); caches.open('forkr-img').then((c) => c.put(e.request, copy)).catch(() => {}); }
      return r;
    }).catch(() => caches.match(e.request).then((hit) => hit || Response.error())));
    return;
  }
  // App shell: network-first so an online load always runs the current code; the precached copy is
  // only the offline fallback. (Cache-first here served stale JS after deploys until a hard reload.)
  e.respondWith(fetch(e.request).then((r) => {
    if (signedOut(r)) return forgetPrivate().then(() => r);
    if (keepable(r)) { const copy = r.clone(); caches.open(VERSION).then((c) => c.put(e.request, copy)).catch(() => {}); }
    return r;
  }).catch(() => caches.match(e.request, { ignoreSearch: true })));
});
