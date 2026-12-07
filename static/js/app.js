/*
 * whatsapp.js — abre o WhatsApp direto, sem a página intermediária
 * "Conversar com ... no WhatsApp" (api.whatsapp.com / wa.me).
 *
 * Em cada computador o usuário escolhe UMA vez como usa o WhatsApp:
 *   - "Aplicativo" -> abre o WhatsApp instalado no Windows/Mac (whatsapp://),
 *                     já na conversa e com a mensagem pronta;
 *   - "WhatsApp Web" -> abre web.whatsapp.com (precisa estar conectado
 *                     NESTE navegador; senão ele pede o QR Code).
 * A escolha fica salva no navegador. No CELULAR usa sempre o wa.me, que abre
 * direto o aplicativo.
 *
 * Qualquer link wa.me / api.whatsapp.com aberto pelo sistema (window.open ou
 * <a href>) passa por aqui automaticamente.
 * Uso direto (opcional):  WhatsApp.abrir("35999010261", "Olá!")
 * Trocar a escolha:       WhatsApp.escolherModo()
 */
(function () {
  "use strict";
  if (window.WhatsApp) return;

  const ABA = "whatsapp_web";
  const CHAVE = "mecprime_whatsapp_modo";
  const celular = /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent || "");
  const openOriginal = window.open.bind(window);

  const soDigitos = (v) => String(v || "").replace(/\D/g, "");
  function normalizarFone(fone) {
    let f = soDigitos(fone);
    if (!f) return "";
    if (!(f.startsWith("55") && f.length >= 12)) f = "55" + f;
    return f;
  }

  function lerModo() {
    try { const m = localStorage.getItem(CHAVE); return m === "app" || m === "web" ? m : null; }
    catch (_) { return null; }
  }
  function salvarModo(m) { try { localStorage.setItem(CHAVE, m); } catch (_) {} }

  function url(modo, fone, texto) {
    const f = normalizarFone(fone);
    const t = texto ? encodeURIComponent(texto) : "";
    if (modo === "celular") return `https://wa.me/${f}${t ? "?text=" + t : ""}`;
    const q = [];
    if (f) q.push("phone=" + f);
    if (t) q.push("text=" + t);
    const base = modo === "app" ? "whatsapp://send" : "https://web.whatsapp.com/send";
    return base + (q.length ? "?" + q.join("&") : "");
  }

  // Janela "de mentira" devolvida quando não abrimos aba (modo aplicativo),
  // para quem chamou window.open() não quebrar ao usar o retorno.
  const JANELA_FALSA = { closed: false, close() {}, focus() {}, location: {} };

  function abrirComModo(modo, fone, texto, janela) {
    if (modo === "app") {
      if (janela && janela !== JANELA_FALSA && !janela.closed) { try { janela.close(); } catch (_) {} }
      window.location.href = url("app", fone, texto);   // abre o aplicativo, a página fica
      return JANELA_FALSA;
    }
    const u = url("web", fone, texto);
    if (janela && janela !== JANELA_FALSA && !janela.closed) { janela.location.href = u; return janela; }
    return openOriginal(u, ABA) || JANELA_FALSA;
  }

  /* ---------------- Tela de escolha (1ª vez em cada computador) ---------------- */
  function mostrarEscolha(aoEscolher, trocando) {
    const antigo = document.getElementById("wa-escolha");
    if (antigo) antigo.remove();
    const atual = lerModo();
    const fundo = document.createElement("div");
    fundo.id = "wa-escolha";
    fundo.style.cssText = "position:fixed;inset:0;background:rgba(15,23,42,.55);z-index:99999;" +
      "display:flex;align-items:center;justify-content:center;padding:16px;font-family:inherit";
    const botao = (modo, icone, titulo, desc) => `
      <button type="button" data-modo="${modo}" style="display:flex;gap:14px;align-items:center;width:100%;
        text-align:left;padding:14px 16px;margin-top:10px;border-radius:12px;cursor:pointer;background:#fff;
        border:2px solid ${atual === modo ? "#16a34a" : "#e2e8f0"};font:inherit;color:#0f172a">
        <span style="font-size:26px;width:32px;text-align:center">${icone}</span>
        <span><b style="display:block;font-size:15px">${titulo}</b>
        <span style="font-size:13px;color:#64748b">${desc}</span></span>
      </button>`;
    fundo.innerHTML = `
      <div style="background:#fff;border-radius:16px;max-width:440px;width:100%;padding:22px;
        box-shadow:0 20px 50px rgba(0,0,0,.25)">
        <div style="font-size:17px;font-weight:700;color:#0f172a">Como você usa o WhatsApp neste computador?</div>
        <div style="font-size:13px;color:#64748b;margin-top:4px">A escolha fica salva neste navegador.</div>
        ${botao("app", "💻", "Aplicativo do WhatsApp", "Abre o WhatsApp instalado no computador, já na conversa.")}
        ${botao("web", "🌐", "WhatsApp Web", "Abre no navegador. Precisa estar conectado neste navegador (QR Code).")}
        <div style="text-align:right;margin-top:14px">
          <button type="button" data-modo="" style="background:none;border:0;color:#64748b;cursor:pointer;font:inherit">
            ${trocando ? "Fechar" : "Cancelar"}</button>
        </div>
      </div>`;
    fundo.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-modo]");
      if (!b) return;
      fundo.remove();
      const modo = b.getAttribute("data-modo");
      if (!modo) return;
      salvarModo(modo);
      if (aoEscolher) aoEscolher(modo);
    });
    document.body.appendChild(fundo);
  }

  /* ---------------- API ---------------- */
  function abrir(fone, texto, janela) {
    if (celular) return openOriginal(url("celular", fone, texto), "_blank") || JANELA_FALSA;
    const modo = lerModo();
    if (modo) return abrirComModo(modo, fone, texto, janela);
    if (janela && janela !== JANELA_FALSA && !janela.closed) { try { janela.close(); } catch (_) {} }
    mostrarEscolha((m) => abrirComModo(m, fone, texto));   // o clique na escolha libera o pop-up
    return JANELA_FALSA;
  }

  // Para telas que só montam a mensagem depois de um await: reserva a aba no
  // clique (só no modo WhatsApp Web, que abre aba) e envia depois.
  function reservar() {
    if (!celular && lerModo() === "web") return openOriginal("", ABA);
    return null;
  }
  function enviar(janela, fone, texto) { return abrir(fone, texto, janela); }

  // Extrai telefone e texto de um link wa.me / api.whatsapp.com (ou null).
  function lerLink(link) {
    if (!link) return null;
    let u;
    try { u = new URL(String(link), location.href); } catch (_) { return null; }
    const host = u.hostname.replace(/^www\./, "");
    if (host === "wa.me") return { fone: u.pathname, texto: u.searchParams.get("text") || "" };
    if ((host === "api.whatsapp.com" || host === "whatsapp.com") && u.pathname.startsWith("/send"))
      return { fone: u.searchParams.get("phone") || "", texto: u.searchParams.get("text") || "" };
    return null;
  }

  // Intercepta window.open de qualquer tela do sistema
  window.open = function (link) {
    const w = !celular && lerLink(link);
    if (w) return abrir(w.fone, w.texto);
    return openOriginal.apply(window, arguments);
  };

  // Intercepta links <a href="https://wa.me/..."> clicados
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || celular) return;
    const a = e.target && e.target.closest && e.target.closest("a[href]");
    if (!a) return;
    const w = lerLink(a.href);
    if (!w) return;
    e.preventDefault();
    abrir(w.fone, w.texto);
  }, true);

  window.WhatsApp = {
    abrir, reservar, enviar,
    escolherModo: () => mostrarEscolha(null, true),
    modo: lerModo,
    url: (fone, texto) => url(celular ? "celular" : (lerModo() || "web"), fone, texto),
  };
})();

/* =======================================================================
   app.js — Camada compartilhada do frontend (Vanilla JS)
   -----------------------------------------------------------------------
   Reúne o que todas as páginas usam:
     - API()      : wrapper do fetch com JSON e tratamento de erro/sessão
     - Layout     : monta sidebar + topbar dinamicamente (menu único)
     - Tema       : alterna claro/escuro e guarda a preferência
     - Modal      : abre/fecha modais reutilizáveis
     - Toast      : notificações
     - fmt        : formatação de moeda/data
   Cada página importa este arquivo antes do seu script específico.
   ======================================================================= */

/* ---------------------- Wrapper de API (fetch) ---------------------- */
const API = {
  async request(url, options = {}) {
    const opts = {
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",         // envia o cookie de sessão
      ...options,
    };
    if (opts.body && typeof opts.body !== "string" && !(opts.body instanceof FormData)) {
      opts.body = JSON.stringify(opts.body);
    }
    if (opts.body instanceof FormData) {
      delete opts.headers["Content-Type"];  // deixa o browser definir o boundary
    }
    const resp = await fetch(url, opts);
    // Sessão expirada -> volta ao login (exceto na própria tela de login)
    if (resp.status === 401 && !location.pathname.includes("login")) {
      location.href = "/sistema/login";
      return;
    }
    let dados = null;
    try { dados = await resp.json(); } catch (_) {}
    if (!resp.ok) {
      throw new Error((dados && dados.erro) || `Erro ${resp.status}`);
    }
    return dados;
  },
  get(u) { return this.request(u); },
  post(u, b) { return this.request(u, { method: "POST", body: b }); },
  put(u, b) { return this.request(u, { method: "PUT", body: b }); },
  del(u) { return this.request(u, { method: "DELETE" }); },
  upload(u, formData) { return this.request(u, { method: "POST", body: formData }); },
};

/* ---------------------- Tema claro/escuro ---------------------- */
const Tema = {
  init() {
    const salvo = localStorage.getItem("tema") || "light";
    document.documentElement.setAttribute("data-theme", salvo);
  },
  alternar() {
    const atual = document.documentElement.getAttribute("data-theme");
    const novo = atual === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", novo);
    localStorage.setItem("tema", novo);
    const icone = document.querySelector("#btn-tema i");
    if (icone) icone.className = novo === "dark" ? "fa-solid fa-sun" : "fa-solid fa-moon";
  },
};
Tema.init();

/* ---------------------- Toast ---------------------- */
function toast(msg, tipo = "success") {
  let box = document.getElementById("toasts");
  if (!box) { box = document.createElement("div"); box.id = "toasts"; document.body.appendChild(box); }
  const icones = { success: "fa-circle-check", error: "fa-circle-xmark", warning: "fa-triangle-exclamation" };
  const el = document.createElement("div");
  el.className = `toast toast--${tipo}`;
  el.innerHTML = `<i class="fa-solid ${icones[tipo] || icones.success}"></i><span>${msg}</span>`;
  box.appendChild(el);
  setTimeout(() => { el.style.opacity = "0"; setTimeout(() => el.remove(), 300); }, 3200);
}

/* ---------------------- Modal reutilizável ---------------------- */
const Modal = {
  abrir(titulo, htmlCorpo, htmlRodape = "", grande = false) {
    this.fechar();
    const bd = document.createElement("div");
    bd.className = "modal-backdrop";
    bd.id = "modal-atual";
    bd.innerHTML = `
      <div class="modal ${grande ? "modal--lg" : ""}">
        <div class="modal__head">
          <div class="modal__title">${titulo}</div>
          <button class="modal__close" onclick="Modal.fechar()">&times;</button>
        </div>
        <div class="modal__body">${htmlCorpo}</div>
        ${htmlRodape ? `<div class="modal__foot">${htmlRodape}</div>` : ""}
      </div>`;
    document.body.appendChild(bd);
    requestAnimationFrame(() => bd.classList.add("open"));
    // Clicar fora (no fundo) NÃO fecha o modal — evita perder o que está sendo
    // preenchido. O modal só fecha pelo X ou pelos botões do rodapé.
    return bd;
  },
  fechar() {
    const bd = document.getElementById("modal-atual");
    if (bd) { bd.classList.remove("open"); setTimeout(() => bd.remove(), 200); }
  },
};

/* ---------------------- Formatação ---------------------- */
const fmt = {
  moeda(v) {
    return (Number(v) || 0).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
  },
  data(v) {
    if (!v) return "-";
    // "YYYY-MM-DD" puro seria lido como meia-noite UTC e, no Brasil (UTC-3),
    // apareceria como o dia anterior. Com "T00:00" é lido no horário local.
    const s = String(v);
    const d = new Date(/^\d{4}-\d{2}-\d{2}$/.test(s) ? s + "T00:00" : s.replace(" ", "T"));
    return isNaN(d) ? v : d.toLocaleDateString("pt-BR");
  },
  dataHora(v) {
    if (!v) return "-";
    const d = new Date(v.replace(" ", "T"));
    return isNaN(d) ? v : d.toLocaleString("pt-BR");
  },
  // Data/hora da última alteração (coluna atualizado_em): "30/11/2026 16:10"
  atualizacao(v) {
    const m = String(v || "").match(/(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/);
    return m ? `${m[3]}/${m[2]}/${m[1]} ${m[4]}:${m[5]}` : "—";
  },
  // Célula da coluna "Atualizado em" nas listagens
  celulaAtualizacao(v) {
    return v ? `<span class="cel-atualizado" title="Última alteração deste registro">${this.atualizacao(v)}</span>` : `<span class="cel-atualizado">—</span>`;
  },
  // Linha "Última alteração" no rodapé dos formulários
  linhaAtualizacao(v) {
    if (!v) return "";
    const [d, h] = this.atualizacao(v).split(" ");
    return `<div class="ultima-alteracao"><i class="fa-regular fa-clock"></i> Última alteração: ${d} às ${h}</div>`;
  },
};

/* ---------------------- Menu lateral (definição única) ---------------------- */
const MENU = [
  { grupo: "Principal", itens: [
    { id: "dashboard", nome: "Dashboard", icone: "fa-gauge-high" },
    { id: "clientes", nome: "Clientes", icone: "fa-users" },
    { id: "veiculos", nome: "Veículos", icone: "fa-car" },
    { id: "ordem_servico", nome: "Ordem de Serviço", icone: "fa-screwdriver-wrench" },
    { id: "orcamentos", nome: "Orçamentos", icone: "fa-file-invoice-dollar" },
    { id: "agendamentos", nome: "Agendamentos", icone: "fa-calendar-days" },
    { id: "lembretes", nome: "Lembretes de Revisão", icone: "fa-bell" },
    { id: "nps", nome: "NPS / Avaliações", icone: "fa-star" },
  ]},
  { grupo: "Cadastros", itens: [
    { id: "servicos", nome: "Serviços", icone: "fa-list-check" },
    { id: "produtos", nome: "Produtos", icone: "fa-box" },
    { id: "fornecedores", nome: "Fornecedores", icone: "fa-truck" },
    { id: "estoque", nome: "Estoque", icone: "fa-warehouse" },
    { id: "xml", nome: "Importação XML", icone: "fa-file-code" },
  ]},
  { grupo: "Financeiro", itens: [
    { id: "financeiro", nome: "Financeiro", icone: "fa-wallet" },
    { id: "cobrancas", nome: "Cobranças", icone: "fa-hand-holding-dollar" },
    { id: "mala_direta", nome: "Mala Direta", icone: "fa-envelope-open-text" },
  ]},
  { grupo: "Sistema", itens: [
    { id: "relatorios", nome: "Relatórios", icone: "fa-chart-column" },
    { id: "notas_fiscais", nome: "Notas Fiscais", icone: "fa-file-invoice" },
    { id: "cartao", nome: "Cartão / Taxas", icone: "fa-credit-card" },
    { id: "cheques", nome: "Cheques", icone: "fa-money-check" },
    { id: "usuarios", nome: "Usuários", icone: "fa-user-gear" },
    { id: "permissoes", nome: "Permissões", icone: "fa-user-shield" },
    { id: "suporte", nome: "Suporte ao Sistema", icone: "fa-headset" },
    { id: "configuracoes", nome: "Configurações", icone: "fa-gear" },
    { id: "logs", nome: "Logs", icone: "fa-clipboard-list" },
  ]},
];

/* Cada item de menu depende de um "módulo" de permissão. Itens de mesmo módulo
   (ex.: orcamentos→ordem_servico, cobrancas→financeiro) seguem o mesmo nível. */
const MODULO_DO_ITEM = {
  dashboard: "dashboard", clientes: "clientes", veiculos: "veiculos",
  ordem_servico: "ordem_servico", orcamentos: "orcamentos",
  agendamentos: "agendamentos", lembretes: "lembretes", nps: "nps",
  servicos: "servicos", produtos: "produtos", fornecedores: "fornecedores", estoque: "estoque", xml: "xml",
  financeiro: "financeiro", cobrancas: "cobrancas", mala_direta: "mala_direta", caixa: "caixa",
  relatorios: "relatorios", notas_fiscais: "notas_fiscais", cartao: "cartao", cheques: "cheques", usuarios: "usuarios", logs: "logs",
  suporte: "suporte",
};

/* ---------------------- Layout: monta a "casca" da página ---------------------- */
const Layout = {
  usuario: null,
  permissoes: {},
  config: {},

  // Monta o endereço da empresa em 1-2 linhas a partir dos campos estruturados
  // (com compatibilidade para o endereço antigo em um campo só).
  enderecoLinhas() {
    const c = this.config || {};
    const rua = [c.empresa_endereco, c.empresa_numero].filter(Boolean).join(", ");
    const l1 = [rua, c.empresa_bairro].filter(Boolean).join(" - ");
    const cidUf = [c.empresa_cidade, c.empresa_estado].filter(Boolean).join("/");
    const l2 = [c.empresa_cep ? "CEP: " + c.empresa_cep : "", cidUf].filter(Boolean).join(" - ");
    return [l1, l2].filter(Boolean);
  },

  // Retorna a primeira página que o usuário tem permissão de acessar
  _primeiraPaginaPermitida(permissoes, perfil) {
    if (perfil === "administrador") return "/sistema/dashboard";
    const candidatos = [
      ["dashboard",     "dashboard"],
      ["ordem_servico", "ordem_servico"],
      ["agendamentos",  "agendamentos"],
      ["clientes",      "clientes"],
      ["veiculos",      "veiculos"],
      ["produtos",      "produtos"],
      ["servicos",      "servicos"],
      ["estoque",       "estoque"],
      ["financeiro",    "financeiro"],
      ["relatorios",    "relatorios"],
      ["orcamentos",    "orcamentos"],
    ];
    for (const [pagina, modulo] of candidatos) {
      if ((permissoes[modulo] || 0) > 0) return `/sistema/${pagina}`;
    }
    return "/sistema/login";
  },

  // Protege a página, carrega o usuário e injeta sidebar/topbar
  async iniciar(paginaAtiva, titulo) {
    try {
      const r = await API.get("/api/me");
      this.usuario = r.usuario;
      this.permissoes = r.permissoes || {};
    } catch (_) {
      location.href = "/sistema/login";
      return null;
    }
    try { this.config = await API.get("/api/configuracoes"); } catch (_) { this.config = {}; }

    // Verifica se o usuário tem permissão para a página atual
    const perfil = this.usuario.perfil;
    if (perfil !== "administrador") {
      const MODULO_PAGINA = {
        dashboard: "dashboard", clientes: "clientes", veiculos: "veiculos",
        ordem_servico: "ordem_servico", orcamentos: "orcamentos",
        agendamentos: "agendamentos", lembretes: "lembretes", nps: "nps", servicos: "servicos", produtos: "produtos",
        fornecedores: "fornecedores", estoque: "estoque", xml: "xml",
        financeiro: "financeiro", cobrancas: "financeiro", mala_direta: "financeiro",
        relatorios: "relatorios", notas_fiscais: "notas_fiscais", caixa: "caixa",
        cartao: "cartao", cheques: "cheques", usuarios: "usuarios", logs: "logs",
        suporte: "suporte",
      };
      const modulo = MODULO_PAGINA[paginaAtiva];
      if (modulo && (this.permissoes[modulo] || 0) === 0) {
        // Sem permissão — redireciona para primeira página permitida
        location.href = this._primeiraPaginaPermitida(this.permissoes, perfil);
        return null;
      }
    }

    // Oculta Caixa/PDV se modo_financeiro = sem_caixa
    if ((this.config?.modo_financeiro || "completo") === "sem_caixa") {
      this._menuItens = this._menuItens || null;
      // Marca os itens a ocultar
      window.__semCaixa = true;
    } else {
      window.__semCaixa = false;
    }
    // Oculta Notas Fiscais se modulo_nfe = desabilitado
    window.__semNfe = (this.config?.modulo_nfe || "habilitado") === "desabilitado";
    this._render(paginaAtiva, titulo);
    return this.usuario;
  },

  _render(ativa, titulo) {
    const iniciais = (this.usuario.nome || "?").split(" ")
      .map((p) => p[0]).slice(0, 2).join("").toUpperCase();

    const ehAdmin = this.usuario.perfil === "administrador";
    const podeVer = (id) => {
      if (id === "permissoes" || id === "configuracoes") return ehAdmin;  // só o admin
      if (ehAdmin) return true;
      const mod = MODULO_DO_ITEM[id];
      return !mod || (this.permissoes[mod] || 0) > 0;   // nível > 0 = visível
    };
    const nav = MENU.map((g) => {
      const itens = g.itens.filter((i) => {
        if (!podeVer(i.id)) return false;
        // Oculta Caixa e PDV no modo sem_caixa
        if (window.__semCaixa && ["caixa", "pdv"].includes(i.id)) return false;
        if (window.__semNfe && i.id === "notas_fiscais") return false;
        return true;
      });
      if (!itens.length) return "";   // não mostra grupo sem itens
      return `
      <div class="sidebar__group">
        <div class="sidebar__group-label">${g.grupo}</div>
        ${itens.map((i) => `
          <a href="/sistema/${i.id}" ${i.novaAba ? 'target="_blank" rel="noopener"' : ""} class="sidebar__link ${i.id === ativa ? "active" : ""}">
            <i class="fa-solid ${i.icone}"></i><span>${i.nome}</span>
          </a>`).join("")}
      </div>`;
    }).join("");

    const temaEscuro = document.documentElement.getAttribute("data-theme") === "dark";

    document.body.innerHTML = `
      <div class="app">
        <aside class="sidebar" id="sidebar">
          <div class="sidebar__brand">
            <div class="sidebar__logo">${this.config.empresa_logo
              ? `<img src="${this.config.empresa_logo}" alt="logo">`
              : `<i class="fa-solid fa-gear"></i>`}</div>
            <div class="sidebar__title">${this.config.empresa_nome || "DevSystem"}<small>${this.config.empresa_nome ? "Gestão do negócio" : "Seu negócio, nosso sistema"}</small></div>
          </div>
          <nav class="sidebar__nav">${nav}</nav>
        </aside>

        <div class="main">
          <header class="topbar">
            <button class="topbar__toggle" onclick="Layout.toggleSidebar()"><i class="fa-solid fa-bars"></i></button>
            <div class="topbar__title">${titulo}</div>
            <div class="topbar__spacer"></div>
            ${this.usuario.perfil === "mecanico" ? `<button class="icon-btn notif-bell" id="btn-notif-orc" title="Orçamentos aprovados" style="display:none;position:relative" onclick="Layout.abrirNotifOrc()">
              <i class="fa-solid fa-bell" style="color:#ef4444"></i>
              <span id="notif-orc-badge" style="position:absolute;top:2px;right:2px;width:10px;height:10px;background:#ef4444;border-radius:50%;animation:piscar 1s infinite"></span>
            </button>` : ""}
            ${this.usuario.perfil === "mecanico" ? `<button class="icon-btn" id="btn-notif-orc-fin" title="Orçamento finalizado — feche a OS" style="display:none;position:relative" onclick="Layout.abrirNotifOrcFin()">
              <i class="fa-solid fa-file-circle-check" style="color:#16a34a"></i>
              <span id="notif-orc-fin-badge" style="position:absolute;top:2px;right:2px;width:10px;height:10px;background:#16a34a;border-radius:50%;animation:piscar 1s infinite"></span>
            </button>` : ""}
            ${["administrador","gerente","atendente"].includes(this.usuario.perfil) ? `<button class="icon-btn" id="btn-notif-diag" title="Diagnósticos pendentes" style="display:none;position:relative" onclick="Layout.abrirNotifDiag()">
              <i class="fa-solid fa-stethoscope" style="color:#ef4444"></i>
              <span id="notif-diag-badge" style="position:absolute;top:2px;right:2px;width:10px;height:10px;background:#ef4444;border-radius:50%;animation:piscar 1s infinite"></span>
            </button>` : ""}
            <button class="btn btn--primary btn--sm btn-instalar-app" id="btn-instalar-app" onclick="AppInstalavel.instalar()" title="Instalar o sistema neste computador" style="display:none">
              <i class="fa-solid fa-download"></i> Instalar app
            </button>
            <button class="icon-btn" id="btn-tema" onclick="Tema.alternar()" title="Alternar tema">
              <i class="fa-solid ${temaEscuro ? "fa-sun" : "fa-moon"}"></i>
            </button>
            <div class="user-chip" onclick="Layout.menuUsuario()">
              <div class="user-chip__avatar">${iniciais}</div>
              <div>
                <div class="user-chip__name">${this.usuario.nome}</div>
                <div class="user-chip__role">${this.usuario.perfil}</div>
              </div>
            </div>
          </header>
          <main class="content" id="conteudo">
            <div class="loading"><i class="fa-solid fa-spinner spin"></i> Carregando…</div>
          </main>
        </div>
      </div>`;
  },

  toggleSidebar() {
    const sb = document.getElementById("sidebar");
    const aberto = sb.classList.toggle("open");
    let ov = document.getElementById("sidebar-overlay");
    if (aberto) {
      if (!ov) {
        ov = document.createElement("div");
        ov.id = "sidebar-overlay";
        ov.style.cssText = "position:fixed;inset:0;z-index:99;background:rgba(0,0,0,.35);cursor:pointer";
        ov.addEventListener("click", (e) => { e.stopPropagation(); Layout.toggleSidebar(); });
        document.body.appendChild(ov);
      }
      ov.style.display = "block";
      sb.style.zIndex = "200";
    } else {
      if (ov) ov.style.display = "none";
      sb.style.zIndex = "";
    }
  },

  menuUsuario() {
    Modal.abrir("Conta",
      `<p class="text-muted">Conectado como <b>${this.usuario.nome}</b> (${this.usuario.perfil}).</p>`,
      `<button class="btn btn--ghost" onclick="Modal.fechar()">Fechar</button>
       <button class="btn btn--danger" onclick="Layout.sair()"><i class="fa-solid fa-right-from-bracket"></i> Sair</button>`);
  },

  async sair() {
    await API.post("/api/logout");
    location.href = "/sistema/login";
  },

  // Atalho: escreve HTML dentro da área de conteúdo
  set(html) { document.getElementById("conteudo").innerHTML = html; },
};

window.Layout = Layout;

/* Utilitário: debounce para campos de busca */
function debounce(fn, ms = 350) {
  let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

/* =========================================================================
   Notificação de orçamento aprovado pelo cliente (somente mecânico)
   Polling a cada 30s — acende um sininho vermelho piscando na topbar.
   ========================================================================= */

// Injeta o CSS da animação piscar uma única vez
(function () {
  if (document.getElementById("_piscar_css")) return;
  const s = document.createElement("style");
  s.id = "_piscar_css";
  s.textContent = `@keyframes piscar { 0%,100%{opacity:1} 50%{opacity:0} }`;
  document.head.appendChild(s);
})();

// Estado global dos orçamentos aprovados pendentes
window._orcsAprovados = [];

Layout.abrirNotifOrc = function () {
  const lista = window._orcsAprovados || [];
  if (!lista.length) return;
  window._diagOS = lista;
  const linhas = lista.map((o, idx) =>
    `<div style="padding:.75rem;border:1.5px solid #0d9488;border-radius:10px;margin-bottom:.5rem;background:#f0fdf4">
       <div style="font-weight:700;color:#0d9488"><i class="fa-solid fa-circle-check"></i> Orçamento Nº ${o.numero || o.id}</div>
       <div style="font-size:.9rem;color:#444;margin-top:.25rem">Cliente: <b>${o.cliente_nome || "—"}</b></div>
       <div style="font-size:.85rem;color:#666">Total: <b>R$ ${(parseFloat(o.total) || 0).toFixed(2).replace(".", ",")}</b></div>
     </div>`
  ).join("");
  Modal.abrir(
    "✅ Cliente aprovou o orçamento!",
    `<div style="margin-bottom:.75rem;color:#555">O(s) seguinte(s) orçamento(s) foram aprovados pelo cliente e aguardam sua execução:</div>
     ${linhas}`,
    `<button class="btn btn--primary" onclick="Modal.fechar()">Entendido</button>`
  );
};

Layout._iniciarPollingOrc = function () {
  if (this.usuario?.perfil !== "mecanico") return;

  const verificar = async () => {
    try {
      // O backend já filtra pela sessão do mecânico; busca status cliente_aprovou
      const r = await API.get("/api/os?orcamento=1&status=cliente_aprovou&notif=1&por_pagina=100");
      const dados = r.dados || [];
      window._orcsAprovados = dados;
      const btn = document.getElementById("btn-notif-orc");
      if (btn) btn.style.display = dados.length ? "inline-flex" : "none";
    } catch (_) {}
  };

  verificar(); // imediato ao carregar
  setInterval(verificar, 30000); // a cada 30s
};

// Hook: dispara o polling logo após o Layout.iniciar
const _iniciarOriginal = Layout.iniciar.bind(Layout);
Layout.iniciar = async function (...args) {
  const r = await _iniciarOriginal(...args);
  Layout._iniciarPollingOrc();
  return r;
};

/* =========================================================================
   Notificação de diagnóstico pendente (admin / gerente / atendente)
   ========================================================================= */
window._diagPendentes = [];

Layout.abrirNotifDiag = function () {
  const lista = window._diagPendentes || [];
  if (!lista.length) return;
  const linhas = lista.map((o, idx) =>
    `<div style="padding:.75rem;border:1.5px solid #f59e0b;border-radius:10px;margin-bottom:.5rem;background:#fffbeb">
       <div style="font-weight:700;color:#b45309"><i class="fa-solid fa-stethoscope"></i> OS Nº ${o.numero || o.id} — ${o.cliente_nome || "—"}</div>
       <div style="font-size:.85rem;color:#555;margin:.25rem 0"><b>Mecânico:</b> ${o.mecanico_nome || "—"}</div>
       <div style="font-size:.85rem;color:#444;background:#fef3c7;border-radius:6px;padding:.4rem .6rem;margin:.25rem 0">${o.diagnostico || ""}</div>
       <button class="btn btn--primary btn--sm" style="margin-top:.5rem"
         onclick="window._abrirOSDiag(${idx})">
         <i class="fa-solid fa-arrow-right"></i> Continuar preenchendo a OS
       </button>
     </div>`
  ).join("");
  Modal.abrir(
    "🔧 Diagnóstico aguardando sua atenção",
    `<div style="margin-bottom:.75rem;color:#555">O(s) mecânico(s) preencheram o diagnóstico. Complete a OS para prosseguir:</div>${linhas}`,
    `<button class="btn btn--ghost" onclick="Modal.fechar()">Fechar</button>`
  );
};

window._abrirOSDiag = function(idx) {
  var o = (window._diagPendentes || [])[idx];
  if (o) Layout._abrirOS(o.id);
};

Layout._abrirOS = async function (id) {
  // Marca como lido antes de navegar (senão a navegação cancela a requisição)
  try { await API.post(`/api/os/${id}/diagnostico-lido`, {}); } catch (_) {}
  Modal.fechar();
  // Navega para a OS — location.assign força reload mesmo na mesma página
  location.assign(`/sistema/ordem_servico?abrir=${id}`);
};

Layout._iniciarPollingDiag = function () {
  const perfil = this.usuario?.perfil;
  if (!["administrador", "gerente", "atendente"].includes(perfil)) return;

  const verificar = async () => {
    try {
      const data = await API.get("/api/os/diagnostico-pendente");
      window._diagPendentes = data.dados || [];
      const btn = document.getElementById("btn-notif-diag");
      if (btn) btn.style.display = window._diagPendentes.length ? "inline-flex" : "none";
    } catch (_) {}
  };

  verificar();
  setInterval(verificar, 30000);
};


Layout.abrirNotifOrcFin = function () {
  const lista = window._orcFinPendentes || [];
  if (!lista.length) return;
  const linhas = lista.map((o, idx) =>
    `<div style="padding:.75rem;border:1.5px solid #16a34a;border-radius:10px;margin-bottom:.5rem;background:#f0fdf4">
       <div style="font-weight:700;color:#15803d"><i class="fa-solid fa-file-circle-check"></i> OS Nº ${o.numero || o.id} — ${o.cliente_nome || "—"}</div>
       <div style="font-size:.85rem;color:#555;margin:.25rem 0"><b>Status:</b> ${o.status || "—"}</div>
       <button class="btn btn--primary btn--sm" style="margin-top:.5rem;background:#16a34a;border-color:#16a34a"
         onclick="window._abrirOSOrcFin(${idx})">
         <i class="fa-solid fa-arrow-right"></i> Ir para a OS e finalizar
       </button>
     </div>`
  ).join("");
  Modal.abrir(
    "✅ Orçamento aprovado e finalizado!",
    `<div style="margin-bottom:.75rem;color:#555">O orçamento foi finalizado pelo cliente. Finalize a OS para concluir o serviço:</div>${linhas}`,
    `<button class="btn btn--ghost" onclick="Modal.fechar()">Fechar</button>`
  );
};

window._abrirOSOrcFin = async function(idx) {
  const o = (window._orcFinPendentes || [])[idx];
  if (!o) return;
  // Espera marcar como lido ANTES de sair da página: antes a requisição era
  // cancelada pela navegação e o aviso voltava a aparecer.
  try { await API.post(`/api/os/${o.id}/orc-finalizado-lido`, {}); } catch (_) {}
  window._orcFinPendentes = (window._orcFinPendentes || []).filter((x) => x.id !== o.id);
  const btn = document.getElementById("btn-notif-orc-fin");
  if (btn) btn.style.display = window._orcFinPendentes.length ? "inline-flex" : "none";
  Modal.fechar();
  location.assign(`/sistema/ordem_servico?abrir=${o.id}`);
};

Layout._iniciarPollingOrcFin = function () {
  if (this.usuario?.perfil !== "mecanico") return;

  const verificar = async () => {
    try {
      const data = await API.get("/api/os/orc-finalizado-pendente");
      window._orcFinPendentes = data.dados || [];
      const btn = document.getElementById("btn-notif-orc-fin");
      if (btn) btn.style.display = window._orcFinPendentes.length ? "inline-flex" : "none";
    } catch (_) {}
  };

  verificar();
  setInterval(verificar, 30000);
};

// Hook no iniciar (complementa o anterior)
const _iniciarComDiag = Layout.iniciar.bind(Layout);
Layout.iniciar = async function (...args) {
  const r = await _iniciarComDiag(...args);
  Layout._iniciarPollingDiag();
  Layout._iniciarPollingOrcFin();
  return r;
};


/* =========================================================================
   Auto-refresh global: recarrega a tela atual silenciosamente
   -------------------------------------------------------------------------
   - a cada 10s enquanto a aba está visível (antes: 30s, mesmo escondida);
   - na hora em que o usuário volta para a aba/janela;
   - pausa com a aba em segundo plano (não gasta servidor à toa).
   Cada tela decide se pode recarregar (ex.: a OS não recarrega com modal aberto).
   ========================================================================= */
// Detecta mudança nas OS/orçamentos com uma consulta leve (?assinatura=1).
// Devolve true quando a lista mudou desde a última conferência.
window.OSSync = {
  _ult: {},
  async mudou(params) {
    const qs = new URLSearchParams(params || {});
    qs.set("assinatura", "1");
    const chave = qs.toString();
    try {
      const r = await API.get(`/api/os?${chave}`);
      if (this._ult[chave] === r.assinatura) return false;
      const primeira = !(chave in this._ult);
      this._ult[chave] = r.assinatura;
      return !primeira;               // 1ª conferência só guarda a referência
    } catch (_) { return false; }
  },
};

(function() {
  // Cada tela pode pedir um intervalo menor (ex.: OS e Orçamentos: 3s).
  const intervalo = () => Number(window.__recarregarIntervalo) || 10000;
  let ultima = 0, rodando = false;
  async function recarregar(forcar) {
    if (typeof window.__recarregar !== "function") return;
    if (document.visibilityState === "hidden") return;
    const agora = Date.now();
    if (rodando || agora - ultima < 1500) return;
    if (!forcar && agora - ultima < intervalo() - 300) return;
    rodando = true; ultima = agora;
    try { await window.__recarregar(); } catch(_) {}
    finally { rodando = false; }
  }
  setInterval(() => recarregar(false), 1000);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") recarregar(true);
  });
  window.addEventListener("focus", () => recarregar(true));
})();

/* App instalável (PWA): o código fica em pwa.js, usado também pelo Caixa. */
(function () {
  const s = document.createElement("script");
  s.src = "/static/js/pwa.js";
  document.head.appendChild(s);
  // Notificações push (sino na barra do topo) — só nas telas do sistema
  if (location.pathname.startsWith("/sistema/") && !location.pathname.endsWith("/login")) {
    const p = document.createElement("script");
    p.src = "/static/js/push.js";
    document.head.appendChild(p);
  }
})();

/* Suporte ao Sistema: número de OS com resposta nova da DevSystem no menu */
window.SuporteAviso = {
  async atualizar() {
    const link = document.querySelector('.sidebar__link[href="/sistema/suporte"]');
    if (!link) return;
    let r;
    try { r = await API.get("/api/suporte/resumo"); } catch (_) { return; }
    let b = link.querySelector(".sidebar__badge");
    if (!r.novas) { if (b) b.remove(); return; }
    if (!b) { b = document.createElement("span"); b.className = "sidebar__badge"; link.appendChild(b); }
    b.textContent = r.novas;
    b.title = `${r.novas} OS com resposta nova da DevSystem`;
  },
};
(function () {
  const iniciarOriginal = Layout.iniciar.bind(Layout);
  Layout.iniciar = async function (...args) {
    const u = await iniciarOriginal(...args);
    window.SuporteAviso.atualizar();
    setInterval(() => { if (document.visibilityState === "visible") window.SuporteAviso.atualizar(); }, 120000);
    return u;
  };
})();

/* Situação da mensalidade (vem do SysAdmin): faixa de aviso quando está
   atrasada e tela de bloqueio quando o SysAdmin bloqueia o sistema. */
window.SituacaoSistema = {
  dados: null,
  esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); },

  async atualizar(verificar = false) {
    if (!location.pathname.startsWith("/sistema/") || location.pathname.endsWith("/login")) return;
    let s;
    try { s = await API.get("/api/sistema/situacao" + (verificar ? "?verificar=1" : "")); } catch (_) { return; }
    if (!s) return;
    this.dados = s;
    this.desenhar();
    return s;
  },

  desenhar() {
    const s = this.dados || {};
    document.getElementById("situacao-faixa")?.remove();
    document.getElementById("situacao-bloqueio")?.remove();
    if (s.estado === "em_dia" || !s.estado) return;
    const semVinculo = s.motivo === "sem_vinculo";
    // Sem a chave, a saída é colar a chave em Configurações: essa tela fica aberta (com a faixa)
    const liberada = semVinculo ? location.pathname === "/sistema/configuracoes" : location.pathname === "/sistema/suporte";
    if (s.estado === "bloqueado" && !liberada) return this.telaBloqueio();
    const main = document.querySelector(".main");
    const conteudo = document.getElementById("conteudo");
    if (!main || !conteudo) return;
    const bloq = s.estado === "bloqueado";
    const faixa = document.createElement("div");
    faixa.id = "situacao-faixa";
    faixa.style.cssText = `display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding:10px 22px;font-size:14px;
      background:var(${bloq ? "--danger-soft" : "--warning-soft"});color:var(${bloq ? "--danger" : "--warning"});
      border-bottom:1px solid var(${bloq ? "--danger" : "--warning"})`;
    faixa.innerHTML = `<i class="fa-solid ${bloq ? "fa-lock" : "fa-triangle-exclamation"}"></i>
      <span style="flex:1;min-width:200px;color:var(--text)">${this.esc(s.mensagem)}</span>
      ${s.cobrancas && s.cobrancas.length ? `<button class="btn btn--sm ${bloq ? "btn--danger" : "btn--accent"}" onclick="SituacaoSistema.comoPagar()">
        <i class="fa-solid fa-qrcode"></i> Como pagar</button>` : ""}`;
    main.insertBefore(faixa, conteudo);
  },

  telaBloqueio() {
    const s = this.dados;
    const div = document.createElement("div");
    div.id = "situacao-bloqueio";
    div.style.cssText = "position:fixed;inset:0;z-index:900;background:var(--bg);overflow:auto;display:flex;align-items:flex-start;justify-content:center;padding:40px 16px";
    div.innerHTML = `
      <div class="card" style="max-width:560px;width:100%;padding:28px">
        <div style="text-align:center;margin-bottom:18px">
          <div style="font-size:42px;color:var(--danger)"><i class="fa-solid fa-lock"></i></div>
          <h2 style="margin:8px 0 6px">Sistema bloqueado</h2>
          <p style="color:var(--muted);line-height:1.5">${this.esc(String(s.mensagem || "").replace(/^Sistema bloqueado:\s*/i, ""))}</p>
        </div>
        ${this.htmlPagamento()}
        <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:center;margin-top:20px">
          ${s.motivo === "sem_vinculo" ? `
          <a class="btn btn--primary" href="/sistema/configuracoes"><i class="fa-solid fa-gear"></i> Abrir Configurações</a>
          <button class="btn btn--ghost" id="btn-ja-paguei" onclick="SituacaoSistema.jaPaguei()"><i class="fa-solid fa-rotate"></i> Verificar de novo</button>` : `
          <button class="btn btn--primary" id="btn-ja-paguei" onclick="SituacaoSistema.jaPaguei()"><i class="fa-solid fa-rotate"></i> Já paguei — verificar</button>
          <a class="btn btn--ghost" href="/sistema/suporte"><i class="fa-solid fa-headset"></i> Falar com a DevSystem</a>`}
          <button class="btn btn--ghost" onclick="Layout.sair()"><i class="fa-solid fa-right-from-bracket"></i> Sair</button>
        </div>
      </div>`;
    document.body.appendChild(div);
  },

  htmlPagamento() {
    const s = this.dados || {};
    const lista = s.cobrancas || [];
    if (!lista.length) return "";
    return lista.map((c, i) => `
      <div style="border:1px solid var(--border);border-radius:var(--radius-sm);padding:14px;margin-top:12px">
        <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap">
          <b>Mensalidade ${this.esc(c.referencia)}</b>
          <span>${fmt.moeda(c.valor)} · venceu ${fmt.data(c.vencimento)}</span>
        </div>
        ${c.pix_copia_cola ? `
          ${c.pix_qr && String(c.pix_qr).startsWith("data:image/svg+xml") ? `<div style="text-align:center;margin:12px 0">
            <img src="${c.pix_qr}" alt="QR Code Pix" style="width:200px;height:200px;background:#fff;border-radius:8px"></div>` : ""}
          <label style="font-size:12px;color:var(--muted)">Pix copia e cola</label>
          <textarea id="pix-cc-${i}" rows="3" readonly style="width:100%;font-family:monospace;font-size:12px">${this.esc(c.pix_copia_cola)}</textarea>
          <button class="btn btn--ghost btn--sm" style="margin-top:6px" onclick="SituacaoSistema.copiar(${i})"><i class="fa-regular fa-copy"></i> Copiar código</button>` : ""}
        ${c.link_pagamento && /^https?:\/\//.test(c.link_pagamento) ? `<div style="margin-top:8px">
          <a class="btn btn--ghost btn--sm" href="${this.esc(c.link_pagamento)}" target="_blank" rel="noopener"><i class="fa-solid fa-barcode"></i> Boleto ou cartão</a></div>` : ""}
      </div>`).join("") + (s.pix && s.pix.chave ? `<p style="font-size:12px;color:var(--muted);margin-top:10px">
        Chave Pix: <b>${this.esc(s.pix.chave)}</b>${s.pix.nome ? " — " + this.esc(s.pix.nome) : ""}</p>` : "");
  },

  comoPagar() {
    Modal.abrir("Mensalidade do sistema", `<p style="color:var(--muted);margin-bottom:6px">${this.esc(this.dados.mensagem)}</p>${this.htmlPagamento()}`,
      `<button class="btn btn--ghost" onclick="Modal.fechar()">Fechar</button>
       <button class="btn btn--primary" onclick="SituacaoSistema.jaPaguei()"><i class="fa-solid fa-rotate"></i> Já paguei — verificar</button>`);
  },

  async copiar(i) {
    const t = document.getElementById("pix-cc-" + i);
    try { await navigator.clipboard.writeText(t.value); } catch (_) { t.select(); document.execCommand("copy"); }
    toast("Código Pix copiado. Cole no app do seu banco.");
  },

  async jaPaguei() {
    const b = document.getElementById("btn-ja-paguei"), antes = this.dados && this.dados.estado;
    this.motivoAntes = this.dados && this.dados.motivo;
    if (b) b.disabled = true;
    const s = await this.atualizar(true);
    if (b) b.disabled = false;
    if (!s) return toast("Não foi possível verificar agora. Tente de novo em instantes.", "error");
    if (s.estado === "em_dia") {
      Modal.fechar();
      toast(antes === "bloqueado" && this.motivoAntes === "sem_vinculo" ? "Ligação com a DevSystem restabelecida." : "Pagamento confirmado. Obrigado!");
      if (antes === "bloqueado") setTimeout(() => location.reload(), 800);
    }
    else if (s.motivo === "sem_vinculo") toast("A chave do suporte ainda não foi aceita. Cole a chave certa em Configurações.", "warning");
    else toast("Ainda não consta o pagamento. A confirmação pode levar alguns minutos depois que a DevSystem receber.", "warning");
  },
};
(function () {
  const iniciarOriginal = Layout.iniciar.bind(Layout);
  Layout.iniciar = async function (...args) {
    const u = await iniciarOriginal(...args);
    if (u) {
      window.SituacaoSistema.atualizar();
      setInterval(() => { if (document.visibilityState === "visible") window.SituacaoSistema.atualizar(); }, 300000);
    }
    return u;
  };
})();
