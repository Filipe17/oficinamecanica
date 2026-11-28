/* =======================================================================
   dashboard.js — Painel principal
   -----------------------------------------------------------------------
   Ordem da tela:
     1. Agendamentos e clientes (agendamentos do mês, clientes agendados,
        comparecimento e clientes por sexo)
     2. Financeiro e oficina (5 indicadores)
     3. Precisa de atenção (atrasos, estoque crítico, garantias, aniversários)
     4. Gráficos (fluxo de caixa, faturamento, OS por status, serviços)
     5. Próximos agendamentos (tabela)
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
  };
  const STATUS_AG = {
    agendado: ["Agendado", "dash-pill--neutro"],
    confirmado: ["Confirmado", "dash-pill--ok"],
  };

  // ---- Casca da página ----
  const skel = (n, cls = "") => Array.from({ length: n }, () => `<div class="dash-skel ${cls}"></div>`).join("");
  Layout.set(`
    <div class="page-head">
      <div><h1>Visão geral</h1><p>Agendamentos, clientes, financeiro e oficina</p></div>
    </div>

    <h2 class="dash-titulo">Agendamentos e clientes</h2>
    <section class="dash-ag" id="dash-ag">${skel(3, "dash-skel--alto")}</section>

    <h2 class="dash-titulo">Financeiro e oficina</h2>
    <section class="dash-kpis" id="dash-kpis">${skel(5)}</section>

    <h2 class="dash-titulo">Precisa de atenção</h2>
    <section class="dash-atencao" id="dash-atencao">${skel(4, "dash-skel--alto")}</section>

    <section class="dash-graficos">
      <div class="dash-card">
        <div class="dash-card__head">Fluxo de caixa — 6 meses
          <span class="dash-legenda"><i class="dash-sq dash-sq--p"></i>Entradas <i class="dash-sq dash-sq--a"></i>Saídas (tracejado)</span>
        </div>
        <div class="dash-canvas"><canvas id="g-fluxo" role="img" aria-label="Entradas e saídas por mês nos últimos 6 meses"></canvas></div>
      </div>
      <div class="dash-card">
        <div class="dash-card__head">Faturamento por mês (OS + PDV)</div>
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
      <div class="dash-card__head">Próximos agendamentos
        <a href="/agendamentos" class="btn btn--sm btn--ghost">Ver agenda</a>
      </div>
      <div id="dash-proximos">${skel(1)}</div>
    </section>
  `);

  // ---- 1. Agendamentos e clientes ----
  function renderAgendamentos(ag, sx) {
    const media = ag.clientes ? (ag.mes / ag.clientes).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) : "0";
    const decididos = ag.vieram + ag.faltaram;
    const comp = decididos ? Math.round((ag.vieram / decididos) * 100) : null;
    const total = sx.total || 0;
    const pF = total ? Math.round((sx.feminino / total) * 100) : 0;
    const pM = total ? Math.round((sx.masculino / total) * 100) : 0;
    const semInfo = Math.max(total - sx.feminino - sx.masculino, 0);
    const pN = total ? Math.max(100 - pF - pM, 0) : 0;

    document.getElementById("dash-ag").innerHTML = `
      <div class="dash-ag__col">
        <a class="dash-kpi" href="/agendamentos">
          <span class="dash-kpi__rot"><i class="fa-regular fa-calendar"></i> Agendamentos no mês</span>
          <span class="dash-kpi__val">${num(ag.mes)}</span>
          <span class="dash-kpi__sub">${num(ag.semana)} para os próximos 7 dias</span>
        </a>
        <a class="dash-kpi" href="/agendamentos">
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
  function renderKpis(f) {
    const ant = f.receita_mes_anterior || 0;
    let delta = `<span class="dash-kpi__sub">Sem receita no mês passado</span>`;
    if (ant > 0) {
      const d = Math.round(((f.receita_mes - ant) / ant) * 100);
      const sobe = d >= 0;
      delta = `<span class="dash-kpi__sub ${sobe ? "dash-up" : "dash-down"}">
        <i class="fa-solid ${sobe ? "fa-arrow-trend-up" : "fa-arrow-trend-down"}"></i>
        ${sobe ? "+" : ""}${d}% vs. mês passado</span>`;
    }
    const margem = f.receita_mes > 0 ? Math.round((f.lucro_mes / f.receita_mes) * 100) : null;
    const temAtraso = f.atraso_qtd > 0;

    document.getElementById("dash-kpis").innerHTML = `
      <a class="dash-kpi dash-kpi--hero" href="/financeiro">
        <span class="dash-kpi__rot">Receita do mês</span>
        <span class="dash-kpi__val">${fmt.moeda(f.receita_mes)}</span>
        ${delta}
      </a>
      <a class="dash-kpi" href="/financeiro">
        <span class="dash-kpi__rot">Lucro do mês</span>
        <span class="dash-kpi__val">${fmt.moeda(f.lucro_mes)}</span>
        <span class="dash-kpi__sub">${margem === null ? "Receita menos despesas pagas" : margem + "% da receita"}</span>
      </a>
      <a class="dash-kpi" href="/financeiro">
        <span class="dash-kpi__rot">A receber</span>
        <span class="dash-kpi__val">${fmt.moeda(f.a_receber)}</span>
        <span class="dash-kpi__sub">${num(f.a_receber_qtd)} ${f.a_receber_qtd === 1 ? "conta" : "contas"}</span>
      </a>
      <a class="dash-kpi" href="/ordem_servico">
        <span class="dash-kpi__rot">OS em aberto</span>
        <span class="dash-kpi__val">${num(f.os_abertas)}</span>
        <span class="dash-kpi__sub">${num(f.os_aguardando_pecas)} aguardando peça</span>
      </a>
      <a class="dash-kpi ${temAtraso ? "dash-kpi--alerta" : ""}" href="/cobrancas">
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
      bloco("fa-hand-holding-dollar", "Cobranças em atraso", "/cobrancas", atrasos, "Nenhuma cobrança vencida.") +
      bloco("fa-box-open", "Estoque crítico", "/estoque", estoque, "Estoque em dia.") +
      bloco("fa-shield-halved", "Garantias vencendo", "/garantias", gar, "Nenhuma garantia vence em breve.") +
      bloco("fa-cake-candles", "Aniversariantes", "/clientes", aniv, "Nenhum aniversário nos próximos 7 dias.");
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
    const eixoCat = { grid: { display: false }, border: { color: c.grid }, ticks: { color: c.tick, autoSkip: false } };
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
    const meses = (d.meses || []).map(nomeMes);
    const ent = d.fluxo?.entradas || [], sai = d.fluxo?.saidas || [];
    const barra = { backgroundColor: c.p, borderRadius: 4, borderSkipped: "start", maxBarThickness: 24 };

    desenhar("g-fluxo", {
      type: "line",
      data: { labels: meses, datasets: [
        { label: "Entradas", data: ent, borderColor: c.p, backgroundColor: c.p, borderWidth: 2, tension: .3,
          pointRadius: 0, pointHoverRadius: 5, borderCapStyle: "round", borderJoinStyle: "round" },
        { label: "Saídas", data: sai, borderColor: c.a, backgroundColor: c.a, borderWidth: 2, tension: .3,
          borderDash: [6, 4], pointRadius: 0, pointHoverRadius: 5, borderCapStyle: "round" },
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

  // ---- 5. Próximos agendamentos ----
  function renderProximos(lista) {
    const el = document.getElementById("dash-proximos");
    if (!lista.length) {
      el.innerHTML = `<p class="dash-vazio">Nenhum agendamento marcado. <a href="/agendamentos">Agendar</a></p>`;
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
  async function carregar() {
    const [d, gar, aniv] = await Promise.all([
      API.get("/api/dashboard"),
      API.get("/api/garantias/vencendo").then((r) => r.dados || []).catch(() => []),
      API.get("/api/clientes/aniversariantes?dias=7").then((r) => r.dados || []).catch(() => []),
    ]);
    ultimo = d;
    renderAgendamentos(d.agendamentos, d.sexo);
    renderKpis(d.financeiro);
    renderAtencao(d, gar, aniv);
    renderGraficos(d);
    renderProximos(d.proximos || []);
  }

  try {
    await carregar();
  } catch (e) {
    toast("Falha ao carregar o dashboard: " + e.message, "error");
  }
  window.__recarregarIntervalo = 30000;
  window.__recarregar = carregar;
})();
