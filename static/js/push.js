/* =======================================================================
   push.js — Notificações push neste aparelho (PC ou celular).
   Coloca um sino na barra do topo: abre uma janela para ativar/desativar
   as notificações e mandar um teste. Carregado pelo app.js.
   ======================================================================= */
(function () {
  if (window.Push) return;
  const suportado = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent);
  const instalado = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

  function b64ParaBytes(b64) {
    const pad = "=".repeat((4 - (b64.length % 4)) % 4);
    const bin = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(bin, (c) => c.charCodeAt(0));
  }

  async function registro() {
    const reg = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
    return navigator.serviceWorker.ready.then(() => reg);
  }

  async function inscricaoAtual() {
    if (!suportado) return null;
    const reg = await navigator.serviceWorker.getRegistration("/");
    return reg ? reg.pushManager.getSubscription() : null;
  }

  const Push = {
    async ativo() {
      if (!suportado || Notification.permission !== "granted") return false;
      const sub = await inscricaoAtual();
      if (!sub) return false;
      try { return (await API.post("/api/push/status", { endpoint: sub.endpoint })).ativo; }
      catch (_) { return false; }
    },

    async ativar() {
      if (!suportado) throw new Error("Este navegador não aceita notificações.");
      const perm = await Notification.requestPermission();
      if (perm !== "granted") throw new Error("Você bloqueou as notificações. Libere no cadeado ao lado do endereço.");
      const { chave } = await API.get("/api/push/chave");
      const reg = await registro();
      let sub = await reg.pushManager.getSubscription();
      if (!sub) {
        sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ParaBytes(chave) });
      }
      await API.post("/api/push/inscrever", sub.toJSON());
    },

    async desativar() {
      const sub = await inscricaoAtual();
      if (!sub) return;
      try { await API.post("/api/push/cancelar", { endpoint: sub.endpoint }); } catch (_) {}
      await sub.unsubscribe();
    },

    async atualizarSino() {
      const btn = document.getElementById("btn-push");
      if (!btn) return;
      const on = await this.ativo();
      btn.innerHTML = `<i class="fa-solid ${on ? "fa-bell" : "fa-bell-slash"}"></i>`;
      btn.title = on ? "Notificações ativas neste aparelho" : "Ativar notificações neste aparelho";
      btn.classList.toggle("btn-push--off", !on);
    },

    async abrir() {
      const on = await this.ativo();
      let aviso = "";
      if (!suportado) {
        aviso = ios && !instalado
          ? `No iPhone/iPad as notificações só funcionam com o sistema <b>instalado</b>: toque em <b>Compartilhar → Adicionar à Tela de Início</b> e abra pelo ícone.`
          : "Este navegador não aceita notificações. Use o Chrome, o Edge ou o app instalado.";
      } else if (Notification.permission === "denied") {
        aviso = "As notificações estão <b>bloqueadas</b> neste navegador. Clique no cadeado ao lado do endereço, libere <b>Notificações</b> e tente de novo.";
      }
      Modal.abrir(`<i class="fa-solid fa-bell"></i> Notificações`, `
        <p>Receba avisos neste aparelho mesmo com o sistema fechado:</p>
        <ul class="push-lista">
          <li><i class="fa-solid fa-screwdriver-wrench"></i> Nova OS atribuída a você (mecânico)</li>
          <li><i class="fa-solid fa-circle-check"></i> Orçamento aprovado pelo cliente</li>
          <li><i class="fa-solid fa-stethoscope"></i> Diagnóstico registrado pelo mecânico</li>
          <li><i class="fa-solid fa-flag-checkered"></i> Orçamento finalizado — fechar a OS</li>
          <li><i class="fa-solid fa-headset"></i> Resposta da DevSystem numa OS de suporte</li>
          <li><i class="fa-solid fa-calendar-check"></i> Agendamento novo, remarcado, confirmado ou cancelado (mecânico)</li>
          <li><i class="fa-solid fa-clock"></i> Lembrete 1 hora antes de cada agendamento</li>
        </ul>
        <div class="push-status ${on ? "push-status--on" : ""}">
          <i class="fa-solid ${on ? "fa-bell" : "fa-bell-slash"}"></i>
          ${on ? "Ativadas neste aparelho." : "Desativadas neste aparelho."}
        </div>
        ${aviso ? `<div class="push-aviso">${aviso}</div>` : ""}`,
        `<button class="btn btn--ghost" onclick="Modal.fechar()">Fechar</button>
         ${on ? `<button class="btn btn--ghost" onclick="Push._acao('teste')"><i class="fa-solid fa-paper-plane"></i> Enviar teste</button>
                 <button class="btn btn--danger" onclick="Push._acao('desativar')"><i class="fa-solid fa-bell-slash"></i> Desativar</button>`
              : (suportado && Notification.permission !== "denied"
                  ? `<button class="btn btn--primary" onclick="Push._acao('ativar')"><i class="fa-solid fa-bell"></i> Ativar notificações</button>` : "")}`);
    },

    async _acao(qual) {
      try {
        if (qual === "ativar") {
          await this.ativar();
          toast("Notificações ativadas neste aparelho");
          try { await API.post("/api/push/teste", {}); } catch (_) {}
        } else if (qual === "desativar") {
          await this.desativar();
          toast("Notificações desativadas neste aparelho");
        } else if (qual === "teste") {
          await API.post("/api/push/teste", {});
          toast("Teste enviado — deve aparecer em instantes");
        }
      } catch (e) { toast(e.message || String(e), "error"); }
      this.atualizarSino();
      if (qual !== "teste") this.abrir();
    },

    // Põe o sino na barra do topo, antes do botão de tema
    montar() {
      const tema = document.getElementById("btn-tema");
      if (!tema || document.getElementById("btn-push")) return;
      const btn = document.createElement("button");
      btn.className = "icon-btn btn-push";
      btn.id = "btn-push";
      btn.onclick = () => Push.abrir();
      tema.parentNode.insertBefore(btn, tema);
      this.atualizarSino();
    },
  };
  window.Push = Push;

  // Ao sair do sistema, o aparelho deixa de receber os avisos deste usuário
  if (window.Layout && Layout.sair) {
    const sairOriginal = Layout.sair.bind(Layout);
    Layout.sair = async function () {
      try { const sub = await inscricaoAtual(); if (sub) await API.post("/api/push/cancelar", { endpoint: sub.endpoint }); } catch (_) {}
      return sairOriginal();
    };
  }

  // A barra do topo pode ainda não existir quando este arquivo carrega
  if (document.getElementById("btn-tema")) Push.montar();
  else {
    const obs = new MutationObserver(() => {
      if (document.getElementById("btn-tema")) { obs.disconnect(); Push.montar(); }
    });
    obs.observe(document.documentElement, { childList: true, subtree: true });
  }
})();
