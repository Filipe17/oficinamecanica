/* =======================================================================
   suporte.js — Suporte ao Sistema: OS abertas pela oficina com a DevSystem
   (suporte, desenvolvimento, financeiro, RH...). É outra tela, separada da
   Ordem de Serviço da oficina. Os dados ficam no painel da DevSystem.
   ======================================================================= */
(async () => {
  await Layout.iniciar("suporte", "Suporte ao Sistema");

  const STATUS = {
    aberta: ["info", "Aberta"], em_analise: ["warning", "Em análise"], em_andamento: ["warning", "Em andamento"],
    aguardando_cliente: ["danger", "Aguardando sua resposta"], resolvida: ["success", "Resolvida — confirme e encerre"],
    concluida: ["success", "Concluída"], cancelada: ["", "Cancelada"],
  };
  const PRECISA_VOCE = ["aguardando_cliente", "resolvida"];   // aba "Aguardando minha resposta"
  const PRIORIDADE = { baixa: "Baixa", normal: "Normal", alta: "Alta", urgente: "Urgente" };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const quando = (v) => (v ? new Date(v).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "—");
  const badge = (st) => { const [t, n] = STATUS[st] || ["", st]; return `<span class="badge badge--${t}">${n}</span>`; };
  let filtro = "abertas", lista = [], deps = [];

  Layout.set(`
    <div class="page-head">
      <div><h1><i class="fa-solid fa-headset" style="color:var(--primary)"></i> Suporte ao Sistema</h1>
        <p>Abra uma OS com a DevSystem: suporte, desenvolvimento, financeiro, RH… e acompanhe as respostas por aqui.</p></div>
      <button class="btn btn--primary" id="sp-nova"><i class="fa-solid fa-plus"></i> Nova OS de suporte</button>
    </div>
    <div class="sp-aviso" id="sp-aviso" hidden></div>
    <div class="card"><div class="card__body">
      <div class="tabs" id="sp-tabs">
        <button class="tab active" data-f="abertas"><i class="fa-solid fa-folder-open"></i> Em aberto</button>
        <button class="tab" data-f="aguardando_cliente"><i class="fa-solid fa-reply"></i> Aguardando minha resposta</button>
        <button class="tab" data-f="concluida"><i class="fa-solid fa-circle-check"></i> Concluídas</button>
        <button class="tab" data-f="todas"><i class="fa-solid fa-list"></i> Todas</button>
      </div>
      <div id="sp-lista"><div class="loading"><i class="fa-solid fa-spinner spin"></i></div></div>
    </div></div>`);

  const $ = (id) => document.getElementById(id);

  async function verificar() {
    const st = await API.get("/api/suporte/status").catch(() => ({ configurado: false }));
    const aviso = $("sp-aviso");
    if (!st.configurado || !st.conectado) {
      aviso.hidden = false;
      aviso.innerHTML = !st.configurado
        ? `<i class="fa-solid fa-circle-info"></i> O suporte ainda não foi configurado. O administrador deve preencher
           <b>Configurações → Suporte DevSystem</b> com o endereço e a chave fornecidos pela DevSystem.`
        : `<i class="fa-solid fa-triangle-exclamation"></i> ${esc(st.erro || "Sem conexão com o suporte.")}`;
      $("sp-nova").disabled = true;
      $("sp-lista").innerHTML = `<div class="empty"><i class="fa-solid fa-headset"></i>Sem conexão com o suporte</div>`;
      return false;
    }
    return true;
  }

  async function carregar() {
    try { lista = await API.get("/api/suporte/chamados"); }
    catch (e) { $("sp-lista").innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${esc(e.message)}</div>`; return; }
    desenhar();
  }

  function desenhar() {
    const filtrada = lista.filter((x) => filtro === "todas" ? true
      : filtro === "abertas" ? !["concluida", "cancelada"].includes(x.status)
      : filtro === "aguardando_cliente" ? PRECISA_VOCE.includes(x.status) : x.status === filtro);
    const alvo = $("sp-lista");
    if (!filtrada.length) {
      alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-inbox"></i>Nenhuma OS ${filtro === "abertas" ? "em aberto" : "aqui"}.
        <div style="margin-top:8px"><button class="btn btn--ghost btn--sm" onclick="document.getElementById('sp-nova').click()">Abrir uma OS</button></div></div>`;
      return;
    }
    alvo.innerHTML = `<div class="table-wrap"><table class="data">
      <thead><tr><th>Nº</th><th>Assunto</th><th>Departamento</th><th>Prioridade</th><th>Status</th><th>Atualizada</th><th></th></tr></thead>
      <tbody>${filtrada.map((x) => `<tr style="${x.lido_cliente ? "" : "font-weight:600"}">
        <td>#${x.id} ${x.lido_cliente ? "" : `<span class="badge badge--danger" title="Resposta nova da DevSystem">nova</span>`}</td>
        <td>${esc(x.titulo)}<div class="cel-atualizado">${x.mensagens} mensagem(ns) · aberta por ${esc(x.solicitante_nome || "—")}</div></td>
        <td>${esc(x.departamento || "—")}</td>
        <td>${PRIORIDADE[x.prioridade] || x.prioridade}</td>
        <td>${badge(x.status)}${x.previsao ? `<div class="cel-atualizado">previsão ${fmt.data(x.previsao)}</div>` : ""}</td>
        <td><span class="cel-atualizado">${quando(x.atualizado_em)}</span></td>
        <td class="text-right"><button class="btn btn--ghost btn--sm" onclick="window.__sp.abrir(${x.id})"><i class="fa-solid fa-eye"></i> Abrir</button></td>
      </tr>`).join("")}</tbody></table></div>`;
  }

  // Reduz a imagem (máx. 1600 px, JPEG) antes de enviar
  function lerImagem(file) {
    return new Promise((ok) => {
      const fr = new FileReader();
      fr.onload = () => {
        const img = new Image();
        img.onload = () => {
          const k = Math.min(1, 1600 / Math.max(img.width, img.height));
          const cv = document.createElement("canvas");
          cv.width = Math.round(img.width * k); cv.height = Math.round(img.height * k);
          cv.getContext("2d").drawImage(img, 0, 0, cv.width, cv.height);
          ok({ nome: file.name, dados: cv.toDataURL("image/jpeg", 0.82) });
        };
        img.onerror = () => ok(null);
        img.src = fr.result;
      };
      fr.readAsDataURL(file);
    });
  }
  const lerArquivos = async (input) => (await Promise.all([...(input.files || [])].slice(0, 3).map(lerImagem))).filter(Boolean);
  const anexosHtml = (l) => (l && l.length ? `<div class="sp-anexos">${l.map((a) => `<a href="${a.dados}" target="_blank" title="${esc(a.nome)}"><img src="${a.dados}" alt=""></a>`).join("")}</div>` : "");

  async function nova() {
    try { deps = await API.get("/api/suporte/departamentos"); } catch (e) { toast(e.message, "error"); return; }
    Modal.abrir(`<i class="fa-solid fa-headset"></i> Nova OS de suporte`, `
      <p class="text-muted" style="margin-top:0">A OS vai para a DevSystem. Você acompanha o andamento e as respostas nesta tela.</p>
      <div class="form-grid">
        <div class="field"><label>Departamento *</label><select id="sp-dep">
          ${deps.map((d) => `<option value="${d.id}">${esc(d.nome)}</option>`).join("")}</select></div>
        <div class="field"><label>Prioridade</label><select id="sp-prio">
          <option value="baixa">Baixa</option><option value="normal" selected>Normal</option>
          <option value="alta">Alta</option><option value="urgente">Urgente — o sistema parou</option></select></div>
        <div class="field col-2"><label>Assunto *</label><input id="sp-titulo" maxlength="160" placeholder="Ex.: Erro ao imprimir a OS / Quero um relatório de comissões"></div>
        <div class="field col-2"><label>Descreva o pedido *</label>
          <textarea id="sp-desc" rows="6" placeholder="O que aconteceu ou o que você precisa? Se for um erro: em qual tela, o que você clicou e a mensagem que apareceu."></textarea></div>
        <div class="field col-2"><label>Prints da tela <span class="text-muted" style="font-weight:400">(até 3 imagens, opcional)</span></label>
          <input type="file" id="sp-arq" accept="image/*" multiple></div>
      </div>`,
      `<button class="btn btn--ghost" onclick="Modal.fechar()">Cancelar</button>
       <button class="btn btn--primary" id="sp-enviar"><i class="fa-solid fa-paper-plane"></i> Enviar para a DevSystem</button>`, true);
    $("sp-enviar").onclick = async (ev) => {
      const btn = ev.currentTarget;
      const titulo = $("sp-titulo").value.trim(), descricao = $("sp-desc").value.trim();
      if (!titulo) { toast("Informe o assunto", "warning"); return; }
      if (!descricao) { toast("Descreva o pedido", "warning"); return; }
      btn.disabled = true;
      try {
        const r = await API.post("/api/suporte/chamados", { departamento_id: Number($("sp-dep").value), prioridade: $("sp-prio").value,
          titulo, descricao, anexos: await lerArquivos($("sp-arq")) });
        Modal.fechar();
        toast(`OS #${r.id} enviada para a DevSystem`);
        carregar();
      } catch (e) { toast(e.message, "error"); btn.disabled = false; }
    };
  }

  async function abrir(id) {
    let ch;
    try { ch = await API.get(`/api/suporte/chamados/${id}`); } catch (e) { toast(e.message, "error"); return; }
    const fechada = ch.status === "cancelada";
    const podeEncerrar = !fechada && ch.status !== "concluida";
    Modal.abrir(`<i class="fa-solid fa-headset"></i> OS #${ch.id} — ${esc(ch.titulo)}`, `
      <div class="sp-info">
        ${badge(ch.status)} <span class="badge">${esc(ch.departamento || "—")}</span>
        <span class="badge">Prioridade ${PRIORIDADE[ch.prioridade] || ch.prioridade}</span>
        ${ch.previsao ? `<span class="badge badge--info">Previsão ${fmt.data(ch.previsao)}</span>` : ""}
        <span class="text-muted" style="margin-left:auto;font-size:12px">Aberta em ${quando(ch.criado_em)} por ${esc(ch.solicitante_nome || "—")}</span>
      </div>
      ${ch.status === "resolvida" ? `<div class="sp-aviso" style="background:#dcfce7;color:#166534"><i class="fa-solid fa-circle-check"></i>
        A DevSystem marcou esta OS como <b>resolvida</b>. Se está tudo certo, clique em <b>Encerrar OS</b>.
        Se não resolveu, responda abaixo e ela volta para análise.</div>` : ""}
      <div class="sp-descricao">${esc(ch.descricao).replace(/\n/g, "<br>")}</div>
      <div class="sp-conversa">${(ch.mensagens || []).map((m) => `
        <div class="sp-msg sp-msg--${m.autor === "cliente" ? "eu" : m.autor}">
          <div class="sp-msg-cab"><b>${m.autor === "admin" ? `<i class="fa-solid fa-headset"></i> DevSystem${m.autor_nome ? " — " + esc(m.autor_nome) : ""}`
            : m.autor === "sistema" ? `<i class="fa-solid fa-gear"></i> Atualização` : `<i class="fa-solid fa-user"></i> ${esc(m.autor_nome || "Você")}`}</b>
            <span>${quando(m.criado_em)}</span></div>
          <div>${esc(m.texto).replace(/\n/g, "<br>")}</div>${anexosHtml(m.anexos)}
        </div>`).join("") || `<div class="text-muted" style="text-align:center;padding:12px">Ainda sem respostas. A DevSystem vai responder por aqui.</div>`}
      </div>
      ${fechada ? `<p class="text-muted">Esta OS foi cancelada. Se precisar, abra uma nova OS.</p>` : `
      <div class="field" style="margin-top:12px"><label>${ch.status === "concluida" ? "Responder (reabre a OS)" : ch.status === "resolvida" ? "Não resolveu? Responda (a OS volta para análise)" : "Responder"}</label>
        <textarea id="sp-resp" rows="3" placeholder="Escreva sua mensagem…"></textarea></div>
      <div class="field"><input type="file" id="sp-resp-arq" accept="image/*" multiple></div>`}`,
      `${podeEncerrar ? `<button class="btn btn--success" id="sp-encerrar" style="margin-right:auto"><i class="fa-solid fa-circle-check"></i> Encerrar OS</button>` : ""}
       <button class="btn btn--ghost" onclick="Modal.fechar()">Fechar</button>
       ${fechada ? "" : `<button class="btn btn--primary" id="sp-resp-enviar"><i class="fa-solid fa-paper-plane"></i> Enviar</button>`}`, true);
    const be = $("sp-encerrar");
    if (be) be.onclick = async () => {
      if (!confirm(`Encerrar a OS #${id}? Faça isso quando o pedido estiver resolvido.`)) return;
      be.disabled = true;
      try {
        await API.post(`/api/suporte/chamados/${id}/encerrar`, {});
        toast(`OS #${id} encerrada`);
        Modal.fechar(); carregar();
      } catch (e) { toast(e.message, "error"); be.disabled = false; }
    };
    const conv = document.querySelector(".sp-conversa"); if (conv) conv.scrollTop = conv.scrollHeight;
    window.SuporteAviso?.atualizar();
    const btn = $("sp-resp-enviar");
    if (btn) btn.onclick = async () => {
      const texto = $("sp-resp").value.trim();
      const anexos = await lerArquivos($("sp-resp-arq"));
      if (!texto && !anexos.length) { toast("Escreva a mensagem", "warning"); return; }
      btn.disabled = true;
      try {
        await API.post(`/api/suporte/chamados/${id}/mensagens`, { texto, anexos });
        toast("Mensagem enviada");
        abrir(id); carregar();
      } catch (e) { toast(e.message, "error"); btn.disabled = false; }
    };
    carregar();
  }

  $("sp-tabs").addEventListener("click", (e) => {
    const b = e.target.closest(".tab"); if (!b) return;
    document.querySelectorAll("#sp-tabs .tab").forEach((t) => t.classList.toggle("active", t === b));
    filtro = b.dataset.f; desenhar();
  });
  $("sp-nova").onclick = nova;
  window.__sp = { abrir };
  window.__recarregarIntervalo = 60000;
  let conectado = false;
  window.__recarregar = () => (!conectado || document.querySelector(".modal-backdrop.open") ? null : carregar());

  conectado = await verificar();
  if (conectado) {
    await carregar();
    // Veio da notificação (?abrir=<id>): abre a OS direto
    const abrirId = parseInt(new URLSearchParams(location.search).get("abrir"));
    if (abrirId) { history.replaceState(null, "", location.pathname); abrir(abrirId); }
  }
})();
