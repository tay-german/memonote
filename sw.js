/* Offline: l'app deve funzionare anche senza rete, perché si studia ovunque.
   Alzare VERSIONE a ogni modifica dei file elencati, altrimenti resta la copia
   vecchia in cache. */

const VERSIONE = "memonote-1";
const FILE = ["./", "./index.html", "./app.js", "./learning-modes.js", "./manifest.json", "./icona.svg"];

self.addEventListener("install", (evento) => {
  evento.waitUntil(caches.open(VERSIONE).then((cache) => cache.addAll(FILE)));
  self.skipWaiting();
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches.keys().then((chiavi) =>
      Promise.all(chiavi.filter((c) => c !== VERSIONE).map((c) => caches.delete(c))))
  );
  self.clients.claim();
});

self.addEventListener("fetch", (evento) => {
  if (evento.request.method !== "GET") return;
  evento.respondWith(
    // Prima la rete, così un aggiornamento arriva subito; la cache è la rete assente.
    fetch(evento.request)
      .then((risposta) => {
        const copia = risposta.clone();
        caches.open(VERSIONE).then((cache) => cache.put(evento.request, copia)).catch(() => {});
        return risposta;
      })
      .catch(() => caches.match(evento.request).then((c) => c || caches.match("./index.html")))
  );
});
