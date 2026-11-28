/* =======================================================================
   clientes.js — Página de Clientes (usa o componente genérico Crud)
   ======================================================================= */
(async () => {
  await Layout.iniciar("clientes", "Clientes");

  // Só-leitura quando o nível do perfil no módulo "clientes" for < 2 (completo).
  const somenteLeitura = (Layout.permissoes?.clientes ?? 2) < 2;

  const crud = new Crud({
    endpoint: "/api/clientes",
    titulo: "Clientes",
    singular: "Cliente",
    subtitulo: "Cadastro de pessoas físicas e jurídicas",
    somenteLeitura,
    paginado: true,
    ordemPadrao: "nome",
    modalGrande: true,
    colunas: [
      { chave: "nome", titulo: "Nome" },
      { chave: "cpf_cnpj", titulo: "CPF/CNPJ" },
      { chave: "telefone", titulo: "Telefone" },
      { chave: "cidade", titulo: "Cidade" },
      { chave: "estado", titulo: "UF" },
      { chave: "_comunicacoes", titulo: "Histórico", render: (v, row) =>
          `<button class="icon-btn btn--sm" title="Histórico de comunicações"
            onclick="event.stopPropagation();window.__com.abrir(${row.id},'${(row.nome||'').replace(/'/g,"\'")}')">
            <i class="fa-solid fa-comments"></i>
          </button>` },
      { chave: "saldo_conta", titulo: "Saldo a favor", render: (v, row) =>
          `<button class="btn btn--sm ${Number(v) > 0 ? "btn--outline" : "btn--ghost"}" title="Conta corrente do cliente"
            onclick="event.stopPropagation();window.__conta.abrir(${row.id},'${(row.nome||'').replace(/'/g,"\\'")}')">
            <i class="fa-solid fa-wallet"></i> ${Number(v) > 0 ? `<b style="color:var(--success,#16a34a)">${fmt.moeda(v)}</b>` : "—"}
          </button>` },
      ...(Layout.config?.fidelidade_ativo === "1" ? [{ chave: "pontos_fidelidade", titulo: "Pontos", render: (v, row) =>
          `<button class="btn btn--sm ${Number(v) > 0 ? "btn--outline" : "btn--ghost"}" title="Programa de fidelidade"
            onclick="event.stopPropagation();window.__fid.abrir(${row.id},'${(row.nome||'').replace(/'/g,"\\'")}')">
            <i class="fa-solid fa-star" style="color:#f59e0b"></i> ${Number(v) ? Number(v).toLocaleString("pt-BR") : "—"}
          </button>` }] : []),
      { chave: "limite_credito", titulo: "Limite / Saldo", render: (v, row) => {
          const limite = Number(v || 0);
          if (!limite) return `<span style="color:var(--text-muted);font-size:.8rem">—</span>`;
          const saldo = Number(row.saldo_devedor || 0);
          const pct = Math.min(Math.round(saldo / limite * 100), 100);
          const cor = pct >= 100 ? "#e74c3c" : pct >= 80 ? "#e67e22" : "#27ae60";
          const label = pct >= 100
            ? `<span style="color:#e74c3c;font-weight:700">Limite atingido</span>`
            : pct >= 80
            ? `<span style="color:#e67e22">⚠ ${pct}% usado</span>`
            : `<span style="color:#27ae60">${fmt.moeda(limite - saldo)} disponível</span>`;
          return `<div style="font-size:.8rem">
            <div>${fmt.moeda(saldo)} / ${fmt.moeda(limite)}</div>
            <div style="background:#eee;border-radius:4px;height:4px;margin-top:2px;width:80px">
              <div style="background:${cor};width:${pct}%;height:4px;border-radius:4px"></div>
            </div>
            <div style="margin-top:1px">${label}</div>
          </div>`;
        }},
    ],
    campos: [
      { nome: "nome", label: "Nome / Razão Social", obrigatorio: true, larguraTotal: true },
      { nome: "tipo", label: "Tipo", tipo: "select", opcoes: [["PF", "Pessoa Física"], ["PJ", "Pessoa Jurídica"]] },
      { nome: "cpf_cnpj", label: "CPF / CNPJ", mascara: "cpf_cnpj", placeholder: "000.000.000-00" },
      { nome: "telefone", label: "Telefone", mascara: "telefone", placeholder: "(00) 0000-0000" },
      { nome: "whatsapp", label: "WhatsApp", mascara: "telefone", placeholder: "(00) 00000-0000" },
      { nome: "email", label: "E-mail", tipo: "email" },
      { nome: "cep", label: "CEP", cep: true, placeholder: "00000-000" },
      { nome: "endereco", label: "Endereço", larguraTotal: true },
      { nome: "numero", label: "Número" },
      { nome: "bairro", label: "Bairro" },
      { nome: "cidade", label: "Cidade" },
      { nome: "estado", label: "Estado (UF)" },
      { nome: "data_nascimento", label: "Data de Nascimento", tipo: "date" },
      { nome: "sexo", label: "Sexo", tipo: "select", opcoes: [["", "Não informado"], ["F", "Feminino"], ["M", "Masculino"]] },
      { nome: "limite_credito", label: "Limite de Crédito (R$)", tipo: "number", placeholder: "0 = sem limite" },
      { nome: "observacoes", label: "Observações", tipo: "textarea", larguraTotal: true },
    ],
  });
  // -----------------------------------------------------------------------
  // Histórico de Comunicações
  // -----------------------------------------------------------------------
  const CANAL_ICONE = {
    ligacao:  { icon: "fa-phone",        cor: "#3b82f6", label: "Ligação" },
    whatsapp: { icon: "fa-brands fa-whatsapp", cor: "#25d366", label: "WhatsApp" },
    email:    { icon: "fa-envelope",     cor: "#0d9488", label: "Email" },
    visita:   { icon: "fa-person-walking", cor: "#8b5cf6", label: "Visita" },
    outro:    { icon: "fa-note-sticky",  cor: "#94a3b8", label: "Outro" },
  };

  window.__com = {
    async abrir(clienteId, clienteNome) {
      Modal.abrir(
        `<i class="fa-solid fa-comments"></i> Comunicações — ${clienteNome}`,
        `<div id="com-body"><div class="loading"><i class="fa-solid fa-spinner spin"></i></div></div>`,
        `<button class="btn btn--ghost" onclick="Modal.fechar()">Fechar</button>
         ${Layout.usuario?.perfil !== "mecanico" ? '<button class="btn btn--primary" id="com-add-btn"><i class="fa-solid fa-plus"></i> Registrar contato</button>' : ""}`,
        true
      );
      await this._carregar(clienteId);

      const comAddBtn = document.getElementById("com-add-btn");
      if (comAddBtn) comAddBtn.onclick = () => this._abrirForm(clienteId);
    },

    async _carregar(clienteId) {
      const alvo = document.getElementById("com-body");
      if (!alvo) return;
      try {
        const r = await API.get(`/api/clientes/${clienteId}/comunicacoes`);
        const lista = r.dados || [];
        if (!lista.length) {
          alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-comments"></i>
            Nenhuma comunicação registrada ainda</div>`;
          return;
        }
        alvo.innerHTML = `
          <p style="font-size:.82rem;color:var(--text-muted);margin-bottom:.75rem">
            ${lista.length} registro(s) de comunicação
          </p>
          <div style="display:flex;flex-direction:column;gap:.6rem">
            ${lista.map((c) => {
              const cfg = CANAL_ICONE[c.canal] || CANAL_ICONE.outro;
              return `<div style="display:flex;gap:.75rem;align-items:flex-start;
                padding:.75rem;background:var(--bg-alt,#f8f9fa);border-radius:8px;
                border-left:3px solid ${cfg.cor}">
                <i class="fa-solid ${cfg.icon}" style="color:${cfg.cor};margin-top:2px;font-size:1rem;flex-shrink:0"></i>
                <div style="flex:1">
                  <div style="display:flex;justify-content:space-between;align-items:flex-start">
                    <strong style="font-size:.85rem">${cfg.label}${c.assunto ? ` — ${c.assunto}` : ""}</strong>
                    ${Layout.usuario?.perfil !== "mecanico" ? `<button class="icon-btn btn--sm" onclick="window.__com._excluir(${c.id},${clienteId})" style="flex-shrink:0"><i class="fa-solid fa-trash" style="font-size:.7rem"></i></button>` : ""}
                  </div>
                  <div style="font-size:.82rem;color:#555;margin:.2rem 0">${c.descricao}</div>
                  <div style="font-size:.75rem;color:var(--text-muted)">
                    ${fmt.dataHora(c.criado_em)} · ${c.usuario_nome || "sistema"}
                  </div>
                </div>
              </div>`;
            }).join("")}
          </div>`;
      } catch(e) {
        if (alvo) alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${e.message}</div>`;
      }
    },

    _abrirForm(clienteId) {
      Modal.abrir(`<i class="fa-solid fa-plus"></i> Registrar Contato`,
        `<div class="form-grid" id="com-form">
          <div class="field col-2"><label>Canal *</label>
            <select id="com-canal">
              <option value="ligacao">📞 Ligação telefônica</option>
              <option value="whatsapp">💬 WhatsApp</option>
              <option value="email">✉️ Email</option>
              <option value="visita">🚶 Visita presencial</option>
              <option value="outro">📝 Outro</option>
            </select>
          </div>
          <div class="field col-2"><label>Assunto</label>
            <input id="com-assunto" placeholder="Ex: Orçamento aprovado, Reclamação…">
          </div>
          <div class="field col-2"><label>Descrição *</label>
            <textarea id="com-desc" rows="3" style="width:100%;font-family:inherit;
              padding:.5rem;border:1px solid var(--border,#ddd);border-radius:6px"
              placeholder="Descreva o conteúdo da conversa…"></textarea>
          </div>
        </div>`,
        `<button class="btn btn--ghost" onclick="Modal.fechar()">Cancelar</button>
         <button class="btn btn--primary" id="com-salvar-btn">
           <i class="fa-solid fa-check"></i> Salvar
         </button>`);

      document.getElementById("com-salvar-btn").onclick = async () => {
        const desc = document.getElementById("com-desc")?.value.trim();
        if (!desc) { toast("Informe a descrição", "warning"); return; }
        const btn = document.getElementById("com-salvar-btn");
        btn.disabled = true;
        btn.innerHTML = `<i class="fa-solid fa-spinner spin"></i> Salvando…`;
        try {
          await API.post(`/api/clientes/${clienteId}/comunicacoes`, {
            canal: document.getElementById("com-canal")?.value,
            assunto: document.getElementById("com-assunto")?.value.trim() || "",
            descricao: desc,
          });
          toast("Contato registrado");
          Modal.fechar();
          // Reabre o modal de histórico
          setTimeout(() => {
            const nome = document.title || "";
            window.__com.abrir(clienteId, "");
          }, 300);
        } catch(e) {
          toast(e.message, "error");
          btn.disabled = false;
          btn.innerHTML = `<i class="fa-solid fa-check"></i> Salvar`;
        }
      };
    },

    async _excluir(mid, clienteId) {
      if (!confirm("⚠️ Excluir registro\n\nEsta ação não pode ser desfeita.")) return;
      try {
        await API.delete(`/api/clientes/comunicacoes/${mid}`);
        toast("Registro excluído");
        this._carregar(clienteId);
      } catch(e) { toast(e.message, "error"); }
    },
  };

  // -----------------------------------------------------------------------
  // Conta corrente do cliente (saldo a favor)
  // -----------------------------------------------------------------------
  const escC = (s) => String(s ?? "").replace(/[&<>"']/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);
  const podeLancarConta = ["administrador", "gerente", "financeiro"].includes(Layout.usuario?.perfil);

  window.__conta = {
    async abrir(cid, nome) {
      Modal.abrir(`<i class="fa-solid fa-wallet"></i> Conta corrente — ${escC(nome)}`,
        `<div id="conta-body"><div class="loading"><i class="fa-solid fa-spinner spin"></i></div></div>`,
        `<button class="btn btn--ghost" onclick="Modal.fechar();window.__recarregar()">Fechar</button>`, true);
      this._carregar(cid);
    },

    async _carregar(cid) {
      const body = document.getElementById("conta-body");
      try {
        const r = await API.get(`/api/clientes/${cid}/conta`);
        const movs = r.movimentos || [];
        body.innerHTML = `
          <div class="stat-grid" style="margin-bottom:1rem">
            <div class="stat ${r.saldo > 0 ? "stat--success" : "stat--info"}"><div class="stat__icon"><i class="fa-solid fa-wallet"></i></div>
              <div class="stat__body"><div class="stat__value">${fmt.moeda(r.saldo)}</div><div class="stat__label">Saldo a favor</div></div></div>
          </div>
          <p class="muted" style="font-size:.8rem;margin:0 0 1rem">O saldo pode ser usado como forma de pagamento no Caixa e na baixa do Financeiro.
            Valores pagos a mais numa baixa do Financeiro entram aqui automaticamente.</p>
          ${podeLancarConta ? `
          <div class="form-grid" id="conta-form" style="margin-bottom:1rem;align-items:end">
            <div class="field"><label>Tipo</label><select name="tipo">
              <option value="credito">Crédito (aumenta o saldo)</option>
              <option value="debito">Débito (usa/reduz o saldo)</option></select></div>
            <div class="field"><label>Valor (R$)</label><input type="number" step="0.01" min="0.01" name="valor"></div>
            <div class="field col-2"><label>Motivo</label><input name="descricao" placeholder="Ex.: devolução de peça não utilizada"></div>
            <div class="field"><button class="btn btn--primary" id="conta-lancar"><i class="fa-solid fa-plus"></i> Lançar</button></div>
          </div>` : ""}
          ${movs.length ? `<div class="table-wrap"><table class="data">
            <thead><tr><th>Data</th><th>Origem</th><th>Descrição</th><th>Usuário</th><th class="text-right">Valor</th></tr></thead>
            <tbody>${movs.map((m) => `<tr>
              <td>${fmt.dataHora(m.criado_em)}</td>
              <td><small>${escC(m.origem_rotulo)}</small></td>
              <td>${escC(m.descricao || "-")}</td>
              <td><small>${escC(m.usuario_nome || "sistema")}</small></td>
              <td class="text-right" style="color:${m.tipo === "credito" ? "var(--success,#16a34a)" : "var(--danger,#ef4444)"}">
                ${m.tipo === "credito" ? "+" : "−"} ${fmt.moeda(m.valor)}</td></tr>`).join("")}
            </tbody></table></div>`
          : `<div class="empty"><i class="fa-solid fa-inbox"></i>Nenhum movimento</div>`}`;

        const btn = document.getElementById("conta-lancar");
        if (btn) btn.onclick = async () => {
          const campo = (n) => document.querySelector(`#conta-form [name="${n}"]`);
          try {
            await API.post(`/api/clientes/${cid}/conta`, {
              tipo: campo("tipo").value, valor: parseFloat(campo("valor").value) || 0,
              descricao: campo("descricao").value.trim(),
            });
            toast("Lançamento registrado");
            this._carregar(cid);
          } catch (e) { toast(e.message, "error"); }
        };
      } catch (e) {
        body.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${escC(e.message)}</div>`;
      }
    },
  };

  // -----------------------------------------------------------------------
  // Programa de fidelidade (pontos -> saldo a favor)
  // -----------------------------------------------------------------------
  const podeResgatar = ["administrador", "gerente", "financeiro", "atendente", "caixa"].includes(Layout.usuario?.perfil);
  const podeAjustarPontos = ["administrador", "gerente"].includes(Layout.usuario?.perfil);

  window.__fid = {
    async abrir(cid, nome) {
      Modal.abrir(`<i class="fa-solid fa-star" style="color:#f59e0b"></i> Fidelidade — ${escC(nome)}`,
        `<div id="fid-body"><div class="loading"><i class="fa-solid fa-spinner spin"></i></div></div>`,
        `<button class="btn btn--ghost" onclick="Modal.fechar();window.__recarregar()">Fechar</button>`, true);
      this._carregar(cid);
    },

    async _carregar(cid) {
      const body = document.getElementById("fid-body");
      try {
        const r = await API.get(`/api/clientes/${cid}/fidelidade`);
        const g = r.regras, movs = r.movimentos || [];
        const podeAgora = g.ativo && r.pontos >= g.minimo_resgate;
        body.innerHTML = `
          <div class="stat-grid" style="margin-bottom:1rem">
            <div class="stat stat--warning"><div class="stat__icon"><i class="fa-solid fa-star"></i></div>
              <div class="stat__body"><div class="stat__value">${r.pontos.toLocaleString("pt-BR")}</div><div class="stat__label">Pontos</div></div></div>
            <div class="stat stat--success"><div class="stat__icon"><i class="fa-solid fa-wallet"></i></div>
              <div class="stat__body"><div class="stat__value">${fmt.moeda(r.valor_equivalente)}</div><div class="stat__label">Valem em saldo</div></div></div>
          </div>
          <p class="muted" style="font-size:.8rem;margin:0 0 1rem">
            ${g.ativo ? `Ganha 1 ponto a cada ${fmt.moeda(g.reais_por_ponto)} pagos. Cada ponto vale ${fmt.moeda(g.valor_ponto)}; resgate a partir de ${g.minimo_resgate} pontos, que viram saldo a favor para usar no Caixa ou no Financeiro.`
              : "O programa de fidelidade está desativado em Configurações."}</p>
          ${podeResgatar && g.ativo ? `<div class="form-grid" id="fid-resgate" style="margin-bottom:.75rem;align-items:end">
            <div class="field"><label>Pontos para resgatar</label>
              <input type="number" name="pontos" min="${g.minimo_resgate}" max="${Math.max(r.pontos, 0)}" step="1" value="${Math.max(r.pontos, 0)}" ${podeAgora ? "" : "disabled"}></div>
            <div class="field"><small class="muted" id="fid-equiv"></small></div>
            <div class="field"><button class="btn btn--success" id="fid-resgatar" ${podeAgora ? "" : "disabled"}
              title="${podeAgora ? "" : `Mínimo de ${g.minimo_resgate} pontos`}"><i class="fa-solid fa-gift"></i> Resgatar em saldo</button></div>
          </div>` : ""}
          ${podeAjustarPontos ? `<details style="margin-bottom:1rem"><summary class="muted" style="cursor:pointer;font-size:.85rem">Ajuste manual de pontos</summary>
            <div class="form-grid" id="fid-ajuste" style="margin-top:.5rem;align-items:end">
              <div class="field"><label>Pontos (use negativo para retirar)</label><input type="number" step="1" name="pontos"></div>
              <div class="field col-2"><label>Motivo</label><input name="descricao" placeholder="Ex.: bônus de indicação"></div>
              <div class="field"><button class="btn btn--outline" id="fid-ajustar">Lançar ajuste</button></div>
            </div></details>` : ""}
          ${movs.length ? `<div class="table-wrap"><table class="data">
            <thead><tr><th>Data</th><th>Movimento</th><th>Descrição</th><th>Usuário</th><th class="text-right">Pontos</th></tr></thead>
            <tbody>${movs.map((m) => `<tr>
              <td>${fmt.dataHora(m.criado_em)}</td><td><small>${escC(m.tipo_rotulo)}</small></td>
              <td>${escC(m.descricao || "-")}</td><td><small>${escC(m.usuario_nome || "sistema")}</small></td>
              <td class="text-right" style="color:${m.pontos > 0 ? "var(--success,#16a34a)" : "var(--danger,#ef4444)"}">
                ${m.pontos > 0 ? "+" : ""}${Number(m.pontos).toLocaleString("pt-BR")}</td></tr>`).join("")}
            </tbody></table></div>`
          : `<div class="empty"><i class="fa-solid fa-star"></i>Nenhum ponto ainda</div>`}`;

        const inp = document.querySelector("#fid-resgate [name=pontos]");
        const equiv = document.getElementById("fid-equiv");
        const atualizar = () => { if (inp && equiv) equiv.textContent = `= ${fmt.moeda((parseInt(inp.value, 10) || 0) * g.valor_ponto)} de saldo`; };
        if (inp) { inp.addEventListener("input", atualizar); atualizar(); }
        const btnR = document.getElementById("fid-resgatar");
        if (btnR) btnR.onclick = async () => {
          const qtd = parseInt(inp.value, 10) || 0;
          if (!confirm(`Resgatar ${qtd} pontos em ${fmt.moeda(qtd * g.valor_ponto)} de saldo a favor?`)) return;
          try { const x = await API.post(`/api/clientes/${cid}/fidelidade/resgatar`, { pontos: qtd });
                toast(`${fmt.moeda(x.valor)} creditados no saldo do cliente`); this._carregar(cid); }
          catch (e) { toast(e.message, "error"); }
        };
        const btnA = document.getElementById("fid-ajustar");
        if (btnA) btnA.onclick = async () => {
          const campo = (n) => document.querySelector(`#fid-ajuste [name="${n}"]`);
          try { await API.post(`/api/clientes/${cid}/fidelidade`, { pontos: parseInt(campo("pontos").value, 10) || 0, descricao: campo("descricao").value.trim() });
                toast("Ajuste registrado"); this._carregar(cid); }
          catch (e) { toast(e.message, "error"); }
        };
      } catch (e) {
        body.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${escC(e.message)}</div>`;
      }
    },
  };

  window.__recarregar = () => crud.carregar();
  crud.montar();
})();
