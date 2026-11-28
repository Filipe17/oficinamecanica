/* =======================================================================
   notas_fiscais.js — Emissão de NF-e (peças) e NFS-e (serviços) por OS.
   A nota nasce da OS finalizada. Cada OS pode ter uma NF-e e/ou uma NFS-e.
   ======================================================================= */
(async () => {
  await Layout.iniciar("notas_fiscais", "Notas Fiscais");

  const soLeitura = (Layout.permissoes?.notas_fiscais || 0) < 2
    && Layout.usuario?.perfil !== "administrador";

  const STATUS = {
    autorizada: { tom: "success", txt: "Autorizada" },
    processando: { tom: "info", txt: "Processando" },
    pendente: { tom: "warning", txt: "Pendente" },
    rejeitada: { tom: "danger", txt: "Rejeitada" },
    cancelada: { tom: "muted", txt: "Cancelada" },
    erro: { tom: "danger", txt: "Erro" },
  };

  const brasilnfe = Layout.config?.fiscal_provedor === "brasilnfe";
  const podeCancelar = ["administrador", "gerente"].includes(Layout.usuario?.perfil);
  const ROTULO = { nfce: "NFC-e", nfe: "NF-e", nfse: "NFS-e" };
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);

  const hojeISO = () => new Date().toISOString().slice(0, 10);
  const primeiroDiaMes = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`; };

  Layout.set(`
    <div class="page-head">
      <div><h1>Notas Fiscais</h1><p>${brasilnfe
        ? "Emita NFC-e (cupom fiscal das peças) e NFS-e (serviços) pela BrasilNFe a partir dos orçamentos finalizados"
        : "Emita NF-e (peças) e NFS-e (serviços) a partir das OS finalizadas"}</p></div>
    </div>

    <div class="card" style="margin-bottom:16px"><div class="card__body">
      <div class="toolbar" style="gap:8px;flex-wrap:wrap;align-items:flex-end">
        <div><label style="display:block;font-size:12px;color:var(--muted)">Exportar XMLs — De</label>
          <input type="date" id="nf-exp-inicio" value="${primeiroDiaMes()}"></div>
        <div><label style="display:block;font-size:12px;color:var(--muted)">Até</label>
          <input type="date" id="nf-exp-fim" value="${hojeISO()}"></div>
        <div><label style="display:block;font-size:12px;color:var(--muted)">Tipo</label>
          <select id="nf-exp-tipo"><option value="">Todas</option><option value="nfce">NFC-e</option><option value="nfe">NF-e</option><option value="nfse">NFS-e</option></select></div>
        <button class="btn btn--ghost btn--sm" id="nf-exp-baixar"><i class="fa-solid fa-file-zipper"></i> Baixar XMLs (zip)</button>
        <span id="nf-exp-info" class="text-muted" style="font-size:12px"></span>
      </div>
      <p class="text-muted" style="margin:8px 0 0;font-size:12px">Baixa os XMLs das notas autorizadas do período, para enviar ao contador (SPED).</p>
    </div></div>

    <div class="card"><div class="card__body" id="nf-tabela">
      <div class="loading"><i class="fa-solid fa-spinner spin"></i></div>
    </div></div>
  `);

  // Exportação de XMLs
  async function atualizarInfoExport() {
    try {
      const ini = document.getElementById("nf-exp-inicio").value;
      const fim = document.getElementById("nf-exp-fim").value;
      const tipo = document.getElementById("nf-exp-tipo").value;
      const r = await API.get(`/api/notas/exportar?inicio=${ini}&fim=${fim}&tipo=${tipo}`);
      const info = document.getElementById("nf-exp-info");
      info.textContent = r.total
        ? `${r.com_xml} de ${r.total} nota(s) com XML — total ${fmt.moeda(r.valor_total)}`
        : "Nenhuma nota autorizada no período";
    } catch (_) {}
  }
  ["nf-exp-inicio", "nf-exp-fim", "nf-exp-tipo"].forEach((id) =>
    document.getElementById(id).addEventListener("change", atualizarInfoExport));
  document.getElementById("nf-exp-baixar").onclick = () => {
    const ini = document.getElementById("nf-exp-inicio").value;
    const fim = document.getElementById("nf-exp-fim").value;
    const tipo = document.getElementById("nf-exp-tipo").value;
    window.location.href = `/api/notas/exportar/zip?inicio=${ini}&fim=${fim}&tipo=${tipo}`;
  };
  atualizarInfoExport();

  function badge(nota) {
    const s = STATUS[nota.status] || { tom: "muted", txt: nota.status };
    const label = ROTULO[nota.tipo] || nota.tipo;
    const pdf = nota.pdf_url ? ` <a href="${esc(nota.pdf_url)}" target="_blank" title="Abrir PDF"><i class="fa-solid fa-file-pdf"></i></a>` : "";
    const consultar = brasilnfe && !soLeitura && nota.tipo === "nfse" && nota.status === "processando"
      ? ` <button class="icon-btn btn--sm" title="Consultar na prefeitura" onclick="window.__nf.consultar(${nota.id})"><i class="fa-solid fa-rotate"></i></button>` : "";
    const cancelar = brasilnfe && podeCancelar && nota.status === "autorizada"
      ? ` <button class="icon-btn btn--sm" title="Cancelar nota" onclick="window.__nf.cancelar(${nota.id}, '${label}')"><i class="fa-solid fa-ban"></i></button>` : "";
    const msg = nota.status !== "autorizada" && nota.mensagem
      ? `<div style="font-size:.72rem;color:var(--text-muted);max-width:320px">${esc(nota.mensagem)}</div>` : "";
    return `<span class="badge badge--${s.tom}" title="${esc(nota.mensagem || "")}">${label}: ${s.txt}${nota.numero ? " nº " + esc(nota.numero) : ""}</span>${pdf}${consultar}${cancelar}${msg}`;
  }

  async function carregar() {
    const alvo = document.getElementById("nf-tabela");
    alvo.innerHTML = `<div class="loading"><i class="fa-solid fa-spinner spin"></i></div>`;
    try {
      const r = await API.get("/api/notas");
      const lista = r.dados || [];
      if (!lista.length) {
        alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-inbox"></i>Nenhum orçamento finalizado para emitir nota</div>`;
        return;
      }
      alvo.innerHTML = `<div class="table-wrap"><table class="data">
        <thead><tr><th>Orçamento</th><th>Cliente</th><th>Data</th><th>Total</th><th>Notas</th><th></th></tr></thead>
        <tbody>${lista.map((o) => {
          const notas = o.notas || [];
          const valida = (n) => ["autorizada", "processando"].includes(n.status);
          const temNfe = notas.some((n) => ["nfe", "nfce"].includes(n.tipo) && valida(n));
          const temNfse = notas.some((n) => n.tipo === "nfse" && valida(n));
          const notasHtml = notas.length ? notas.map(badge).join(" ") : `<small class="text-muted">—</small>`;
          const numero = (o.numero || String(o.id)).replace(/^[A-Z]+-/, "");
          const acoes = soLeitura ? "" : `
            ${brasilnfe ? `<button class="btn btn--ghost btn--sm" onclick="window.__nf.emitir(${o.id}, 'nfce')" ${temNfe ? "disabled" : ""}
              title="Cupom fiscal das peças"><i class="fa-solid fa-receipt"></i> NFC-e</button>` : ""}
            <button class="btn btn--ghost btn--sm" onclick="window.__nf.emitir(${o.id}, 'nfe')" ${temNfe ? "disabled" : ""}>
              <i class="fa-solid fa-box"></i> NF-e</button>
            <button class="btn btn--ghost btn--sm" onclick="window.__nf.emitir(${o.id}, 'nfse')" ${temNfse ? "disabled" : ""}>
              <i class="fa-solid fa-screwdriver-wrench"></i> NFS-e</button>`;
          return `<tr>
            <td><b>${numero}</b></td>
            <td>${o.cliente_nome || "—"}</td>
            <td>${fmt.data(o.data)}</td>
            <td>${fmt.moeda(o.total)}</td>
            <td>${notasHtml}</td>
            <td class="text-right">${acoes}</td>
          </tr>`;
        }).join("")}</tbody></table></div>`;
    } catch (e) {
      alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${e.message}</div>`;
    }
  }

  window.__nf = {
    async emitir(oid, tipo) {
      const nome = { nfce: "NFC-e (cupom fiscal das peças)", nfe: "NF-e (peças)", nfse: "NFS-e (serviços)" }[tipo];
      if (!confirm(`Emitir ${nome} da OS?`)) return;
      try {
        const r = await API.post("/api/notas/emitir", { os_id: oid, tipo });
        if (r.status === "autorizada") {
          toast(`${nome} autorizada${r.numero ? " — nº " + r.numero : ""}`);
          if (r.pdf_url) window.open(r.pdf_url, "_blank");
        } else if (r.status === "processando") toast(r.mensagem || "Enviada — aguardando a prefeitura", "warning");
        else if (r.status === "nao_configurado") toast(r.mensagem || "Configure o gateway em Configurações", "warning");
        else if (r.status === "pendente") toast(r.mensagem || "Emissão pendente (gateway não configurado)", "warning");
        else toast(r.mensagem || `Status: ${r.status}`, r.ok ? "success" : "error");
        carregar();
      } catch (e) { toast(e.message, "error"); carregar(); }
    },
    async consultar(nid) {
      try {
        const r = await API.post(`/api/notas/${nid}/consultar`, {});
        toast(r.status === "autorizada" ? `NFS-e autorizada${r.numero ? " — nº " + r.numero : ""}` : (r.mensagem || r.status),
              r.status === "autorizada" ? "success" : "warning");
        carregar();
      } catch (e) { toast(e.message, "error"); }
    },
    async cancelar(nid, rotulo) {
      const just = prompt(`Cancelar ${rotulo}? Informe a justificativa (mínimo 15 caracteres).
` +
                          "NFC-e só pode ser cancelada até 30 minutos após a emissão; NF-e até 24 horas.");
      if (just === null) return;
      if (just.trim().length < 15) { toast("A justificativa precisa ter pelo menos 15 caracteres", "warning"); return; }
      try {
        const r = await API.post(`/api/notas/${nid}/cancelar`, { justificativa: just.trim() });
        toast(r.status === "cancelada" ? `${rotulo} cancelada` : (r.mensagem || "Cancelamento enviado"));
        carregar();
      } catch (e) { toast(e.message, "error"); }
    },
  };

  carregar();
})();
