/* =======================================================================
   dashboard.js — Painel principal
   -----------------------------------------------------------------------
   Ordem da tela:
     1. Agendamentos e clientes (agendamentos do mês, clientes agendados,
        comparecimento e clientes por sexo)
     2. Financeiro e oficina (5 indicadores)
     3. Precisa de atenção (atrasos, estoque crítico, garantias, aniversários)
     4. Gráficos (fluxo de caixa, faturamento, OS por status, serviços)
     5. Agendamentos do período (tabela)
   Dados: /api/dashboard (uma chamada), /api/garantias/vencendo e
   /api/clientes/aniversariantes. Atualiza sozinho via window.__recarregar.
   ======================================================================= */
(async () => {
  await Layout.iniciar("dashboard", "Dashboard");

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
  const num = (v) => (Number(v) || 0).toLocaleString("pt-BR");
  const pct = (v) => (Number(v) || 0).toLocaleString("pt-BR", { maximumFractionDigits: 0 }) + "%";
  const NOME_MES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
  const nomeMes = (ym) => NOME_MES[Number(String(ym).slice(5, 7)) - 1] || ym;

  const STATUS_OS = {
    aberta: "Aberta", em_analise: "Em análise", aguardando_aprovacao: "Aguard. aprovação",
    aguardando_pecas: "Aguard. peças", em_execucao: "Em execução",
    finalizada_mecanico: "Finaliz. mecânico", finalizada: "Finalizada", cancelada: "Cancelada",
    cliente_aprovou: "Cliente aprovou",
  };
  const STATUS_AG = {
    agendado: ["Agendado", "dash-pill--neutro"],
    confirmado: ["Confirmado", "dash-pill--info"],
    compareceu: ["Compareceu", "dash-pill--ok"],
    faltou: ["Faltou", "dash-pill--falta"],
  };

  // ---- Casca da página ----
  const skel = (n, cls = "") => Array.from({ length: n }, () => `<div class="dash-skel ${cls}"></div>`).join("");
  Layout.set(`
    <div class="page-head">
      <div class="dash-intro">
        <p>Este painel apresenta o resultado de <strong>Agendamento, Cliente, Financeiro e Oficina</strong></p>
        <p class="dash-intro__aviso" id="dash-sub" hidden></p>
      </div>
      <form class="dash-filtro dash-filtro--datas" id="dash-filtro" autocomplete="off">
        <label>Data inicial<input type="date" id="dash-ini" required></label>
        <label>Data final<input type="date" id="dash-fim" required></label>
      </form>
      <div class="dash-atualizacao" title="Atualizado em: última gravação de cliente, veículo, OS, lançamento, agendamento, produto ou serviço. Período: do registro mais antigo ao mais recente.">
        <div class="dash-atualizacao__linha"><span>Atualizado em:</span> <strong id="dash-atualizado">—</strong></div>
        <div class="dash-atualizacao__linha" title="Data mais antiga e mais recente dos registros: data da OS, vencimento da conta, data do agendamento e da venda"><span>Período:</span> <strong id="dash-periodo-dados">—</strong></div>
      </div>
    </div>
    <form class="dash-filtro dash-filtro--linha" id="dash-filtro2" autocomplete="off">
      <label>Cliente<select id="dash-cli"><option value="">Todos os clientes</option></select></label>
      <label>Veículo<select id="dash-vei"><option value="">Todos os veículos</option></select></label>
      <label>OS<select id="dash-os"><option value="">Todas as OS</option></select></label>
      <label>Orçamento<select id="dash-orc"><option value="">Todos os orçamentos</option></select></label>
      <button type="button" class="btn btn--ghost btn--sm" id="dash-limpar" hidden><i class="fa-solid fa-xmark"></i> Limpar filtros</button>
    </form>

    <h2 class="dash-titulo">Agendamentos e clientes</h2>
    <section class="dash-ag" id="dash-ag">${skel(3, "dash-skel--alto")}</section>

    <h2 class="dash-titulo">Financeiro e oficina</h2>
    <section class="dash-kpis" id="dash-kpis">${skel(5)}</section>

    <h2 class="dash-titulo">Precisa de atenção</h2>
    <section class="dash-atencao" id="dash-atencao">${skel(4, "dash-skel--alto")}</section>

    <section class="dash-graficos">
      <div class="dash-card">
        <div class="dash-card__head">Fluxo de caixa
          <span class="dash-legenda"><i class="dash-sq dash-sq--p"></i>Entradas <i class="dash-sq dash-sq--a"></i>Saídas (tracejado)</span>
        </div>
        <div class="dash-canvas"><canvas id="g-fluxo" role="img" aria-label="Entradas e saídas por mês nos últimos 6 meses"></canvas></div>
      </div>
      <div class="dash-card">
        <div class="dash-card__head"><span id="dash-fat-tit">Faturamento por mês</span> (OS + PDV)</div>
        <div class="dash-canvas"><canvas id="g-fat" role="img" aria-label="Faturamento por mês nos últimos 6 meses"></canvas></div>
      </div>
      <div class="dash-card">
        <div class="dash-card__head">OS por status</div>
        <div class="dash-canvas"><canvas id="g-status" role="img" aria-label="Quantidade de ordens de serviço por status"></canvas></div>
      </div>
      <div class="dash-card">
        <div class="dash-card__head">Serviços mais vendidos</div>
        <div class="dash-canvas"><canvas id="g-serv" role="img" aria-label="Serviços mais vendidos"></canvas></div>
      </div>
    </section>

    <section class="dash-card dash-tabela">
      <div class="dash-card__head">Agendamentos do período
        <a href="/sistema/agendamentos" class="btn btn--sm btn--ghost">Ver agenda</a>
      </div>
      <div id="dash-proximos">${skel(1)}</div>
    </section>
  `);

  // ---- 1. Agendamentos e clientes ----
  function renderAgendamentos(ag, sx) {
    const media = ag.clientes ? (ag.total / ag.clientes).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) : "0";
    const decididos = ag.vieram + ag.faltaram;
    const comp = decididos ? Math.round((ag.vieram / decididos) * 100) : null;
    const total = sx.total || 0;
    const pF = total ? Math.round((sx.feminino / total) * 100) : 0;
    const pM = total ? Math.round((sx.masculino / total) * 100) : 0;
    const semInfo = Math.max(total - sx.feminino - sx.masculino, 0);
    const pN = total ? Math.max(100 - pF - pM, 0) : 0;

    document.getElementById("dash-ag").innerHTML = `
      <div class="dash-ag__col">
        <a class="dash-kpi" href="/sistema/agendamentos">
          <span class="dash-kpi__rot"><i class="fa-regular fa-calendar"></i> Agendamentos no período</span>
          <span class="dash-kpi__val">${num(ag.total)}</span>
          <span class="dash-kpi__sub">${num(ag.semana)} para os próximos 7 dias</span>
        </a>
        <a class="dash-kpi" href="/sistema/agendamentos">
          <span class="dash-kpi__rot"><i class="fa-solid fa-users"></i> Clientes agendados</span>
          <span class="dash-kpi__val">${num(ag.clientes)}</span>
          <span class="dash-kpi__sub">${media} agendamento por cliente</span>
        </a>
      </div>
      <div class="dash-kpi">
        <span class="dash-kpi__rot"><i class="fa-solid fa-user-check"></i> Comparecimento</span>
        <span class="dash-kpi__val">${comp === null ? "—" : pct(comp)}</span>
        <span class="dash-kpi__sub">${num(ag.vieram)} vieram · ${num(ag.faltaram)} faltaram</span>
        <div class="dash-meter" role="img" aria-label="Comparecimento ${comp ?? 0}%"><div style="width:${comp ?? 0}%"></div></div>
      </div>
      <div class="dash-card dash-sexo">
        <div class="dash-card__head dash-sexo__head">Clientes por sexo</div>
        <div class="dash-sexo__grid">
          <div class="dash-sexo__item dash-sexo--f">
            <div class="dash-sexo__av"><i class="fa-solid fa-person-dress"></i></div>
            <div class="dash-sexo__pct">${pF}%</div>
            <span class="dash-sexo__pill">Mulheres · ${num(sx.feminino)}</span>
          </div>
          <div class="dash-sexo__item dash-sexo--m">
            <div class="dash-sexo__av"><i class="fa-solid fa-person"></i></div>
            <div class="dash-sexo__pct">${pM}%</div>
            <span class="dash-sexo__pill">Homens · ${num(sx.masculino)}</span>
          </div>
        </div>
        <p class="dash-sexo__rodape">${pN}% não informaram o sexo (${num(semInfo)} ${semInfo === 1 ? "cliente" : "clientes"}).</p>
      </div>`;
  }

  // ---- 2. Financeiro e oficina ----
  function renderKpis(f, per) {
    const ant = f.receita_anterior || 0;
    const titAnt = `Período anterior: ${fmt.data(per.anterior_inicio)} a ${fmt.data(per.anterior_fim)}`;
    let delta = `<span class="dash-kpi__sub" title="${titAnt}">Sem receita no período anterior</span>`;
    if (ant > 0) {
      const d = Math.round(((f.receita - ant) / ant) * 100);
      const sobe = d >= 0;
      delta = `<span class="dash-kpi__sub ${sobe ? "dash-up" : "dash-down"}" title="${titAnt}">
        <i class="fa-solid ${sobe ? "fa-arrow-trend-up" : "fa-arrow-trend-down"}"></i>
        ${sobe ? "+" : ""}${d}% vs. período anterior</span>`;
    }
    const margem = f.receita > 0 ? Math.round((f.lucro / f.receita) * 100) : null;
    const temAtraso = f.atraso_qtd > 0;

    document.getElementById("dash-kpis").innerHTML = `
      <a class="dash-kpi dash-kpi--hero" href="/sistema/financeiro">
        <span class="dash-kpi__rot">Receita no período</span>
        <span class="dash-kpi__val">${fmt.moeda(f.receita)}</span>
        ${delta}
      </a>
      <a class="dash-kpi" href="/sistema/financeiro">
        <span class="dash-kpi__rot">Lucro no período</span>
        <span class="dash-kpi__val">${fmt.moeda(f.lucro)}</span>
        <span class="dash-kpi__sub">${margem === null ? "Receita menos despesas pagas" : margem + "% da receita"}</span>
      </a>
      <a class="dash-kpi" href="/sistema/financeiro">
        <span class="dash-kpi__rot">A receber</span>
        <span class="dash-kpi__val">${fmt.moeda(f.a_receber)}</span>
        <span class="dash-kpi__sub">${num(f.a_receber_qtd)} ${f.a_receber_qtd === 1 ? "conta" : "contas"}</span>
      </a>
      <a class="dash-kpi" href="/sistema/ordem_servico">
        <span class="dash-kpi__rot">OS em aberto</span>
        <span class="dash-kpi__val">${num(f.os_abertas)}</span>
        <span class="dash-kpi__sub">${num(f.os_aguardando_pecas)} aguardando peça</span>
      </a>
      <a class="dash-kpi ${temAtraso ? "dash-kpi--alerta" : ""}" href="/sistema/cobrancas">
        <span class="dash-kpi__rot"><i class="fa-solid ${temAtraso ? "fa-triangle-exclamation" : "fa-circle-check"}"></i> Em atraso</span>
        <span class="dash-kpi__val">${fmt.moeda(f.atraso_total)}</span>
        <span class="dash-kpi__sub">${temAtraso ? `${num(f.atraso_qtd)} ${f.atraso_qtd === 1 ? "cobrança" : "cobranças"}` : "Nenhuma cobrança vencida"}</span>
      </a>`;
  }

  // ---- 3. Precisa de atenção ----
  const empresa = () => (Layout.config || {}).empresa_nome || "Oficina";
  const zapLink = (tel, msg) => {
    const n = String(tel || "").replace(/\D/g, "");
    return n ? `<a class="dash-zap" title="Enviar WhatsApp" target="_blank" rel="noopener"
      href="https://wa.me/55${n}?text=${encodeURIComponent(msg)}"><i class="fa-brands fa-whatsapp"></i></a>` : "";
  };
  const bloco = (icone, titulo, link, linhas, vazio) => `
    <div class="dash-card">
      <div class="dash-card__head"><span><i class="fa-solid ${icone}"></i> ${titulo}</span>
        <a href="${link}" class="dash-link">Ver</a></div>
      ${linhas.length ? linhas.join("") : `<p class="dash-vazio">${vazio}</p>`}
    </div>`;
  const linha = (esq, dir, extra = "") =>
    `<div class="dash-linha"><span class="dash-linha__nome">${esq}</span><span class="dash-linha__dir">${dir}${extra}</span></div>`;

  function renderAtencao(d, garantias, aniversarios) {
    const hoje = new Date(); hoje.setHours(0, 0, 0, 0);
    const diasAtraso = (v) => {
      const dt = new Date(String(v).slice(0, 10) + "T00:00");
      return isNaN(dt) ? 0 : Math.round((hoje - dt) / 86400000);
    };
    const atrasos = (d.atrasados || []).map((a) =>
      linha(esc(a.nome || "—"), `${fmt.moeda(a.falta)} <small>${diasAtraso(a.vencimento)}d</small>`));
    const estoque = (d.criticos || []).map((p) =>
      linha(esc(p.nome), `${num(p.estoque_atual)} un <small>mín. ${num(p.estoque_minimo)}</small>`));
    const gar = garantias.slice(0, 5).map((g) => {
      const veic = [g.veiculo_modelo, g.veiculo_placa].filter(Boolean).join(" ") || g.cliente_nome || "—";
      const quando = g.dias_restantes === 0 ? "hoje" : `${g.dias_restantes} dias`;
      const msg = `Olá ${(g.cliente_nome || "").split(" ")[0]}! Aqui é da ${empresa()}. A garantia do serviço` +
        `${veic ? ` no seu ${veic}` : ""} vence em ${fmt.data(g.data_fim)}. Se notou qualquer problema, traga o veículo para avaliarmos.`;
      return linha(esc(veic), `<span class="${g.dias_restantes <= 7 ? "dash-urgente" : ""}">${quando}</span>`, zapLink(g.whatsapp || g.telefone, msg));
    });
    const aniv = aniversarios.slice(0, 5).map((c) => {
      const quando = c.dias_para_aniversario === 0 ? "hoje" : `em ${c.dias_para_aniversario}d`;
      const msg = `Olá ${c.nome.split(" ")[0]}! Feliz aniversário! A equipe da ${empresa()} deseja muita saúde e alegria.`;
      return linha(esc(c.nome), quando, zapLink(c.whatsapp || c.telefone, msg));
    });

    document.getElementById("dash-atencao").innerHTML =
      bloco("fa-hand-holding-dollar", "Cobranças em atraso", "/sistema/cobrancas", atrasos, "Nenhuma cobrança vencida.") +
      bloco("fa-box-open", "Estoque crítico", "/sistema/estoque", estoque, "Estoque em dia.") +
      bloco("fa-shield-halved", "Garantias vencendo", "/sistema/garantias", gar, "Nenhuma garantia vence em breve.") +
      bloco("fa-cake-candles", "Aniversariantes", "/sistema/clientes", aniv, "Nenhum aniversário nos próximos 7 dias.");
  }

  // ---- 4. Gráficos ----
  const graficos = {};
  function cores() {
    const escuro = document.documentElement.getAttribute("data-theme") === "dark";
    return escuro
      ? { p: "#22b8c0", a: "#f9a826", grid: "#24323f", tick: "#8a9baa", tip: "#0b1118" }
      : { p: "#0e7c86", a: "#f59e0b", grid: "#e6ebf0", tick: "#64748b", tip: "#1a2530" };
  }
  const moedaCurta = (v) => {
    const n = Number(v) || 0;
    if (Math.abs(n) >= 1000) return "R$ " + (n / 1000).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " mil";
    return "R$ " + n.toLocaleString("pt-BR", { maximumFractionDigits: 0 });
  };
  function opcoes(c, { horizontal = false, moeda = false } = {}) {
    const eixoValor = { grid: { color: c.grid }, border: { display: false },
      ticks: { color: c.tick, callback: moeda ? moedaCurta : undefined, precision: 0 }, beginAtZero: true };
    const eixoCat = { grid: { display: false }, border: { color: c.grid }, ticks: { color: c.tick, autoSkip: true, maxRotation: 0 } };
    return {
      responsive: true, maintainAspectRatio: false, animation: false,
      indexAxis: horizontal ? "y" : "x",
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: { backgroundColor: c.tip, padding: 10, boxPadding: 4,
          callbacks: { label: (ctx) => ` ${ctx.dataset.label}: ${moeda ? fmt.moeda(ctx.parsed[horizontal ? "x" : "y"]) : num(ctx.parsed[horizontal ? "x" : "y"])}` } },
      },
      scales: horizontal ? { x: eixoValor, y: eixoCat } : { x: eixoCat, y: eixoValor },
    };
  }
  function desenhar(id, config, temDados) {
    const canvas = document.getElementById(id);
    if (!canvas) return;
    const box = canvas.parentElement;
    let vazio = box.querySelector(".dash-sem-dados");
    if (!temDados) {
      if (graficos[id]) { graficos[id].destroy(); delete graficos[id]; }
      canvas.style.display = "none";
      if (!vazio) box.insertAdjacentHTML("beforeend", `<div class="dash-sem-dados"><i class="fa-solid fa-chart-simple"></i>Sem dados ainda</div>`);
      return;
    }
    canvas.style.display = "";
    if (vazio) vazio.remove();
    const g = graficos[id];
    if (g && g.config.type === config.type) {
      g.data = config.data; g.options = config.options; g.update("none");
    } else {
      if (g) g.destroy();
      graficos[id] = new Chart(canvas, config);
    }
  }

  let ultimo = null;
  function renderGraficos(d) {
    const c = cores();
    Chart.defaults.font.family = "Inter, system-ui, sans-serif";
    Chart.defaults.font.size = 11;
    const eixo = d.eixo || { tipo: "mes", chaves: [] };
    const porDia = eixo.tipo === "dia";
    const anos = new Set(eixo.chaves.map((k) => k.slice(0, 4)));
    const meses = eixo.chaves.map((k) => porDia
      ? `${k.slice(8, 10)}/${k.slice(5, 7)}`
      : nomeMes(k) + (anos.size > 1 ? "/" + k.slice(2, 4) : ""));
    document.getElementById("dash-fat-tit").textContent = porDia ? "Faturamento por dia" : "Faturamento por mês";
    const ponto = eixo.chaves.length <= 1 ? 4 : 0;
    const ent = d.fluxo?.entradas || [], sai = d.fluxo?.saidas || [];
    const barra = { backgroundColor: c.p, borderRadius: 4, borderSkipped: "start", maxBarThickness: 24 };

    desenhar("g-fluxo", {
      type: "line",
      data: { labels: meses, datasets: [
        { label: "Entradas", data: ent, borderColor: c.p, backgroundColor: c.p, borderWidth: 2, tension: .3,
          pointRadius: ponto, pointHoverRadius: 5, borderCapStyle: "round", borderJoinStyle: "round" },
        { label: "Saídas", data: sai, borderColor: c.a, backgroundColor: c.a, borderWidth: 2, tension: .3,
          borderDash: [6, 4], pointRadius: ponto, pointHoverRadius: 5, borderCapStyle: "round" },
      ] },
      options: opcoes(c, { moeda: true }),
    }, ent.some((v) => v) || sai.some((v) => v));

    desenhar("g-fat", {
      type: "bar",
      data: { labels: meses, datasets: [{ label: "Faturamento", data: d.faturamento || [], ...barra }] },
      options: opcoes(c, { moeda: true }),
    }, (d.faturamento || []).some((v) => v));

    const st = d.os_status || [];
    desenhar("g-status", {
      type: "bar",
      data: { labels: st.map((r) => STATUS_OS[r.status] || r.status),
        datasets: [{ label: "OS", data: st.map((r) => r.total), ...barra, maxBarThickness: 18 }] },
      options: opcoes(c, { horizontal: true }),
    }, st.length > 0);

    const sv = d.servicos_top || [];
    desenhar("g-serv", {
      type: "bar",
      data: { labels: sv.map((r) => String(r.descricao || "").slice(0, 28)),
        datasets: [{ label: "Vezes", data: sv.map((r) => r.qtd), ...barra, maxBarThickness: 18 }] },
      options: opcoes(c, { horizontal: true }),
    }, sv.length > 0);
  }

  // Redesenha os gráficos ao trocar o tema claro/escuro.
  new MutationObserver(() => { if (ultimo) renderGraficos(ultimo); })
    .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  // ---- 5. Agendamentos do período ----
  function renderProximos(lista) {
    const el = document.getElementById("dash-proximos");
    if (!lista.length) {
      el.innerHTML = `<p class="dash-vazio">Nenhum agendamento neste período. <a href="/sistema/agendamentos">Abrir a agenda</a></p>`;
      return;
    }
    const sexo = { F: "F", M: "M" };
    el.innerHTML = `
      <div class="table-wrap"><table class="dash-tab">
        <thead><tr><th>Data</th><th>Cliente</th><th>Sexo</th><th>Veículo</th><th>Serviço</th><th>Status</th></tr></thead>
        <tbody>${lista.map((a) => {
          const [rot, cls] = STATUS_AG[a.status] || [a.status, "dash-pill--neutro"];
          const veic = [a.veiculo_modelo, a.veiculo_placa].filter(Boolean).join(" ");
          return `<tr>
            <td>${fmt.data(a.data)}${a.hora ? " " + esc(a.hora) : ""}</td>
            <td>${esc(a.cliente || "—")}</td>
            <td>${sexo[a.sexo] || "—"}</td>
            <td>${esc(veic || "—")}</td>
            <td>${esc(a.servico || a.descricao || "—")}</td>
            <td><span class="dash-pill ${cls}">${esc(rot)}</span></td>
          </tr>`;
        }).join("")}</tbody>
      </table></div>`;
  }

  // ---- Carregamento (também usado pela atualização automática) ----
  // Filtro de período: padrão do 1º de janeiro do ano atual até hoje.
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const campoIni = document.getElementById("dash-ini");
  const campoFim = document.getElementById("dash-fim");
  const hoje = new Date();
  campoIni.value = `${hoje.getFullYear()}-01-01`;
  campoFim.value = iso(hoje);

  // ---- Filtros de cliente, veículo, OS e orçamento ----
  const selCli = document.getElementById("dash-cli");
  const selVei = document.getElementById("dash-vei");
  const selOs = document.getElementById("dash-os");
  const selOrc = document.getElementById("dash-orc");
  const btnLimpar = document.getElementById("dash-limpar");
  let listas = { veiculos: [], os: [], orcamentos: [] };

  const preencher = (sel, todos, itens, rotulo) => {
    const atual = sel.value;
    sel.innerHTML = `<option value="">${todos}</option>` +
      itens.map((x) => `<option value="${x.id}">${esc(rotulo(x))}</option>`).join("");
    sel.value = itens.some((x) => String(x.id) === atual) ? atual : "";
  };
  const rotuloOrdem = (pref) => (o) =>
    [o.numero || `${pref} ${o.id}`, o.cliente, o.placa, STATUS_OS[o.status] || o.status].filter(Boolean).join(" · ");

  async function carregarOpcoes() {
    const qs = new URLSearchParams();
    if (selCli.value) qs.set("cliente_id", selCli.value);
    if (selVei.value) qs.set("veiculo_id", selVei.value);
    listas = await API.get("/api/dashboard/opcoes?" + qs);
    if (selCli.options.length <= 1) preencher(selCli, "Todos os clientes", listas.clientes, (c) => c.nome);
    preencher(selVei, "Todos os veículos", listas.veiculos,
      (v) => [v.placa, [v.marca, v.modelo].filter(Boolean).join(" ")].filter(Boolean).join(" · "));
    preencher(selOs, "Todas as OS", listas.os, rotuloOrdem("OS"));
    preencher(selOrc, "Todos os orçamentos", listas.orcamentos, rotuloOrdem("Orç."));
  }

  const filtroAtivo = () => !!(selCli.value || selVei.value || selOs.value || selOrc.value);

  selCli.addEventListener("change", async () => {
    selVei.value = ""; selOs.value = ""; selOrc.value = "";
    await carregarOpcoes(); aplicarFiltro();
  });
  selVei.addEventListener("change", async () => {
    const v = listas.veiculos.find((x) => String(x.id) === selVei.value);
    if (v && v.cliente_id && !selCli.value) selCli.value = String(v.cliente_id);
    await carregarOpcoes(); aplicarFiltro();
  });
  selOs.addEventListener("change", aplicarFiltro);
  selOrc.addEventListener("change", aplicarFiltro);
  btnLimpar.addEventListener("click", async () => {
    selCli.value = ""; selVei.value = ""; selOs.value = ""; selOrc.value = "";
    await carregarOpcoes(); aplicarFiltro();
  });

  async function carregar() {
    const qs = new URLSearchParams({ inicio: campoIni.value, fim: campoFim.value });
    if (selCli.value) qs.set("cliente_id", selCli.value);
    if (selVei.value) qs.set("veiculo_id", selVei.value);
    if (selOs.value) qs.set("os_id", selOs.value);
    if (selOrc.value) qs.set("orcamento_id", selOrc.value);
    let [d, gar, aniv] = await Promise.all([
      API.get("/api/dashboard?" + qs),
      API.get("/api/garantias/vencendo").then((r) => r.dados || []).catch(() => []),
      API.get("/api/clientes/aniversariantes?dias=7").then((r) => r.dados || []).catch(() => []),
    ]);
    // Garantias e aniversariantes vêm de outras rotas: aplica o filtro aqui.
    if (d.filtro && d.filtro.ativo) {
      const ids = [selOs.value, selOrc.value].filter(Boolean).map(String);
      gar = gar.filter((g) =>
        (!selCli.value || String(g.cliente_id) === selCli.value) &&
        (!selVei.value || String(g.veiculo_id) === selVei.value) &&
        (!ids.length || ids.includes(String(g.os_id))));
      const clis = new Set((d.filtro.clientes || []).map(String));
      aniv = aniv.filter((c) => clis.has(String(c.id)));
    }
    ultimo = d;
    btnLimpar.hidden = !filtroAtivo();
    const dt = d.atualizado_em ? new Date(String(d.atualizado_em).replace(" ", "T")) : null;
    document.getElementById("dash-atualizado").textContent = dt && !isNaN(dt)
      ? `${dt.toLocaleDateString("pt-BR")} às ${dt.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}`
      : "—";
    const pd = d.dados_periodo || {};
    document.getElementById("dash-periodo-dados").textContent =
      pd.inicio && pd.fim ? `${fmt.data(String(pd.inicio).slice(0, 10))} a ${fmt.data(String(pd.fim).slice(0, 10))}` : "—";
    const aviso = document.getElementById("dash-sub");
    aviso.hidden = !(d.filtro && d.filtro.pdv_excluido);
    aviso.textContent = "Filtrando por veículo, OS ou orçamento: as vendas do PDV não entram nas contas.";
    renderAgendamentos(d.agendamentos, d.sexo);
    renderKpis(d.financeiro, d.periodo);
    renderAtencao(d, gar, aniv);
    renderGraficos(d);
    renderProximos(d.proximos || []);
  }

  async function aplicarFiltro() {
    if (!campoIni.value || !campoFim.value) return;           // data incompleta: espera terminar
    if (campoIni.value > campoFim.value) {
      toast("A data inicial não pode ser depois da data final.", "error");
      return;
    }
    try { await carregar(); }
    catch (e) { toast("Falha ao carregar o dashboard: " + e.message, "error"); }
  }
  campoIni.addEventListener("change", aplicarFiltro);
  campoFim.addEventListener("change", aplicarFiltro);
  document.getElementById("dash-filtro").addEventListener("submit", (e) => { e.preventDefault(); aplicarFiltro(); });

  await Promise.all([aplicarFiltro(), carregarOpcoes().catch(() => {})]);
  window.__recarregarIntervalo = 30000;
  window.__recarregar = carregar;
})();
