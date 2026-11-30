"""
nfe.py — Notas fiscais da oficina, emitidas pelo provedor BrasilNFe.

    - A emissão parte do ORÇAMENTO finalizado (ordens_servico, eh_orcamento=1).
    - Peças  -> NFC-e (cupom fiscal, modelo 65) ou NF-e (modelo 55): ICMS, estadual.
    - Serviços -> NFS-e: ISS, municipal.
    - A comunicação com a BrasilNFe (montagem, envio, consulta e cancelamento)
      fica em api/brasilnfe.py; aqui ficam as rotas e o registro em
      'notas_fiscais' (status, número, chave, XML e PDF).

IMPORTANTE: os valores fiscais padrão (CSOSN/CST, PIS/COFINS, CFOP) vêm das
Configurações e dos cadastros (NCM do produto, código LC 116 do serviço) e
devem ser confirmados com o contador.
"""

from flask import Blueprint, request, jsonify, session
from database.database import query, now, registrar_log
from api.usuarios import login_obrigatorio, perfil_permitido
from api.configuracoes import obter_config

nfe_bp = Blueprint("nfe", __name__)


def _modulo_nfe_ativo():
    """Retorna False se o módulo NF-e estiver desabilitado nas configurações."""
    return (obter_config().get("modulo_nfe") or "habilitado") != "desabilitado"


# =========================================================================
# Dados da OS para as telas
# =========================================================================
def _dados_os(oid):
    """Carrega a OS + cliente + itens necessários para montar as notas."""
    o = query(
        "SELECT o.*, c.nome AS cliente_nome, c.cpf_cnpj AS cliente_doc, "
        "c.email AS cliente_email, c.endereco, c.numero, c.bairro, c.cidade, "
        "c.estado, c.cep FROM ordens_servico o "
        "LEFT JOIN clientes c ON c.id=o.cliente_id WHERE o.id=?",
        (oid,), fetchone=True)
    if not o:
        return None, [], []
    itens = query("SELECT * FROM os_itens WHERE os_id=?", (oid,))
    produtos = [i for i in itens if i.get("tipo") == "produto"]
    servicos = [i for i in itens if i.get("tipo") == "servico"]
    return o, produtos, servicos


# =========================================================================
# Emissão pelo provedor BrasilNFe (NFC-e, NF-e e NFS-e)
# =========================================================================
ROTULO_TIPO = {"nfce": "NFC-e", "nfe": "NF-e", "nfse": "NFS-e"}


def emitir_documento(oid, tipo, cpf_cnpj=None, usuario_id=None):
    """
    Emite a nota de uma OS/orçamento pela BrasilNFe e registra em notas_fiscais.
    Usada pela tela Notas Fiscais e pelo Caixa (NFC-e ao receber).
    Retorna (nota_id, resultado) ou lança brasilnfe.ErroBrasilNFe.
    """
    from api import brasilnfe
    if tipo == "nfe":
        raise brasilnfe.ErroBrasilNFe("A oficina emite só NFC-e (cupom fiscal das peças) e NFS-e (serviços)")
    if tipo not in ROTULO_TIPO:
        raise brasilnfe.ErroBrasilNFe("Tipo de nota inválido")
    # Mesma mercadoria não pode sair em duas notas (NFC-e e NF-e são excludentes)
    grupo = ("nfse",) if tipo == "nfse" else ("nfce", "nfe")
    marcas = ",".join("?" * len(grupo))
    ja = query(f"SELECT tipo, numero FROM notas_fiscais WHERE os_id=? AND tipo IN ({marcas}) "
               f"AND status IN ('autorizada','processando') LIMIT 1", (oid, *grupo), fetchone=True)
    if ja:
        raise brasilnfe.ErroBrasilNFe(
            f"Esta OS já tem {ROTULO_TIPO.get(ja['tipo'], ja['tipo'])} "
            f"{'nº ' + str(ja['numero']) if ja.get('numero') else 'em processamento'}")

    if tipo == "nfse":
        # A NFS-e usa o id da nota como número do lote: grava antes de enviar
        nid = query("INSERT INTO notas_fiscais (os_id, tipo, ambiente, status, valor, criado_em, atualizado_em) "
                    "VALUES (?,?,?,?,?,?,?)", (oid, tipo, "", "processando", 0, now(), now()),
                    commit=True)["_lastid"]
        try:
            res = brasilnfe.emitir_nfse(oid, nid)
        except Exception:
            query("DELETE FROM notas_fiscais WHERE id=?", (nid,), commit=True)
            raise
    else:
        res = brasilnfe.emitir_nota_produto(oid, 65 if tipo == "nfce" else 55, cpf_cnpj)
        nid = query("INSERT INTO notas_fiscais (os_id, tipo, ambiente, status, valor, criado_em, atualizado_em) "
                    "VALUES (?,?,?,?,?,?,?)", (oid, tipo, res["ambiente"], "pendente", res["valor"], now(), now()),
                    commit=True)["_lastid"]
    _atualizar_nota(nid, res)
    registrar_log(usuario_id, f"emitir_{tipo}", f"OS {oid} -> {res.get('status')} {res.get('numero') or ''}")
    return nid, res


def _atualizar_nota(nid, res):
    """Grava o retorno do provedor na nota (sem apagar o que já havia)."""
    campos = {"status": res.get("status"), "mensagem": (res.get("mensagem") or "")[:1000]}
    for k in ("numero", "serie", "chave", "protocolo", "ref_externa", "xml", "pdf_base64", "valor", "ambiente"):
        if res.get(k) not in (None, ""):
            campos[k] = res[k]
    if res.get("pdf_base64"):
        campos["pdf_url"] = f"/api/notas/{nid}/pdf"
    sets = ", ".join(f"{k}=?" for k in campos)
    query(f"UPDATE notas_fiscais SET {sets}, atualizado_em=? WHERE id=?",
          (*campos.values(), now(), nid), commit=True)


# =========================================================================
# Rotas
# =========================================================================
@nfe_bp.route("/api/notas", methods=["GET"])
@login_obrigatorio
def listar_notas():
    if not _modulo_nfe_ativo():
        return jsonify({"erro": "Módulo Nota Fiscal desabilitado"}), 403
    """
    Lista as OS candidatas a emissão + as notas já emitidas de cada uma.
    O front usa isso para montar a tela 'Notas Fiscais'.
    """
    # Orçamentos finalizados — candidatos a nota fiscal.
    oss = query(
        "SELECT o.id, o.numero, o.data, o.total, o.status, c.nome AS cliente_nome "
        "FROM ordens_servico o LEFT JOIN clientes c ON c.id=o.cliente_id "
        "WHERE o.eh_orcamento=1 AND o.status='finalizada' "
        "ORDER BY o.id DESC LIMIT 200")
    notas = query("SELECT id, os_id, tipo, ambiente, numero, serie, chave, protocolo, status, valor, mensagem, "
                  "ref_externa, pdf_url, criado_em, atualizado_em FROM notas_fiscais ORDER BY id DESC")
    por_os = {}
    for n in notas:
        por_os.setdefault(n["os_id"], []).append(n)
    for o in oss:
        o["notas"] = por_os.get(o["id"], [])
    return jsonify({"dados": oss})


@nfe_bp.route("/api/notas/os/<int:oid>", methods=["GET"])
@login_obrigatorio
def notas_da_os(oid):
    if not _modulo_nfe_ativo():
        return jsonify({"erro": "Módulo Nota Fiscal desabilitado"}), 403
    """Detalhe: o que a OS tem (produtos/serviços) e as notas já emitidas."""
    o, produtos, servicos = _dados_os(oid)
    if not o:
        return jsonify({"erro": "OS não encontrada"}), 404
    notas = query("SELECT id, os_id, tipo, ambiente, numero, serie, chave, protocolo, status, valor, mensagem, "
                  "ref_externa, pdf_url, criado_em, atualizado_em FROM notas_fiscais WHERE os_id=? ORDER BY id DESC", (oid,))
    return jsonify({
        "os": {"id": o["id"], "numero": o.get("numero"), "cliente": o.get("cliente_nome"),
               "total": o.get("total")},
        "tem_produtos": len(produtos) > 0,
        "tem_servicos": len(servicos) > 0,
        "notas": notas,
    })


@nfe_bp.route("/api/notas/emitir", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador", "gerente", "financeiro")
def emitir():
    if not _modulo_nfe_ativo():
        return jsonify({"erro": "Módulo Nota Fiscal desabilitado"}), 403
    """
    Emite a nota de uma OS pela BrasilNFe.
    Body: { "os_id": N, "tipo": "nfce" | "nfse", "cpf_cnpj": opcional }.
    """
    d = request.get_json(force=True)
    oid = d.get("os_id")
    tipo = (d.get("tipo") or "").lower()

    # Provedor BrasilNFe: emissão real (NFC-e ou NFS-e)
    from api import brasilnfe
    if brasilnfe.ativo():
        try:
            nid, res = emitir_documento(oid, tipo, d.get("cpf_cnpj"), session.get("user_id"))
        except brasilnfe.ErroBrasilNFe as e:
            return jsonify({"ok": False, "status": "erro", "mensagem": str(e)}), 400
        return jsonify({"ok": res["status"] in ("autorizada", "processando"), "nota_id": nid,
                        "status": res["status"], "numero": res.get("numero"),
                        "mensagem": res.get("mensagem"),
                        "pdf_url": f"/api/notas/{nid}/pdf" if res.get("pdf_base64") else None})

    return jsonify({"ok": False, "status": "nao_configurado",
                    "mensagem": "Para emitir notas, escolha a BrasilNFe e cole o token em "
                                "Configurações → Provedor fiscal"}), 400


@nfe_bp.route("/api/notas/<int:nid>", methods=["GET"])
@login_obrigatorio
def detalhe_nota(nid):
    if not _modulo_nfe_ativo():
        return jsonify({"erro": "Módulo Nota Fiscal desabilitado"}), 403
    n = query("SELECT * FROM notas_fiscais WHERE id=?", (nid,), fetchone=True)
    if not n:
        return jsonify({"erro": "Nota não encontrada"}), 404
    n.pop("pdf_base64", None)  # o PDF sai pela rota própria
    return jsonify(n)


@nfe_bp.route("/api/notas/<int:nid>/pdf", methods=["GET"])
@login_obrigatorio
def pdf_nota(nid):
    """DANFE / DANFCE / DANFSE em PDF devolvido pelo provedor."""
    import base64
    from flask import Response
    n = query("SELECT tipo, numero, chave, pdf_base64 FROM notas_fiscais WHERE id=?", (nid,), fetchone=True)
    if not n or not n.get("pdf_base64"):
        return jsonify({"erro": "PDF desta nota não disponível"}), 404
    try:
        dados = base64.b64decode(n["pdf_base64"])
    except (ValueError, TypeError):
        return jsonify({"erro": "PDF inválido"}), 500
    nome = f"{n['tipo']}_{n.get('numero') or n.get('chave') or nid}.pdf"
    return Response(dados, mimetype="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={nome}"})


@nfe_bp.route("/api/notas/<int:nid>/consultar", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador", "gerente", "financeiro")
def consultar_nota(nid):
    """Consulta na BrasilNFe uma NFS-e que ficou 'processando' na prefeitura."""
    from api import brasilnfe
    n = query("SELECT * FROM notas_fiscais WHERE id=?", (nid,), fetchone=True)
    if not n:
        return jsonify({"erro": "Nota não encontrada"}), 404
    if n["tipo"] != "nfse" or not n.get("ref_externa"):
        return jsonify({"erro": "Só NFS-e em processamento pode ser consultada"}), 400
    try:
        res = brasilnfe.consultar_nfse(n["ref_externa"])
    except brasilnfe.ErroBrasilNFe as e:
        return jsonify({"erro": str(e)}), 400
    _atualizar_nota(nid, res)
    return jsonify({"ok": True, "status": res["status"], "numero": res.get("numero"),
                    "mensagem": res.get("mensagem")})


@nfe_bp.route("/api/notas/<int:nid>/cancelar", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador", "gerente")
def cancelar_nota(nid):
    """Cancela uma nota autorizada pela BrasilNFe (justificativa de 15+ caracteres)."""
    from api import brasilnfe
    n = query("SELECT * FROM notas_fiscais WHERE id=?", (nid,), fetchone=True)
    if not n:
        return jsonify({"erro": "Nota não encontrada"}), 404
    if n["status"] != "autorizada":
        return jsonify({"erro": "Só nota autorizada pode ser cancelada"}), 400
    justificativa = (request.get_json(force=True) or {}).get("justificativa")
    try:
        r = brasilnfe.cancelar(n, justificativa)
    except brasilnfe.ErroBrasilNFe as e:
        return jsonify({"erro": str(e)}), 400
    if not r["ok"]:
        return jsonify({"erro": r["mensagem"]}), 400
    query("UPDATE notas_fiscais SET status=?, mensagem=?, atualizado_em=? WHERE id=?",
          ("cancelada" if r["status"] == "cancelada" else n["status"],
           f"Cancelamento: {r['mensagem']} — {justificativa}"[:1000], now(), nid), commit=True)
    registrar_log(session["user_id"], f"cancelar_{n['tipo']}", f"nota {nid}: {justificativa}")
    return jsonify({"ok": True, "status": r["status"], "mensagem": r["mensagem"]})


# =========================================================================
# Exportação de XMLs para o contador (SPED é gerado por ele a partir daqui)
# =========================================================================
@nfe_bp.route("/api/notas/exportar", methods=["GET"])
@login_obrigatorio
@perfil_permitido("administrador", "gerente", "financeiro")
def exportar_lista():
    if not _modulo_nfe_ativo():
        return jsonify({"erro": "Módulo Nota Fiscal desabilitado"}), 403
    """
    Lista as notas autorizadas do período (para a tela de exportação).
    Parâmetros: inicio, fim (YYYY-MM-DD), tipo (nfe|nfse|'' para ambos).
    """
    inicio = request.args.get("inicio", "").strip()
    fim = request.args.get("fim", "").strip()
    tipo = request.args.get("tipo", "").strip()

    # Prefixo "n." obrigatório: ordens_servico também tem status e criado_em
    where = ["n.status='autorizada'"]
    params = []
    if inicio:
        where.append("substr(n.criado_em,1,10) >= ?"); params.append(inicio)
    if fim:
        where.append("substr(n.criado_em,1,10) <= ?"); params.append(fim)
    if tipo in ("nfe", "nfse", "nfce"):
        where.append("n.tipo = ?"); params.append(tipo)

    notas = query(
        f"SELECT n.id, n.os_id, n.tipo, n.numero, n.chave, n.valor, n.criado_em, "
        f"CASE WHEN n.xml IS NULL OR n.xml='' THEN 0 ELSE 1 END AS tem_xml, "
        f"o.numero AS os_numero FROM notas_fiscais n "
        f"LEFT JOIN ordens_servico o ON o.id=n.os_id "
        f"WHERE {' AND '.join(where)} ORDER BY n.criado_em, n.id", params)
    com_xml = sum(1 for n in notas if n["tem_xml"])
    total_valor = sum(n["valor"] or 0 for n in notas)
    return jsonify({"dados": notas, "total": len(notas),
                    "com_xml": com_xml, "valor_total": round(total_valor, 2)})


@nfe_bp.route("/api/notas/exportar/zip", methods=["GET"])
@login_obrigatorio
@perfil_permitido("administrador", "gerente", "financeiro")
def exportar_zip():
    if not _modulo_nfe_ativo():
        return jsonify({"erro": "Módulo Nota Fiscal desabilitado"}), 403
    """
    Gera um .zip com os XMLs das notas autorizadas do período (download).
    Só inclui notas que tenham XML gravado.
    """
    import io
    import zipfile
    from flask import Response

    inicio = request.args.get("inicio", "").strip()
    fim = request.args.get("fim", "").strip()
    tipo = request.args.get("tipo", "").strip()

    where = ["status='autorizada'", "xml IS NOT NULL", "xml <> ''"]
    params = []
    if inicio:
        where.append("substr(criado_em,1,10) >= ?"); params.append(inicio)
    if fim:
        where.append("substr(criado_em,1,10) <= ?"); params.append(fim)
    if tipo in ("nfe", "nfse", "nfce"):
        where.append("tipo = ?"); params.append(tipo)

    notas = query(
        f"SELECT id, tipo, numero, chave, xml FROM notas_fiscais "
        f"WHERE {' AND '.join(where)} ORDER BY criado_em, id", params)

    if not notas:
        return jsonify({"erro": "Nenhuma nota com XML no período selecionado"}), 404

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for n in notas:
            base = n.get("chave") or n.get("numero") or f"id{n['id']}"
            nome = f"{n['tipo']}_{base}.xml"
            zf.writestr(nome, n["xml"] or "")
    buf.seek(0)

    periodo = f"{inicio or 'inicio'}_a_{fim or 'fim'}"
    registrar_log(session["user_id"], "exportar_xml_notas", f"{len(notas)} notas ({periodo})")
    return Response(
        buf.getvalue(), mimetype="application/zip",
        headers={"Content-Disposition": f"attachment; filename=notas_{periodo}.zip"})
