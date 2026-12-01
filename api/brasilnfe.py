"""
brasilnfe.py — Integração com o provedor fiscal BrasilNFe (brasilnfe.com.br).

A BrasilNFe faz toda a parte burocrática: guarda o certificado A1 da empresa,
assina, transmite à SEFAZ / prefeitura e devolve XML e PDF. Aqui só montamos o
pedido a partir da OS/orçamento e interpretamos a resposta.

  NFC-e (cupom fiscal, modelo 65) e NF-e (modelo 55) — peças (ICMS):
      POST {base}/EnviarNotaFiscal            (síncrono)
  NFS-e — serviços (ISS):
      POST {base}/EnviarNotaFiscalServico     (pode ser assíncrono: consultar depois)
      POST {base}/BuscarNotaFiscalServico     (status do lote)
  Cancelamento (NF-e/NFC-e: TipoDocumento 0; NFS-e: TipoDocumento 1):
      POST {base}/CancelarNotaFiscal

Autenticação: cabeçalho "Token" com o token da empresa (Configurações →
Provedor fiscal). O ambiente vai no corpo: TipoAmbiente 1 = produção,
2 = homologação (mesma URL). Erros chegam com HTTP 200 e "status": 2 +
"erros": [...], então sempre interpretamos o corpo.

Referência: https://www.brasilnfe.com.br/docs  e  /api/nf-e-e-nfc-e, /api/nfs-e,
/api/eventos-nf-e-nfc-e. Os valores fiscais padrão (CSOSN/CST, PIS/COFINS,
CFOP) vêm das Configurações e devem ser confirmados com o contador.
"""

import base64
import json
import os
import re
import urllib.error
import urllib.request
from datetime import date

from database.database import query

BASE_URL = os.getenv("BRASILNFE_URL", "https://api.brasilnfe.com.br/services/fiscal/").rstrip("/") + "/"
TIMEOUT = 120

# Formas de pagamento do sistema -> código da tabela da BrasilNFe/SEFAZ
FORMA_PAGAMENTO = {
    "dinheiro": "01", "cheque": "02", "credito": "03", "cartao": "03", "debito": "04",
    "carne": "05", "boleto": "15", "pix": "20", "transferencia": "18",
    "saldo": "99", "saldo_cliente": "99", "outros": "99", "misto": "99",
}
BANDEIRA = {"visa": "01", "mastercard": "02", "american express": "03", "amex": "03", "sorocred": "04",
            "diners": "05", "elo": "06", "hipercard": "07", "aura": "08", "cabal": "09"}
# CFOPs aceitos pela SEFAZ em NFC-e (modelo 65)
CFOP_NFCE = {"5101", "5102", "5103", "5104", "5115", "5405", "5656", "5667", "5933", "6108", "6109", "6110"}


class ErroBrasilNFe(Exception):
    """Erro de configuração/dados antes de enviar, ou de comunicação."""


# =========================================================================
# Configuração e utilitários
# =========================================================================

def config():
    from api.configuracoes import obter_config
    c = obter_config()
    return {
        "ativo": (c.get("fiscal_provedor") or "") == "brasilnfe",
        "token": (os.getenv("BRASILNFE_TOKEN") or c.get("brasilnfe_token") or "").strip(),
        "csosn": (c.get("fiscal_csosn_padrao") or "102").strip(),
        "pis_cofins_cst": (c.get("fiscal_pis_cofins_cst") or "49").strip(),
        "origem": (c.get("fiscal_origem_padrao") or "0").strip(),
        "cfop": (c.get("fiscal_cfop_padrao") or "5102").strip(),
        "serie_nfce": (c.get("nfce_serie") or "").strip(),
        "amb_nfce": c.get("nfce_ambiente") or "homologacao",
        "amb_nfe": c.get("nfe_ambiente") or c.get("nfce_ambiente") or "homologacao",
        "amb_nfse": c.get("nfse_ambiente") or "homologacao",
        "uf": (c.get("empresa_estado") or "").upper(),
        "municipio_ibge": re.sub(r"\D", "", c.get("nfse_codigo_municipio") or ""),
        "cod_tributacao": (c.get("nfse_codigo_tributacao") or "").strip(),
        "iss_retido": str(c.get("nfse_iss_retido") or "0") == "1",
        "info_pecas": str(c.get("nfse_info_pecas") or "0") == "1",
    }


def ativo():
    return config()["ativo"]


def _so_digitos(v):
    return re.sub(r"\D", "", str(v or ""))


def _tipo_ambiente(amb):
    return 1 if amb == "producao" else 2


def _g(d, *nomes, padrao=None):
    """Lê uma chave do JSON sem depender de maiúsculas (TipoAmbiente/tipoAmbiente)."""
    if not isinstance(d, dict):
        return padrao
    baixo = {k.lower(): v for k, v in d.items()}
    for n in nomes:
        if n.lower() in baixo and baixo[n.lower()] not in (None, ""):
            return baixo[n.lower()]
    return padrao


def _b64_texto(v):
    if not v:
        return None
    try:
        return base64.b64decode(v).decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return None


def _post(endpoint, corpo, token):
    """POST JSON na BrasilNFe. Retorna o corpo já decodificado (dict)."""
    req = urllib.request.Request(
        BASE_URL + endpoint, data=json.dumps(corpo).encode("utf-8"), method="POST",
        headers={"Token": token, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            texto = r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        texto = e.read().decode("utf-8", errors="replace")
        try:
            return json.loads(texto)
        except ValueError:
            raise ErroBrasilNFe(f"BrasilNFe respondeu HTTP {e.code}: {texto[:300]}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ErroBrasilNFe(f"Não foi possível falar com a BrasilNFe: {e}")
    try:
        return json.loads(texto) if texto.strip() else {}
    except ValueError:
        raise ErroBrasilNFe(f"Resposta inválida da BrasilNFe: {texto[:300]}")


def _erros_gerais(resp):
    """Erros de autenticação/validação: {"status": 2, "erros": [{codigo, mensagem}]} ou "Error"."""
    erros = _g(resp, "erros", "Erros", padrao=[]) or []
    msgs = []
    for e in erros if isinstance(erros, list) else [erros]:
        if isinstance(e, dict):
            cod = _g(e, "codigo", "Codigo", padrao="")
            txt = _g(e, "mensagem", "descricao", "Mensagem", padrao="") or json.dumps(e, ensure_ascii=False)
            msgs.append(f"{cod} {txt}".strip())
        else:
            msgs.append(str(e))
    erro = _g(resp, "Error", "erro")
    if erro and isinstance(erro, str):
        msgs.append(erro)
    return "; ".join(m for m in msgs if m)


# =========================================================================
# Dados da OS/orçamento
# =========================================================================

def _carregar(oid):
    o = query(
        "SELECT o.*, c.nome AS cliente_nome, c.cpf_cnpj AS cliente_doc, c.email AS cliente_email, "
        "c.telefone AS cliente_telefone, c.endereco AS cli_end, c.numero AS cli_num, c.bairro AS cli_bairro, "
        "c.cidade AS cli_cidade, c.estado AS cli_uf, c.cep AS cli_cep "
        "FROM ordens_servico o LEFT JOIN clientes c ON c.id=o.cliente_id WHERE o.id=?",
        (oid,), fetchone=True)
    if not o:
        raise ErroBrasilNFe("OS/orçamento não encontrado")
    itens = query("SELECT * FROM os_itens WHERE os_id=? ORDER BY id", (oid,))
    return o, itens


def _rateio_desconto(o, itens):
    """Desconto geral da OS repartido pelos itens, proporcional ao valor de cada um."""
    desc = round(float(o.get("desconto") or 0), 2)
    base = sum(float(i.get("subtotal") or 0) for i in itens)
    if desc <= 0 or base <= 0:
        return {i["id"]: 0.0 for i in itens}
    out, acumulado = {}, 0.0
    for n, i in enumerate(itens):
        parte = desc - acumulado if n == len(itens) - 1 else round(desc * float(i.get("subtotal") or 0) / base, 2)
        out[i["id"]] = parte
        acumulado += parte
    return out


def _cliente(o, exigir_documento=False):
    doc = _so_digitos(o.get("cliente_doc"))
    if not doc:
        if exigir_documento:
            raise ErroBrasilNFe("O cliente precisa ter CPF/CNPJ cadastrado para esta nota")
        return None
    return {
        "CpfCnpj": doc,
        "NmCliente": (o.get("cliente_nome") or "")[:60],
        "IndicadorIe": 9,  # não contribuinte (consumidor)
        "Endereco": {
            "Cep": _so_digitos(o.get("cli_cep")), "Logradouro": o.get("cli_end") or "",
            "Numero": o.get("cli_num") or "S/N", "Bairro": o.get("cli_bairro") or "",
            "Municipio": o.get("cli_cidade") or "", "Uf": (o.get("cli_uf") or "").upper(),
            "CodPais": "1058", "Pais": "BRASIL",
        },
        "Contato": {"Telefone": _so_digitos(o.get("cliente_telefone")), "Email": o.get("cliente_email") or ""},
    }


def _pagamentos(oid, total_nota):
    """
    Formas usadas para pagar este orçamento (Caixa ou baixa no Financeiro),
    proporcionais ao valor da nota (a OS pode ter peças e serviços; cada nota
    só leva a parte dela).
    """
    formas = {}
    for f in query("SELECT id, valor_pago, forma_pagamento FROM financeiro "
                   "WHERE tipo='receber' AND os_id=? AND valor_pago > 0", (oid,)):
        do_caixa = query(
            "SELECT pf.forma, pf.valor, pf.bandeira FROM caixa_pagamento_formas pf "
            "JOIN caixa_pagamentos p ON p.id=pf.pagamento_id "
            "WHERE p.financeiro_id=? AND p.status='pago'", (f["id"],))
        if do_caixa:
            for x in do_caixa:
                k = (x["forma"], x.get("bandeira") or "")
                formas[k] = formas.get(k, 0) + float(x["valor"] or 0)
        else:
            k = (f.get("forma_pagamento") or "outros", "")
            formas[k] = formas.get(k, 0) + float(f["valor_pago"] or 0)
    pago = sum(formas.values())
    if not formas or pago <= 0:
        return [{"IndicadorPagamento": 0, "FormaPagamento": "99", "VlPago": round(total_nota, 2),
                 "Descricao": "A receber"}]
    saida, acumulado, lista = [], 0.0, list(formas.items())
    for n, ((forma, bandeira), valor) in enumerate(lista):
        vl = round(total_nota - acumulado, 2) if n == len(lista) - 1 else round(total_nota * valor / pago, 2)
        acumulado += vl
        codigo = FORMA_PAGAMENTO.get((forma or "").lower(), "99")
        p = {"IndicadorPagamento": 0, "FormaPagamento": codigo, "VlPago": vl}
        if codigo == "99":
            p["Descricao"] = "Saldo do cliente" if "saldo" in (forma or "") else (forma or "Outros").capitalize()
        if codigo in ("03", "04"):
            p["BandeiraOperadora"] = BANDEIRA.get((bandeira or "").lower(), "99")
        saida.append(p)
    return saida


# =========================================================================
# NFC-e (65) / NF-e (55) — peças
# =========================================================================

def montar_nota_produto(oid, modelo=65, cpf_cnpj=None):
    """Monta o corpo de EnviarNotaFiscal a partir dos itens de PEÇAS da OS."""
    cfg = config()
    o, itens = _carregar(oid)
    pecas = [i for i in itens if i.get("tipo") != "servico"]
    if not pecas:
        raise ErroBrasilNFe("Esta OS não tem peças/produtos: use a NFS-e (serviços)")
    rateio = _rateio_desconto(o, itens)

    produtos, faltando_ncm, total = [], [], 0.0
    for it in pecas:
        prod = query("SELECT codigo, ncm, cfop, cest, ean FROM produtos WHERE id=?",
                     (it.get("referencia_id"),), fetchone=True) or {}
        ncm = _so_digitos(prod.get("ncm"))
        if len(ncm) != 8:
            faltando_ncm.append(it.get("descricao") or "item")
        cfop = _so_digitos(prod.get("cfop")) or cfg["cfop"]
        if modelo == 65 and cfop not in CFOP_NFCE:
            cfop = "5102" if cfg["cfop"] not in CFOP_NFCE else cfg["cfop"]
        qtd = float(it.get("quantidade") or 0)
        vu = float(it.get("valor_unitario") or 0)
        bruto = round(qtd * vu, 2)
        desconto = round(float(it.get("desconto") or 0) + rateio.get(it["id"], 0), 2)
        total += bruto - desconto
        produtos.append({
            "CodProdutoServico": prod.get("codigo") or str(it.get("referencia_id") or it["id"]),
            "NmProduto": (it.get("descricao") or "")[:120],
            "EAN": _so_digitos(prod.get("ean")) or "SEM GTIN",
            "NCM": ncm, "CEST": _so_digitos(prod.get("cest")) or None,
            "CFOP": cfop, "UnidadeComercial": (it.get("unidade") or "UN")[:6],
            "Quantidade": qtd, "ValorUnitario": vu, "ValorTotal": bruto,
            "ValorDesconto": desconto, "OrigemProduto": int(cfg["origem"] or 0),
            "Imposto": {
                "ICMS": {"CodSituacaoTributaria": cfg["csosn"]},
                "PIS": {"CodSituacaoTributaria": cfg["pis_cofins_cst"]},
                "COFINS": {"CodSituacaoTributaria": cfg["pis_cofins_cst"]},
            },
        })
    if faltando_ncm:
        raise ErroBrasilNFe("Cadastre o NCM (8 dígitos) destes produtos antes de emitir: "
                            + ", ".join(faltando_ncm[:8]))
    total = round(total, 2)
    if total <= 0:
        raise ErroBrasilNFe("Valor das peças é zero")

    if cpf_cnpj:
        o = dict(o, cliente_doc=cpf_cnpj)
    cliente = _cliente(o, exigir_documento=(modelo == 55))
    amb = cfg["amb_nfce"] if modelo == 65 else cfg["amb_nfe"]
    corpo = {
        "TipoAmbiente": _tipo_ambiente(amb),
        "ModeloDocumento": modelo,
        "NaturezaOperacao": "VENDA AO CONSUMIDOR" if modelo == 65 else "VENDA DE MERCADORIA",
        "Finalidade": 1,
        "IndicadorPresenca": 1,
        "ConsumidorFinal": True,
        "EnviarEmail": bool(cliente and cliente["Contato"]["Email"]),
        "IdentificadorInterno": f"{o.get('numero') or oid}-{'NFCE' if modelo == 65 else 'NFE'}",
        "Observacao": f"Referente a {o.get('numero') or 'OS'}",
        "ValorTotal": total,
        "Produtos": produtos,
        "Pagamentos": _pagamentos(oid, total),
    }
    if modelo == 65 and cfg["serie_nfce"].isdigit():
        corpo["Serie"] = int(cfg["serie_nfce"])
    if cliente:
        corpo["Cliente"] = cliente
    return corpo, total, amb


def interpretar_nota_produto(resp):
    """Resposta de EnviarNotaFiscal -> dict padronizado de notas_fiscais."""
    geral = _erros_gerais(resp)
    ret = _g(resp, "ReturnNF", "returnNF", padrao={}) or {}
    ok = bool(_g(ret, "Ok", padrao=False))
    cod = _g(ret, "CodStatusRespostaSefaz")
    try:
        cod = int(cod) if cod is not None else None
    except (TypeError, ValueError):
        cod = None
    base = {
        "numero": _g(ret, "Numero"), "serie": _g(ret, "Serie"), "chave": _g(ret, "ChaveNF"),
        "protocolo": _g(ret, "NumeroProtocolo"),
        "xml": _b64_texto(_g(resp, "Base64Xml")), "pdf_base64": _g(resp, "Base64File"),
    }
    if ok and (cod in (100, 150) or cod is None):
        return dict(base, status="autorizada", mensagem=_g(ret, "DsStatusRespostaSefaz") or "Autorizada")
    if ret and not ok and (cod or _g(ret, "DsStatusRespostaSefaz")):
        return dict(base, status="rejeitada",
                    mensagem=f"{cod or ''} {_g(ret, 'DsStatusRespostaSefaz') or ''} {geral}".strip())
    return dict(base, status="erro", mensagem=geral or "BrasilNFe não autorizou a nota (sem detalhes)")


def emitir_nota_produto(oid, modelo=65, cpf_cnpj=None):
    cfg = config()
    if not cfg["token"]:
        raise ErroBrasilNFe("Cole o token da BrasilNFe em Configurações → Provedor fiscal")
    corpo, total, amb = montar_nota_produto(oid, modelo, cpf_cnpj)
    resp = _post("EnviarNotaFiscal", corpo, cfg["token"])
    return dict(interpretar_nota_produto(resp), valor=total, ambiente=amb)


# =========================================================================
# NFS-e — serviços
# =========================================================================

def montar_nfse(oid, lote):
    cfg = config()
    o, itens = _carregar(oid)
    servicos = [i for i in itens if i.get("tipo") == "servico"]
    if not servicos:
        raise ErroBrasilNFe("Esta OS não tem serviços: use a NFC-e (peças)")
    if not cfg["municipio_ibge"]:
        raise ErroBrasilNFe("Informe o código IBGE do município em Configurações → NFS-e")
    rateio = _rateio_desconto(o, itens)
    codigos, aliquotas, linhas, total = set(), [], [], 0.0
    for it in servicos:
        srv = query("SELECT codigo_servico, iss_percentual FROM servicos WHERE id=?",
                    (it.get("referencia_id"),), fetchone=True) or {}
        cod = _so_digitos(srv.get("codigo_servico"))
        if cod:
            codigos.add(cod)
        valor = round(float(it.get("subtotal") or 0) - rateio.get(it["id"], 0), 2)
        total += valor
        aliquotas.append((float(srv.get("iss_percentual") or 0), valor))
        qtd = float(it.get("quantidade") or 1)
        linhas.append(f"{it.get('descricao') or 'Serviço'}"
                      + (f" ({qtd:g}x)" if qtd != 1 else "") + f" - R$ {valor:.2f}".replace(".", ","))
    if len(codigos) > 1:
        raise ErroBrasilNFe("Os serviços desta OS têm códigos LC 116 diferentes ("
                            + ", ".join(sorted(codigos)) + "): a prefeitura aceita um código por nota")
    item_lista = next(iter(codigos), "") or _so_digitos(cfg["cod_tributacao"])
    if not item_lista:
        raise ErroBrasilNFe("Informe o código do serviço (LC 116) no cadastro do serviço "
                            "ou o padrão em Configurações → NFS-e")
    total = round(total, 2)
    aliquota = round(sum(a * v for a, v in aliquotas) / total, 4) if total else 0

    tomador = None
    doc = _so_digitos(o.get("cliente_doc"))
    if doc:
        c = _cliente(o)
        tomador = {"CpfCnpj": doc, "NmTomador": c["NmCliente"], "Endereco": c["Endereco"],
                   "Contato": c["Contato"]}
    veiculo = query("SELECT placa, modelo FROM veiculos WHERE id=?", (o.get("veiculo_id"),), fetchone=True) \
        if o.get("veiculo_id") else None
    descricao = "\n".join(linhas)
    # Peças só como informação (algumas prefeituras pedem): não entram no valor
    # nem na base do ISS da NFS-e — continuam tributadas na NFC-e (ICMS).
    pecas = [i for i in itens if i.get("tipo") != "servico"]
    if cfg["info_pecas"] and pecas:
        total_pecas = 0.0
        linhas_p = []
        for it in pecas:
            v = round(float(it.get("subtotal") or 0) - rateio.get(it["id"], 0), 2)
            total_pecas += v
            q = float(it.get("quantidade") or 1)
            linhas_p.append(f"- {it.get('descricao') or 'Peça'}" + (f" ({q:g}x)" if q != 1 else "")
                            + f" - R$ {v:.2f}".replace(".", ","))
        descricao += ("\n\nPeças aplicadas (informativo — não compõem o valor do serviço nem a base do ISS; "
                      "documentadas em nota/cupom fiscal de mercadoria):\n" + "\n".join(linhas_p)
                      + f"\nTotal das peças: R$ {total_pecas:.2f}".replace(".", ","))
    if veiculo:
        descricao += f"\nVeículo: {veiculo.get('modelo') or ''} placa {veiculo.get('placa') or ''}".rstrip()
    descricao += f"\nRef.: {o.get('numero') or 'OS'}"

    info = {
        "IdentificadorInterno": f"{o.get('numero') or oid}-NFSE",
        "EnviarEmail": bool(tomador and tomador["Contato"]["Email"]),
        "DataCompetencia": date.today().isoformat(),
        "Servico": {
            "Descricao": descricao[:2000],
            "ItemListaServico": item_lista,
            "CodTributacaoMunicipio": _so_digitos(cfg["cod_tributacao"]) or None,
            "IssRetido": cfg["iss_retido"],
            "CodMunicipioIncidencia": cfg["municipio_ibge"],
            "CodMunicipioPrestacao": cfg["municipio_ibge"],
            "Valores": {"ValorServico": total, "Aliquota": aliquota},
        },
    }
    if tomador:
        info["Tomador"] = tomador
    return {"TipoAmbiente": _tipo_ambiente(cfg["amb_nfse"]), "Lote": int(lote), "nFSInfo": [info]}, total, cfg["amb_nfse"]


def interpretar_nfse(resp):
    """Resposta de EnviarNotaFiscalServico / BuscarNotaFiscalServico -> dict padronizado."""
    geral = _erros_gerais(resp)
    status_lote = _g(resp, "StatusLote")
    try:
        status_lote = int(status_lote) if status_lote is not None else None
    except (TypeError, ValueError):
        status_lote = None
    notas = _g(resp, "Notas", padrao=[]) or []
    n = notas[0] if notas and isinstance(notas[0], dict) else {}
    base = {
        "ref_externa": str(_g(resp, "CodLote", "codLote", padrao="") or "") or None,
        "protocolo": _g(resp, "Protocolo"),
        "numero": _g(n, "NumeroNFSe"), "serie": None,
        "chave": _g(n, "Chave") or _g(n, "CodVerificacao"),
        "xml": _b64_texto(_g(n, "Base64Xml")), "pdf_base64": _g(n, "Base64Doc"),
    }
    erro_nota = _g(n, "Erro")
    if base["numero"] and not erro_nota:
        return dict(base, status="cancelada" if _g(n, "Cancelada") else "autorizada", mensagem="Autorizada")
    if status_lote == 2 and not geral:
        return dict(base, status="processando", mensagem="A prefeitura ainda está processando — consulte depois")
    if status_lote == 1 and base["numero"]:
        return dict(base, status="autorizada", mensagem="Autorizada")
    return dict(base, status="erro" if not erro_nota else "rejeitada",
                mensagem=(erro_nota or geral or "Prefeitura não autorizou a NFS-e (sem detalhes)"))


def emitir_nfse(oid, lote):
    cfg = config()
    if not cfg["token"]:
        raise ErroBrasilNFe("Cole o token da BrasilNFe em Configurações → Provedor fiscal")
    corpo, total, amb = montar_nfse(oid, lote)
    resp = _post("EnviarNotaFiscalServico", corpo, cfg["token"])
    return dict(interpretar_nfse(resp), valor=total, ambiente=amb)


def consultar_nfse(cod_lote):
    cfg = config()
    resp = _post("BuscarNotaFiscalServico", {"codLote": str(cod_lote), "Rps": []}, cfg["token"])
    return interpretar_nfse(resp)


# =========================================================================
# Cancelamento
# =========================================================================

def cancelar(nota, justificativa):
    """Cancela uma nota autorizada. NFC-e: até 30 min; NF-e: até 24 h (regra da SEFAZ)."""
    cfg = config()
    if not cfg["token"]:
        raise ErroBrasilNFe("Cole o token da BrasilNFe em Configurações → Provedor fiscal")
    justificativa = (justificativa or "").strip()
    if len(justificativa) < 15:
        raise ErroBrasilNFe("A justificativa precisa ter pelo menos 15 caracteres (exigência da SEFAZ)")
    corpo = {"TipoAmbiente": _tipo_ambiente(nota.get("ambiente")), "Justificativa": justificativa[:1000]}
    if nota["tipo"] == "nfse":
        corpo.update({"TipoDocumento": 1, "CodCancelamentoNFSe": 9})
        if nota.get("chave"):
            corpo["ChaveNF"] = nota["chave"]
        else:
            corpo["NumeroNFSe"] = nota.get("numero")
    else:
        corpo.update({"TipoDocumento": 0, "ChaveNF": nota.get("chave")})
        if nota.get("protocolo"):
            corpo["NumeroProtocolo"] = nota["protocolo"]
    resp = _post("CancelarNotaFiscal", corpo, cfg["token"])
    geral = _erros_gerais(resp)
    status = _g(resp, "Status")
    cod = _g(resp, "CodStatusRespostaSefaz")
    motivo = _g(resp, "DsMotivo", "DsEvento", padrao="")
    try:
        status, cod = (int(status) if status is not None else None), (int(cod) if cod is not None else None)
    except (TypeError, ValueError):
        pass
    if (status == 1 or cod in (101, 135, 155)) and not geral:
        return {"ok": True, "status": "cancelada", "mensagem": motivo or "Cancelada",
                "xml_cancelamento": _b64_texto(_g(resp, "Base64Xml"))}
    if status == 2 and not geral:
        return {"ok": True, "status": "processando", "mensagem": "Cancelamento em processamento na prefeitura"}
    return {"ok": False, "status": None, "mensagem": geral or motivo or "Cancelamento não aceito"}
