/* =======================================================================
   xml.js — Importação de NF-e (XML) + Importação de Produtos em Lote
   ======================================================================= */
(async () => {
  await Layout.iniciar("xml", "Importação XML");

  Layout.set(`
    <div class="page-head">
      <div><h1>Importação XML</h1><p>Importe NF-e de compra ou cadastre produtos em lote via XML</p></div>
    </div>

    <!-- NF-e -->
    <div class="card"><div class="card__body">
      <h3 style="margin-bottom:.75rem"><i class="fa-solid fa-file-invoice" style="color:var(--primary)"></i> Importar NF-e de Compra</h3>
      <p style="color:var(--text-muted);font-size:.85rem;margin-bottom:1rem">
        Atualiza estoque e preço de compra automaticamente a partir da nota fiscal eletrônica.
      </p>
      <label class="xml-opcao"><input type="checkbox" id="xml-gerar-conta">
        <span><i class="fa-solid fa-file-invoice-dollar"></i> Gerar conta a pagar no Financeiro
          <small class="text-muted">— usa as parcelas (duplicatas) e os vencimentos do XML; sem duplicatas, lança à vista na data da nota</small></span></label>
      <label class="xml-drop" id="xml-drop">
        <input type="file" id="xml-file" accept=".xml" hidden>
        <i class="fa-solid fa-file-code"></i>
        <b>Clique para selecionar</b> ou arraste o arquivo XML aqui
        <small>Fornecedor, produtos, NCM, CFOP, EAN e quantidades são lidos automaticamente</small>
      </label>
      <div class="nm-sem-xml">
        <div><i class="fa-solid fa-circle-question"></i> O fornecedor não mandou o XML?
          <span class="text-muted">Lance a nota digitando os dados do DANFE impresso.</span></div>
        <button class="btn btn--outline btn--sm" id="nm-abrir"><i class="fa-solid fa-keyboard"></i> Lançar nota sem XML</button>
      </div>
      ${Layout.config?.servicos_terceiros_ativo === "1" ? `<div class="nm-sem-xml">
        <div><i class="fa-solid fa-screwdriver-wrench"></i> Contratou um serviço de terceiro?
          <span class="text-muted">Retífica, torno, guincho, funilaria… lance a nota de serviço (NFS-e) recebida.</span></div>
        <button class="btn btn--outline btn--sm" id="ns-abrir"><i class="fa-solid fa-file-signature"></i> Lançar nota de serviço</button>
      </div>` : ""}
      <div id="xml-resultado"></div>
    </div></div>

    <!-- Produtos em lote -->
    <div class="card"><div class="card__body">
      <h3 style="margin-bottom:.75rem"><i class="fa-solid fa-boxes-stacked" style="color:var(--primary)"></i> Importar Produtos em Lote</h3>
      <p style="color:var(--text-muted);font-size:.85rem;margin-bottom:1rem">
        Cadastre ou atualize múltiplos produtos de uma vez usando o XML próprio do DevSystem PRIME.<br>
        Suporta produtos simples e produtos com grade (variações por embalagem, medida, tamanho etc).
      </p>
      <div style="display:flex;gap:.75rem;align-items:center;flex-wrap:wrap;margin-bottom:1rem">
        <label class="xml-drop" id="prod-drop" style="flex:1;min-width:260px;padding:1.2rem 1.5rem">
          <input type="file" id="prod-file" accept=".xml" hidden>
          <i class="fa-solid fa-layer-group"></i>
          <b>Clique para selecionar</b> ou arraste o XML de produtos
          <small>Produtos novos são criados; existentes (mesmo código/EAN) são atualizados</small>
        </label>
        <a href="/static/modelos/produtos_importacao.xml" download
           style="white-space:nowrap"
           class="btn btn--ghost btn--sm">
          <i class="fa-solid fa-download"></i> Baixar modelo XML
        </a>
      </div>
      <div id="prod-resultado"></div>
    </div></div>

    <!-- Histórico NF-e -->
    <div class="card"><div class="card__body">
      <h3>Histórico de notas de compra</h3>
      <div id="xml-historico"><div class="loading"><i class="fa-solid fa-spinner spin"></i></div></div>
    </div></div>
  `);

  // --- NF-e ---
  // Opção "Gerar conta a pagar": marcada por padrão e lembrada neste navegador
  const opConta = document.getElementById("xml-gerar-conta");
  opConta.checked = localStorage.getItem("xml_gerar_conta") !== "0";
  opConta.onchange = () => localStorage.setItem("xml_gerar_conta", opConta.checked ? "1" : "0");
  const drop = document.getElementById("xml-drop");
  const input = document.getElementById("xml-file");
  input.onchange = () => { if (input.files[0]) enviarNfe(input.files[0]); };
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("drag"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault(); drop.classList.remove("drag");
    if (e.dataTransfer.files[0]) enviarNfe(e.dataTransfer.files[0]);
  });

  async function enviarNfe(arquivo) {
    const box = document.getElementById("xml-resultado");
    box.innerHTML = `<div class="loading"><i class="fa-solid fa-spinner spin"></i> Processando ${arquivo.name}…</div>`;
    const fd = new FormData();
    fd.append("arquivo", arquivo);
    fd.append("gerar_conta", document.getElementById("xml-gerar-conta").checked ? "1" : "0");
    try {
      const r = await API.upload("/api/xml/importar", fd);
      box.innerHTML = `
        <div class="xml-ok">
          <i class="fa-solid fa-circle-check"></i>
          <div>
            <b>Importado com sucesso!</b>
            <div>Fornecedor: ${r.fornecedor || "-"}</div>
            <div>${r.total_itens} itens — ${r.produtos_novos} novos, ${r.produtos_atualizados} atualizados</div>
            ${(r.contas_a_pagar || []).length ? `<div>Contas a pagar: ${r.contas_a_pagar.map((c) => `${fmt.data(c.vencimento)} ${fmt.moeda(c.valor)}`).join(" · ")}</div>` : ""}
            ${r.custo_real && (r.custos || []).some((c) => Math.abs(c.preco_compra - c.valor_unitario) > 0.004)
              ? `<div><small>Preço de compra com frete e impostos rateados: ${r.custos.slice(0, 4).map((c) => `${c.nome} ${fmt.moeda(c.preco_compra)}`).join(" · ")}${r.custos.length > 4 ? "…" : ""}</small></div>` : ""}
          </div>
        </div>`;
      toast("XML importado");
      carregarHistorico();
    } catch (e) {
      box.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${e.message}</div>`;
      toast(e.message, "error");
    }
  }

  // --- Produtos em lote ---
  const prodDrop = document.getElementById("prod-drop");
  const prodInput = document.getElementById("prod-file");
  prodInput.onchange = () => { if (prodInput.files[0]) enviarProdutos(prodInput.files[0]); };
  prodDrop.addEventListener("dragover", (e) => { e.preventDefault(); prodDrop.classList.add("drag"); });
  prodDrop.addEventListener("dragleave", () => prodDrop.classList.remove("drag"));
  prodDrop.addEventListener("drop", (e) => {
    e.preventDefault(); prodDrop.classList.remove("drag");
    if (e.dataTransfer.files[0]) enviarProdutos(e.dataTransfer.files[0]);
  });

  async function enviarProdutos(arquivo) {
    const box = document.getElementById("prod-resultado");
    box.innerHTML = `<div class="loading"><i class="fa-solid fa-spinner spin"></i> Processando ${arquivo.name}…</div>`;
    const fd = new FormData();
    fd.append("arquivo", arquivo);
    try {
      const r = await API.upload("/api/xml/importar-produtos", fd);
      box.innerHTML = `
        <div class="xml-ok">
          <i class="fa-solid fa-circle-check"></i>
          <div>
            <b>Produtos importados com sucesso!</b>
            <div>${r.total_produtos} produto(s) processado(s) —
              ${r.produtos_novos} novo(s), ${r.produtos_atualizados} atualizado(s)</div>
            ${r.variacoes_criadas ? `<div>${r.variacoes_criadas} variação(ões) de grade criada(s)</div>` : ""}
          </div>
        </div>`;
      toast("Produtos importados");
    } catch (e) {
      box.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${e.message}</div>`;
      toast(e.message, "error");
    }
  }

  // Impostos da nota no histórico: ICMS, ICMS ST e IPI (o que tiver valor)
  function impostosHtml(x) {
    if (x.origem === "servico") {
      const ret = [["IR", x.ret_ir], ["INSS", x.ret_inss], ["PIS", x.ret_pis], ["COFINS", x.ret_cofins], ["CSLL", x.ret_csll]]
        .filter(([, v]) => Number(v) > 0).map(([n, v]) => `${n} ${fmt.moeda(v)}`);
      const iss = Number(x.valor_iss) > 0 ? [`ISS ${fmt.moeda(x.valor_iss)}${Number(x.iss_retido) ? " (retido)" : ""}`] : [];
      const tudo = [...iss, ...ret];
      return tudo.length ? `<small>${tudo.join("<br>")}</small>` : `<small class="text-muted">—</small>`;
    }
    const partes = [["ICMS", x.valor_icms], ["ST", x.valor_icms_st], ["IPI", x.valor_ipi]]
      .filter(([, v]) => Number(v) > 0).map(([n, v]) => `${n} ${fmt.moeda(v)}`);
    return partes.length ? `<small>${partes.join("<br>")}</small>` : `<small class="text-muted">—</small>`;
  }

  // --- Histórico NF-e ---
  async function carregarHistorico() {
    const alvo = document.getElementById("xml-historico");
    try {
      const r = await API.get("/api/xml/historico");
      const lista = r.dados || [];
      if (!lista.length) {
        alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-inbox"></i>Nenhuma importação ainda</div>`;
        return;
      }
      alvo.innerHTML = `<div class="table-wrap"><table class="data">
        <thead><tr><th>Data</th><th>Origem</th><th>Nota</th><th>Fornecedor</th><th>Itens</th><th>Impostos</th><th>Valor</th><th>Chave</th></tr></thead>
        <tbody>${lista.map((x) => `<tr>
          <td>${fmt.dataHora(x.criado_em)}</td>
          <td>${x.origem === "servico" ? `<span class="badge badge--success" title="${esc(x.descricao || "Nota de serviço recebida")}">Serviço</span>`
              : x.origem === "manual" ? `<span class="badge badge--warning" title="Lançada sem XML">Manual</span>` : `<span class="badge badge--info">XML</span>`}</td>
          <td>${x.numero ? `${x.numero}${x.serie ? "/" + x.serie : ""}` : "—"}</td>
          <td>${x.fornecedor || "-"}</td>
          <td>${x.qtd_produtos ?? "-"}</td>
          <td>${impostosHtml(x)}</td><td>${fmt.moeda(x.valor_total)}</td>
          <td><small>${x.chave ? x.chave.slice(0, 20) + "…" : "—"}</small></td></tr>`).join("")}
        </tbody></table></div>`;
    } catch (e) {
      alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${e.message}</div>`;
    }
  }


  // --- Nota de compra SEM XML (digitada a partir do DANFE) ---
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v) => { const n = parseFloat(String(v ?? "").replace(",", ".")); return isNaN(n) ? 0 : n; };
  const hojeIso = () => new Date().toISOString().slice(0, 10);
  const somaDias = (iso, dias) => { const d = new Date(iso + "T00:00"); d.setDate(d.getDate() + dias); return d.toISOString().slice(0, 10); };

  let _fornecedores = [], _produtos = [];

  async function abrirNotaManual() {
    try {
      const [f, p] = await Promise.all([API.get("/api/fornecedores"), API.get("/api/produtos?por_pagina=2000&ordem=nome")]);
      _fornecedores = f.dados || f || [];
      _produtos = (p.dados || p || []);
    } catch (e) { toast(e.message, "error"); return; }

    Modal.abrir(`<i class="fa-solid fa-keyboard"></i> Lançar nota sem XML`, `
      <div class="nm">
        <p class="text-muted" style="margin:0 0 12px">Digite os dados do DANFE (a nota impressa). Ao salvar, o estoque e o preço de compra
          são atualizados como na importação do XML.</p>

        <h4 class="nm-titulo"><i class="fa-solid fa-file-invoice"></i> Nota</h4>
        <div class="form-grid nm-cab">
          <div class="field col-2"><label>Fornecedor *</label>
            <select id="nm-forn"><option value="">— selecione —</option>
              ${_fornecedores.map((x) => `<option value="${x.id}">${esc(x.nome)}</option>`).join("")}
              <option value="novo">+ Novo fornecedor…</option></select></div>
          <div class="field nm-novo" hidden><label>Nome do novo fornecedor *</label><input id="nm-forn-nome"></div>
          <div class="field nm-novo" hidden><label>CNPJ</label><input id="nm-forn-cnpj" inputmode="numeric"></div>
          <div class="field"><label>Número da nota *</label><input id="nm-numero" inputmode="numeric"></div>
          <div class="field"><label>Série</label><input id="nm-serie" inputmode="numeric" value="1"></div>
          <div class="field"><label>Data de emissão *</label><input id="nm-emissao" type="date" value="${hojeIso()}"></div>
          <div class="field col-2"><label>Chave de acesso <span class="text-muted" style="font-weight:400">(opcional)</span></label>
            <input id="nm-chave" inputmode="numeric" maxlength="60" placeholder="44 números — dá para ler o código de barras do DANFE"
              title="Opcional. Digite os 44 números ou leia o código de barras do DANFE com o leitor">
            <small class="text-muted" id="nm-chave-info"></small></div>
        </div>

        <h4 class="nm-titulo"><i class="fa-solid fa-boxes-stacked"></i> Itens</h4>
        <datalist id="nm-dl">${_produtos.map((x) => `<option value="${esc(x.nome)}">${esc(x.codigo || "")}</option>`).join("")}</datalist>
        <div class="table-wrap"><table class="data nm-itens">
          <thead><tr><th>Produto</th><th style="width:110px">Código</th><th style="width:90px">Qtd *</th>
            <th style="width:120px">Valor unit. *</th><th style="width:110px" class="text-right">Subtotal</th>
            <th style="width:120px" class="text-right" title="Preço de compra que vai para o produto">Custo final un.</th><th style="width:40px"></th></tr></thead>
          <tbody id="nm-linhas"></tbody>
        </table></div>
        <button class="btn btn--ghost btn--sm" id="nm-add" style="margin-top:6px"><i class="fa-solid fa-plus"></i> Adicionar item</button>

        <h4 class="nm-titulo"><i class="fa-solid fa-calculator"></i> Cálculo do imposto
          <small class="text-muted" style="font-weight:400">— copie do quadro do DANFE</small></h4>
        <div class="nm-impostos">
          <div class="field"><label>Base de cálculo do ICMS</label><input id="nm-base_icms" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>Valor do ICMS</label><input id="nm-valor_icms" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>Base de cálculo do ICMS ST</label><input id="nm-base_icms_st" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>Valor do ICMS ST</label><input id="nm-valor_icms_st" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>Valor total dos produtos</label><input id="nm-vprod" disabled value="0,00"></div>
          <div class="field"><label>Valor do frete</label><input id="nm-frete" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>Valor do seguro</label><input id="nm-seguro" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>Desconto</label><input id="nm-desconto" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>Outras despesas</label><input id="nm-outras" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>Valor do IPI</label><input id="nm-valor_ipi" type="number" step="0.01" min="0" value="0"></div>
        </div>
        <div class="nm-totais">
          <small class="text-muted nm-formula">Total = produtos + frete + seguro + outras despesas + ICMS ST + IPI − desconto
            <br>(o ICMS fica só registrado: ele já está dentro do preço dos produtos)</small>
          <div class="nm-total">Valor total da nota<b id="nm-total">R$ 0,00</b></div>
        </div>

        <h4 class="nm-titulo"><label style="display:flex;align-items:center;gap:8px;cursor:pointer;font:inherit">
          <input type="checkbox" id="nm-gerar" checked> <i class="fa-solid fa-file-invoice-dollar"></i> Gerar conta a pagar no Financeiro</label></h4>
        <div id="nm-fin">
          <div class="form-grid nm-cab">
            <div class="field"><label>Forma de pagamento</label><select id="nm-forma">
              <option value="boleto">Boleto</option><option value="pix">Pix</option><option value="transferencia">Transferência</option>
              <option value="dinheiro">Dinheiro</option><option value="cartao">Cartão</option><option value="cheque">Cheque</option></select></div>
            <div class="field"><label>Parcelas</label><select id="nm-nparc">${Array.from({ length: 12 }, (_, i) => `<option value="${i + 1}">${i + 1}x</option>`).join("")}</select></div>
            <div class="field"><label>1º vencimento</label><input id="nm-venc1" type="date" value="${somaDias(hojeIso(), 30)}"></div>
            <div class="field"><label>Intervalo (dias)</label><input id="nm-intervalo" type="number" min="1" value="30"></div>
          </div>
          <div id="nm-parcelas"></div>
        </div>
        <div class="field" style="margin-top:10px"><label>Observações</label><input id="nm-obs" placeholder="Opcional"></div>
      </div>`,
      `<div class="nm-rodape-total">Total da nota <b id="nm-total-rodape">R$ 0,00</b></div>
       <button class="btn btn--ghost" onclick="Modal.fechar()">Cancelar</button>
       <button class="btn btn--primary" id="nm-salvar"><i class="fa-solid fa-check"></i> Lançar nota</button>`, true);
    // Janela no tamanho da tela (formulário grande, como o DANFE)
    document.querySelector("#modal-atual .modal")?.classList.add("modal--tela");

    const $ = (id) => document.getElementById(id);
    let parcelasEditadas = false;

    function linhaHtml() {
      return `<tr>
        <td><input class="nm-prod" list="nm-dl" placeholder="Busque pelo nome ou digite um produto novo">
            <small class="nm-tag"></small></td>
        <td><input class="nm-cod"></td>
        <td><input class="nm-qtd" type="number" step="0.01" min="0"></td>
        <td><input class="nm-vu" type="number" step="0.01" min="0"></td>
        <td class="text-right nm-sub">R$ 0,00</td>
        <td class="text-right nm-custo cel-atualizado">—</td>
        <td><button class="icon-btn btn--sm nm-del" title="Remover"><i class="fa-solid fa-trash"></i></button></td></tr>`;
    }
    function acharProduto(nome) {
      const n = String(nome || "").trim().toUpperCase();
      return n ? _produtos.find((p) => String(p.nome || "").toUpperCase() === n) : null;
    }
    function lerItens() {
      return [...document.querySelectorAll("#nm-linhas tr")].map((tr) => {
        const nome = tr.querySelector(".nm-prod").value.trim();
        const p = acharProduto(nome);
        return { tr, produto_id: p ? p.id : null, nome, codigo: tr.querySelector(".nm-cod").value.trim(),
                 quantidade: num(tr.querySelector(".nm-qtd").value), valor_unitario: num(tr.querySelector(".nm-vu").value) };
      }).filter((i) => i.nome);
    }
    const totalProdutos = () => Math.round(lerItens().reduce((s, i) => s + i.quantidade * i.valor_unitario, 0) * 100) / 100;
    function total() {
      return Math.round((totalProdutos() + num($("nm-frete").value) + num($("nm-seguro").value)
        + num($("nm-outras").value) + num($("nm-valor_icms_st").value) + num($("nm-valor_ipi").value)
        - num($("nm-desconto").value)) * 100) / 100;
    }
    function gerarParcelas() {
      const t = total(), n = parseInt($("nm-nparc").value) || 1;
      const base = Math.floor((t / n) * 100) / 100;
      const venc1 = $("nm-venc1").value || somaDias($("nm-emissao").value || hojeIso(), 30);
      const intervalo = parseInt($("nm-intervalo").value) || 30;
      $("nm-parcelas").innerHTML = `<table class="data nm-parc"><thead><tr><th>Parcela</th><th>Vencimento</th><th class="text-right">Valor</th></tr></thead><tbody>
        ${Array.from({ length: n }, (_, k) => {
          const valor = k === n - 1 ? Math.round((t - base * (n - 1)) * 100) / 100 : base;
          return `<tr><td>${k + 1}/${n}</td><td><input type="date" class="nm-pv" value="${somaDias(venc1, intervalo * k)}"></td>
            <td class="text-right"><input type="number" step="0.01" class="nm-pval" value="${valor.toFixed(2)}" style="width:120px;text-align:right"></td></tr>`;
        }).join("")}</tbody></table><small class="text-muted" id="nm-parc-info"></small>`;
      parcelasEditadas = false;
      conferirParcelas();
    }
    function conferirParcelas() {
      const info = $("nm-parc-info"); if (!info) return;
      const soma = [...document.querySelectorAll(".nm-pval")].reduce((s, i) => s + num(i.value), 0);
      const dif = Math.round((soma - total()) * 100) / 100;
      info.innerHTML = Math.abs(dif) > 0.009
        ? `<span style="color:var(--danger,#dc2626)">A soma das parcelas (${fmt.moeda(soma)}) está diferente do total da nota.</span>` : "";
    }
    // Custo final de cada peça (mesma conta do servidor): valor + parte proporcional
    // de frete, seguro, outras, ST e IPI, menos o desconto
    function custosFinais() {
      const linhas = [...document.querySelectorAll("#nm-linhas tr")];
      const real = (Layout.config?.custo_entrada || "real") !== "nota";
      const subs = linhas.map((tr) => num(tr.querySelector(".nm-qtd").value) * num(tr.querySelector(".nm-vu").value));
      const base = subs.reduce((s, v) => s + v, 0);
      const extras = num($("nm-frete").value) + num($("nm-seguro").value) + num($("nm-outras").value)
        + num($("nm-valor_icms_st").value) + num($("nm-valor_ipi").value) - num($("nm-desconto").value);
      linhas.forEach((tr, k) => {
        const q = num(tr.querySelector(".nm-qtd").value), vu = num(tr.querySelector(".nm-vu").value);
        const cel = tr.querySelector(".nm-custo");
        if (!q || !tr.querySelector(".nm-prod").value.trim()) { cel.textContent = "—"; return; }
        const custo = real && base > 0 ? (subs[k] + extras * subs[k] / base) / q : vu;
        cel.textContent = fmt.moeda(custo);
        cel.title = real ? "Valor unitário + rateio de frete, seguro, outras, ST e IPI − desconto" : "Configurado para usar só o valor da nota";
      });
    }

    function recalcular() {
      document.querySelectorAll("#nm-linhas tr").forEach((tr) => {
        const q = num(tr.querySelector(".nm-qtd").value), v = num(tr.querySelector(".nm-vu").value);
        tr.querySelector(".nm-sub").textContent = fmt.moeda(q * v);
        const nome = tr.querySelector(".nm-prod").value.trim();
        const p = acharProduto(nome), tag = tr.querySelector(".nm-tag");
        tag.innerHTML = !nome ? "" : p ? `<i class="fa-solid fa-check"></i> cadastrado · estoque ${p.estoque_atual ?? 0}`
                                       : `<i class="fa-solid fa-plus"></i> produto novo — será cadastrado`;
        tag.className = "nm-tag " + (p ? "nm-tag--ok" : "nm-tag--novo");
      });
      $("nm-vprod").value = totalProdutos().toLocaleString("pt-BR", { minimumFractionDigits: 2 });
      custosFinais();
      $("nm-total").textContent = fmt.moeda(total());
      $("nm-total-rodape").textContent = fmt.moeda(total());
      if (!parcelasEditadas) gerarParcelas(); else conferirParcelas();
    }

    const tbody = $("nm-linhas");
    const addLinha = () => { tbody.insertAdjacentHTML("beforeend", linhaHtml()); };
    addLinha();
    $("nm-add").onclick = () => { addLinha(); tbody.lastElementChild.querySelector(".nm-prod").focus(); };
    tbody.addEventListener("input", (e) => {
      if (e.target.classList.contains("nm-prod")) {
        const p = acharProduto(e.target.value), tr = e.target.closest("tr");
        if (p) {
          tr.querySelector(".nm-cod").value = p.codigo || "";
          const vu = tr.querySelector(".nm-vu"); if (!vu.value) vu.value = Number(p.preco_compra || 0).toFixed(2);
        }
      }
      recalcular();
    });
    tbody.addEventListener("click", (e) => {
      const b = e.target.closest(".nm-del"); if (!b) return;
      b.closest("tr").remove(); if (!tbody.children.length) addLinha(); recalcular();
    });
    ["nm-frete", "nm-outras", "nm-desconto", "nm-seguro", "nm-valor_icms_st", "nm-valor_ipi"]
      .forEach((id) => $(id).addEventListener("input", recalcular));
    ["nm-nparc", "nm-venc1", "nm-intervalo"].forEach((id) => $(id).addEventListener("input", gerarParcelas));
    $("nm-emissao").addEventListener("change", () => { $("nm-venc1").value = somaDias($("nm-emissao").value || hojeIso(), 30); gerarParcelas(); });
    $("nm-parcelas").addEventListener("input", () => { parcelasEditadas = true; conferirParcelas(); });
    $("nm-gerar").onchange = () => { $("nm-fin").hidden = !$("nm-gerar").checked; };
    $("nm-forn").onchange = () => {
      document.querySelectorAll(".nm-novo").forEach((el) => { el.hidden = $("nm-forn").value !== "novo"; });
    };
    // Chave de acesso: só números; com 44 dígitos preenche número e série da nota
    $("nm-chave").addEventListener("input", () => {
      const ch = $("nm-chave").value.replace(/\D/g, "");
      const info = $("nm-chave-info");
      if (!ch) { info.textContent = ""; return; }
      if (ch.length !== 44) { info.textContent = `${ch.length} de 44 números`; return; }
      info.innerHTML = `<i class="fa-solid fa-check" style="color:#16a34a"></i> Chave completa`;
      if (!$("nm-numero").value) $("nm-numero").value = String(parseInt(ch.slice(25, 34), 10));
      if (!$("nm-serie").value || $("nm-serie").value === "1") $("nm-serie").value = String(parseInt(ch.slice(22, 25), 10));
    });
    gerarParcelas();

    $("nm-salvar").onclick = async (ev) => {
      const btn = ev.currentTarget;
      const forn = $("nm-forn").value;
      const itens = lerItens();
      if (!forn) { toast("Escolha o fornecedor", "warning"); return; }
      if (forn === "novo" && !$("nm-forn-nome").value.trim()) { toast("Informe o nome do novo fornecedor", "warning"); return; }
      if (!$("nm-numero").value.trim()) { toast("Informe o número da nota", "warning"); return; }
      if (!itens.length) { toast("Adicione pelo menos um item", "warning"); return; }
      const ruim = itens.find((i) => i.quantidade <= 0);
      if (ruim) { toast(`Informe a quantidade de "${ruim.nome}"`, "warning"); return; }
      const corpo = {
        fornecedor_id: forn !== "novo" ? Number(forn) : null,
        fornecedor_nome: forn === "novo" ? $("nm-forn-nome").value.trim() : null,
        fornecedor_cnpj: forn === "novo" ? $("nm-forn-cnpj").value.trim() : null,
        numero: $("nm-numero").value, serie: $("nm-serie").value, data_emissao: $("nm-emissao").value,
        chave: $("nm-chave").value, obs: $("nm-obs").value,
        frete: num($("nm-frete").value), outras: num($("nm-outras").value), desconto: num($("nm-desconto").value),
        seguro: num($("nm-seguro").value), base_icms: num($("nm-base_icms").value), valor_icms: num($("nm-valor_icms").value),
        base_icms_st: num($("nm-base_icms_st").value), valor_icms_st: num($("nm-valor_icms_st").value),
        valor_ipi: num($("nm-valor_ipi").value),
        itens: itens.map(({ tr, ...i }) => i),
        financeiro: $("nm-gerar").checked ? {
          gerar: true, forma_pagamento: $("nm-forma").value,
          parcelas: [...document.querySelectorAll("#nm-parcelas tbody tr")].map((tr) => ({
            vencimento: tr.querySelector(".nm-pv").value, valor: num(tr.querySelector(".nm-pval").value) })),
        } : { gerar: false },
      };
      btn.disabled = true;
      try {
        const r = await API.post("/api/xml/nota-manual", corpo);
        Modal.fechar();
        toast(`${r.documento} lançada: ${fmt.moeda(r.total)}`);
        document.getElementById("xml-resultado").innerHTML = `
          <div class="xml-ok"><i class="fa-solid fa-circle-check"></i>
            <div><b>${esc(r.documento)} — ${esc(r.fornecedor)}</b> lançada sem XML.<br>
            ${r.produtos_atualizados} produto(s) atualizado(s), ${r.produtos_novos} novo(s) cadastrado(s)${r.contas_a_pagar ? `, ${r.contas_a_pagar} conta(s) a pagar no Financeiro` : ""}.</div></div>`;
        carregarHistorico();
      } catch (e) { toast(e.message, "error"); btn.disabled = false; }
    };
  }
  document.getElementById("nm-abrir").onclick = abrirNotaManual;

  // --- Nota de SERVIÇO recebida de terceiros (NFS-e) ---
  async function abrirNotaServico() {
    let fornecedores = [], oss = [];
    try {
      const [f, o] = await Promise.all([API.get("/api/fornecedores"), API.get("/api/os")]);
      fornecedores = f.dados || f || [];
      oss = (o.dados || o || []).filter((x) => x.status !== "cancelada");
    } catch (e) { toast(e.message, "error"); return; }

    Modal.abrir(`<i class="fa-solid fa-file-signature"></i> Lançar nota de serviço recebida`, `
      <div class="nm">
        <p class="text-muted" style="margin:0 0 12px">Serviço contratado pela oficina (retífica, torno, guincho…). Não mexe no estoque:
          registra o serviço, o ISS e as retenções e gera a conta a pagar ao prestador pelo valor líquido.</p>

        <h4 class="nm-titulo"><i class="fa-solid fa-file-invoice"></i> Nota de serviço</h4>
        <div class="form-grid nm-cab">
          <div class="field"><label>Prestador *</label>
            <select id="ns-forn"><option value="">— selecione —</option>
              ${fornecedores.map((x) => `<option value="${x.id}">${esc(x.nome)}</option>`).join("")}
              <option value="novo">+ Novo prestador…</option></select></div>
          <div class="field"><label>Número da NFS-e *</label><input id="ns-numero" inputmode="numeric"></div>
          <div class="field"><label>Data de emissão *</label><input id="ns-emissao" type="date" value="${hojeIso()}"></div>
          <div class="field"><label>Código de verificação</label><input id="ns-verif" placeholder="Opcional"></div>
          <div class="field"><label>OS vinculada <span class="text-muted" style="font-weight:400">(opcional)</span></label>
            <select id="ns-os"><option value="">— nenhuma —</option>
              ${oss.map((o) => `<option value="${o.id}">${esc(o.numero || "OS " + o.id)} — ${esc(o.cliente_nome || "")}${o.veiculo_placa ? " · " + esc(o.veiculo_placa) : ""}</option>`).join("")}</select></div>
          <div class="field ns-novo" hidden><label>Nome do novo prestador *</label><input id="ns-forn-nome"></div>
          <div class="field ns-novo" hidden><label>CNPJ / CPF</label><input id="ns-forn-cnpj" inputmode="numeric"></div>
        </div>
        <div class="field" style="margin-top:10px"><label>Descrição do serviço *</label>
          <textarea id="ns-desc" rows="2" placeholder="Ex.: Retífica do cabeçote, troca de guias e plaina"></textarea></div>

        <h4 class="nm-titulo"><i class="fa-solid fa-calculator"></i> Valores e retenções</h4>
        <div class="nm-impostos">
          <div class="field"><label>Valor do serviço *</label><input id="ns-valor" type="number" step="0.01" min="0"></div>
          <div class="field"><label>Alíquota do ISS (%)</label><input id="ns-aliq" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>Valor do ISS</label><input id="ns-iss" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>ISS retido pela oficina?</label><select id="ns-retido">
            <option value="0">Não — o prestador recolhe</option><option value="1">Sim — a oficina retém e recolhe</option></select></div>
          <div class="field"><label>Valor líquido a pagar</label><input id="ns-liquido" disabled value="0,00"></div>
          <div class="field"><label>IR retido</label><input id="ns-ir" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>INSS retido</label><input id="ns-inss" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>PIS retido</label><input id="ns-pis" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>COFINS retido</label><input id="ns-cofins" type="number" step="0.01" min="0" value="0"></div>
          <div class="field"><label>CSLL retido</label><input id="ns-csll" type="number" step="0.01" min="0" value="0"></div>
        </div>
        <div class="nm-totais">
          <small class="text-muted nm-formula">Líquido = valor do serviço − ISS (só se retido) − IR − INSS − PIS − COFINS − CSLL
            <br>O que a oficina retém ela mesma recolhe ao governo; ao prestador vai só o líquido.</small>
          <div class="nm-total">Valor líquido ao prestador<b id="ns-total">R$ 0,00</b></div>
        </div>

        <div id="ns-guias-bloco" hidden>
          <h4 class="nm-titulo"><label style="display:flex;align-items:center;gap:8px;cursor:pointer;font:inherit">
            <input type="checkbox" id="ns-guias-gerar" checked> <i class="fa-solid fa-landmark"></i> Lançar as guias dos impostos retidos no Financeiro</label></h4>
          <p class="text-muted" style="margin:-4px 0 8px;font-size:12px">O que a oficina reteve ela recolhe ao governo. Confira os vencimentos
            (o do ISS muda de cidade para cidade).</p>
          <div id="ns-guias"></div>
        </div>

        <h4 class="nm-titulo"><label style="display:flex;align-items:center;gap:8px;cursor:pointer;font:inherit">
          <input type="checkbox" id="ns-gerar" checked> <i class="fa-solid fa-file-invoice-dollar"></i> Gerar conta a pagar ao prestador</label></h4>
        <div id="ns-fin">
          <div class="form-grid nm-cab">
            <div class="field"><label>Forma de pagamento</label><select id="ns-forma">
              <option value="pix">Pix</option><option value="boleto">Boleto</option><option value="transferencia">Transferência</option>
              <option value="dinheiro">Dinheiro</option><option value="cartao">Cartão</option><option value="cheque">Cheque</option></select></div>
            <div class="field"><label>Parcelas</label><select id="ns-nparc">${Array.from({ length: 12 }, (_, i) => `<option value="${i + 1}">${i + 1}x</option>`).join("")}</select></div>
            <div class="field"><label>1º vencimento</label><input id="ns-venc1" type="date" value="${hojeIso()}"></div>
            <div class="field"><label>Intervalo (dias)</label><input id="ns-intervalo" type="number" min="1" value="30"></div>
          </div>
          <div id="ns-parcelas"></div>
        </div>
        <div class="field" style="margin-top:10px"><label>Observações</label><input id="ns-obs" placeholder="Opcional"></div>
      </div>`,
      `<div class="nm-rodape-total">Líquido a pagar <b id="ns-total-rodape">R$ 0,00</b></div>
       <button class="btn btn--ghost" onclick="Modal.fechar()">Cancelar</button>
       <button class="btn btn--primary" id="ns-salvar"><i class="fa-solid fa-check"></i> Lançar nota de serviço</button>`, true);
    document.querySelector("#modal-atual .modal")?.classList.add("modal--tela");

    const $ = (id) => document.getElementById(id);
    let issManual = false, parcelasEditadas = false;
    const liquido = () => Math.round((num($("ns-valor").value) - ($("ns-retido").value === "1" ? num($("ns-iss").value) : 0)
      - ["ns-ir", "ns-inss", "ns-pis", "ns-cofins", "ns-csll"].reduce((s, id) => s + num($(id).value), 0)) * 100) / 100;

    function gerarParcelas() {
      const t = liquido(), n = parseInt($("ns-nparc").value) || 1;
      const base = Math.floor((t / n) * 100) / 100;
      const venc1 = $("ns-venc1").value || hojeIso(), intervalo = parseInt($("ns-intervalo").value) || 30;
      $("ns-parcelas").innerHTML = `<table class="data nm-parc"><thead><tr><th>Parcela</th><th>Vencimento</th><th class="text-right">Valor</th></tr></thead><tbody>
        ${Array.from({ length: n }, (_, k) => {
          const v = k === n - 1 ? Math.round((t - base * (n - 1)) * 100) / 100 : base;
          return `<tr><td>${k + 1}/${n}</td><td><input type="date" class="ns-pv" value="${somaDias(venc1, intervalo * k)}"></td>
            <td class="text-right"><input type="number" step="0.01" class="ns-pval" value="${v.toFixed(2)}" style="width:120px;text-align:right"></td></tr>`;
        }).join("")}</tbody></table><small class="text-muted" id="ns-parc-info"></small>`;
      parcelasEditadas = false;
    }
    function conferir() {
      const soma = [...document.querySelectorAll(".ns-pval")].reduce((s, i) => s + num(i.value), 0);
      const info = $("ns-parc-info");
      if (info) info.innerHTML = Math.abs(soma - liquido()) > 0.009
        ? `<span style="color:var(--danger,#dc2626)">A soma das parcelas (${fmt.moeda(soma)}) está diferente do líquido a pagar.</span>` : "";
    }
    // Guias das retenções (ISS só se retido; PIS/COFINS/CSLL numa guia só)
    const GUIAS = [["iss", "ISS retido (guia da prefeitura)"], ["irrf", "IRRF retido (DARF 1708)"],
                   ["inss", "INSS retido (DCTFWeb)"], ["csrf", "PIS/COFINS/CSLL retidos (DARF 5952)"]];
    let vencSugeridos = {}, vencEditados = {};
    async function sugerirVencimentos() {
      try { vencSugeridos = await API.get(`/api/xml/nota-servico/guias?emissao=${$("ns-emissao").value}`); } catch (_) { vencSugeridos = {}; }
      desenharGuias();
    }
    function valoresGuias() {
      return { iss: $("ns-retido").value === "1" ? num($("ns-iss").value) : 0, irrf: num($("ns-ir").value), inss: num($("ns-inss").value),
               csrf: num($("ns-pis").value) + num($("ns-cofins").value) + num($("ns-csll").value) };
    }
    function desenharGuias() {
      const v = valoresGuias();
      const ativas = GUIAS.filter(([k]) => v[k] > 0);
      $("ns-guias-bloco").hidden = !ativas.length;
      $("ns-guias").innerHTML = ativas.length ? `<table class="data nm-parc"><thead><tr><th>Guia</th><th class="text-right">Valor</th><th>Vencimento</th></tr></thead><tbody>
        ${ativas.map(([k, nome]) => `<tr><td>${nome}</td><td class="text-right">${fmt.moeda(v[k])}</td>
          <td><input type="date" class="ns-guia-venc" data-k="${k}" value="${vencEditados[k] || vencSugeridos[k] || ""}"></td></tr>`).join("")}
        </tbody></table>` : "";
    }

    function recalcular() {
      if (!issManual) $("ns-iss").value = (Math.round(num($("ns-valor").value) * num($("ns-aliq").value)) / 100).toFixed(2);
      const l = liquido();
      $("ns-liquido").value = l.toLocaleString("pt-BR", { minimumFractionDigits: 2 });
      $("ns-total").textContent = fmt.moeda(l);
      $("ns-total-rodape").textContent = fmt.moeda(l);
      if (!parcelasEditadas) gerarParcelas();
      conferir();
      desenharGuias();
    }
    $("ns-iss").addEventListener("input", () => { issManual = true; recalcular(); });
    ["ns-valor", "ns-aliq", "ns-ir", "ns-inss", "ns-pis", "ns-cofins", "ns-csll"].forEach((id) => $(id).addEventListener("input", recalcular));
    $("ns-retido").onchange = recalcular;
    ["ns-nparc", "ns-venc1", "ns-intervalo"].forEach((id) => $(id).addEventListener("input", () => { gerarParcelas(); conferir(); }));
    $("ns-parcelas").addEventListener("input", () => { parcelasEditadas = true; conferir(); });
    $("ns-gerar").onchange = () => { $("ns-fin").hidden = !$("ns-gerar").checked; };
    $("ns-guias").addEventListener("input", (e) => { if (e.target.dataset.k) vencEditados[e.target.dataset.k] = e.target.value; });
    $("ns-guias-gerar").onchange = () => { $("ns-guias").hidden = !$("ns-guias-gerar").checked; };
    $("ns-emissao").addEventListener("change", () => { vencEditados = {}; sugerirVencimentos(); });
    sugerirVencimentos();
    $("ns-forn").onchange = () => document.querySelectorAll(".ns-novo").forEach((el) => { el.hidden = $("ns-forn").value !== "novo"; });
    recalcular();

    $("ns-salvar").onclick = async (ev) => {
      const btn = ev.currentTarget, forn = $("ns-forn").value;
      if (!forn) { toast("Escolha o prestador", "warning"); return; }
      if (forn === "novo" && !$("ns-forn-nome").value.trim()) { toast("Informe o nome do novo prestador", "warning"); return; }
      if (!$("ns-numero").value.trim()) { toast("Informe o número da NFS-e", "warning"); return; }
      if (!$("ns-desc").value.trim()) { toast("Descreva o serviço prestado", "warning"); return; }
      if (num($("ns-valor").value) <= 0) { toast("Informe o valor do serviço", "warning"); return; }
      const corpo = {
        fornecedor_id: forn !== "novo" ? Number(forn) : null,
        fornecedor_nome: forn === "novo" ? $("ns-forn-nome").value.trim() : null,
        fornecedor_cnpj: forn === "novo" ? $("ns-forn-cnpj").value.trim() : null,
        numero: $("ns-numero").value, data_emissao: $("ns-emissao").value, codigo_verificacao: $("ns-verif").value,
        os_id: $("ns-os").value ? Number($("ns-os").value) : null, descricao: $("ns-desc").value, obs: $("ns-obs").value,
        valor_servico: num($("ns-valor").value), aliquota_iss: num($("ns-aliq").value), valor_iss: num($("ns-iss").value),
        iss_retido: $("ns-retido").value === "1",
        ret_ir: num($("ns-ir").value), ret_inss: num($("ns-inss").value), ret_pis: num($("ns-pis").value),
        ret_cofins: num($("ns-cofins").value), ret_csll: num($("ns-csll").value),
        gerar_guias: $("ns-guias-gerar").checked,
        guias_vencimentos: Object.fromEntries([...document.querySelectorAll(".ns-guia-venc")].map((i) => [i.dataset.k, i.value])),
        financeiro: $("ns-gerar").checked ? {
          gerar: true, forma_pagamento: $("ns-forma").value,
          parcelas: [...document.querySelectorAll("#ns-parcelas tbody tr")].map((tr) => ({
            vencimento: tr.querySelector(".ns-pv").value, valor: num(tr.querySelector(".ns-pval").value) })),
        } : { gerar: false },
      };
      btn.disabled = true;
      try {
        const r = await API.post("/api/xml/nota-servico", corpo);
        Modal.fechar();
        toast(`${r.documento} lançada: líquido ${fmt.moeda(r.liquido)}`);
        document.getElementById("xml-resultado").innerHTML = `
          <div class="xml-ok"><i class="fa-solid fa-circle-check"></i>
            <div><b>${esc(r.documento)} — ${esc(r.fornecedor)}</b> lançada.<br>
            Serviço ${fmt.moeda(r.valor)} · líquido a pagar ${fmt.moeda(r.liquido)}${r.contas_a_pagar ? ` · ${r.contas_a_pagar} conta(s) a pagar no Financeiro` : ""}.
            ${(r.guias || []).length ? `<br><small>Guias lançadas: ${r.guias.map((g) => `${g.nome} ${fmt.moeda(g.valor)} vence ${fmt.data(g.vencimento)}`).join(" · ")}</small>` : ""}</div></div>`;
        carregarHistorico();
      } catch (e) { toast(e.message, "error"); btn.disabled = false; }
    };
  }
  document.getElementById("ns-abrir")?.addEventListener("click", abrirNotaServico);

  carregarHistorico();
})();
