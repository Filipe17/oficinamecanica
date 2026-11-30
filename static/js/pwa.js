/* ---------------------- App instalável (PWA) ----------------------
   Usado pelo sistema (via app.js) e pelo Caixa (caixa.html).
   - Liga o manifesto certo: o Caixa é um app separado (/caixa), com
     nome e ícone próprios; o resto do sistema usa o manifesto principal.
   - Registra o service worker e mostra o botão "Instalar app" quando o
     navegador permite instalar.
   - O botão fica na barra do topo (#btn-instalar-app, criado pela tela);
     nas telas de login ele aparece flutuando no canto. */
(function () {
  if (window.AppInstalavel) return;
  const caixa = location.pathname === "/caixa" || location.pathname.startsWith("/caixa/");

  const AppInstalavel = {
    _aviso: null,

    instalado() {
      return window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
    },

    _ios() { return /iphone|ipad|ipod/i.test(navigator.userAgent); },

    atualizar() {
      if (!document.body) return;
      const mostrar = !this.instalado() && !!(this._aviso || this._ios());
      let btn = document.getElementById("btn-instalar-app");
      if (!btn && mostrar && document.body.classList.contains("login-body")) {
        btn = document.createElement("button");
        btn.id = "btn-instalar-app";
        btn.type = "button";
        btn.className = "btn btn--primary btn-instalar-app btn-instalar-app--flutuante";
        btn.innerHTML = '<i class="fa-solid fa-download"></i> Instalar app';
        btn.onclick = () => AppInstalavel.instalar();
        document.body.appendChild(btn);
      }
      if (btn) btn.style.display = mostrar ? "" : "none";
    },

    async instalar() {
      if (this._aviso) {
        const aviso = this._aviso;
        this._aviso = null;
        aviso.prompt();
        try { await aviso.userChoice; } catch (_) {}
        this.atualizar();
        return;
      }
      const msg = this._ios()
        ? 'No iPhone/iPad: toque em <b>Compartilhar</b> e escolha <b>"Adicionar à Tela de Início"</b>.'
        : 'Abra o menu do navegador (<b>⋮</b> ou <b>⋯</b>) e escolha <b>"Instalar app"</b>.';
      if (window.Modal) Modal.abrir("Instalar o sistema", `<p>${msg}</p>`,
        `<button class="btn btn--primary" onclick="Modal.fechar()">Entendi</button>`);
      else alert(msg.replace(/<[^>]+>/g, ""));
    },

    iniciar() {
      const head = document.head;
      const tag = (nome, attrs) => {
        const el = document.createElement(nome);
        Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
        head.appendChild(el);
      };
      const icone = caixa ? "app-icon-caixa" : "app-icon";
      if (!head.querySelector('link[rel="manifest"]'))
        tag("link", { rel: "manifest", href: caixa ? "/caixa.webmanifest" : "/manifest.webmanifest" });
      if (!head.querySelector('meta[name="theme-color"]'))
        tag("meta", { name: "theme-color", content: caixa ? "#047857" : "#1e40af" });
      if (!head.querySelector('link[rel="icon"]'))
        tag("link", { rel: "icon", type: "image/png", href: `/static/img/${icone}-192.png` });
      tag("link", { rel: "apple-touch-icon", href: `/static/img/${icone}-180.png` });
      tag("meta", { name: "apple-mobile-web-app-capable", content: "yes" });
      tag("meta", { name: "apple-mobile-web-app-title", content: caixa ? "Caixa" : "DevSystem" });

      if ("serviceWorker" in navigator) {
        const registrar = () => navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
        if (document.readyState === "complete") registrar();
        else window.addEventListener("load", registrar);
      }
      window.addEventListener("beforeinstallprompt", (e) => {
        e.preventDefault();
        this._aviso = e;
        this.atualizar();
      });
      window.addEventListener("appinstalled", () => {
        this._aviso = null;
        this.atualizar();
        if (typeof toast === "function") toast("Sistema instalado! Abra pelo ícone na área de trabalho.");
      });

      // As telas trocam o conteúdo inteiro da página (login -> sistema/caixa):
      // a cada troca, decide de novo onde o botão aparece.
      const observar = () => {
        new MutationObserver(() => this.atualizar()).observe(document.body, { childList: true });
        this.atualizar();
      };
      if (document.body) observar();
      else document.addEventListener("DOMContentLoaded", observar);
    },
  };

  window.AppInstalavel = AppInstalavel;
  AppInstalavel.iniciar();
})();
