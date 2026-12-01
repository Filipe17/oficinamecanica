"""
xml.py — Importação de XML de NF-e (entrada de mercadorias).

Lê o XML da nota, extrai fornecedor e itens (produtos, quantidades, preços,
tributos, NCM/CFOP/EAN), cadastra produtos inexistentes, atualiza o estoque
automaticamente e evita reimportar a mesma nota (controle pela chave de acesso).

O parser usa xml.etree do próprio Python (sem dependências externas) e é
tolerante ao namespace padrão da NF-e.
"""

import xml.etree.ElementTree as ET
from flask import Blueprint, request, jsonify, session
from database.database import query, now, registrar_log
from api.usuarios import login_obrigatorio
from api.estoque import movimentar_estoque

xml_bp = Blueprint("xml", __name__)

# Namespace padrão do portal da NF-e
NS = {"nfe": "http://www.portalfiscal.inf.br/nfe"}


def _texto(elemento, caminho, default=""):
    """Busca texto respeitando o namespace; devolve default se não achar."""
    if elemento is None:
        return default
    achado = elemento.find(caminho, NS)
    return achado.text if (achado is not None and achado.text) else default


def _parse_nfe(conteudo_xml):
    """Extrai os dados relevantes do XML. Retorna dict com fornecedor + itens."""
    root = ET.fromstring(conteudo_xml)

    # A infNFe pode estar sob nfeProc/NFe/infNFe ou NFe/infNFe
    infnfe = root.find(".//nfe:infNFe", NS)
    if infnfe is None:
        raise ValueError("XML não parece ser uma NF-e válida")

    chave = (infnfe.get("Id") or "").replace("NFe", "")

    emit = infnfe.find("nfe:emit", NS)
    fornecedor = _texto(emit, "nfe:xNome") or _texto(emit, "nfe:xFant")
    cnpj = _texto(emit, "nfe:CNPJ")

    itens = []
    for det in infnfe.findall("nfe:det", NS):
        prod = det.find("nfe:prod", NS)
        if prod is None:
            continue
        num = lambda el, tag: float(_texto(el, tag, "0") or 0)
        imposto = det.find("nfe:imposto", NS)
        ipi = num(imposto, "nfe:IPI/nfe:IPITrib/nfe:vIPI") if imposto is not None else 0.0
        st = 0.0
        if imposto is not None:
            for grupo in imposto.findall("nfe:ICMS/*", NS):
                st += num(grupo, "nfe:vICMSST")
        qtd = num(prod, "nfe:qCom")
        itens.append({
            "codigo": _texto(prod, "nfe:cProd"),
            "ean": _texto(prod, "nfe:cEAN"),
            "nome": _texto(prod, "nfe:xProd"),
            "ncm": _texto(prod, "nfe:NCM"),
            "cfop": _texto(prod, "nfe:CFOP"),
            "quantidade": qtd,
            "valor_unitario": num(prod, "nfe:vUnCom"),
            # parte do item no frete, seguro, outras, desconto e impostos por fora
            "valor_produto": num(prod, "nfe:vProd") or round(qtd * num(prod, "nfe:vUnCom"), 2),
            "extras": num(prod, "nfe:vFrete") + num(prod, "nfe:vSeg") + num(prod, "nfe:vOutro")
                      + ipi + st - num(prod, "nfe:vDesc"),
        })

    icmstot = infnfe.find("nfe:total/nfe:ICMSTot", NS)
    valor_total = float(_texto(icmstot, "nfe:vNF", "0") or 0)
    tot = lambda tag: round(float(_texto(icmstot, f"nfe:{tag}", "0") or 0), 2)
    impostos = {
        "valor_produtos": tot("vProd"), "frete": tot("vFrete"), "seguro": tot("vSeg"),
        "outras": tot("vOutro"), "desconto": tot("vDesc"),
        "base_icms": tot("vBC"), "valor_icms": tot("vICMS"),
        "base_icms_st": tot("vBCST"), "valor_icms_st": tot("vST"), "valor_ipi": tot("vIPI"),
    }

    ide = infnfe.find("nfe:ide", NS)
    emissao = (_texto(ide, "nfe:dhEmi") or _texto(ide, "nfe:dEmi"))[:10]

    # Duplicatas (parcelas a pagar) do grupo de cobrança
    duplicatas = []
    for dup in infnfe.findall("nfe:cobr/nfe:dup", NS):
        venc = (_texto(dup, "nfe:dVenc") or "")[:10]
        valor = float(_texto(dup, "nfe:vDup", "0") or 0)
        if venc and valor > 0:
            duplicatas.append({"numero": _texto(dup, "nfe:nDup"), "vencimento": venc, "valor": round(valor, 2)})

    # Forma de pagamento (tPag da NF-e)
    tpag = _texto(infnfe.find("nfe:pag/nfe:detPag", NS), "nfe:tPag")

    # Se o fornecedor não ratear algum valor nos itens, a diferença para o total
    # da nota é distribuída proporcionalmente ao valor de cada item.
    extras_nota = (impostos["frete"] + impostos["seguro"] + impostos["outras"]
                   + impostos["valor_ipi"] + impostos["valor_icms_st"] - impostos["desconto"])
    _ratear(itens, extras_nota - sum(i["extras"] for i in itens))
    for i in itens:
        i["custo_unitario"] = round((i["valor_produto"] + i["extras"]) / i["quantidade"], 4) if i["quantidade"] else i["valor_unitario"]

    return {"chave": chave, "fornecedor": fornecedor, "cnpj": cnpj,
            "itens": itens, "valor_total": valor_total,
            "numero": (_texto(ide, "nfe:nNF") or "").lstrip("0") or None,
            "serie": _texto(ide, "nfe:serie") or None, "emissao": emissao or None,
            "duplicatas": duplicatas, "tpag": tpag, "impostos": impostos}


def _ratear(itens, valor):
    """Distribui 'valor' entre os itens proporcionalmente ao valor_produto (centavo vai no maior item)."""
    if abs(valor) < 0.005 or not itens:
        return
    base = sum(i["valor_produto"] for i in itens) or 0
    if base <= 0:
        return
    feito = 0.0
    for i in itens:
        parte = round(valor * i["valor_produto"] / base, 2)
        i["extras"] += parte
        feito += parte
    max(itens, key=lambda i: i["valor_produto"])["extras"] += round(valor - feito, 2)


def _usar_custo_real():
    r = query("SELECT valor FROM configuracoes WHERE chave='custo_entrada'", fetchone=True)
    return (r or {}).get("valor") != "nota"


# Totais do quadro "Cálculo do imposto" guardados no histórico de notas
_CAMPOS_IMPOSTO = ("valor_produtos", "frete", "seguro", "outras", "desconto", "base_icms",
                   "valor_icms", "base_icms_st", "valor_icms_st", "valor_ipi")

# Código tPag da NF-e -> forma de pagamento usada no Financeiro
_FORMA_TPAG = {"01": "dinheiro", "02": "cheque", "03": "cartao", "04": "cartao", "05": "outro",
               "10": "outro", "11": "outro", "12": "outro", "13": "outro", "15": "boleto",
               "16": "transferencia", "17": "pix", "18": "transferencia", "19": "outro", "99": "outro"}


def _gerar_contas_pagar(fornecedor_id, fornecedor_nome, documento, parcelas, forma):
    """Cria as contas a pagar (uma por parcela) da nota de compra. Retorna os ids."""
    import uuid
    from database.database import now as _now
    ids, grupo, n = [], str(uuid.uuid4()), len(parcelas)
    for k, p in enumerate(parcelas, 1):
        descr = f"{documento} — {fornecedor_nome}" + (f" ({k}/{n})" if n > 1 else "")
        r = query("INSERT INTO financeiro (tipo, descricao, fornecedor_id, valor, vencimento, "
                  "forma_pagamento, categoria, status, carne_id, num_parcela, total_parcelas, criado_em) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  ("pagar", descr, fornecedor_id, p["valor"], p["vencimento"], forma or "boleto",
                   "Custo - Peças/Mercadorias", "aberto", grupo, k, n, _now()), commit=True)
        ids.append(r["_lastid"])
    return ids


@xml_bp.route("/api/xml/importar", methods=["POST"])
@login_obrigatorio
def importar():
    """
    Recebe o arquivo XML (multipart 'arquivo' ou JSON {'xml': '...'}),
    processa e atualiza o estoque.
    """
    conteudo = None
    if "arquivo" in request.files:
        conteudo = request.files["arquivo"].read().decode("utf-8", errors="ignore")
    else:
        d = request.get_json(silent=True) or {}
        conteudo = d.get("xml")

    if not conteudo:
        return jsonify({"erro": "Nenhum XML enviado"}), 400

    try:
        dados = _parse_nfe(conteudo)
    except (ET.ParseError, ValueError) as e:
        return jsonify({"erro": f"Falha ao ler XML: {e}"}), 400

    # Evita duplicidade pela chave de acesso
    if dados["chave"]:
        ja = query("SELECT id, origem FROM xml_importacoes WHERE chave=?",
                   (dados["chave"],), fetchone=True)
        if ja:
            if ja.get("origem") == "manual":
                return jsonify({"erro": "Esta nota já foi lançada manualmente (sem XML)"}), 409
            return jsonify({"erro": "Esta nota já foi importada"}), 409

    # Garante que o fornecedor existe (procura pelo CNPJ e depois pelo nome)
    fornecedor_id = None
    if dados["cnpj"] or dados["fornecedor"]:
        f = None
        if dados["cnpj"]:
            f = query("SELECT id FROM fornecedores WHERE REPLACE(REPLACE(REPLACE(cnpj,'.',''),'/',''),'-','')=?",
                      (dados["cnpj"],), fetchone=True)
        if not f and dados["fornecedor"]:
            f = query("SELECT id FROM fornecedores WHERE nome=?",
                      (dados["fornecedor"],), fetchone=True)
        if f:
            fornecedor_id = f["id"]
        else:
            r = query("INSERT INTO fornecedores (nome, cnpj, criado_em) VALUES (?,?,?)",
                      (dados["fornecedor"], dados["cnpj"], now()), commit=True)
            fornecedor_id = r["_lastid"]

    # A mesma nota (fornecedor + número + série) já lançada à mão não entra de novo
    if fornecedor_id and dados["numero"]:
        ja = query("SELECT id FROM xml_importacoes WHERE fornecedor_id=? AND numero=? AND COALESCE(serie,'')=? "
                   "AND COALESCE(origem,'xml')<>'servico'",
                   (fornecedor_id, dados["numero"], dados["serie"] or ""), fetchone=True)
        if ja:
            return jsonify({"erro": f"A nota {dados['numero']} deste fornecedor já foi lançada"}), 409

    novos, atualizados = 0, 0
    custo_real = _usar_custo_real()
    for it in dados["itens"]:
        it["preco_compra"] = it["custo_unitario"] if custo_real else it["valor_unitario"]
        # Procura produto por EAN ou código
        existente = None
        if it["ean"] and it["ean"] not in ("SEM GTIN", ""):
            existente = query("SELECT * FROM produtos WHERE ean=?",
                              (it["ean"],), fetchone=True)
        if not existente and it["codigo"]:
            existente = query("SELECT * FROM produtos WHERE codigo=?",
                              (it["codigo"],), fetchone=True)

        if existente:
            # Atualiza preço de compra e dá entrada no estoque
            query("UPDATE produtos SET preco_compra=?, fornecedor_id=? WHERE id=?",
                  (it["preco_compra"], fornecedor_id, existente["id"]), commit=True)
            movimentar_estoque(existente["id"], "entrada", it["quantidade"],
                               origem="xml", documento=dados["chave"])
            atualizados += 1
        else:
            # Cadastra produto novo (preço de venda inicia igual ao de compra)
            r = query(
                "INSERT INTO produtos (codigo, ean, nome, ncm, cfop, fornecedor_id, "
                "preco_compra, preco_venda, estoque_atual, criado_em) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (it["codigo"], it["ean"], it["nome"], it["ncm"], it["cfop"],
                 fornecedor_id, it["preco_compra"], it["preco_compra"],
                 0, now()), commit=True)
            movimentar_estoque(r["_lastid"], "entrada", it["quantidade"],
                               origem="xml", documento=dados["chave"])
            novos += 1

    # Conta a pagar: as duplicatas do XML; sem duplicatas, uma conta à vista
    # (vencimento na emissão). tPag 90 = "sem pagamento" (ex.: bonificação).
    contas = []
    gerar = str(request.form.get("gerar_conta") or (request.get_json(silent=True) or {}).get("gerar_conta") or "1") == "1"
    if gerar and fornecedor_id and dados["tpag"] != "90":
        parcelas = dados["duplicatas"] or (
            [{"vencimento": dados["emissao"], "valor": round(dados["valor_total"], 2)}]
            if dados["valor_total"] > 0 and dados["emissao"] else [])
        if parcelas:
            documento = f"NF {dados['numero']}" + (f"/{dados['serie']}" if dados["serie"] else "") if dados["numero"] else "NF-e"
            forma = "boleto" if dados["duplicatas"] else _FORMA_TPAG.get(dados["tpag"], "outro")
            ids = _gerar_contas_pagar(fornecedor_id, dados["fornecedor"], documento, parcelas, forma)
            contas = [{"vencimento": p["vencimento"], "valor": p["valor"]} for p in parcelas]

    # Registra histórico da importação
    query(
        "INSERT INTO xml_importacoes (chave, fornecedor, qtd_produtos, valor_total, criado_em, "
        "origem, numero, serie, fornecedor_id, data_emissao, usuario_id, " + ", ".join(_CAMPOS_IMPOSTO) + ") "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?" + ",?" * len(_CAMPOS_IMPOSTO) + ")",
        (dados["chave"], dados["fornecedor"], len(dados["itens"]),
         dados["valor_total"], now(), "xml", dados["numero"], dados["serie"], fornecedor_id,
         dados["emissao"], session.get("user_id"),
         *[dados["impostos"].get(k, 0) for k in _CAMPOS_IMPOSTO]), commit=True)

    registrar_log(session["user_id"], "importar_xml", dados["chave"])
    return jsonify({
        "ok": True,
        "fornecedor": dados["fornecedor"],
        "produtos_novos": novos,
        "produtos_atualizados": atualizados,
        "total_itens": len(dados["itens"]),
        "contas_a_pagar": contas,
        "custo_real": custo_real,
        "custos": [{"nome": i["nome"], "valor_unitario": i["valor_unitario"], "preco_compra": round(i["preco_compra"], 2)}
                   for i in dados["itens"]],
    })


@xml_bp.route("/api/xml/historico", methods=["GET"])
@login_obrigatorio
def historico():
    lista = query("SELECT * FROM xml_importacoes ORDER BY id DESC LIMIT 100")
    return jsonify({"dados": lista})


# =========================================================================
# Nota de compra SEM XML (lançamento manual a partir do DANFE em papel)
# =========================================================================
def _num(v, padrao=0.0):
    try:
        return float(str(v).replace(",", ".")) if v not in (None, "") else padrao
    except (TypeError, ValueError):
        return padrao


@xml_bp.route("/api/xml/nota-manual", methods=["POST"])
@login_obrigatorio
def nota_manual():
    """
    Lança uma nota de compra digitada (quando o fornecedor não manda o XML).
    Faz o mesmo que a importação do XML — entrada no estoque, atualiza o preço
    de compra e o fornecedor do produto, registra no histórico — e, se pedido,
    gera a conta a pagar (à vista ou parcelada).

    Body: {
      fornecedor_id | fornecedor_nome (+ fornecedor_cnpj),
      numero*, serie, data_emissao*, chave (44 dígitos, opcional), obs,
      itens*: [{produto_id | nome (+ codigo) , quantidade*, valor_unitario*}],
      frete, outras, desconto,
      financeiro: {gerar: bool, forma_pagamento, parcelas: [{vencimento, valor}]}
    }
    """
    import re
    d = request.get_json(silent=True) or {}

    # ---- Validação (tudo antes de gravar qualquer coisa) ----
    numero = re.sub(r"\D", "", str(d.get("numero") or ""))
    serie = re.sub(r"\D", "", str(d.get("serie") or "")) or None
    emissao = str(d.get("data_emissao") or "")[:10]
    chave = re.sub(r"\D", "", str(d.get("chave") or "")) or None
    if not numero:
        return jsonify({"erro": "Informe o número da nota"}), 400
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", emissao):
        return jsonify({"erro": "Informe a data de emissão"}), 400
    if chave and len(chave) != 44:
        return jsonify({"erro": "A chave de acesso tem 44 números (confira no DANFE)"}), 400

    fornecedor_id = d.get("fornecedor_id")
    forn = query("SELECT id, nome FROM fornecedores WHERE id=?", (fornecedor_id,), fetchone=True) if fornecedor_id else None
    nome_novo = (d.get("fornecedor_nome") or "").strip()
    if not forn and not nome_novo:
        return jsonify({"erro": "Escolha o fornecedor (ou informe o nome de um novo)"}), 400

    itens = []
    for i, it in enumerate(d.get("itens") or [], 1):
        qtd, vu = _num(it.get("quantidade")), _num(it.get("valor_unitario"))
        pid = it.get("produto_id")
        nome = (it.get("nome") or "").strip()
        if not pid and not nome:
            continue                                  # linha em branco
        if qtd <= 0:
            return jsonify({"erro": f"Item {i}: informe a quantidade"}), 400
        if vu < 0:
            return jsonify({"erro": f"Item {i}: valor unitário inválido"}), 400
        if pid and not query("SELECT id FROM produtos WHERE id=?", (pid,), fetchone=True):
            return jsonify({"erro": f"Item {i}: produto não encontrado"}), 400
        codigo = (it.get("codigo") or "").strip() or None
        if not pid and codigo:
            # Mesmo código de um produto já cadastrado: usa ele (como na importação do XML)
            ex = query("SELECT id FROM produtos WHERE codigo=?", (codigo,), fetchone=True)
            if ex:
                pid = ex["id"]
        itens.append({"produto_id": pid, "nome": nome, "codigo": codigo,
                      "quantidade": qtd, "valor_unitario": round(vu, 4),
                      "subtotal": round(qtd * vu, 2)})
    if not itens:
        return jsonify({"erro": "Adicione pelo menos um item"}), 400

    frete, outras, desconto = _num(d.get("frete")), _num(d.get("outras")), _num(d.get("desconto"))
    # Cálculo do imposto (quadro do DANFE). ICMS só fica registrado (já está no
    # preço); ICMS-ST, IPI e seguro são somados por fora, como no total da nota.
    imp = {k: round(max(_num(d.get(k)), 0), 2) for k in
           ("seguro", "base_icms", "valor_icms", "base_icms_st", "valor_icms_st", "valor_ipi")}
    valor_produtos = round(sum(i["subtotal"] for i in itens), 2)
    total = round(valor_produtos + frete + imp["seguro"] + outras + imp["valor_icms_st"]
                  + imp["valor_ipi"] - desconto, 2)
    if total < 0:
        return jsonify({"erro": "O desconto é maior que o valor da nota"}), 400

    fin = d.get("financeiro") or {}
    parcelas = []
    if fin.get("gerar"):
        for p in fin.get("parcelas") or []:
            venc = str(p.get("vencimento") or "")[:10]
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", venc):
                return jsonify({"erro": "Informe o vencimento de todas as parcelas"}), 400
            parcelas.append({"vencimento": venc, "valor": round(_num(p.get("valor")), 2)})
        if not parcelas:
            return jsonify({"erro": "Informe as parcelas da conta a pagar"}), 400
        if abs(sum(p["valor"] for p in parcelas) - total) > 0.01:
            return jsonify({"erro": "A soma das parcelas precisa ser igual ao total da nota"}), 400

    # ---- Duplicidade: mesma chave, ou mesmo fornecedor + número + série ----
    if chave and query("SELECT id FROM xml_importacoes WHERE chave=?", (chave,), fetchone=True):
        return jsonify({"erro": "Esta nota já foi lançada (mesma chave de acesso)"}), 409
    if forn:
        ja = query("SELECT id FROM xml_importacoes WHERE fornecedor_id=? AND numero=? "
                   "AND COALESCE(serie,'')=? AND COALESCE(origem,'xml')<>'servico'",
                   (forn["id"], numero, serie or ""), fetchone=True)
        if ja:
            return jsonify({"erro": f"A nota {numero} deste fornecedor já foi lançada"}), 409

    # ---- Gravação ----
    if not forn:
        r = query("INSERT INTO fornecedores (nome, cnpj, criado_em) VALUES (?,?,?)",
                  (nome_novo.upper(), (d.get("fornecedor_cnpj") or "").strip() or None, now()), commit=True)
        forn = {"id": r["_lastid"], "nome": nome_novo.upper()}

    documento = f"NF {numero}" + (f"/{serie}" if serie else "")
    novos = atualizados = 0
    # Custo real: frete, seguro, outras, ST e IPI menos desconto, rateados pelo valor de cada item
    custo_real = _usar_custo_real()
    for it in itens:
        it["valor_produto"], it["extras"] = it["subtotal"], 0.0
    if custo_real:
        _ratear(itens, frete + imp["seguro"] + outras + imp["valor_icms_st"] + imp["valor_ipi"] - desconto)
    for it in itens:
        it["preco_compra"] = round((it["valor_produto"] + it["extras"]) / it["quantidade"], 4) if custo_real else it["valor_unitario"]
    for it in itens:
        if it["produto_id"]:
            query("UPDATE produtos SET preco_compra=?, fornecedor_id=? WHERE id=?",
                  (it["preco_compra"], forn["id"], it["produto_id"]), commit=True)
            atualizados += 1
        else:
            r = query("INSERT INTO produtos (codigo, nome, fornecedor_id, preco_compra, preco_venda, "
                      "estoque_atual, criado_em) VALUES (?,?,?,?,?,?,?)",
                      (it["codigo"], it["nome"].upper(), forn["id"], it["preco_compra"],
                       it["preco_compra"], 0, now()), commit=True)
            it["produto_id"] = r["_lastid"]
            novos += 1
        movimentar_estoque(it["produto_id"], "entrada", it["quantidade"],
                           origem="nota_manual", documento=documento)

    contas = _gerar_contas_pagar(forn["id"], forn["nome"], documento, parcelas,
                                 fin.get("forma_pagamento")) if parcelas else []

    valores = {"valor_produtos": valor_produtos, "frete": frete, "outras": outras,
               "desconto": desconto, **imp}
    query("INSERT INTO xml_importacoes (chave, fornecedor, qtd_produtos, valor_total, criado_em, "
          "origem, numero, serie, fornecedor_id, data_emissao, obs, usuario_id, " + ", ".join(_CAMPOS_IMPOSTO) + ") "
          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?" + ",?" * len(_CAMPOS_IMPOSTO) + ")",
          (chave, forn["nome"], len(itens), total, now(), "manual", numero, serie, forn["id"],
           emissao, (d.get("obs") or "").strip() or None, session.get("user_id"),
           *[valores.get(k, 0) for k in _CAMPOS_IMPOSTO]), commit=True)
    registrar_log(session["user_id"], "nota_manual", f"{documento} forn={forn['id']} total={total}")
    return jsonify({"ok": True, "fornecedor": forn["nome"], "total": total, "documento": documento,
                    "produtos_novos": novos, "produtos_atualizados": atualizados,
                    "contas_a_pagar": len(contas)})


# =========================================================================
# Nota de SERVIÇO recebida de terceiros (NFS-e: retífica, torno, guincho...)
# =========================================================================
# Guias dos impostos retidos na nota de serviço (a oficina recolhe ao governo)
GUIAS_RETENCAO = (
    ("iss", "ISS retido (guia da prefeitura)", 10),
    ("irrf", "IRRF retido (DARF 1708)", 20),
    ("inss", "INSS retido (DCTFWeb)", 20),
    ("csrf", "PIS/COFINS/CSLL retidos (DARF 5952)", 20),
)


def _vencimento_guia(emissao, dia):
    """Dia 'dia' do mês seguinte à emissão; caindo em fim de semana, volta para sexta."""
    from datetime import date, timedelta
    d = date.fromisoformat(emissao)
    ano, mes = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    v = date(ano, mes, dia)
    while v.weekday() >= 5:
        v -= timedelta(days=1)
    return v.isoformat()


def _servicos_terceiros_ativo():
    r = query("SELECT valor FROM configuracoes WHERE chave='servicos_terceiros_ativo'", fetchone=True)
    return (r or {}).get("valor") == "1"


@xml_bp.route("/api/xml/nota-servico", methods=["POST"])
@login_obrigatorio
def nota_servico():
    """
    Registra uma NFS-e recebida de um prestador (serviço contratado pela
    oficina). Não mexe no estoque. Guarda o serviço, o ISS e as retenções e,
    se pedido, gera a conta a pagar ao prestador pelo valor LÍQUIDO
    (serviço menos o que a oficina reteve), na categoria de serviços de terceiros.

    Body: { fornecedor_id | fornecedor_nome (+ fornecedor_cnpj), numero*, data_emissao*,
            codigo_verificacao, descricao*, os_id, valor_servico*, aliquota_iss, valor_iss,
            iss_retido, ret_ir, ret_inss, ret_pis, ret_cofins, ret_csll, obs,
            financeiro: {gerar, forma_pagamento, parcelas: [{vencimento, valor}]} }
    """
    import re
    if not _servicos_terceiros_ativo():
        return jsonify({"erro": "Ative 'Notas de serviço de terceiros' em Configurações → Modo de Operação"}), 403
    d = request.get_json(silent=True) or {}

    numero = re.sub(r"\D", "", str(d.get("numero") or ""))
    emissao = str(d.get("data_emissao") or "")[:10]
    descricao = (d.get("descricao") or "").strip()
    valor = round(_num(d.get("valor_servico")), 2)
    if not numero:
        return jsonify({"erro": "Informe o número da nota de serviço"}), 400
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", emissao):
        return jsonify({"erro": "Informe a data de emissão"}), 400
    if not descricao:
        return jsonify({"erro": "Descreva o serviço prestado"}), 400
    if valor <= 0:
        return jsonify({"erro": "Informe o valor do serviço"}), 400

    forn = None
    if d.get("fornecedor_id"):
        forn = query("SELECT id, nome FROM fornecedores WHERE id=?", (d.get("fornecedor_id"),), fetchone=True)
    nome_novo = (d.get("fornecedor_nome") or "").strip()
    if not forn and not nome_novo:
        return jsonify({"erro": "Escolha o prestador (ou informe o nome de um novo)"}), 400

    os_id = d.get("os_id") or None
    os_num = None
    if os_id:
        o = query("SELECT id, numero FROM ordens_servico WHERE id=?", (os_id,), fetchone=True)
        if not o:
            return jsonify({"erro": "OS não encontrada"}), 400
        os_num = o.get("numero")

    aliq = round(max(_num(d.get("aliquota_iss")), 0), 4)
    valor_iss = round(max(_num(d.get("valor_iss")), 0), 2) or round(valor * aliq / 100, 2)
    iss_retido = 1 if d.get("iss_retido") in (True, 1, "1", "true", "sim") else 0
    ret = {k: round(max(_num(d.get(k)), 0), 2) for k in ("ret_ir", "ret_inss", "ret_pis", "ret_cofins", "ret_csll")}
    liquido = round(valor - (valor_iss if iss_retido else 0) - sum(ret.values()), 2)
    if liquido < 0:
        return jsonify({"erro": "As retenções são maiores que o valor do serviço"}), 400

    fin = d.get("financeiro") or {}
    parcelas = []
    if fin.get("gerar"):
        for p in fin.get("parcelas") or []:
            venc = str(p.get("vencimento") or "")[:10]
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", venc):
                return jsonify({"erro": "Informe o vencimento de todas as parcelas"}), 400
            parcelas.append({"vencimento": venc, "valor": round(_num(p.get("valor")), 2)})
        if not parcelas:
            return jsonify({"erro": "Informe as parcelas da conta a pagar"}), 400
        if abs(sum(p["valor"] for p in parcelas) - liquido) > 0.01:
            return jsonify({"erro": "A soma das parcelas precisa ser igual ao valor líquido a pagar"}), 400

    if forn and query("SELECT id FROM xml_importacoes WHERE fornecedor_id=? AND numero=? AND origem='servico'",
                      (forn["id"], numero), fetchone=True):
        return jsonify({"erro": f"A nota de serviço {numero} deste prestador já foi lançada"}), 409

    if not forn:
        r = query("INSERT INTO fornecedores (nome, cnpj, criado_em) VALUES (?,?,?)",
                  (nome_novo.upper(), (d.get("fornecedor_cnpj") or "").strip() or None, now()), commit=True)
        forn = {"id": r["_lastid"], "nome": nome_novo.upper()}

    # Guias das retenções: uma conta a pagar por guia (vencimento editável na tela)
    retidos = {"iss": valor_iss if iss_retido else 0, "irrf": ret["ret_ir"], "inss": ret["ret_inss"],
               "csrf": round(ret["ret_pis"] + ret["ret_cofins"] + ret["ret_csll"], 2)}
    guias = []
    if d.get("gerar_guias"):
        vencs = d.get("guias_vencimentos") or {}
        for chave, nome, dia in GUIAS_RETENCAO:
            if retidos[chave] > 0:
                venc = str(vencs.get(chave) or "")[:10] or _vencimento_guia(emissao, dia)
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", venc):
                    return jsonify({"erro": f"Vencimento inválido na guia: {nome}"}), 400
                guias.append((nome, round(retidos[chave], 2), venc))

    documento = f"NFS-e {numero}" + (f" ({os_num})" if os_num else "")
    contas = []
    if parcelas:
        ids = _gerar_contas_pagar(forn["id"], forn["nome"], documento, parcelas, fin.get("forma_pagamento"))
        query(f"UPDATE financeiro SET categoria='Custo - Serviços de terceiros', os_id=? "
              f"WHERE id IN ({','.join('?' * len(ids))})", (os_id, *ids), commit=True)
        contas = ids

    for nome, valor_guia, venc in guias:
        # O retido faz parte do custo do serviço (líquido ao prestador + guias = valor do serviço)
        query("INSERT INTO financeiro (tipo, descricao, os_id, valor, vencimento, forma_pagamento, categoria, status, "
              "num_parcela, total_parcelas, criado_em) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              ("pagar", f"{nome} — {documento} — {forn['nome']}", os_id, valor_guia, venc, "boleto",
               "Custo - Serviços de terceiros", "aberto", 1, 1, now()), commit=True)

    query("INSERT INTO xml_importacoes (chave, fornecedor, qtd_produtos, valor_total, criado_em, origem, numero, "
          "fornecedor_id, data_emissao, obs, usuario_id, os_id, codigo_verificacao, descricao, aliquota_iss, "
          "valor_iss, iss_retido, ret_ir, ret_inss, ret_pis, ret_cofins, ret_csll, valor_liquido) "
          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (None, forn["nome"], 0, valor, now(), "servico", numero, forn["id"], emissao,
           (d.get("obs") or "").strip() or None, session.get("user_id"), os_id,
           (d.get("codigo_verificacao") or "").strip() or None, descricao[:2000], aliq, valor_iss, iss_retido,
           ret["ret_ir"], ret["ret_inss"], ret["ret_pis"], ret["ret_cofins"], ret["ret_csll"], liquido), commit=True)
    registrar_log(session["user_id"], "nota_servico", f"{documento} forn={forn['id']} valor={valor}")
    return jsonify({"ok": True, "documento": documento, "fornecedor": forn["nome"], "valor": valor,
                    "liquido": liquido, "contas_a_pagar": len(contas),
                    "guias": [{"nome": n, "valor": v, "vencimento": ve} for n, v, ve in guias]})


@xml_bp.route("/api/xml/nota-servico/guias", methods=["GET"])
@login_obrigatorio
def nota_servico_guias():
    """Vencimentos sugeridos das guias para a data de emissão informada."""
    emissao = (request.args.get("emissao") or "")[:10]
    try:
        return jsonify({c: _vencimento_guia(emissao, dia) for c, _, dia in GUIAS_RETENCAO})
    except Exception:
        return jsonify({"erro": "Data de emissão inválida"}), 400


# =========================================================================
# Importação de Produtos em Lote (XML próprio do DevSystem PRIME)
# =========================================================================

def _parse_produtos_xml(conteudo):
    """
    Lê o XML de produtos no formato próprio do DevSystem PRIME.
    Retorna lista de dicts com os campos do produto + variações.
    """
    root = ET.fromstring(conteudo)
    if root.tag != "produtos":
        raise ValueError("XML não parece ser um arquivo de importação de produtos válido")

    def txt(el, tag, default=""):
        found = el.find(tag)
        return (found.text or "").strip() if found is not None else default

    def num(el, tag, default=0.0):
        v = txt(el, tag)
        try: return float(v) if v else default
        except ValueError: return default

    produtos = []
    for p in root.findall("produto"):
        variacoes = []
        vars_el = p.find("variacoes")
        if vars_el is not None:
            for v in vars_el.findall("variacao"):
                variacoes.append({
                    "atributo":           txt(v, "atributo"),
                    "codigo":             txt(v, "codigo") or None,
                    "codigo_barras":      txt(v, "codigo_barras") or None,
                    "ean":                txt(v, "ean") or None,
                    "preco_compra":       num(v, "preco_compra"),
                    "preco_venda":        num(v, "preco_venda"),
                    "estoque_atual":      num(v, "estoque_atual"),
                    "estoque_minimo":     num(v, "estoque_minimo"),
                    "estoque_maximo":     num(v, "estoque_maximo"),
                    "comissao_percentual":num(v, "comissao_percentual"),
                })
        produtos.append({
            "codigo":             txt(p, "codigo") or None,
            "codigo_barras":      txt(p, "codigo_barras") or None,
            "nome":               txt(p, "nome"),
            "categoria":          txt(p, "categoria") or None,
            "marca":              txt(p, "marca") or None,
            "fornecedor":         txt(p, "fornecedor") or None,
            "localizacao":        txt(p, "localizacao") or None,
            "preco_compra":       num(p, "preco_compra"),
            "preco_venda":        num(p, "preco_venda"),
            "estoque_atual":      num(p, "estoque_atual"),
            "estoque_minimo":     num(p, "estoque_minimo"),
            "estoque_maximo":     num(p, "estoque_maximo"),
            "comissao_percentual":num(p, "comissao_percentual"),
            "ncm":                txt(p, "ncm") or None,
            "cfop":               txt(p, "cfop") or None,
            "cest":               txt(p, "cest") or None,
            "ean":                txt(p, "ean") or None,
            "variacoes":          variacoes,
        })

    if not produtos:
        raise ValueError("Nenhum produto encontrado no XML")
    return produtos


@xml_bp.route("/api/xml/importar-produtos", methods=["POST"])
@login_obrigatorio
def importar_produtos():
    """
    Importa produtos em lote a partir do XML próprio do DevSystem PRIME.
    Cria produtos novos e atualiza existentes (localiza por código ou EAN).
    Suporta grade: variações são criadas como produtos filhos (produto_pai_id).
    """
    conteudo = None
    if "arquivo" in request.files:
        conteudo = request.files["arquivo"].read().decode("utf-8", errors="ignore")
    else:
        d = request.get_json(silent=True) or {}
        conteudo = d.get("xml")

    if not conteudo:
        return jsonify({"erro": "Nenhum XML enviado"}), 400

    try:
        produtos = _parse_produtos_xml(conteudo)
    except (ET.ParseError, ValueError) as e:
        return jsonify({"erro": f"Falha ao ler XML de produtos: {e}"}), 400

    novos = atualizados = variacoes_criadas = 0

    for p in produtos:
        # Resolve fornecedor pelo nome
        fornecedor_id = None
        if p["fornecedor"]:
            f = query("SELECT id FROM fornecedores WHERE lower(nome)=lower(?)",
                      (p["fornecedor"],), fetchone=True)
            if f:
                fornecedor_id = f["id"]
            else:
                r = query("INSERT INTO fornecedores (nome, criado_em) VALUES (?,?)",
                          (p["fornecedor"], now()), commit=True)
                fornecedor_id = r["_lastid"]

        # Localiza produto existente por código ou EAN
        existente = None
        if p["codigo"]:
            existente = query("SELECT * FROM produtos WHERE codigo=? AND (produto_pai_id IS NULL OR produto_pai_id=0)",
                              (p["codigo"],), fetchone=True)
        if not existente and p["ean"]:
            existente = query("SELECT * FROM produtos WHERE ean=? AND (produto_pai_id IS NULL OR produto_pai_id=0)",
                              (p["ean"],), fetchone=True)

        if existente:
            query(
                "UPDATE produtos SET codigo=?, codigo_barras=?, nome=?, categoria=?, marca=?, "
                "fornecedor_id=?, localizacao=?, preco_compra=?, preco_venda=?, "
                "estoque_minimo=?, estoque_maximo=?, comissao_percentual=?, "
                "ncm=?, cfop=?, cest=?, ean=? WHERE id=?",
                (p["codigo"], p["codigo_barras"], p["nome"], p["categoria"], p["marca"],
                 fornecedor_id, p["localizacao"], p["preco_compra"], p["preco_venda"],
                 p["estoque_minimo"], p["estoque_maximo"], p["comissao_percentual"],
                 p["ncm"], p["cfop"], p["cest"], p["ean"], existente["id"]),
                commit=True,
            )
            pai_id = existente["id"]
            atualizados += 1
        else:
            r = query(
                "INSERT INTO produtos (codigo, codigo_barras, nome, categoria, marca, "
                "fornecedor_id, localizacao, preco_compra, preco_venda, estoque_atual, "
                "estoque_minimo, estoque_maximo, comissao_percentual, ncm, cfop, cest, "
                "ean, criado_em) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (p["codigo"], p["codigo_barras"], p["nome"], p["categoria"], p["marca"],
                 fornecedor_id, p["localizacao"], p["preco_compra"], p["preco_venda"],
                 p["estoque_atual"], p["estoque_minimo"], p["estoque_maximo"],
                 p["comissao_percentual"], p["ncm"], p["cfop"], p["cest"],
                 p["ean"], now()),
                commit=True,
            )
            pai_id = r["_lastid"]
            novos += 1

        # Processa variações
        for v in p.get("variacoes", []):
            if not v.get("atributo"):
                continue
            # Verifica se a variação já existe (mesmo pai + mesmo atributo)
            var_exist = query(
                "SELECT id FROM produtos WHERE produto_pai_id=? AND lower(variacao_atributo)=lower(?)",
                (pai_id, v["atributo"]), fetchone=True)
            nome_var = f"{p['nome']} — {v['atributo']}"
            if var_exist:
                query(
                    "UPDATE produtos SET codigo=?, codigo_barras=?, nome=?, preco_compra=?, "
                    "preco_venda=?, estoque_minimo=?, estoque_maximo=?, "
                    "comissao_percentual=?, ean=? WHERE id=?",
                    (v["codigo"], v["codigo_barras"], nome_var, v["preco_compra"],
                     v["preco_venda"], v["estoque_minimo"], v["estoque_maximo"],
                     v["comissao_percentual"], v["ean"], var_exist["id"]),
                    commit=True,
                )
            else:
                query(
                    "INSERT INTO produtos (produto_pai_id, variacao_atributo, codigo, "
                    "codigo_barras, nome, categoria, marca, fornecedor_id, localizacao, "
                    "preco_compra, preco_venda, estoque_atual, estoque_minimo, estoque_maximo, "
                    "comissao_percentual, ncm, cfop, cest, ean, criado_em) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (pai_id, v["atributo"], v["codigo"], v["codigo_barras"], nome_var,
                     p["categoria"], p["marca"], fornecedor_id, p["localizacao"],
                     v["preco_compra"], v["preco_venda"], v["estoque_atual"],
                     v["estoque_minimo"], v["estoque_maximo"], v["comissao_percentual"],
                     p["ncm"], p["cfop"], p["cest"], v["ean"], now()),
                    commit=True,
                )
                variacoes_criadas += 1

    registrar_log(session["user_id"], "importar_produtos_xml",
                  f"novos={novos} atualizados={atualizados} variacoes={variacoes_criadas}")
    return jsonify({
        "ok": True,
        "produtos_novos": novos,
        "produtos_atualizados": atualizados,
        "variacoes_criadas": variacoes_criadas,
        "total_produtos": len(produtos),
    })
