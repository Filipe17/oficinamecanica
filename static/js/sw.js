/* Service worker do app instalável (PWA).
   - Os dados (/api/...) vêm sempre do servidor: nada é guardado.
   - CSS, JS e imagens: busca no servidor primeiro e guarda uma cópia,
     usada só se a internet cair.
   - Sem internet, as páginas mostram um aviso simples. */
const CACHE = "devsystem-v1";

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((chaves) => Promise.all(chaves.filter((c) => c !== CACHE).map((c) => caches.delete(c))))
      .then(() => self.clients.claim())
  );
});

const OFFLINE = `<!DOCTYPE html><html lang="pt-BR"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0"><title>Sem conexão</title>
<style>body{font-family:system-ui,sans-serif;display:flex;align-items:center;justify-content:center;
min-height:100vh;margin:0;background:#f5f7fb;color:#1e293b;text-align:center;padding:24px}
button{margin-top:16px;background:#1e40af;color:#fff;border:0;border-radius:8px;padding:10px 20px;font:inherit;cursor:pointer}</style>
</head><body><div><h2>Sem conexão com o servidor</h2>
<p>Verifique a internet e tente de novo.</p>
<button onclick="location.reload()">Tentar novamente</button></div></body></html>`;

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;

  if (req.mode === "navigate") {
    e.respondWith(fetch(req).catch(() =>
      new Response(OFFLINE, { headers: { "Content-Type": "text/html; charset=utf-8" } })));
    return;
  }

  if (url.pathname.startsWith("/static/")) {
    e.respondWith(
      fetch(req)
        .then((resp) => {
          if (resp.ok) {
            const copia = resp.clone();
            caches.open(CACHE).then((c) => c.put(req, copia));
          }
          return resp;
        })
        .catch(() => caches.match(req))
    );
  }
});
