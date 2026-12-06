/* sw.js — Service Worker de Therap-IA Glow (modo offline)
 * Debe servirse desde la raíz ("/sw.js") para controlar toda la app. Ver server/security_snippets.py.
 * - Navegación: red primero y copia en caché como respaldo (la app abre sin internet tras la primera visita).
 * - Archivos propios y CDN (Font Awesome, Leaflet, Firebase JS): stale-while-revalidate.
 * - NUNCA cachea: API del backend, Firestore/Firebase Auth, Twilio, Jitsi, ElevenLabs, OpenAI ni teselas del mapa.
 */
const V = 'tia-glow-v1';
const NEVER = /(127\.0\.0\.1|localhost):8000|firestore\.googleapis|identitytoolkit|securetoken|firebaseinstallations|twilio|jit\.si|elevenlabs|openai|tile\.openstreetmap|googleapis\.com\/(identitytoolkit|v1)/;
const CDN = /(cdnjs\.cloudflare\.com|gstatic\.com\/firebasejs|fonts\.googleapis|fonts\.gstatic|unpkg\.com|cdn\.jsdelivr)/;

self.addEventListener('install', e => { self.skipWaiting(); });
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== V) await caches.delete(k);
  await self.clients.claim();
})()));

self.addEventListener('message', e => {
  if (!e.data || e.data.type !== 'PRECACHE') return;
  e.waitUntil((async () => {
    const c = await caches.open(V);
    await Promise.all((e.data.urls || []).map(u => c.add(new Request(u, { cache: 'reload' })).catch(() => { })));
  })());
});

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET' || NEVER.test(req.url)) return;
  const url = new URL(req.url);
  if (req.mode === 'navigate') {
    e.respondWith((async () => {
      const c = await caches.open(V);
      try { const r = await fetch(req); if (r.ok) c.put(req, r.clone()); return r; }
      catch (_) { return (await c.match(req, { ignoreSearch: true })) || (await c.match(url.pathname)) || (await c.match('/')) || new Response('Sin conexión', { status: 503 }); }
    })());
    return;
  }
  if (url.origin === location.origin || CDN.test(req.url)) {
    e.respondWith((async () => {
      const c = await caches.open(V), hit = await c.match(req);
      const net = fetch(req).then(r => { if (r && (r.ok || r.type === 'opaque')) c.put(req, r.clone()); return r; }).catch(() => null);
      return hit || (await net) || new Response('', { status: 504 });
    })());
  }
});
