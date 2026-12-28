// Keeps the page and the last notices on the device, so that Tracings opens without internet.
// The network always comes first: a kept copy is used only when there is no answer in time.
const KEPT = 'tracings-1';
const SHELL = ['./', 'lib/leaflet.css', 'lib/leaflet.js', 'data/coast.json', 'manifest.webmanifest', 'icons/icon-180.png', 'icons/icon-192.png'];
const NOTICES = 'data/tp_notices.json';
const url = (path) => new URL(path, self.registration.scope).href;
const WAIT_MS = { shell: 5000, notices: 20000 }; // ship connections are slow

// A login page of a network can answer in place of the notices.
const usable = (res, name) => res.ok && !res.redirected && (!name.endsWith('.json') || (res.headers.get('content-type') || '').includes('json'));

self.addEventListener('install', (e) => {
  self.skipWaiting();
  e.waitUntil(caches.open(KEPT).then((c) => c.addAll([...SHELL, NOTICES].map((p) => new Request(url(p), { cache: 'no-cache' })))));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((all) => Promise.all(all.filter((k) => k.startsWith('tracings-') && k !== KEPT).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

self.addEventListener('fetch', (e) => {
  const asked = new URL(e.request.url);
  asked.search = ''; // the page asks for the notices with ?v=time
  asked.hash = '';
  if (asked.href === url('index.html')) asked.href = url('./');
  if (e.request.method !== 'GET' || ![...SHELL, NOTICES].some((p) => url(p) === asked.href)) return;
  e.respondWith(answer(e, asked.href));
});

async function answer(e, name) {
  const cache = await caches.open(KEPT);
  // no-cache: the server says "not changed" instead of sending the 10 MB again.
  const online = fetch(name, { cache: 'no-cache' }).then(async (res) => {
    if (!usable(res, name)) throw new Error('not usable');
    await cache.put(name, res.clone());
    return res;
  });
  e.waitUntil(online.catch(() => {})); // a late answer is kept for the next time
  const kept = await cache.match(name);
  if (!kept) return online;
  const late = new Promise((resolve) => setTimeout(resolve, name === url(NOTICES) ? WAIT_MS.notices : WAIT_MS.shell, kept));
  return Promise.race([online.catch(() => kept), late]);
}
