/* =======================================================================
   financeiro.js — Contas a receber / a pagar + fluxo de caixa
   Baixa parcial + juros/multa + edição de lançamento.
   ======================================================================= */
(async () => {
  await Layout.iniciar("financeiro", "Financeiro");

  const FORMAS = ["pix", "cartao", "dinheiro", "boleto", "cheque", "carne"];

  // Categorias para a DRE. As de "pagar" separam custo x despesa operacional;
  // as de "receber" são simples. O usuário pode deixar em "— sem categoria —".
  const CATEGORIAS = {
    pagar: [
      "Custo - Peças/Mercadorias", "Custo - Serviços de terceiros",
      "Despesa - Aluguel", "Despesa - Pessoal/Salários", "Despesa - Água/Luz/Telefone",
      "Despesa - Impostos/Taxas", "Despesa - Manutenção", "Despesa - Marketing",
      "Despesa - Financeira (juros/tarifas)", "Despesa - Outras",
    ],
    receber: [
      "Receita - Serviços", "Receita - Peças/Mercadorias", "Receita - Outras",
    ],
  };
  let tipo = "receber";
  let clientes = [], fornecedores = [];
  try {
    const [rc, rf] = await Promise.all([
      API.get("/api/clientes?por_pagina=1000&ordem=nome"),
      API.get("/api/fornecedores"),
    ]);
    clientes = rc.dados || [];
    fornecedores = rf.dados || rf || [];
  } catch (_) {}

  // Guarda os lançamentos carregados para o form de baixa/edição consultar.
  let cache = [];

  const num = (v) => (parseFloat(v) || 0);
  const totalDevido = (f) => num(f.valor) + num(f.juros) + num(f.multa);
  const restante = (f) => Math.max(totalDevido(f) - num(f.valor_pago), 0);

  Layout.set(`
    <div class="page-head">
      <div><h1>Financeiro</h1><p>Contas a receber, a pagar e fluxo de caixa</p></div>
      <button class="btn btn--primary" id="fin-novo"><i class="fa-solid fa-plus"></i> Novo lançamento</button>
    </div>
    <div class="tabs" id="fin-tabs">
      <button class="tab active" data-tipo="receber"><i class="fa-solid fa-hand-holding-dollar"></i> Contas a receber</button>
      <button class="tab" data-tipo="pagar"><i class="fa-solid fa-file-invoice-dollar"></i> Contas a pagar</button>
      ${["administrador", "gerente", "financeiro"].includes(Layout.usuario?.perfil)
        ? `<button class="tab" data-tipo="projecao"><i class="fa-solid fa-chart-line"></i> Fluxo projetado</button>
           <button class="tab" data-tipo="conciliacao"><i class="fa-solid fa-building-columns"></i> Conciliação</button>` : ""}
    </div>
    <div class="fin-totais stat-grid" id="fin-totais"></div>
    <div class="card"><div class="card__body" id="fin-tabela">
      <div class="loading"><i class="fa-solid fa-spinner spin"></i></div>
    </div></div>
  `);

  document.getElementById("fin-novo").onclick = () => abrirForm();
  document.getElementById("fin-tabs").addEventListener("click", (e) => {
    const b = e.target.closest(".tab"); if (!b) return;
    document.querySelectorAll("#fin-tabs .tab").forEach((t) => t.classList.remove("active"));
    b.classList.add("active"); tipo = b.dataset.tipo;
    // O formulário de lançamento depende de receber/pagar: some na aba de projeção.
    document.getElementById("fin-novo").style.display = ["projecao", "conciliacao"].includes(tipo) ? "none" : "";
    carregar();
  });

  // -------------------------------------------------------------------------
  // Fluxo de caixa projetado: o que falta receber/pagar por data, com saldo
  // acumulado a partir do saldo atual informado (salvo no navegador).
  // -------------------------------------------------------------------------
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
  const proj = {
    dias: Number(localStorage.getItem("fin_proj_dias")) || 30,
    saldo: num(localStorage.getItem("fin_proj_saldo")),
    atrasados: localStorage.getItem("fin_proj_atrasados") !== "0",
    dados: null,
  };

  async function carregarProjecao() {
    const alvo = document.getElementById("fin-tabela");
    alvo.innerHTML = `<div class="loading"><i class="fa-solid fa-spinner spin"></i></div>`;
    document.getElementById("fin-totais").innerHTML = "";
    try {
      proj.dados = await API.get(`/api/financeiro/projecao?dias=${proj.dias}`);
      desenharProjecao();
    } catch (e) {
      alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${esc(e.message)}</div>`;
    }
  }

  function desenharProjecao() {
    const r = proj.dados; if (!r) return;
    const atr = r.atrasados || { receber: 0, pagar: 0, qtd: 0 };
    const linhas = [];
    if (proj.atrasados && (atr.receber || atr.pagar)) {
      linhas.push({ data: null, entradas: atr.receber, saidas: atr.pagar, itens: [], atrasado: true });
    }
    linhas.push(...(r.dias_mov || []));

    let acumulado = proj.saldo, menor = { valor: proj.saldo, data: r.hoje };
    linhas.forEach((l) => {
      acumulado += num(l.entradas) - num(l.saidas);
      l.acumulado = acumulado;
      if (acumulado < menor.valor) menor = { valor: acumulado, data: l.data || r.hoje };
    });
    const entradas = linhas.reduce((s, l) => s + num(l.entradas), 0);
    const saidas = linhas.reduce((s, l) => s + num(l.saidas), 0);
    const final = proj.saldo + entradas - saidas;
    const corValor = (v) => v < 0 ? "color:var(--danger,#ef4444);font-weight:700" : "";

    document.getElementById("fin-totais").innerHTML = `
      <div class="stat stat--success"><div class="stat__icon"><i class="fa-solid fa-arrow-down"></i></div>
        <div class="stat__body"><div class="stat__value">${fmt.moeda(entradas)}</div><div class="stat__label">A receber no período</div></div></div>
      <div class="stat stat--danger"><div class="stat__icon"><i class="fa-solid fa-arrow-up"></i></div>
        <div class="stat__body"><div class="stat__value">${fmt.moeda(saidas)}</div><div class="stat__label">A pagar no período</div></div></div>
      <div class="stat ${final < 0 ? "stat--danger" : "stat--info"}"><div class="stat__icon"><i class="fa-solid fa-scale-balanced"></i></div>
        <div class="stat__body"><div class="stat__value" style="${corValor(final)}">${fmt.moeda(final)}</div><div class="stat__label">Saldo previsto em ${fmt.data(r.fim)}</div></div></div>
      <div class="stat ${menor.valor < 0 ? "stat--danger" : "stat--warning"}"><div class="stat__icon"><i class="fa-solid fa-arrow-trend-down"></i></div>
        <div class="stat__body"><div class="stat__value" style="${corValor(menor.valor)}">${fmt.moeda(menor.valor)}</div><div class="stat__label">Menor saldo (${fmt.data(menor.data)})</div></div></div>`;

    const detalhe = (l) => l.itens.map((i) => `
      <div style="display:flex;justify-content:space-between;gap:1rem;font-size:.8rem;padding:2px 0">
        <span><i class="fa-solid ${i.origem === "cheque" ? "fa-money-check" : "fa-file-invoice-dollar"}" style="color:var(--text-muted);margin-right:4px"></i>
          ${esc(i.descricao)}${i.nome ? ` <span class="muted">· ${esc(i.nome)}</span>` : ""}${i.parcial ? ` <span class="badge badge--warning">restante</span>` : ""}</span>
        <span style="white-space:nowrap;color:${i.tipo === "receber" ? "var(--success,#16a34a)" : "var(--danger,#ef4444)"}">
          ${i.tipo === "receber" ? "+" : "−"} ${fmt.moeda(i.valor)}</span>
      </div>`).join("");

    document.getElementById("fin-tabela").innerHTML = `
      <div class="toolbar" style="flex-wrap:wrap;gap:.75rem;align-items:flex-end">
        <div class="field" style="margin:0"><label>Período</label>
          <div style="display:flex;gap:.3rem">${[30, 60, 90].map((d) =>
            `<button class="btn btn--sm ${proj.dias === d ? "btn--primary" : "btn--outline"}" data-proj-dias="${d}">${d} dias</button>`).join("")}</div></div>
        <div class="field" style="margin:0;max-width:200px"><label>Saldo atual em caixa/banco (R$)</label>
          <input type="number" step="0.01" id="proj-saldo" value="${proj.saldo || ""}" placeholder="0,00"></div>
        <label style="display:flex;align-items:center;gap:.4rem;font-size:.85rem;padding-bottom:.45rem">
          <input type="checkbox" id="proj-atrasados" ${proj.atrasados ? "checked" : ""}>
          Incluir atrasados${atr.qtd ? ` (${atr.qtd}: +${fmt.moeda(atr.receber)} / −${fmt.moeda(atr.pagar)})` : ""}</label>
      </div>
      ${linhas.length ? `<div class="table-wrap"><table class="data">
        <thead><tr><th>Data</th><th class="text-right">Entradas</th><th class="text-right">Saídas</th>
          <th class="text-right">Saldo do dia</th><th class="text-right">Saldo acumulado</th></tr></thead>
        <tbody>${linhas.map((l, idx) => {
          const dia = num(l.entradas) - num(l.saidas);
          return `<tr ${l.itens.length ? `data-proj-linha="${idx}" style="cursor:pointer" title="Clique para ver os lançamentos"` : ""}>
            <td>${l.atrasado ? `<span class="badge badge--danger">Atrasados</span>`
              : `<b>${fmt.data(l.data)}</b>${l.data === r.hoje ? ` <span class="badge badge--info">hoje</span>` : ""}
                 ${l.itens.length ? `<small class="muted"> · ${l.itens.length} lanç. <i class="fa-solid fa-chevron-down"></i></small>` : ""}`}</td>
            <td class="text-right" style="color:var(--success,#16a34a)">${num(l.entradas) ? fmt.moeda(l.entradas) : "-"}</td>
            <td class="text-right" style="color:var(--danger,#ef4444)">${num(l.saidas) ? fmt.moeda(l.saidas) : "-"}</td>
            <td class="text-right" style="${corValor(dia)}">${fmt.moeda(dia)}</td>
            <td class="text-right" style="${corValor(l.acumulado)}"><b>${fmt.moeda(l.acumulado)}</b></td>
          </tr>
          ${l.itens.length ? `<tr data-proj-det="${idx}" style="display:none"><td colspan="5" style="background:var(--bg-alt,#f8f9fa)">${detalhe(l)}</td></tr>` : ""}`;
        }).join("")}</tbody></table></div>`
      : `<div class="empty"><i class="fa-solid fa-calendar-check"></i>Nenhuma conta ou cheque previsto nos próximos ${r.dias} dias</div>`}
      <p class="muted" style="font-size:.75rem;margin-top:.75rem">
        Considera contas em aberto pelo vencimento (valor restante, com juros/multa) e cheques ainda não compensados pela data "bom para".
        Vendas futuras e recebimentos de cartão já baixados não entram.</p>`;

    const alvo = document.getElementById("fin-tabela");
    alvo.querySelectorAll("[data-proj-dias]").forEach((b) => b.onclick = () => {
      proj.dias = Number(b.dataset.projDias); localStorage.setItem("fin_proj_dias", proj.dias); carregarProjecao();
    });
    const inpSaldo = document.getElementById("proj-saldo");
    inpSaldo.onchange = () => {
      proj.saldo = num(inpSaldo.value); localStorage.setItem("fin_proj_saldo", proj.saldo); desenharProjecao();
    };
    document.getElementById("proj-atrasados").onchange = (e) => {
      proj.atrasados = e.target.checked; localStorage.setItem("fin_proj_atrasados", proj.atrasados ? "1" : "0"); desenharProjecao();
    };
    alvo.querySelectorAll("[data-proj-linha]").forEach((tr) => tr.onclick = () => {
      const det = alvo.querySelector(`[data-proj-det="${tr.dataset.projLinha}"]`);
      if (det) det.style.display = det.style.display === "none" ? "" : "none";
    });
  }

  // -------------------------------------------------------------------------
  // Conciliação bancária: importa o extrato OFX e casa cada transação com um
  // lançamento já baixado no financeiro.
  // -------------------------------------------------------------------------
  const CONC = "/api/financeiro/conciliacao";
  const conc = { extratoId: null };
  const podeExcluirExtrato = ["administrador", "gerente"].includes(Layout.usuario?.perfil);

  // Bancos brasileiros costumam gerar OFX em Windows-1252: decodifica certo os acentos
  async function lerArquivoOfx(arquivo) {
    const buf = await arquivo.arrayBuffer();
    const cabecalho = new TextDecoder("ascii").decode(buf.slice(0, 400)).toUpperCase();
    if (/CHARSET:\s*1252|ENCODING:\s*USASCII|ISO-8859/.test(cabecalho)) return new TextDecoder("windows-1252").decode(buf);
    try { return new TextDecoder("utf-8", { fatal: true }).decode(buf); }
    catch (_) { return new TextDecoder("windows-1252").decode(buf); }
  }

  async function carregarConciliacao() {
    const alvo = document.getElementById("fin-tabela");
    document.getElementById("fin-totais").innerHTML = "";
    alvo.innerHTML = `<div class="loading"><i class="fa-solid fa-spinner spin"></i></div>`;
    let extratos = [];
    try { extratos = (await API.get(`${CONC}/extratos`)).dados || []; }
    catch (e) { alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${esc(e.message)}</div>`; return; }
    if (conc.extratoId && !extratos.some((x) => x.id === conc.extratoId)) conc.extratoId = null;
    if (!conc.extratoId && extratos.length) conc.extratoId = extratos[0].id;

    alvo.innerHTML = `
      <div class="toolbar" style="flex-wrap:wrap;gap:.75rem;align-items:flex-end">
        <div class="field" style="margin:0"><label>Importar extrato do banco (.ofx)</label>
          <div style="display:flex;gap:.4rem">
            <input type="file" id="conc-arquivo" accept=".ofx,.OFX">
            <button class="btn btn--primary btn--sm" id="conc-importar"><i class="fa-solid fa-file-import"></i> Importar</button>
          </div></div>
        ${extratos.length ? `<div class="field" style="margin:0;min-width:320px"><label>Extrato</label>
          <select id="conc-extrato">${extratos.map((x) => `<option value="${x.id}" ${x.id === conc.extratoId ? "selected" : ""}>
            ${fmt.data(x.inicio)} a ${fmt.data(x.fim)} · conta ${esc(x.conta)} · ${x.pendentes} pendente(s) de ${x.total}</option>`).join("")}
          </select></div>` : ""}
      </div>
      <p class="muted" style="font-size:.78rem;margin:.25rem 0 1rem">
        No internet banking, exporte o extrato no formato <b>OFX</b> (às vezes chamado "Money" ou "Quicken").
        Reimportar o mesmo arquivo não duplica transações.</p>
      <div id="conc-corpo">${extratos.length ? `<div class="loading"><i class="fa-solid fa-spinner spin"></i></div>`
        : `<div class="empty"><i class="fa-solid fa-building-columns"></i>Nenhum extrato importado ainda</div>`}</div>`;

    document.getElementById("conc-importar").onclick = async () => {
      const arq = document.getElementById("conc-arquivo").files[0];
      if (!arq) { toast("Selecione o arquivo .ofx", "warning"); return; }
      try {
        const r = await API.post(`${CONC}/importar`, { arquivo: arq.name, conteudo: await lerArquivoOfx(arq) });
        toast(r.novos ? `${r.novos} transação(ões) importada(s)${r.repetidos ? ` · ${r.repetidos} já existiam` : ""}` : r.msg,
              r.novos ? "success" : "warning");
        if (r.extrato_id) conc.extratoId = r.extrato_id;
        carregarConciliacao();
      } catch (e) { toast(e.message, "error"); }
    };
    const sel = document.getElementById("conc-extrato");
    if (sel) sel.onchange = () => { conc.extratoId = Number(sel.value); desenharExtrato(); };
    if (conc.extratoId) desenharExtrato();
  }

  async function desenharExtrato() {
    const corpo = document.getElementById("conc-corpo");
    let r;
    try { r = await API.get(`${CONC}/extratos/${conc.extratoId}`); }
    catch (e) { corpo.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
    const s = r.resumo, e = r.extrato;
    document.getElementById("fin-totais").innerHTML = `
      <div class="stat stat--info"><div class="stat__icon"><i class="fa-solid fa-list"></i></div>
        <div class="stat__body"><div class="stat__value">${s.total}</div><div class="stat__label">Transações no extrato</div></div></div>
      <div class="stat stat--success"><div class="stat__icon"><i class="fa-solid fa-circle-check"></i></div>
        <div class="stat__body"><div class="stat__value">${s.conciliadas}</div><div class="stat__label">Conciliadas${s.ignoradas ? ` · ${s.ignoradas} ignorada(s)` : ""}</div></div></div>
      <div class="stat ${s.pendentes ? "stat--warning" : "stat--success"}"><div class="stat__icon"><i class="fa-solid fa-hourglass-half"></i></div>
        <div class="stat__body"><div class="stat__value">${s.pendentes}</div><div class="stat__label">Pendentes${s.com_sugestao ? ` · ${s.com_sugestao} com sugestão` : ""}</div></div></div>
      ${e.saldo_final != null ? `<div class="stat stat--info"><div class="stat__icon"><i class="fa-solid fa-building-columns"></i></div>
        <div class="stat__body"><div class="stat__value">${fmt.moeda(e.saldo_final)}</div><div class="stat__label">Saldo no banco em ${fmt.data(e.fim)}</div></div></div>` : ""}`;

    const situacao = (t) => {
      if (t.status === "conciliada") return `<span class="badge badge--success"><i class="fa-solid fa-check"></i> conciliada</span>
        <small>${esc(t.fin_descricao || "")} · ${fmt.moeda(t.fin_valor)} · pago em ${fmt.data(String(t.fin_pago_em || "").slice(0, 10))}</small>`;
      if (t.status === "ignorada") return `<span class="badge">ignorada</span>`;
      if (t.sugestao) return `<span class="badge badge--info">sugestão</span>
        <small>${esc(t.sugestao.descricao || "")}${t.sugestao.nome ? ` · ${esc(t.sugestao.nome)}` : ""} · pago em
        ${fmt.data(String(t.sugestao.pago_em).slice(0, 10))}${t.sugestao.dias ? ` (${t.sugestao.dias} dia(s) de diferença)` : ""}</small>`;
      return `<span class="badge badge--warning">sem correspondência</span>`;
    };
    const acoes = (t) => t.status !== "pendente"
      ? `<button class="btn btn--sm btn--ghost" data-acao="desfazer" data-id="${t.id}"><i class="fa-solid fa-rotate-left"></i> Desfazer</button>`
      : `${t.sugestao ? `<button class="btn btn--sm btn--success" data-acao="confirmar" data-id="${t.id}" data-fin="${t.sugestao.id}" title="Confirmar sugestão"><i class="fa-solid fa-check"></i></button>` : ""}
         <button class="btn btn--sm btn--outline" data-acao="escolher" data-id="${t.id}" title="Escolher lançamento"><i class="fa-solid fa-magnifying-glass"></i></button>
         <button class="btn btn--sm btn--outline" data-acao="criar" data-id="${t.id}" title="Criar lançamento a partir desta transação"><i class="fa-solid fa-plus"></i></button>
         <button class="btn btn--sm btn--ghost" data-acao="ignorar" data-id="${t.id}" title="Ignorar (ex.: transferência entre contas)"><i class="fa-solid fa-eye-slash"></i></button>`;

    corpo.innerHTML = `
      <div style="display:flex;gap:.5rem;justify-content:flex-end;margin-bottom:.5rem">
        ${s.com_sugestao ? `<button class="btn btn--primary btn--sm" id="conc-auto"><i class="fa-solid fa-wand-magic-sparkles"></i> Conciliar ${s.com_sugestao} sugestão(ões)</button>` : ""}
        ${podeExcluirExtrato ? `<button class="btn btn--ghost btn--sm" id="conc-excluir"><i class="fa-solid fa-trash"></i> Excluir extrato</button>` : ""}
      </div>
      <div class="table-wrap"><table class="data">
        <thead><tr><th>Data</th><th>Descrição no banco</th><th class="text-right">Valor</th><th>Situação</th><th class="text-right">Ações</th></tr></thead>
        <tbody>${r.transacoes.map((t) => `<tr>
          <td>${fmt.data(t.data)}</td>
          <td>${esc(t.descricao || "-")}</td>
          <td class="text-right" style="white-space:nowrap;color:${t.valor > 0 ? "var(--success,#16a34a)" : "var(--danger,#ef4444)"}">
            ${t.valor > 0 ? "+" : "−"} ${fmt.moeda(Math.abs(t.valor))}</td>
          <td style="max-width:380px">${situacao(t)}</td>
          <td class="text-right" style="white-space:nowrap">${acoes(t)}</td></tr>`).join("")}
        </tbody></table></div>`;

    const porId = Object.fromEntries(r.transacoes.map((t) => [t.id, t]));
    const executar = async (url, corpoReq, msg) => {
      try { await API.post(url, corpoReq || {}); if (msg) toast(msg); Modal.fechar?.(); carregarConciliacao(); }
      catch (err) { toast(err.message, "error"); }
    };
    const auto = document.getElementById("conc-auto");
    if (auto) auto.onclick = async () => {
      try { const x = await API.post(`${CONC}/extratos/${conc.extratoId}/auto`, {}); toast(`${x.conciliadas} transação(ões) conciliada(s)`); carregarConciliacao(); }
      catch (err) { toast(err.message, "error"); }
    };
    const exc = document.getElementById("conc-excluir");
    if (exc) exc.onclick = async () => {
      if (!confirm("Excluir este extrato importado e suas conciliações? Os lançamentos do financeiro não são apagados.")) return;
      try { await API.del(`${CONC}/extratos/${conc.extratoId}`); conc.extratoId = null; toast("Extrato excluído"); carregarConciliacao(); }
      catch (err) { toast(err.message, "error"); }
    };
    corpo.querySelectorAll("[data-acao]").forEach((b) => b.onclick = () => {
      const t = porId[b.dataset.id], base = `${CONC}/transacoes/${t.id}`;
      if (b.dataset.acao === "confirmar") return executar(`${base}/conciliar`, { financeiro_id: Number(b.dataset.fin) }, "Transação conciliada");
      if (b.dataset.acao === "ignorar") return executar(`${base}/ignorar`, null, "Transação ignorada");
      if (b.dataset.acao === "desfazer") return executar(`${base}/desfazer`, null, "Conciliação desfeita");
      if (b.dataset.acao === "escolher") return escolherLancamento(t, base, executar);
      if (b.dataset.acao === "criar") return criarDoExtrato(t, base, executar);
    });
  }

  async function escolherLancamento(t, base, executar) {
    Modal.abrir("Escolher lançamento", `<div id="conc-cands"><div class="loading"><i class="fa-solid fa-spinner spin"></i></div></div>`,
      `<button class="btn btn--ghost" onclick="Modal.fechar()">Cancelar</button>`, true);
    try {
      const lista = (await API.get(`${base}/candidatos`)).dados || [];
      document.getElementById("conc-cands").innerHTML = `
        <p class="muted" style="font-size:.85rem">Transação de ${fmt.data(t.data)}: <b>${esc(t.descricao)}</b>
          ${t.valor > 0 ? "+" : "−"} ${fmt.moeda(Math.abs(t.valor))}. Mostrando ${t.valor > 0 ? "contas a receber" : "contas a pagar"}
          baixadas até 15 dias antes ou depois.</p>
        ${lista.length ? `<div class="table-wrap"><table class="data">
          <thead><tr><th>Lançamento</th><th>Pago em</th><th class="text-right">Valor pago</th><th></th></tr></thead>
          <tbody>${lista.map((f) => `<tr>
            <td>${esc(f.descricao || "-")}${f.nome ? ` <small class="muted">· ${esc(f.nome)}</small>` : ""}</td>
            <td>${fmt.data(String(f.pago_em).slice(0, 10))} <small class="muted">(${f.dias} dia(s))</small></td>
            <td class="text-right">${fmt.moeda(f.valor_pago)} ${f.valor_bate ? `<span class="badge badge--success">valor igual</span>` : `<span class="badge badge--warning">valor diferente</span>`}</td>
            <td class="text-right"><button class="btn btn--sm btn--primary" data-fin="${f.id}">Conciliar</button></td></tr>`).join("")}
          </tbody></table></div>`
        : `<div class="empty"><i class="fa-solid fa-inbox"></i>Nenhum lançamento baixado nesse período. Use "Criar lançamento".</div>`}`;
      document.querySelectorAll("#conc-cands [data-fin]").forEach((b) =>
        b.onclick = () => executar(`${base}/conciliar`, { financeiro_id: Number(b.dataset.fin) }, "Transação conciliada"));
    } catch (e) { document.getElementById("conc-cands").innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
  }

  function criarDoExtrato(t, base, executar) {
    const tp = t.valor > 0 ? "receber" : "pagar";
    Modal.abrir(`Criar lançamento ${tp === "receber" ? "a receber" : "a pagar"} já baixado`, `
      <div class="form-grid" id="conc-novo">
        <div class="field col-2"><label>Descrição</label><input name="descricao" value="${esc(t.descricao || "")}"></div>
        <div class="field"><label>Valor</label><input value="${fmt.moeda(Math.abs(t.valor))}" disabled></div>
        <div class="field"><label>Data</label><input value="${fmt.data(t.data)}" disabled></div>
        <div class="field col-2"><label>Categoria (DRE)</label><select name="categoria"><option value="">— sem categoria —</option>
          ${(CATEGORIAS[tp] || []).map((c) => `<option>${c}</option>`).join("")}</select></div>
        <div class="field col-2"><small class="muted">Use para movimentos que não estavam no sistema, como tarifas, juros, rendimentos ou pagamentos feitos direto no banco.</small></div>
      </div>`,
      `<button class="btn btn--ghost" onclick="Modal.fechar()">Cancelar</button>
       <button class="btn btn--primary" id="conc-novo-ok"><i class="fa-solid fa-check"></i> Criar e conciliar</button>`);
    document.getElementById("conc-novo-ok").onclick = () => {
      const campo = (n) => document.querySelector(`#conc-novo [name="${n}"]`);
      executar(`${base}/criar`, { descricao: campo("descricao").value.trim(), categoria: campo("categoria").value }, "Lançamento criado e conciliado");
    };
  }

  // Assinatura da última lista desenhada: a atualização automática só redesenha
  // quando algo mudou (antes trocava tudo por um spinner a cada 10 s = "piscar").
  let ultimaAssinatura = "";

  async function carregar(silencioso = false) {
    if (tipo === "projecao") return carregarProjecao();
    if (tipo === "conciliacao") return carregarConciliacao();
    const alvo = document.getElementById("fin-tabela");
    const tipoPedido = tipo;
    if (!silencioso) alvo.innerHTML = `<div class="loading"><i class="fa-solid fa-spinner spin"></i></div>`;
    try {
      const r = await API.get(`/api/financeiro?tipo=${tipo}`);
      if (tipoPedido !== tipo) return;  // trocou de aba durante a consulta
      const assinatura = tipo + JSON.stringify(r);
      if (silencioso && assinatura === ultimaAssinatura) return;  // nada mudou: não mexe na tela
      ultimaAssinatura = assinatura;
      const lista = r.dados || [], t = r.totais || {};
      cache = lista;
      document.getElementById("fin-totais").innerHTML = `
        <div class="stat stat--info"><div class="stat__icon"><i class="fa-solid fa-clock"></i></div>
          <div class="stat__body"><div class="stat__value">${fmt.moeda(t.aberto)}</div><div class="stat__label">Em aberto</div></div></div>
        <div class="stat stat--success"><div class="stat__icon"><i class="fa-solid fa-circle-check"></i></div>
          <div class="stat__body"><div class="stat__value">${fmt.moeda(t.pago)}</div><div class="stat__label">Baixado</div></div></div>
        <div class="stat stat--danger"><div class="stat__icon"><i class="fa-solid fa-triangle-exclamation"></i></div>
          <div class="stat__body"><div class="stat__value">${fmt.moeda(t.atrasado)}</div><div class="stat__label">Atrasado</div></div></div>`;

      if (!lista.length) { alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-inbox"></i>Nenhum lançamento</div>`; return; }
      const tom = { aberto: "info", parcial: "warning", pago: "success", atrasado: "danger" };
      const rotulo = { aberto: "aberto", parcial: "parcial", pago: "pago", atrasado: "atrasado" };
      alvo.innerHTML = `<div class="table-wrap"><table class="data">
        <thead><tr><th>Descrição</th><th>${tipo === "receber" ? "Cliente" : "Fornecedor"}</th>
          <th>Categoria</th><th>Vencimento</th><th>Valor</th><th>Pago</th><th>Status</th><th>Atualizado em</th><th></th></tr></thead>
        <tbody>${lista.map((f) => {
          const temEncargo = num(f.juros) + num(f.multa) > 0;
          const rest = restante(f);
          return `<tr>
          <td>
            ${f.descricao || "-"}
            ${f.total_parcelas > 1 ? `<span style="font-size:.7rem;background:#e0f2fe;color:#0369a1;
              padding:1px 6px;border-radius:99px;margin-left:4px;white-space:nowrap">
              ${f.num_parcela === 0 ? "Entrada" : `${f.num_parcela}/${f.total_parcelas}`}
            </span>` : ""}
          </td>
          <td>${(tipo === "receber" ? f.cliente_nome : f.fornecedor_nome) || "-"}</td>
          <td>${f.categoria ? `<span class="badge badge--info">${f.categoria}</span>` : `<small class="muted">—</small>`}</td>
          <td>${fmt.data(f.vencimento)}</td>
          <td>${fmt.moeda(f.valor)}${temEncargo ? ` <i class="fa-solid fa-plus-circle" title="+ ${fmt.moeda(num(f.juros)+num(f.multa))} juros/multa"></i>` : ""}</td>
          <td>${num(f.valor_pago) ? fmt.moeda(f.valor_pago) : "-"}${f.status === "parcial" ? ` <small class="muted">(falta ${fmt.moeda(rest)})</small>` : ""}</td>
          <td><span class="badge badge--${tom[f.status] || ""}">${rotulo[f.status] || f.status}</span></td>
          <td>${fmt.celulaAtualizacao(f.atualizado_em)}</td>
          <td class="text-right">
            ${f.status !== "pago" ? `<button class="icon-btn btn--sm" title="Baixar" onclick="window.__fin.baixar(${f.id})"><i class="fa-solid fa-check-double"></i></button>` : ""}
            ${tipo === "receber" && f.status !== "pago" ? (f.boleto_url
              ? `<a class="icon-btn btn--sm" title="Ver boleto" href="${f.boleto_url}" target="_blank"><i class="fa-solid fa-barcode"></i></a>`
              : `<button class="icon-btn btn--sm" title="Gerar boleto" onclick="window.__fin.boleto(${f.id})"><i class="fa-solid fa-barcode"></i></button>`) : ""}
            ${f.status !== "pago" ? `<button class="icon-btn btn--sm" title="Editar" onclick="window.__fin.editar(${f.id})"><i class="fa-solid fa-pen"></i></button>` : ""}
            <button class="icon-btn btn--sm" title="Excluir" onclick="window.__fin.excluir(${f.id})"><i class="fa-solid fa-trash"></i></button>
          </td></tr>`;
        }).join("")}
        </tbody></table></div>`;
    } catch (e) {
      alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${e.message}</div>`;
    }
  }

  // Form de criar/editar. Se "reg" vier preenchido, é edição.
  function abrirForm(reg) {
    const ed = !!reg;
    const val = (k, d = "") => (ed && reg[k] != null ? reg[k] : d);
    const parceiro = tipo === "receber"
      ? `<div class="field col-2"><label>Cliente</label><select name="cliente_id"><option value="">— nenhum —</option>
          ${clientes.map((c) => `<option value="${c.id}" ${String(val("cliente_id")) === String(c.id) ? "selected" : ""}>${c.nome}</option>`).join("")}</select></div>`
      : `<div class="field col-2"><label>Fornecedor</label><select name="fornecedor_id"><option value="">— nenhum —</option>
          ${fornecedores.map((f) => `<option value="${f.id}" ${String(val("fornecedor_id")) === String(f.id) ? "selected" : ""}>${f.nome}</option>`).join("")}</select></div>`;
    Modal.abrir(`${ed ? "Editar" : "Novo"} lançamento — ${tipo === "receber" ? "a receber" : "a pagar"}`, `
      <div class="form-grid" id="fin-form">
        <div class="field col-2"><label>Descrição *</label><input name="descricao" value="${val("descricao")}"></div>
        ${parceiro}
        <div class="field"><label>Valor *</label><input type="number" step="0.01" name="valor" id="fin-valor" value="${val("valor")}" oninput="window.__fin._prevCarne()"></div>
        <div class="field"><label>Vencimento</label><input type="date" name="vencimento" value="${val("vencimento") ? String(val("vencimento")).slice(0,10) : ""}"></div>
        <div class="field"><label>Juros (R$)</label><input type="number" step="0.01" name="juros" value="${val("juros", 0)}"></div>
        <div class="field"><label>Multa (R$)</label><input type="number" step="0.01" name="multa" value="${val("multa", 0)}"></div>
        <div class="field"><label>Forma de pagamento</label><select name="forma_pagamento">
          ${FORMAS.map((f) => `<option value="${f}" ${val("forma_pagamento") === f ? "selected" : ""}>${f}</option>`).join("")}</select></div>
        <div class="field"><label>Categoria (DRE)</label><select name="categoria">
          <option value="">— sem categoria —</option>
          ${(CATEGORIAS[tipo] || []).map((c) => `<option value="${c}" ${val("categoria") === c ? "selected" : ""}>${c}</option>`).join("")}</select></div>
        ${!ed ? `
        <!-- Parcelamento / Carnê -->
        <div class="field col-2" style="border-top:1px solid var(--border,#eee);padding-top:.75rem;margin-top:.25rem">
          <label style="display:flex;align-items:center;gap:.5rem;cursor:pointer">
            <input type="checkbox" id="fin-parcelar" onchange="window.__fin._toggleCarne(this.checked)">
            <span style="font-weight:600"><i class="fa-solid fa-receipt"></i> Parcelar / Gerar Carnê</span>
          </label>
        </div>
        <div id="fin-carne-wrap" style="display:none;grid-column:1/-1">
          <div class="form-grid" style="grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:.6rem">
            <div class="field"><label>Nº de parcelas</label>
              <input type="number" id="carne-parcelas" value="3" min="2" max="60"
                oninput="window.__fin._prevCarne()"></div>
            <div class="field"><label>Entrada (R$)</label>
              <input type="number" id="carne-entrada" value="0" min="0" step="0.01"
                oninput="window.__fin._prevCarne()"></div>
            <div class="field"><label>1ª parcela em</label>
              <input type="date" id="carne-data1"></div>
          </div>
          <div id="carne-preview" style="margin-top:.75rem;background:var(--bg-alt,#f8f9fa);
            border-radius:8px;padding:.75rem;font-size:.82rem"></div>
        </div>` : ""}
      </div>${ed ? fmt.linhaAtualizacao(reg.atualizado_em) : ""}`,
      `<button class="btn btn--ghost" onclick="Modal.fechar()">Cancelar</button>
       <button class="btn btn--primary" id="fin-salvar"><i class="fa-solid fa-check"></i> Salvar</button>`);

    // Preview do carnê
    window.__fin._prevCarne = () => {
      const wrap = document.getElementById("carne-preview");
      if (!wrap) return;
      const total = parseFloat(document.getElementById("fin-valor")?.value) || 0;
      const n = parseInt(document.getElementById("carne-parcelas")?.value) || 1;
      const ent = parseFloat(document.getElementById("carne-entrada")?.value) || 0;
      const data1Inp = document.getElementById("carne-data1")?.value;
      if (!total || n < 1) { wrap.innerHTML = ""; return; }
      const parc = (total - ent) / n;
      const hoje = new Date();
      const linhas = [];
      if (ent > 0) {
        linhas.push(`<tr><td>Entrada</td><td>${hoje.toLocaleDateString("pt-BR")}</td>
          <td style="text-align:right"><strong>${fmt.moeda(ent)}</strong></td></tr>`);
      }
      for (let i = 0; i < n; i++) {
        let d;
        if (data1Inp) {
          d = new Date(data1Inp + "T00:00");
          d.setMonth(d.getMonth() + i);
        } else {
          d = new Date();
          d.setMonth(d.getMonth() + i + 1);
        }
        const val = i === n-1 ? Math.round((total - ent - parc*(n-1))*100)/100 : Math.round(parc*100)/100;
        linhas.push(`<tr><td>${i+1}/${n}</td><td>${d.toLocaleDateString("pt-BR")}</td>
          <td style="text-align:right">${fmt.moeda(val)}</td></tr>`);
      }
      wrap.innerHTML = `<strong>Preview do carnê:</strong>
        <table style="width:100%;border-collapse:collapse;margin-top:.4rem">
          <thead><tr style="color:var(--text-muted)"><th style="text-align:left">Parcela</th>
            <th style="text-align:left">Vencimento</th><th style="text-align:right">Valor</th></tr></thead>
          <tbody>${linhas.join("")}</tbody>
          <tfoot><tr style="border-top:1px solid #ddd;font-weight:700">
            <td colspan="2">Total</td><td style="text-align:right">${fmt.moeda(total)}</td></tr></tfoot>
        </table>`;
    };
    window.__fin._toggleCarne = (on) => {
      const w = document.getElementById("fin-carne-wrap");
      if (w) w.style.display = on ? "" : "none";
      if (on) {
        // Pré-preenche data1 com próximo mês
        const d = new Date(); d.setMonth(d.getMonth()+1);
        const inp = document.getElementById("carne-data1");
        if (inp && !inp.value) inp.value = d.toISOString().slice(0,10);
        window.__fin._prevCarne();
      }
    };

    document.getElementById("fin-salvar").onclick = async () => {
      const f = document.getElementById("fin-form");
      const usaCarne = document.getElementById("fin-parcelar")?.checked;
      const descricao = f.querySelector("[name=descricao]").value.trim();
      const valor = parseFloat(f.querySelector("[name=valor]").value) || 0;
      const vencimento = f.querySelector("[name=vencimento]")?.value || null;
      const forma = f.querySelector("[name=forma_pagamento]").value;
      const categoria = f.querySelector("[name=categoria]").value || null;
      const juros = parseFloat(f.querySelector("[name=juros]")?.value) || 0;
      const multa = parseFloat(f.querySelector("[name=multa]")?.value) || 0;
      const cli = f.querySelector("[name=cliente_id]");
      const forn = f.querySelector("[name=fornecedor_id]");
      if (!descricao || !valor) { toast("Informe descrição e valor", "warning"); return; }

      try {
        if (ed) {
          await API.put(`/api/financeiro/${reg.id}`, {
            tipo, descricao, valor, vencimento, forma_pagamento: forma,
            categoria, juros, multa,
            cliente_id: cli ? (cli.value || null) : null,
            fornecedor_id: forn ? (forn.value || null) : null,
          });
          toast("Lançamento atualizado");
        } else if (usaCarne) {
          const n = parseInt(document.getElementById("carne-parcelas")?.value) || 1;
          const ent = parseFloat(document.getElementById("carne-entrada")?.value) || 0;
          const data1 = document.getElementById("carne-data1")?.value || null;
          if (n < 2) { toast("Parcelamento requer ao menos 2 parcelas", "warning"); return; }
          await API.post("/api/financeiro/parcelar", {
            tipo, descricao, valor_total: valor, entrada: ent,
            num_parcelas: n, primeira_data: data1,
            forma_pagamento: forma, categoria,
            cliente_id: cli ? (cli.value || null) : null,
            os_id: null,
          });
          toast(`Carnê gerado — ${n} parcela(s)${ent > 0 ? " + entrada" : ""}`);
        } else {
          await API.post("/api/financeiro", {
            tipo, descricao, valor, vencimento, forma_pagamento: forma,
            categoria, juros, multa,
            cliente_id: cli ? (cli.value || null) : null,
            fornecedor_id: forn ? (forn.value || null) : null,
          });
          toast("Lançamento criado");
        }
        Modal.fechar(); carregar();
      } catch (e) { toast(e.message, "error"); }
    };
  }

  window.__fin = {
    async baixar(id) {
      const f = cache.find((x) => x.id === id);
      if (!f) return;
      const devido = totalDevido(f);
      const rest = restante(f);
      const encargo = num(f.juros) + num(f.multa);
      Modal.abrir("Baixar lançamento", `
        <div class="form-grid" id="baixa-form">
          <div class="field col-2">
            <div class="baixa-resumo">
              <div>Valor: <strong>${fmt.moeda(f.valor)}</strong></div>
              ${encargo > 0 ? `<div>Juros + multa: <strong>${fmt.moeda(encargo)}</strong></div>` : ""}
              <div>Total devido: <strong>${fmt.moeda(devido)}</strong></div>
              ${num(f.valor_pago) ? `<div>Já pago: <strong>${fmt.moeda(f.valor_pago)}</strong></div>` : ""}
              <div>Restante: <strong>${fmt.moeda(rest)}</strong></div>
            </div>
          </div>
          <div class="field"><label>Valor a pagar agora</label><input type="number" step="0.01" name="valor_pago" value="${rest.toFixed(2)}"></div>
          <div class="field"><label>Forma</label><select name="forma_pagamento">
            ${FORMAS.map((x) => `<option value="${x}" ${f.forma_pagamento === x ? "selected" : ""}>${x}</option>`).join("")}
            ${tipo === "receber" && num(f.saldo_cliente) > 0
              ? `<option value="saldo_cliente">saldo do cliente (${fmt.moeda(f.saldo_cliente)})</option>` : ""}</select></div>
          <div class="field col-2"><small class="muted" id="baixa-dica">Pagar menos que o restante registra baixa parcial; o saldo continua em aberto.
            ${tipo === "receber" && f.cliente_id ? "Pagar a mais guarda o excedente como saldo a favor do cliente." : ""}</small></div>
        </div>`,
        `<button class="btn btn--ghost" onclick="Modal.fechar()">Cancelar</button>
         <button class="btn btn--success" id="baixa-ok"><i class="fa-solid fa-check-double"></i> Confirmar baixa</button>`);
      // O formulário é uma <div>: os campos são lidos por querySelector
      const campo = (n) => document.querySelector(`#baixa-form [name="${n}"]`);
      const dica = document.getElementById("baixa-dica");
      const dicaPadrao = dica.innerHTML;
      const atualizarDica = () => {
        const vp = parseFloat(campo("valor_pago").value) || 0;
        const usaSaldo = campo("forma_pagamento").value === "saldo_cliente";
        if (usaSaldo && vp > Math.min(rest, num(f.saldo_cliente)) + 0.009) {
          dica.innerHTML = `<span style="color:var(--danger,#ef4444)">Com saldo do cliente, use no máximo ${fmt.moeda(Math.min(rest, num(f.saldo_cliente)))}.</span>`;
        } else if (!usaSaldo && tipo === "receber" && f.cliente_id && vp > rest + 0.009) {
          dica.innerHTML = `<span style="color:var(--success,#16a34a)"><i class="fa-solid fa-wallet"></i> ${fmt.moeda(vp - rest)} a mais vão para o saldo a favor do cliente.</span>`;
        } else dica.innerHTML = dicaPadrao;
      };
      campo("valor_pago").addEventListener("input", atualizarDica);
      campo("forma_pagamento").addEventListener("change", () => {
        if (campo("forma_pagamento").value === "saldo_cliente")
          campo("valor_pago").value = Math.min(rest, num(f.saldo_cliente)).toFixed(2);
        atualizarDica();
      });
      document.getElementById("baixa-ok").onclick = async () => {
        const vp = parseFloat(campo("valor_pago").value) || rest;
        try {
          const r = await API.post(`/api/financeiro/${id}/baixar`, {
            valor_pago: vp,
            forma_pagamento: campo("forma_pagamento").value,
          });
          toast((r.status === "parcial"
            ? `Baixa parcial — restam ${fmt.moeda(r.restante)}`
            : "Lançamento quitado")
            + (r.credito_gerado > 0 ? ` · ${fmt.moeda(r.credito_gerado)} viraram saldo do cliente` : ""));
          Modal.fechar(); carregar();
        } catch (e) { toast(e.message, "error"); }
      };
    },
    editar(id) {
      const f = cache.find((x) => x.id === id);
      if (f) abrirForm(f);
    },
    async boleto(id) {
      if (!confirm("Gerar boleto para esta conta a receber?")) return;
      try {
        const r = await API.post(`/api/boletos/gerar/${id}`, {});
        if (r.status === "nao_configurado") { toast(r.mensagem || "Provedor de boleto não configurado", "warning"); return; }
        if (r.ok) {
          toast("Boleto gerado");
          if (r.boleto_url) window.open(r.boleto_url, "_blank");
          carregar();
        } else {
          toast(r.mensagem || "Não foi possível gerar o boleto", "error");
        }
      } catch (e) { toast(e.message, "error"); }
    },
    async excluir(id) {
      const lanc = _dados?.find?.(f => f.id === id);
      const desc = lanc?.descricao ? `"${lanc.descricao}"` : `#${id}`;
      if (!confirm(`⚠️ Excluir Lançamento\n\n${desc}\nValor: R$ ${Number(lanc?.valor||0).toFixed(2)}\n\nEsta ação não pode ser desfeita. Confirma a exclusão?`)) return;
      try { await API.del(`/api/financeiro/${id}`); toast("Excluído"); carregar(); }
      catch (e) { toast(e.message, "error"); }
    },
  };

  // Atualização automática (app.js chama a cada ~10 s e ao voltar para a janela).
  // Fluxo projetado e Conciliação só mudam por ação do usuário (e já recarregam
  // depois de cada ação): não atualizam sozinhos, senão perderiam o arquivo
  // escolhido, as linhas abertas etc. Com uma janela aberta (ex.: baixa), espera.
  window.__recarregar = () => {
    if (tipo === "projecao" || tipo === "conciliacao") return;
    if (document.getElementById("modal-atual")) return;
    return carregar(true);
  };
  carregar();
})();
