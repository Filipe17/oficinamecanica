/* =======================================================================
   configuracoes.js — Configurações da empresa (somente administrador)
   Nome, CNPJ, telefone, endereço (com busca por CEP) e logo.
   Máscaras de telefone/CNPJ/CEP são aplicadas ao digitar. O CEP preenche
   rua, bairro, cidade e estado automaticamente (ViaCEP); número é digitado.
   ======================================================================= */
(async () => {
  await Layout.iniciar("configuracoes", "Configurações");

  if (Layout.usuario?.perfil !== "administrador") {
    Layout.set(`<div class="empty"><i class="fa-solid fa-lock"></i>Acesso restrito ao administrador.</div>`);
    return;
  }

  const c = Layout.config || {};
  let logoAtual = c.empresa_logo || "";

  /* ---------------- máscaras (embutidas para não depender do crud.js) ------ */
  const mascara = {
    cnpj(v) {
      v = (v || "").replace(/\D/g, "").slice(0, 14);
      return v.replace(/(\d{2})(\d)/, "$1.$2").replace(/(\d{3})(\d)/, "$1.$2")
              .replace(/(\d{3})(\d)/, "$1/$2").replace(/(\d{4})(\d{1,2})$/, "$1-$2");
    },
    telefone(v) {
      v = (v || "").replace(/\D/g, "").slice(0, 11);
      if (v.length <= 10) return v.replace(/(\d{2})(\d)/, "($1) $2").replace(/(\d{4})(\d{1,4})$/, "$1-$2");
      return v.replace(/(\d{2})(\d)/, "($1) $2").replace(/(\d{5})(\d{1,4})$/, "$1-$2");
    },
    cep(v) {
      v = (v || "").replace(/\D/g, "").slice(0, 8);
      return v.replace(/(\d{5})(\d{1,3})$/, "$1-$2");
    },
  };

  Layout.set(`
    <div class="page-head">
      <div><h1>Configurações</h1><p>Dados da empresa que aparecem no sistema e nos recibos</p></div>
    </div>
    <div class="card" style="max-width:760px"><div class="card__body">
      <div class="form-grid" id="cfg-form">
        <div class="field col-2"><label>Nome da empresa</label>
          <input name="empresa_nome" value="${c.empresa_nome || ""}" placeholder="Ex: Oficina do Zé Ltda"></div>
        <div class="field"><label>CNPJ</label>
          <input name="empresa_cnpj" data-mask="cnpj" value="${c.empresa_cnpj || ""}" placeholder="00.000.000/0000-00"></div>
        <div class="field"><label>Telefone</label>
          <input name="empresa_telefone" data-mask="telefone" value="${c.empresa_telefone || ""}" placeholder="(00) 00000-0000"></div>

        <div class="field"><label>CEP</label>
          <input name="empresa_cep" data-mask="cep" data-cep="1" value="${c.empresa_cep || ""}" placeholder="00000-000"></div>
        <div class="field"><label>Número</label>
          <input name="empresa_numero" value="${c.empresa_numero || ""}" placeholder="123"></div>
        <div class="field col-2"><label>Endereço (rua)</label>
          <input name="empresa_endereco" value="${c.empresa_endereco || ""}" placeholder="Preenchido pelo CEP"></div>
        <div class="field"><label>Bairro</label>
          <input name="empresa_bairro" value="${c.empresa_bairro || ""}" placeholder="Preenchido pelo CEP"></div>
        <div class="field"><label>Cidade</label>
          <input name="empresa_cidade" value="${c.empresa_cidade || ""}" placeholder="Preenchido pelo CEP"></div>
        <div class="field"><label>Estado (UF)</label>
          <input name="empresa_estado" value="${c.empresa_estado || ""}" maxlength="2" placeholder="UF" style="text-transform:uppercase"></div>

        <div class="field"><label>Regime tributário</label>
          <select name="empresa_regime_tributario">
            ${["", "Simples Nacional", "Lucro Presumido", "Lucro Real"].map((r) =>
              `<option value="${r}" ${(c.empresa_regime_tributario || "") === r ? "selected" : ""}>${r || "— selecione —"}</option>`).join("")}
          </select></div>
        <div class="field"><label>Inscrição Estadual</label>
          <input name="empresa_inscricao_estadual" value="${c.empresa_inscricao_estadual || ""}" placeholder="ISENTO ou número"></div>
      </div>

      <h3 style="margin:22px 0 4px;font-size:15px">Provedor fiscal &mdash; BrasilNFe</h3>
      <p class="text-muted" style="margin:0 0 12px;font-size:13px">
        Com a <a href="https://www.brasilnfe.com.br" target="_blank" rel="noopener">BrasilNFe</a>, toda a parte burocr&aacute;tica
        (certificado digital, assinatura, envio &agrave; SEFAZ e &agrave; prefeitura, XML e PDF) fica com o provedor.
        O sistema emite a <b>NFC-e (cupom fiscal) das pe&ccedil;as</b> e a <b>NFS-e dos servi&ccedil;os</b> direto da OS e do Caixa.
      </p>
      <div class="form-grid" id="cfg-form-provedor">
        <div class="field"><label>Provedor fiscal</label>
          <select name="fiscal_provedor" id="cfg-fiscal-provedor">
            <option value="" ${(c.fiscal_provedor || "") !== "brasilnfe" ? "selected" : ""}>Nenhum</option>
            <option value="brasilnfe" ${c.fiscal_provedor === "brasilnfe" ? "selected" : ""}>BrasilNFe</option>
          </select></div>
        <div class="field"><label>Token da BrasilNFe <span class="text-muted" style="font-weight:400">(token da empresa)</span></label>
          <input type="password" name="brasilnfe_token" value="${c.brasilnfe_token || ""}" placeholder="Cole aqui o token do painel BrasilNFe" autocomplete="new-password" style="font-family:monospace"></div>
        <div class="field"><label>CSOSN / CST do ICMS (padr&atilde;o)</label>
          <input name="fiscal_csosn_padrao" value="${c.fiscal_csosn_padrao || "102"}" placeholder="102" maxlength="3"></div>
        <div class="field"><label>CST do PIS/COFINS (padr&atilde;o)</label>
          <input name="fiscal_pis_cofins_cst" value="${c.fiscal_pis_cofins_cst || "49"}" placeholder="49" maxlength="2"></div>
        <div class="field"><label>Origem da mercadoria (padr&atilde;o)</label>
          <select name="fiscal_origem_padrao">
            ${[["0", "0 — Nacional"], ["1", "1 — Estrangeira (importação direta)"], ["2", "2 — Estrangeira (mercado interno)"]]
              .map(([v, t]) => `<option value="${v}" ${(c.fiscal_origem_padrao || "0") === v ? "selected" : ""}>${t}</option>`).join("")}
          </select></div>
        <div class="field"><label>CFOP padr&atilde;o <span class="text-muted" style="font-weight:400">(quando o produto n&atilde;o tem)</span></label>
          <input name="fiscal_cfop_padrao" value="${c.fiscal_cfop_padrao || "5102"}" placeholder="5102" maxlength="4"></div>
        <div class="field col-2"><p style="font-size:.8rem;color:var(--text-muted);margin:0">
          <i class="fa-solid fa-circle-info"></i>
          O <b>certificado A1</b> e o <b>CSC</b> da NFC-e s&atilde;o cadastrados no painel da BrasilNFe (n&atilde;o aqui).
          Comece em <b>Homologa&ccedil;&atilde;o</b> nos campos de ambiente abaixo e confirme CSOSN/CST e CFOP com o contador.
          Cada produto precisa de <b>NCM</b> e cada servi&ccedil;o do <b>c&oacute;digo LC 116</b>.</p></div>
      </div>

      <h3 style="margin:22px 0 4px;font-size:15px">NFC-e &mdash; Nota Fiscal Eletr&ocirc;nica (Cupom Fiscal / PDV)</h3>
      <p class="text-muted" id="cfg-nfce-brasilnfe" style="margin:0 0 8px;font-size:13px;display:none">
        Com a BrasilNFe, a NFC-e das pe&ccedil;as sai no Caixa ao receber o pagamento (op&ccedil;&atilde;o &ldquo;Emitir NFC-e&rdquo;)
        ou pela tela Notas Fiscais. Certificado e CSC ficam no painel da BrasilNFe.
      </p>
      <p class="text-muted" id="cfg-nfce-proprio" style="margin:0 0 8px;font-size:13px">
        Configure os dados fiscais e o certificado digital A1 (.pfx) para emiss&atilde;o de NFC-e.
        <strong>Sem o certificado, o sistema gera e salva o XML mas n&atilde;o transmite &agrave; SEFAZ.</strong>
      </p>
      <div id="cfg-aviso-esqueleto" style="background:#fef9c3;border:1px solid #f59e0b;border-radius:10px;padding:.85rem 1rem;margin-bottom:14px;display:${c.nfe_certificado_pfx&&c.nfce_csc?'none':'flex'};gap:.75rem;align-items:flex-start">
        <span style="font-size:1.2rem">&#x26A0;</span>
        <div>
          <strong style="color:#92400e">Modo Esqueleto &mdash; Aguardando ${c.nfe_certificado_pfx?"CSC":"Certificado Digital"}</strong><br>
          <span style="font-size:.82rem;color:#78350f">Preencha os dados abaixo e fa&ccedil;a o upload do <strong>.pfx</strong> para ativar a transmiss&atilde;o &agrave; SEFAZ.</span>
        </div>
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:1rem;margin-bottom:.5rem">
        <div style="border:1px solid var(--border);border-radius:12px;padding:1rem">
          <div style="font-weight:700;margin-bottom:.75rem;font-size:.88rem">
            <i class="fa-regular fa-file-lines" style="color:#6366f1;margin-right:6px"></i>Dados Fiscais
          </div>
          <div class="form-grid" id="cfg-form-nfce" style="gap:.55rem">
            <div class="field col-2"><label>NFC-e ativa?</label>
              <select name="nfce_ativo">
                <option value="0" ${(c.nfce_ativo||"0")==="0"?"selected":""}>N&atilde;o (desativada)</option>
                <option value="1" ${(c.nfce_ativo||"")==="1"?"selected":""}>Sim &mdash; emitir NFC-e no caixa</option>
              </select></div>
            <div class="field col-2"><label>CNPJ</label>
              <input value="${c.empresa_cnpj||""}" placeholder="00.000.000/0001-00" readonly style="background:var(--bg-alt);color:var(--text-muted);cursor:default"></div>
            <div class="field col-2"><label>Inscri&ccedil;&atilde;o Estadual</label>
              <input value="${c.empresa_inscricao_estadual||""}" placeholder="000.000.000.000" readonly style="background:var(--bg-alt);color:var(--text-muted);cursor:default"></div>
            <div class="field col-2"><label>UF (Estado)</label>
              <input value="${c.empresa_estado||""}" placeholder="SP" readonly style="background:var(--bg-alt);color:var(--text-muted);cursor:default"></div>
            <div class="field"><label>S&eacute;rie NFC-e</label>
              <input name="nfce_serie" value="${c.nfce_serie||"001"}" placeholder="001"></div>
            <div class="field"><label>Pr&oacute;ximo n&uacute;mero</label>
              <input type="number" name="nfce_numero_inicial" value="${c.nfce_numero_inicial||"1"}" min="1"></div>
            <div class="field col-2"><label>Ambiente</label>
              <select name="nfce_ambiente">
                <option value="homologacao" ${(c.nfce_ambiente||"homologacao")==="homologacao"?"selected":""}>Homologa&ccedil;&atilde;o (testes)</option>
                <option value="producao" ${(c.nfce_ambiente||"")==="producao"?"selected":""}>Produ&ccedil;&atilde;o (valendo)</option>
              </select></div>
            <div class="field col-2" style="font-size:.78rem;color:var(--text-muted)">
              <i class="fa-solid fa-circle-info"></i> CNPJ, IE e UF s&atilde;o editados nos Dados da empresa acima.
            </div>
          </div>
        </div>
        <div id="cfg-bloco-cert" style="border:1px solid var(--border);border-radius:12px;padding:1rem">
          <div style="font-weight:700;margin-bottom:.75rem;font-size:.88rem">
            <i class="fa-solid fa-lock" style="color:#f59e0b;margin-right:6px"></i>Certificado e CSC
          </div>
          <div class="form-grid" style="gap:.55rem">
            <div class="field col-2"><label>CSC &mdash; C&oacute;digo de Seguran&ccedil;a do Contribuinte <span class="text-muted" style="font-weight:400">(gerado na SEFAZ)</span></label>
              <input name="nfce_csc" value="${c.nfce_csc||""}" placeholder="Cole o CSC aqui..." autocomplete="off"></div>
            <div class="field col-2"><label>ID do CSC</label>
              <input name="nfce_csc_id" value="${c.nfce_csc_id||"000001"}" placeholder="000001"></div>
            <div class="field col-2"><label>Certificado Digital A1 (.pfx)</label>
              <div style="display:flex;gap:.5rem;align-items:center;flex-wrap:wrap">
                <label class="btn btn--primary btn--sm" style="cursor:pointer;margin:0">
                  <i class="fa-solid fa-key"></i> Selecionar .pfx
                  <input type="file" id="cfg-nfce-cert-input" accept=".pfx,.p12" style="display:none">
                </label>
                <span id="cfg-nfce-cert-nome" style="font-size:.82rem;color:var(--text-muted)">
                  ${c.nfe_certificado_pfx?"&#x2705; Certificado j&aacute; carregado":"Nenhum arquivo selecionado"}
                </span>
              </div>
              <input type="hidden" name="nfce_certificado_pfx" id="cfg-nfce-cert-dados" value=""></div>
            <div class="field col-2"><label>Senha do certificado</label>
              <input type="password" name="nfe_certificado_senha" value="${c.nfe_certificado_senha||""}" placeholder="Senha do arquivo .pfx" autocomplete="new-password"></div>
          </div>
        </div>
      </div>

      <h3 style="margin:22px 0 4px;font-size:15px">NFS-e &mdash; Nota Fiscal de Servi&ccedil;os Eletr&ocirc;nica</h3>
      <p class="text-muted" style="margin:0 0 12px;font-size:13px">
        Configure a emiss&atilde;o de NFS-e (nota de servi&ccedil;o municipal).
        O c&oacute;digo IBGE do munic&iacute;pio &eacute; exigido pela maioria dos provedores.
      </p>
      <div class="form-grid" id="cfg-form-nfse">
        <div class="field"><label>NFS-e ativa?</label>
          <select name="nfse_ativo">
            <option value="0" ${(c.nfse_ativo||"0")==="0"?"selected":""}>N&atilde;o (desativada)</option>
            <option value="1" ${(c.nfse_ativo||"")==="1"?"selected":""}>Sim &mdash; emitir NFS-e</option>
          </select></div>
        <div class="field"><label>Ambiente</label>
          <select name="nfse_ambiente">
            <option value="homologacao" ${(c.nfse_ambiente||"homologacao")==="homologacao"?"selected":""}>Homologa&ccedil;&atilde;o (teste)</option>
            <option value="producao" ${(c.nfse_ambiente||"")==="producao"?"selected":""}>Produ&ccedil;&atilde;o (valendo)</option>
          </select></div>
        <div class="field col-2 cfg-nfse-gateway"><label>Provedor NFS-e</label>
          <select name="nfse_provedor">
            ${["","focus","plugnotas","nfeio","enotas"].map((p)=>{
              const nm={"":"&mdash; selecione &mdash;",focus:"Focus NFe",plugnotas:"PlugNotas",nfeio:"NFe.io",enotas:"eNotas"};
              return `<option value="${p}" ${(c.nfse_provedor||"")===p?"selected":""}>${nm[p]}</option>`;
            }).join("")}
          </select></div>
        <div class="field col-2 cfg-nfse-gateway"><label>Token / chave da API</label>
          <input name="nfse_token" value="${c.nfse_token||""}" placeholder="Cole aqui o token do provedor" autocomplete="off"></div>
        <div class="field"><label>C&oacute;digo IBGE do munic&iacute;pio <a href="https://www.ibge.gov.br/explica/codigos-dos-municipios.php" target="_blank" style="font-size:.8rem">(consultar)</a></label>
          <input name="nfse_codigo_municipio" value="${c.nfse_codigo_municipio||""}" placeholder="Ex: 3550308 (S&atilde;o Paulo)"></div>
        <div class="field"><label>C&oacute;digo de tributa&ccedil;&atilde;o LC 116</label>
          <input name="nfse_codigo_tributacao" value="${c.nfse_codigo_tributacao||""}" placeholder="Ex: 14.01"></div>
        <div class="field col-2"><label>Inscri&ccedil;&atilde;o Municipal</label>
          <input name="empresa_inscricao_municipal" value="${c.empresa_inscricao_municipal||""}" placeholder="N&uacute;mero da inscri&ccedil;&atilde;o na prefeitura"></div>
        <div class="field col-2"><label>ISS retido na fonte?</label>
          <select name="nfse_iss_retido">
            <option value="0" ${(c.nfse_iss_retido||"0")==="0"?"selected":""}>N&atilde;o</option>
            <option value="1" ${(c.nfse_iss_retido||"")==="1"?"selected":""}>Sim &mdash; ISS retido pelo tomador</option>
          </select></div>
        <div class="field col-2"><p style="font-size:.8rem;color:var(--text-muted);margin:0">
          <i class="fa-solid fa-circle-info"></i>
          O regime tribut&aacute;rio fica nos Dados da empresa acima.
          O percentual de ISS de cada servi&ccedil;o &eacute; configurado no cadastro de Servi&ccedil;os.</p></div>
      </div>

            <h3 style="margin:22px 0 4px;font-size:15px">Boleto Bancário</h3>
      <p class="text-muted" style="margin:0 0 12px;font-size:13px">Escolha como os boletos serão emitidos. Preencha após contratar/habilitar.</p>
      <div class="form-grid" id="cfg-form-boleto">
        <div class="field col-2"><label>Método de emissão</label>
          <select name="boleto_metodo" id="cfg-boleto-metodo">
            ${[["", "— nenhum —"], ["provedor", "Via provedor (Asaas/Efí/Cora)"], ["banco", "Direto pelo banco"]].map(([v, t]) =>
              `<option value="${v}" ${(c.boleto_metodo || "") === v ? "selected" : ""}>${t}</option>`).join("")}
          </select></div>

        <!-- Campos do PROVEDOR -->
        <div class="field boleto-prov"><label>Provedor</label>
          <select name="boleto_provedor">
            ${["", "asaas", "efi", "cora", "cobrefacil"].map((p) => {
              const nomes = { "": "— nenhum —", asaas: "Asaas", efi: "Efí (Gerencianet)", cora: "Cora", cobrefacil: "Cobre Fácil" };
              return `<option value="${p}" ${(c.boleto_provedor || "") === p ? "selected" : ""}>${nomes[p]}</option>`;
            }).join("")}
          </select></div>
        <div class="field boleto-prov"><label>Ambiente</label>
          <select name="boleto_ambiente">
            ${["homologacao", "producao"].map((a) =>
              `<option value="${a}" ${(c.boleto_ambiente || "homologacao") === a ? "selected" : ""}>${a === "homologacao" ? "Homologação (teste)" : "Produção (valendo)"}</option>`).join("")}
          </select></div>
        <div class="field col-2 boleto-prov"><label>Token / chave da API do provedor</label>
          <input name="boleto_token" value="${c.boleto_token || ""}" placeholder="Cole aqui a chave de API do provedor de boleto" autocomplete="off"></div>

        <!-- Campos do BANCO (genéricos por enquanto; os específicos vêm ao implementar o banco) -->
        <div class="field boleto-banco"><label>Banco</label>
          <input name="boleto_banco" value="${c.boleto_banco || ""}" placeholder="Ex: Banco do Brasil, Sicoob…"></div>
        <div class="field boleto-banco"><label>Agência</label>
          <input name="boleto_agencia" value="${c.boleto_agencia || ""}" placeholder="0000"></div>
        <div class="field boleto-banco"><label>Conta</label>
          <input name="boleto_conta" value="${c.boleto_conta || ""}" placeholder="00000-0"></div>
        <div class="field boleto-banco"><label>Convênio / Cedente</label>
          <input name="boleto_convenio" value="${c.boleto_convenio || ""}" placeholder="Código do convênio/beneficiário"></div>
        <div class="field boleto-banco"><label>Carteira</label>
          <input name="boleto_carteira" value="${c.boleto_carteira || ""}" placeholder="Ex: 17, 09, 109…"></div>
        <div class="field boleto-banco"><label>Ambiente</label>
          <select name="boleto_banco_ambiente">
            ${["homologacao", "producao"].map((a) =>
              `<option value="${a}" ${(c.boleto_banco_ambiente || "homologacao") === a ? "selected" : ""}>${a === "homologacao" ? "Homologação (teste)" : "Produção (valendo)"}</option>`).join("")}
          </select></div>
        <div class="field col-2 boleto-banco"><label>Credenciais da API (Client ID / Secret)</label>
          <input name="boleto_banco_credenciais" value="${c.boleto_banco_credenciais || ""}" placeholder="Definiremos os campos exatos ao integrar o banco escolhido" autocomplete="off"></div>
      </div>

      <h3 style="margin:22px 0 4px;font-size:15px">Email (SMTP)</h3>
      <p class="text-muted" style="margin:0 0 12px;font-size:13px">
        Configurações do servidor de email para envio de cotações e pedidos de compra aos fornecedores.
        Funciona com Gmail, Outlook, Zoho, e qualquer provedor SMTP.
      </p>
      <div class="form-grid" id="cfg-form-smtp">
        <div class="field"><label>Servidor SMTP</label>
          <input name="smtp_host" value="${c.smtp_host || ""}" placeholder="ex: smtp.gmail.com"></div>
        <div class="field"><label>Porta</label>
          <input name="smtp_porta" type="number" value="${c.smtp_porta || "587"}" placeholder="587"></div>
        <div class="field"><label>Usuário / Email</label>
          <input name="smtp_usuario" type="email" value="${c.smtp_usuario || ""}" placeholder="seu@email.com"></div>
        <div class="field"><label>Senha / App Password</label>
          <input name="smtp_senha" type="password" value="${c.smtp_senha || ""}" placeholder="Senha ou App Password" autocomplete="off"></div>
        <div class="field"><label>SSL/TLS</label>
          <select name="smtp_ssl">
            <option value="0" ${(c.smtp_ssl || "0") === "0" ? "selected" : ""}>STARTTLS (porta 587)</option>
            <option value="1" ${(c.smtp_ssl || "") === "1" ? "selected" : ""}>SSL direto (porta 465)</option>
          </select></div>
        <div class="field"><label>Email remetente</label>
          <input name="smtp_email_remetente" type="email" value="${c.smtp_email_remetente || ""}" placeholder="Deixe vazio para usar o usuário"></div>
        <div class="field col-2"><label>Nome do remetente</label>
          <input name="smtp_nome_remetente" value="${c.smtp_nome_remetente || ""}" placeholder="Ex: Oficina do Zé — Compras"></div>
        <div class="field col-2"><label>Parabéns automático aos clientes</label>
          <select name="parabens_auto">
            <option value="1" ${(c.parabens_auto ?? "1") !== "0" ? "selected" : ""}>Ativado — envia email no dia do aniversário, a partir das 9h</option>
            <option value="0" ${c.parabens_auto === "0" ? "selected" : ""}>Desativado — só envio manual pelo Dashboard</option>
          </select>
          <small class="text-muted">Usa o SMTP acima. Cada cliente recebe no máximo um email por ano, e o envio fica no histórico de comunicações dele.</small></div>
      </div>

      <h3 style="margin:22px 0 4px;font-size:15px">Impressora de Etiquetas</h3>
      <p class="text-muted" style="margin:0 0 12px;font-size:13px">
        Defina o padrão de etiqueta da sua impressora. Será pré-selecionado ao imprimir etiquetas de produtos.
      </p>
      <div class="form-grid" id="cfg-form-etiqueta">
        <div class="field col-2"><label>Tipo de impressora / etiqueta padrão</label>
          <select name="etiqueta_tipo">
            <option value="pimaco_a4" ${(c.etiqueta_tipo||"pimaco_a4")==="pimaco_a4"?"selected":""}>Impressora comum — Pimaco A4 (3 colunas, 66×38mm)</option>
            <option value="termica_10x5" ${(c.etiqueta_tipo||"")==="termica_10x5"?"selected":""}>Térmica 10×5 cm — Zebra / Argox / Elgin</option>
            <option value="termica_10x3" ${(c.etiqueta_tipo||"")==="termica_10x3"?"selected":""}>Térmica 10×3 cm — Mini etiqueta</option>
          </select>
        </div>
        <div class="field"><label>Mostrar preço na etiqueta?</label>
          <select name="etiqueta_mostrar_preco">
            <option value="1" ${(c.etiqueta_mostrar_preco||"1")==="1"?"selected":""}>Sim</option>
            <option value="0" ${(c.etiqueta_mostrar_preco||"")==="0"?"selected":""}>Não</option>
          </select>
        </div>
        <div class="field"><label>Mostrar código de barras?</label>
          <select name="etiqueta_mostrar_barras">
            <option value="1" ${(c.etiqueta_mostrar_barras||"1")==="1"?"selected":""}>Sim (se disponível)</option>
            <option value="0" ${(c.etiqueta_mostrar_barras||"")==="0"?"selected":""}>Não</option>
          </select>
        </div>
        <div class="field"><label>Mostrar localização?</label>
          <select name="etiqueta_mostrar_local">
            <option value="1" ${(c.etiqueta_mostrar_local||"1")==="1"?"selected":""}>Sim</option>
            <option value="0" ${(c.etiqueta_mostrar_local||"")==="0"?"selected":""}>Não</option>
          </select>
        </div>
        <div class="field"><label>Mostrar nome da empresa?</label>
          <select name="etiqueta_mostrar_empresa">
            <option value="1" ${(c.etiqueta_mostrar_empresa||"1")==="1"?"selected":""}>Sim</option>
            <option value="0" ${(c.etiqueta_mostrar_empresa||"")==="0"?"selected":""}>Não</option>
          </select>
        </div>
      </div>

      <h3 style="margin:22px 0 4px;font-size:15px">Modo de Operação</h3>
      <p class="text-muted" style="margin:0 0 12px;font-size:13px">
        Configure como o sistema integra com o financeiro/caixa. Útil para clientes
        que ainda usam outro sistema de caixa/fiscal em paralelo.
      </p>
      <div class="form-grid" id="cfg-form-modo">
        <div class="field col-2"><label>Módulo financeiro / caixa</label>
          <select name="modo_financeiro">
            <option value="completo" ${(c.modo_financeiro||"completo")==="completo"?"selected":""}>
              Completo — gera lançamentos e usa o caixa do sistema
            </option>
            <option value="sem_caixa" ${(c.modo_financeiro||"")==="sem_caixa"?"selected":""}>
              Sem caixa — não gera lançamentos ao finalizar OS/orçamento (caixa externo)
            </option>
          </select>
        </div>
        <div class="field col-2"><label>Comissão do mecânico</label>
          <select name="comissao_momento">
            <option value="finalizacao" ${(c.comissao_momento||"finalizacao")!=="recebimento"?"selected":""}>
              Na finalização da OS — liberada assim que a OS é finalizada
            </option>
            <option value="recebimento" ${c.comissao_momento==="recebimento"?"selected":""}>
              No recebimento — fica pendente até a OS ser paga (Caixa ou baixa no Financeiro)
            </option>
          </select>
          <small class="text-muted">No modo <strong>Sem caixa</strong> o sistema não registra pagamentos, então a comissão é sempre liberada na finalização.</small>
        </div>
        <div class="field col-2"><label>Programa de fidelidade</label>
          <select name="fidelidade_ativo">
            <option value="0" ${(c.fidelidade_ativo || "0") !== "1" ? "selected" : ""}>Desativado</option>
            <option value="1" ${c.fidelidade_ativo === "1" ? "selected" : ""}>Ativado — cliente ganha pontos quando a OS é paga</option>
          </select></div>
        <div class="field"><label>Ganha 1 ponto a cada (R$)</label>
          <input name="fidelidade_reais_por_ponto" type="number" min="0.01" step="0.01" value="${c.fidelidade_reais_por_ponto || "10"}"></div>
        <div class="field"><label>Cada ponto vale no resgate (R$)</label>
          <input name="fidelidade_valor_ponto" type="number" min="0.01" step="0.01" value="${c.fidelidade_valor_ponto || "0.10"}"></div>
        <div class="field"><label>Resgate mínimo (pontos)</label>
          <input name="fidelidade_minimo_resgate" type="number" min="1" step="1" value="${c.fidelidade_minimo_resgate || "100"}"></div>
        <div class="field"><small class="text-muted" id="cfg-fid-exemplo"></small></div>
        <div class="field col-2">
          <p style="font-size:.82rem;color:var(--text-muted);margin:0">
            <i class="fa-solid fa-circle-info"></i>
            No modo <strong>Sem caixa</strong>: o menu Caixa/PDV é ocultado e ao finalizar
            uma OS ou orçamento nenhum lançamento financeiro é gerado automaticamente.
            Ideal para quem usa outro sistema de caixa/fiscal em paralelo.
          </p>
        </div>
        <div class="field col-2"><label>Módulo Nota Fiscal (NF-e)</label>
          <select name="modulo_nfe">
            <option value="habilitado" ${(c.modulo_nfe||"habilitado")==="habilitado"?"selected":""}>
              Habilitado — exibe o menu Notas Fiscais
            </option>
            <option value="desabilitado" ${(c.modulo_nfe||"")==="desabilitado"?"selected":""}>
              Desabilitado — oculta o menu Notas Fiscais
            </option>
          </select>
        </div>
      </div>

      <h3 style="margin:22px 0 4px;font-size:15px">Backup do Banco de Dados</h3>
      <p class="text-muted" style="margin:0 0 12px;font-size:13px">
        O sistema gera um backup automático todos os dias às 23h (horário de Brasília) e mantém os últimos 7 arquivos no servidor.
        <strong>No Railway o disco do servidor é apagado a cada atualização</strong>: ative o envio por e-mail abaixo
        para que cada backup fique guardado fora do servidor.
      </p>
      <div class="form-grid" id="cfg-form-backup" style="margin-bottom:.75rem">
        <div class="field"><label>Enviar backup diário por e-mail</label>
          <select name="backup_email_ativo">
            <option value="0" ${(c.backup_email_ativo || "0") !== "1" ? "selected" : ""}>Não</option>
            <option value="1" ${c.backup_email_ativo === "1" ? "selected" : ""}>Sim — enviar compactado todo dia</option>
          </select></div>
        <div class="field"><label>E-mail(s) que recebem o backup <span class="text-muted" style="font-weight:400">(separe por vírgula)</span></label>
          <input name="backup_email_destino" value="${c.backup_email_destino || ""}" placeholder="dono@empresa.com.br, contador@escritorio.com.br"></div>
        <div class="field col-2"><small class="text-muted">Usa o servidor SMTP da seção Email. O arquivo vai compactado (.sql.gz);
          se passar de 20 MB, vai um aviso para baixar pelo sistema. Use um e-mail que não seja o mesmo do servidor de envio, de preferência.</small></div>
      </div>
      <div id="cfg-backup-situacao" style="font-size:.82rem;margin-bottom:.75rem;padding:.6rem .8rem;border-radius:8px;background:var(--bg-alt,#f8f9fa)">
        <div><b>Último backup:</b> ${c.backup_ultimo_resultado ? String(c.backup_ultimo_resultado).replace(/</g, "&lt;") : "nenhum registrado ainda"}</div>
        <div><b>Último envio por e-mail:</b> ${c.backup_envio_resultado ? String(c.backup_envio_resultado).replace(/</g, "&lt;") : "nenhum ainda"}</div>
      </div>
      <div style="display:flex;gap:.75rem;flex-wrap:wrap;align-items:center;margin-bottom:1rem">
        <button class="btn btn--outline" id="cfg-backup-gerar">
          <i class="fa-solid fa-database"></i> Gerar backup agora
        </button>
        <button class="btn btn--outline" id="cfg-backup-email" title="Gera um backup agora e envia para os e-mails acima (salve as configurações antes)">
          <i class="fa-solid fa-envelope"></i> Enviar backup por e-mail agora
        </button>
        <button class="btn btn--ghost" id="cfg-backup-listar">
          <i class="fa-solid fa-list"></i> Ver backups disponíveis
        </button>
        <label class="btn btn--outline" style="cursor:pointer" title="Selecionar o arquivo .sql ou .sql.gz (recebido por e-mail) para restaurar">
          <i class="fa-solid fa-folder-open"></i> Restaurar de arquivo
          <input type="file" id="cfg-backup-upload" accept=".sql,.gz" style="display:none">
        </label>
        <span id="cfg-backup-status" style="font-size:.85rem;color:var(--text-muted)"></span>
      </div>
      <div id="cfg-backup-lista"></div>

      <div class="cfg-logo">
        <label>Logo da empresa</label>
        <div class="cfg-logo__box">
          <div class="cfg-logo__preview" id="cfg-preview">
            ${logoAtual ? `<img src="${logoAtual}" alt="logo">` : `<i class="fa-solid fa-image"></i><span>Sem logo</span>`}
          </div>
          <div class="cfg-logo__acoes">
            <label class="btn btn--ghost btn--sm">
              <i class="fa-solid fa-upload"></i> Escolher imagem
              <input type="file" id="cfg-file" accept="image/*" hidden>
            </label>
            <button class="btn btn--ghost btn--sm" id="cfg-remover" ${logoAtual ? "" : "style=display:none"}>
              <i class="fa-solid fa-trash"></i> Remover</button>
            <small class="text-muted">PNG ou JPG, até ~400 KB. Recomendado quadrado.</small>
          </div>
        </div>
      </div>

      <div style="margin-top:20px">
        <button class="btn btn--primary" id="cfg-salvar"><i class="fa-solid fa-check"></i> Salvar configurações</button>
      </div>
    </div></div>
  `);

  const form = document.getElementById("cfg-form");
  const campo = (nome) => form.querySelector(`[name="${nome}"]`);

  // Aplica máscaras ao digitar
  form.querySelectorAll("[data-mask]").forEach((inp) => {
    const tipo = inp.dataset.mask;
    inp.addEventListener("input", () => { inp.value = mascara[tipo](inp.value); });
  });

  // Busca de endereço pelo CEP (ViaCEP) ao sair do campo
  const cepInp = campo("empresa_cep");
  cepInp.addEventListener("blur", async () => {
    const num = cepInp.value.replace(/\D/g, "");
    if (num.length !== 8) return;
    try {
      const resp = await fetch(`https://viacep.com.br/ws/${num}/json/`);
      const d = await resp.json();
      if (d.erro) { toast("CEP não encontrado", "warning"); return; }
      const set = (nome, val) => { const el = campo(nome); if (el && val) el.value = val; };
      set("empresa_endereco", d.logradouro);
      set("empresa_bairro", d.bairro);
      set("empresa_cidade", d.localidade);
      set("empresa_estado", d.uf);
      campo("empresa_numero").focus();   // número não vem do ViaCEP
    } catch (_) { /* offline: ignora */ }
  });

  /* ---------------- logo ---------------- */
  const preview = document.getElementById("cfg-preview");
  const btnRemover = document.getElementById("cfg-remover");

  document.getElementById("cfg-file").onchange = (e) => {
    const arquivo = e.target.files[0];
    if (!arquivo) return;
    if (arquivo.size > 500 * 1024) { toast("Imagem muito grande. Escolha uma até ~400 KB.", "warning"); return; }
    const reader = new FileReader();
    reader.onload = () => {
      logoAtual = reader.result;
      preview.innerHTML = `<img src="${logoAtual}" alt="logo">`;
      btnRemover.style.display = "";
    };
    reader.readAsDataURL(arquivo);
  };
  btnRemover.onclick = () => {
    logoAtual = "";
    preview.innerHTML = `<i class="fa-solid fa-image"></i><span>Sem logo</span>`;
    btnRemover.style.display = "none";
  };

  /* ---------------- alterna campos de boleto conforme o método ---------------- */
  const metodoSel = document.getElementById("cfg-boleto-metodo");
  function alternarBoleto() {
    const m = metodoSel ? metodoSel.value : "";
    document.querySelectorAll(".boleto-prov").forEach((el) => el.style.display = (m === "provedor") ? "" : "none");
    document.querySelectorAll(".boleto-banco").forEach((el) => el.style.display = (m === "banco") ? "" : "none");
  }
  if (metodoSel) { metodoSel.addEventListener("change", alternarBoleto); alternarBoleto(); }

  /* ---------------- salvar ---------------- */
  // Exemplo ao vivo das regras de fidelidade (ex.: R$ 100 pagos = 10 pontos = R$ 1,00)
  const fidCampo = (n) => document.querySelector(`#cfg-form-modo [name="${n}"]`);
  const fidExemplo = () => {
    const alvo = document.getElementById("cfg-fid-exemplo");
    if (!alvo || !fidCampo("fidelidade_reais_por_ponto")) return;
    const rpp = parseFloat(fidCampo("fidelidade_reais_por_ponto").value) || 10;
    const vp = parseFloat(fidCampo("fidelidade_valor_ponto").value) || 0.1;
    const pts = Math.floor(1000 / rpp);
    alvo.textContent = `Exemplo: OS de R$ 1.000,00 paga = ${pts} pontos = ${fmt.moeda(pts * vp)} de saldo (${((pts * vp) / 10).toFixed(1).replace(".", ",")}% de volta).`;
  };
  ["fidelidade_reais_por_ponto", "fidelidade_valor_ponto"].forEach((n) => fidCampo(n)?.addEventListener("input", fidExemplo));
  fidExemplo();

  // Com a BrasilNFe, certificado/CSC e o "provedor NFS-e" antigo não são usados (ficam no provedor)
  const provedorFiscal = document.getElementById("cfg-fiscal-provedor");
  const aplicarProvedor = () => {
    const brasil = provedorFiscal?.value === "brasilnfe";
    ["cfg-bloco-cert", "cfg-aviso-esqueleto"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.style.display = brasil ? "none" : (id === "cfg-aviso-esqueleto" ? el.dataset.display || "flex" : "");
    });
    document.querySelectorAll(".cfg-nfse-gateway").forEach((el) => { el.style.display = brasil ? "none" : ""; });
    const txtBr = document.getElementById("cfg-nfce-brasilnfe"), txtProprio = document.getElementById("cfg-nfce-proprio");
    if (txtBr) txtBr.style.display = brasil ? "" : "none";
    if (txtProprio) txtProprio.style.display = brasil ? "none" : "";
  };
  const aviso = document.getElementById("cfg-aviso-esqueleto");
  if (aviso) aviso.dataset.display = aviso.style.display;
  provedorFiscal?.addEventListener("change", aplicarProvedor);
  aplicarProvedor();

  // Backup por e-mail agora (teste da configuração)
  const btnBackupEmail = document.getElementById("cfg-backup-email");
  if (btnBackupEmail) btnBackupEmail.onclick = async () => {
    if (!confirm("Gerar um backup agora e enviar para os e-mails configurados?\n(Salve as configurações antes, se acabou de alterá-las.)")) return;
    const st = document.getElementById("cfg-backup-status");
    btnBackupEmail.disabled = true;
    st.textContent = "Gerando e enviando backup…";
    try {
      const r = await API.post("/api/backup/enviar-email", {});
      toast("Backup enviado por e-mail");
      st.textContent = r.mensagem || "";
    } catch (e) {
      toast(e.message, "error");
      st.textContent = e.message;
    } finally {
      btnBackupEmail.disabled = false;
      try {
        const s2 = await API.get("/api/backup/status");
        const sit = document.getElementById("cfg-backup-situacao");
        const t = (v, padrao) => (v ? String(v).replace(/</g, "&lt;") : padrao);
        if (sit) sit.innerHTML = `<div><b>Último backup:</b> ${t(s2.ultimo_backup, "nenhum registrado ainda")}</div>
          <div><b>Último envio por e-mail:</b> ${t(s2.ultimo_envio, "nenhum ainda")}</div>`;
      } catch (_) {}
    }
  };

  document.getElementById("cfg-salvar").onclick = async () => {
    const val = (n) => (document.querySelector(`#cfg-form [name="${n}"], #cfg-form-modo [name="${n}"], #cfg-form-fiscal [name="${n}"], #cfg-form-nfce [name="${n}"], #cfg-form-boleto [name="${n}"], #cfg-form-smtp [name="${n}"], #cfg-form-etiqueta [name="${n}"], #cfg-form-nfse [name="${n}"], #cfg-form-provedor [name="${n}"], #cfg-form-backup [name="${n}"]`)?.value || "").trim();
    const dados = {
      empresa_nome: val("empresa_nome"),
      empresa_cnpj: val("empresa_cnpj"),
      empresa_telefone: val("empresa_telefone"),
      empresa_cep: val("empresa_cep"),
      empresa_endereco: val("empresa_endereco"),
      empresa_numero: val("empresa_numero"),
      empresa_bairro: val("empresa_bairro"),
      empresa_cidade: val("empresa_cidade"),
      empresa_estado: val("empresa_estado").toUpperCase(),
      empresa_regime_tributario: val("empresa_regime_tributario"),
      empresa_inscricao_estadual: val("empresa_inscricao_estadual"),
      empresa_inscricao_municipal: val("empresa_inscricao_municipal"),
      modo_financeiro: val("modo_financeiro"),
      comissao_momento: val("comissao_momento"),
      fidelidade_ativo: val("fidelidade_ativo"),
      fidelidade_reais_por_ponto: val("fidelidade_reais_por_ponto"),
      fidelidade_valor_ponto: val("fidelidade_valor_ponto"),
      fidelidade_minimo_resgate: val("fidelidade_minimo_resgate"),
      modulo_nfe: val("modulo_nfe"),
      nfce_ativo: val("nfce_ativo"),
      nfce_serie: val("nfce_serie"),
      nfce_numero_inicial: val("nfce_numero_inicial"),
      nfce_csc: val("nfce_csc"),
      nfce_csc_id: val("nfce_csc_id"),
      nfce_ambiente: val("nfce_ambiente"),
      backup_email_ativo: val("backup_email_ativo"),
      backup_email_destino: val("backup_email_destino"),
      fiscal_provedor: val("fiscal_provedor"),
      brasilnfe_token: val("brasilnfe_token"),
      fiscal_csosn_padrao: val("fiscal_csosn_padrao"),
      fiscal_pis_cofins_cst: val("fiscal_pis_cofins_cst"),
      fiscal_origem_padrao: val("fiscal_origem_padrao"),
      fiscal_cfop_padrao: val("fiscal_cfop_padrao"),
      nfse_ativo: val("nfse_ativo"),
      nfse_provedor: val("nfse_provedor"),
      nfse_token: val("nfse_token"),
      nfse_ambiente: val("nfse_ambiente"),
      nfse_codigo_municipio: val("nfse_codigo_municipio"),
      nfse_codigo_tributacao: val("nfse_codigo_tributacao"),
      nfse_iss_retido: val("nfse_iss_retido"),
      boleto_metodo: val("boleto_metodo"),
      boleto_provedor: val("boleto_provedor"),
      boleto_ambiente: val("boleto_ambiente"),
      boleto_token: val("boleto_token"),
      boleto_banco: val("boleto_banco"),
      boleto_agencia: val("boleto_agencia"),
      boleto_conta: val("boleto_conta"),
      boleto_convenio: val("boleto_convenio"),
      boleto_carteira: val("boleto_carteira"),
      boleto_banco_ambiente: val("boleto_banco_ambiente"),
      boleto_banco_credenciais: val("boleto_banco_credenciais"),
      smtp_host: val("smtp_host"),
      smtp_porta: val("smtp_porta"),
      smtp_usuario: val("smtp_usuario"),
      smtp_senha: val("smtp_senha"),
      smtp_ssl: val("smtp_ssl"),
      smtp_email_remetente: val("smtp_email_remetente"),
      smtp_nome_remetente: val("smtp_nome_remetente"),
      parabens_auto: val("parabens_auto"),
      etiqueta_tipo: val("etiqueta_tipo"),
      etiqueta_mostrar_preco: val("etiqueta_mostrar_preco"),
      etiqueta_mostrar_barras: val("etiqueta_mostrar_barras"),
      etiqueta_mostrar_local: val("etiqueta_mostrar_local"),
      etiqueta_mostrar_empresa: val("etiqueta_mostrar_empresa"),
      empresa_logo: logoAtual,
    };
    try {
      await API.post("/api/configuracoes", dados);
      toast("Configurações salvas");
      setTimeout(() => location.reload(), 600);
    } catch (e) { toast(e.message, "error"); }
  };

  // -----------------------------------------------------------------------
  // Backup
  // -----------------------------------------------------------------------

  // Certificado NFC-e
  document.getElementById("cfg-nfce-cert-input")?.addEventListener("change", (e) => {
    const file = e.target.files?.[0]; if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      document.getElementById("cfg-nfce-cert-dados").value = reader.result;
      document.getElementById("cfg-nfce-cert-nome").textContent = "&#x2705; " + file.name + " (" + (file.size/1024).toFixed(1) + " KB)";
    };
    reader.readAsDataURL(file);
  });

  // Certificado NF-e (modo certificado próprio)
  document.getElementById("cfg-cert-input")?.addEventListener("change", (e) => {
    const file = e.target.files?.[0]; if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      document.getElementById("cfg-cert-dados").value = reader.result;
      document.getElementById("cfg-cert-nome").textContent = `✅ ${file.name} (${(file.size/1024).toFixed(1)} KB)`;
    };
    reader.readAsDataURL(file);
  });

  // Restaurar de arquivo local
  document.getElementById("cfg-backup-upload")?.addEventListener("change", async (e) => {
    const arquivo = e.target.files?.[0];
    if (!arquivo) return;
    e.target.value = "";
    const conf1 = confirm(
      `⚠️ ATENÇÃO — Restaurar backup de arquivo\n\nArquivo: ${arquivo.name}\n\n` +
      `Esta operação irá SUBSTITUIR todos os dados atuais.\n` +
      `Um backup de segurança será gerado automaticamente antes.\n\nConfirma?`
    );
    if (!conf1) return;
    const conf2 = confirm(
      `⚠️ CONFIRMAÇÃO FINAL\n\nVocê está prestes a restaurar:\n${arquivo.name}\n\n` +
      `TODOS OS DADOS ATUAIS SERÃO SUBSTITUÍDOS.\n\nClique OK apenas se tiver certeza absoluta.`
    );
    if (!conf2) return;
    const status = document.getElementById("cfg-backup-status");
    status.innerHTML = `<span style="color:#f59e0b"><i class="fa-solid fa-spinner spin"></i> Enviando e restaurando… aguarde.</span>`;
    const fd = new FormData();
    fd.append("arquivo", arquivo);
    try {
      const r = await API.upload("/api/backup/restaurar-upload", fd);
      status.innerHTML = `<span style="color:#27ae60"><i class="fa-solid fa-check"></i>
        <strong>Restaurado com sucesso!</strong><br>
        <small>Backup de segurança gerado: <strong>${r.backup_seguranca}</strong></small></span>`;
      toast("Backup restaurado! Recarregando…");
      setTimeout(() => location.reload(), 2500);
    } catch(e) {
      status.innerHTML = `<span style="color:#e74c3c"><i class="fa-solid fa-triangle-exclamation"></i> ${e.message}</span>`;
      toast(e.message, "error");
    }
  });

  document.getElementById("cfg-backup-gerar")?.addEventListener("click", async () => {
    const btn = document.getElementById("cfg-backup-gerar");
    const status = document.getElementById("cfg-backup-status");
    btn.disabled = true;
    btn.innerHTML = `<i class="fa-solid fa-spinner spin"></i> Gerando…`;
    status.textContent = "";
    try {
      const r = await API.post("/api/backup/gerar");
      status.innerHTML = `<span style="color:#27ae60"><i class="fa-solid fa-check"></i> Backup gerado: <strong>${r.arquivo}</strong> (${r.tamanho})</span>`;
      toast("Backup gerado com sucesso");
      _carregarListaBackups();
    } catch(e) {
      status.innerHTML = `<span style="color:#e74c3c"><i class="fa-solid fa-triangle-exclamation"></i> ${e.message}</span>`;
      toast(e.message, "error");
    }
    btn.disabled = false;
    btn.innerHTML = `<i class="fa-solid fa-database"></i> Gerar backup agora`;
  });

  document.getElementById("cfg-backup-listar")?.addEventListener("click", _carregarListaBackups);

  // Restauração de backup
  window.__backupRestore = async function(arquivo) {
    const conf1 = confirm(
      `⚠️ ATENÇÃO — Restaurar backup\n\n` +
      `Arquivo: ${arquivo}\n\n` +
      `Esta operação irá SUBSTITUIR todos os dados atuais pelos dados deste backup.\n` +
      `Os dados atuais serão perdidos (um backup de segurança será gerado automaticamente antes).\n\n` +
      `Tem certeza que deseja continuar?`
    );
    if (!conf1) return;

    const conf2 = confirm(
      `⚠️ CONFIRMAÇÃO FINAL\n\n` +
      `Você está prestes a restaurar o backup:\n${arquivo}\n\n` +
      `TODOS OS DADOS ATUAIS SERÃO SUBSTITUÍDOS.\n\n` +
      `Clique OK apenas se tiver certeza absoluta.`
    );
    if (!conf2) return;

    const status = document.getElementById("cfg-backup-status");
    status.innerHTML = `<span style="color:#f59e0b"><i class="fa-solid fa-spinner spin"></i> Restaurando backup… aguarde, isso pode levar alguns minutos.</span>`;

    try {
      const r = await API.post(`/api/backup/restaurar/${arquivo}`);
      status.innerHTML = `
        <span style="color:#27ae60">
          <i class="fa-solid fa-check"></i>
          <strong>Backup restaurado com sucesso!</strong><br>
          <small>Backup de segurança gerado antes da restauração: <strong>${r.backup_seguranca}</strong></small>
        </span>`;
      toast("Backup restaurado! Recarregando sistema…");
      setTimeout(() => location.reload(), 2500);
    } catch(e) {
      status.innerHTML = `
        <span style="color:#e74c3c">
          <i class="fa-solid fa-triangle-exclamation"></i>
          <strong>Erro na restauração:</strong> ${e.message}
          ${e.backup_seguranca ? `<br><small>Backup de segurança salvo: ${e.backup_seguranca}</small>` : ""}
        </span>`;
      toast(e.message, "error");
    }
  };

  async function _carregarListaBackups() {
    const alvo = document.getElementById("cfg-backup-lista");
    alvo.innerHTML = `<div class="loading"><i class="fa-solid fa-spinner spin"></i></div>`;
    try {
      const r = await API.get("/api/backup/listar");
      if (!r.backups?.length) {
        alvo.innerHTML = `<div class="empty" style="padding:.75rem 0">
          <i class="fa-solid fa-inbox"></i> Nenhum backup disponível ainda</div>`;
        return;
      }
      alvo.innerHTML = `
        <div class="table-wrap"><table class="data">
          <thead><tr><th>Arquivo</th><th>Tamanho</th><th>Data</th><th></th></tr></thead>
          <tbody>${r.backups.map((b) => `<tr>
            <td><i class="fa-solid fa-file-code" style="color:#0d9488;margin-right:6px"></i>${b.arquivo}</td>
            <td>${b.tamanho}</td>
            <td>${b.criado_em}</td>
            <td style="white-space:nowrap;display:flex;gap:.4rem">
              <a class="btn btn--sm btn--primary" href="/api/backup/baixar/${b.arquivo}"
                download="${b.arquivo}">
                <i class="fa-solid fa-download"></i> Baixar
              </a>
              <button class="btn btn--sm btn--danger" style="background:#e74c3c;color:#fff;border:none"
                onclick="window.__backupRestore('${b.arquivo}')">
                <i class="fa-solid fa-rotate-left"></i> Restaurar
              </button>
            </td>
          </tr>`).join("")}
          </tbody>
        </table></div>
        <p style="font-size:.8rem;color:var(--text-muted);margin-top:.5rem">
          <i class="fa-solid fa-info-circle"></i>
          Os últimos 7 backups são mantidos automaticamente. Salve em HD externo ou Google Drive.
        </p>`;
    } catch(e) {
      alvo.innerHTML = `<div class="empty"><i class="fa-solid fa-triangle-exclamation"></i>${e.message}</div>`;
    }
  }

})();
