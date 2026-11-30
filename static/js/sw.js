/* Service worker do app instalável (PWA).
   - Os dados (/api/...) vêm sempre do servidor: nada é guardado.
   - CSS, JS e imagens: busca no servidor primeiro e guarda uma cópia,
     usada só se a internet cair.
   - Sem internet, as páginas mostram um aviso simples. */
const CACHE = "devsystem-v2";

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

/* ---------- Notificações push ---------- */
self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (_) { d = { corpo: e.data && e.data.text() }; }
  const titulo = d.titulo || "DevSystem";
  e.waitUntil(self.registration.showNotification(titulo, {
    body: d.corpo || "",
    icon: "/static/img/app-icon-192.png",
    badge: "/static/img/app-icon-192.png",
    tag: d.tag || undefined,
    renotify: !!d.tag,
    data: { url: d.url || "/sistema/" },
  }));
});

// Clique na notificação: foca uma janela do sistema já aberta ou abre uma nova
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const alvo = new URL((e.notification.data && e.notification.data.url) || "/sistema/", self.location.origin).href;
  e.waitUntil((async () => {
    const janelas = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const j of janelas) {
      if (new URL(j.url).pathname.startsWith("/sistema/") && "focus" in j) {
        await j.focus();
        if ("navigate" in j) return j.navigate(alvo);
        return;
      }
    }
    return self.clients.openWindow(alvo);
  })());
});
