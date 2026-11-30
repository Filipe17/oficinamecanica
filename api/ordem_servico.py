"""
ordem_servico.py — Ordens de Serviço e Orçamentos.

Um orçamento e uma OS compartilham a mesma tabela (ordens_servico), diferenciados
pela coluna eh_orcamento. Converter orçamento em OS é apenas trocar essa flag.

Ao salvar itens, o total é recalculado no backend (nunca confiar no total do front).
Ao finalizar uma OS, os produtos utilizados dão baixa no estoque e é possível
gerar automaticamente uma conta a receber no financeiro.
"""

from flask import Blueprint, request, jsonify, session
from database.database import query, now, registrar_log
from api.usuarios import login_obrigatorio
from api.estoque import movimentar_estoque

os_bp = Blueprint("ordem_servico", __name__)


@os_bp.route("/api/os/mecanicos", methods=["GET"])
@login_obrigatorio
def listar_mecanicos():
    """
    Lista os usuários com perfil 'mecânico' (id e nome) para preencher o
    seletor de mecânico da OS. Fica sob o prefixo /api/os de propósito: assim
    o próprio mecânico consegue acessá-la sem liberar o cadastro de usuários.
    """
    lista = query("SELECT id, nome FROM usuarios WHERE perfil='mecanico' "
                  "AND ativo=1 ORDER BY nome")
    return jsonify({"dados": lista})


# Colunas extras (diagnostico_notificado, os_referencia etc.) são criadas em
# database._migrar_colunas(), que roda dentro de init_db() após o schema existir.

STATUS_VALIDOS = {
    "aberta", "em_analise", "aguardando_aprovacao", "aguardando_pecas",
    "em_execucao", "finalizada_mecanico", "finalizada", "cancelada",
    "cliente_aprovou",
}


def _dono_os(oid):
    """
    True se o usuário logado pode acessar esta OS. Mecânicos só acessam as OS
    em que são o responsável; demais perfis não têm essa restrição.
    """
    if session.get("perfil") != "mecanico":
        return True
    row = query("SELECT mecanico_id FROM ordens_servico WHERE id=?", (oid,), fetchone=True)
    return bool(row) and row["mecanico_id"] == session.get("user_id")


def _proximo_numero(eh_orcamento=0):
    """
    Gera número sequencial no formato OS-000001 ou ORC-000001.

    Usa o MAIOR número já emitido + 1. Antes era COUNT(*) + 1, que repetia
    números depois de uma exclusão (ex.: com OS-000001, 000003 e 000005 na
    base, a contagem é 3 e a próxima seria OS-000004, depois OS-000005 de novo).
    Números de registros excluídos não são reaproveitados.
    """
    import re as _re
    prefixo = "ORC-" if eh_orcamento else "OS-"
    linhas = query("SELECT numero FROM ordens_servico WHERE numero LIKE ?",
                   (prefixo + "%",))
    maior = 0
    for l in linhas:
        m = _re.match(_re.escape(prefixo) + r"(\d+)$", str(l.get("numero") or ""))
        if m:
            maior = max(maior, int(m.group(1)))
    return f"{prefixo}{maior + 1:06d}"


def _chave_item(it):
    """Identifica um item para casar OS x orçamento (produto/serviço + id ou nome)."""
    ref = it.get("referencia_id")
    nome = (it.get("descricao") or "").strip().lower()
    return (it.get("tipo"), ref if ref else nome)


def _copiar_itens_os(oid, orc_id, precos=None):
    """
    Copia os itens da OS para o orçamento, preenchendo código e valor de venda
    a partir do cadastro (na OS as peças ficam com valor_unitario=0 e
    codigo=null). A peça pode ter sido digitada pelo mecânico sem vínculo
    (referencia_id nulo); nesse caso localizamos o produto pelo nome.

    precos: {chave_item: (valor_unitario, desconto)} já definidos no orçamento,
    para não perder preço/desconto ajustados à mão ao sincronizar de novo.
    """
    precos = precos or {}
    itens = query("SELECT * FROM os_itens WHERE os_id=? ORDER BY id", (oid,))
    for it in itens:
        ref_id = it.get("referencia_id")
        codigo = it.get("codigo")
        unidade = it.get("unidade")
        vu = float(it.get("valor_unitario") or 0)
        qtd = float(it.get("quantidade") or 1)
        desc = float(it.get("desconto") or 0)
        chave_os = _chave_item(it)
        if it.get("tipo") == "produto":
            prod = None
            if ref_id:
                prod = query("SELECT id, codigo, preco_venda FROM produtos WHERE id=?",
                             (ref_id,), fetchone=True)
            if not prod and (it.get("descricao") or "").strip():
                prod = query("SELECT id, codigo, preco_venda FROM produtos "
                             "WHERE lower(trim(nome))=lower(trim(?))",
                             (it["descricao"],), fetchone=True)
            if prod:
                ref_id = prod.get("id")
                codigo = prod.get("codigo")
                unidade = unidade or "UN"
                if not vu:
                    vu = float(prod.get("preco_venda") or 0)
        # Preço/desconto já ajustado no orçamento tem prioridade
        chave_orc = (it.get("tipo"), ref_id) if ref_id else chave_os
        for k in (chave_orc, chave_os):
            if k in precos:
                vu, desc = precos[k]
                break
        subtotal = round(qtd * vu - desc, 2)
        query(
            "INSERT INTO os_itens (os_id, tipo, referencia_id, descricao, codigo, "
            "unidade, quantidade, valor_unitario, desconto, subtotal, comissao_percentual) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (orc_id, it.get("tipo"), ref_id, it.get("descricao"), codigo, unidade,
             qtd, vu, desc, subtotal, float(it.get("comissao_percentual") or 0)),
            commit=True,
        )


def _sincronizar_orcamentos_da_os(oid):
    """
    Quando os itens de uma OS mudam, atualiza os orçamentos gerados a partir
    dela que ainda não foram finalizados. Mantém preço e desconto que já
    tinham sido ajustados no orçamento.
    """
    import json as _json
    cands = query(
        "SELECT id, os_referencia FROM ordens_servico "
        "WHERE eh_orcamento=1 AND status<>'finalizada' AND os_referencia LIKE ?",
        (f"%{oid}%",))
    for orc in cands:
        try:
            refs = _json.loads(orc.get("os_referencia") or "[]")
        except Exception:
            continue
        ids = [(r.get("id") if isinstance(r, dict) else r) for r in refs]
        if oid not in ids:
            continue
        atuais = query("SELECT * FROM os_itens WHERE os_id=?", (orc["id"],))
        precos = {}
        for a in atuais:
            precos[_chave_item(a)] = (float(a.get("valor_unitario") or 0),
                                      float(a.get("desconto") or 0))
        query("DELETE FROM os_itens WHERE os_id=?", (orc["id"],), commit=True)
        _copiar_itens_os(oid, orc["id"], precos)
        _recalcular_total(orc["id"])


def _recalcular_total(os_id):
    """Soma os itens, aplica o desconto e grava o total na OS."""
    itens = query("SELECT subtotal FROM os_itens WHERE os_id=?", (os_id,))
    soma = sum(i["subtotal"] or 0 for i in itens)
    os_reg = query("SELECT desconto FROM ordens_servico WHERE id=?",
                   (os_id,), fetchone=True)
    desconto = float(os_reg["desconto"] or 0) if os_reg else 0
    total = max(soma - desconto, 0)
    query("UPDATE ordens_servico SET total=? WHERE id=?", (total, os_id), commit=True)
    return total


@os_bp.route("/api/os", methods=["GET"])
@login_obrigatorio
def listar():
    # eh_orcamento=1 filtra orçamentos; padrão lista ordens de serviço
    eh_orc = request.args.get("orcamento", "0")
    status = request.args.get("status", "").strip()
    q = request.args.get("q", "").strip().upper()

    where = ["o.eh_orcamento = ?"]
    params = [1 if eh_orc == "1" else 0]
    if status:
        where.append("o.status = ?")
        params.append(status)
    if q:
        where.append("(UPPER(o.numero) LIKE ? OR UPPER(c.nome) LIKE ? OR UPPER(v.placa) LIKE ?)")
        params += [f"%{q}%"] * 3

    # Mecânico só enxerga as OS em que ele é o responsável (não as dos colegas).
    # Exceção: notif=1 é usado pelo polling de notificação — mostra todos os
    # orçamentos com cliente_aprovou independente de mecânico atribuído.
    notif = request.args.get("notif", "0") == "1"
    if session.get("perfil") == "mecanico" and not notif:
        where.append("o.mecanico_id = ?")
        params.append(session.get("user_id"))
    else:
        # Filtro por mecânico (admin/gerente/atendente): ?mecanico=<id> ou ?mecanico=sem
        mec = request.args.get("mecanico", "").strip()
        if mec == "sem":
            where.append("o.mecanico_id IS NULL")
        elif mec.isdigit():
            where.append("o.mecanico_id = ?")
            params.append(int(mec))

    clausula = "WHERE " + " AND ".join(where)

    # ?assinatura=1: devolve só um "resumo" da lista (hash). As telas consultam
    # isso a cada poucos segundos e só baixam a lista inteira quando muda.
    if request.args.get("assinatura") == "1":
        import hashlib
        linhas = query(
            f"SELECT o.id, o.numero, o.status, o.total, o.cliente_id, o.veiculo_id, "
            f"o.mecanico_id, o.previsao, o.retirada_avisada_em FROM ordens_servico o "
            f"LEFT JOIN clientes c ON c.id=o.cliente_id "
            f"LEFT JOIN veiculos v ON v.id=o.veiculo_id "
            f"{clausula} ORDER BY o.id DESC LIMIT 500", params)
        chaves = ("id", "numero", "status", "total", "cliente_id", "veiculo_id",
                  "mecanico_id", "previsao", "retirada_avisada_em")
        texto = "|".join(",".join(str(l.get(k)) for k in chaves) for l in linhas)
        return jsonify({"assinatura": hashlib.md5(texto.encode()).hexdigest(),
                        "n": len(linhas)})

    lista = query(
        f"SELECT o.*, c.nome AS cliente_nome, v.placa AS veiculo_placa, "
        f"v.modelo AS veiculo_modelo, u.nome AS mecanico_nome, "
        f"c.telefone AS cliente_telefone, c.whatsapp AS cliente_whatsapp, "
        f"c.email AS cliente_email FROM ordens_servico o "
        f"LEFT JOIN clientes c ON c.id=o.cliente_id "
        f"LEFT JOIN veiculos v ON v.id=o.veiculo_id "
        f"LEFT JOIN usuarios u ON u.id=o.mecanico_id "
        f"{clausula} ORDER BY o.id DESC LIMIT 200", params)
    # Mesma normalização do detalhe: telas que abrem a OS a partir da lista
    # (ex.: painel do mecânico) também precisam da data em AAAA-MM-DD.
    lista = [dict(o) for o in lista]
    for o in lista:
        o["previsao"] = _data_iso(o.get("previsao"))
        o["validade"] = _data_iso(o.get("validade"))
    return jsonify({"dados": lista})


@os_bp.route("/api/os/diagnostico-pendente", methods=["GET"])
@login_obrigatorio
def diagnostico_pendente():
    """OS com diagnóstico preenchido pelo mecânico aguardando atenção do admin."""
    lista = query(
        "SELECT o.id, o.numero, o.diagnostico, o.status, "
        "c.nome AS cliente_nome, u.nome AS mecanico_nome "
        "FROM ordens_servico o "
        "LEFT JOIN clientes c ON c.id=o.cliente_id "
        "LEFT JOIN usuarios u ON u.id=o.mecanico_id "
        "WHERE o.diagnostico_notificado=1 AND o.eh_orcamento=0 "
        "ORDER BY o.id DESC")
    return jsonify({"dados": lista})


@os_bp.route("/api/os/<int:oid>/diagnostico-lido", methods=["POST"])
@login_obrigatorio
def diagnostico_lido(oid):
    """Marca diagnóstico como lido."""
    query("UPDATE ordens_servico SET diagnostico_notificado=0 WHERE id=?",
          (oid,), commit=True)
    return jsonify({"ok": True})


@os_bp.route("/api/os/orc-finalizado-pendente", methods=["GET"])
@login_obrigatorio
def orc_finalizado_pendente():
    """
    OS com orçamento finalizado aguardando o mecânico fechar a OS.
    Não lista OS que o mecânico já concluiu (finalizada pelo mecânico,
    finalizada ou cancelada) e, para o mecânico, só as OS dele.
    """
    where = ["o.orc_finalizado_notif=1", "o.eh_orcamento=0",
             "o.status NOT IN ('finalizada_mecanico','finalizada','cancelada')"]
    params = []
    if session.get("perfil") == "mecanico":
        where.append("o.mecanico_id=?")
        params.append(session.get("user_id"))
    lista = query(
        "SELECT o.id, o.numero, o.status, "
        "c.nome AS cliente_nome, u.nome AS mecanico_nome "
        "FROM ordens_servico o "
        "LEFT JOIN clientes c ON c.id=o.cliente_id "
        "LEFT JOIN usuarios u ON u.id=o.mecanico_id "
        "WHERE " + " AND ".join(where) + " ORDER BY o.id DESC", tuple(params))
    return jsonify({"dados": lista})


@os_bp.route("/api/os/<int:oid>/orc-finalizado-lido", methods=["POST"])
@login_obrigatorio
def orc_finalizado_lido(oid):
    """Marca notificação de orçamento finalizado como lida."""
    query("UPDATE ordens_servico SET orc_finalizado_notif=0 WHERE id=?",
          (oid,), commit=True)
    return jsonify({"ok": True})


def _data_iso(v):
    """
    Devolve a data no formato YYYY-MM-DD, que é o único que o <input type="date">
    entende. No PostgreSQL a coluna pode vir como date/datetime, e o jsonify do
    Flask transforma isso em "Wed, 30 Sep 2026 00:00:00 GMT": o campo aparece
    vazio na tela e, ao salvar, a previsão era apagada.
    """
    if not v:
        return None
    from datetime import date, datetime
    if isinstance(v, (date, datetime)):
        return v.strftime("%Y-%m-%d")
    t = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%a, %d %b %Y %H:%M:%S GMT"):
        try:
            return datetime.strptime(t[:len(t) if "GMT" in t else 10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return t[:10]


@os_bp.route("/api/os/<int:oid>", methods=["GET"])
@login_obrigatorio
def detalhe(oid):
    if not _dono_os(oid):
        return jsonify({"erro": "Esta OS pertence a outro mecânico"}), 403
    o = query(
        "SELECT o.*, c.nome AS cliente_nome, v.placa AS veiculo_placa, "
        "v.modelo AS veiculo_modelo, u.nome AS mecanico_nome, "
        "c.telefone AS cliente_telefone, c.whatsapp AS cliente_whatsapp, "
        "c.email AS cliente_email "
        "FROM ordens_servico o "
        "LEFT JOIN clientes c ON c.id=o.cliente_id "
        "LEFT JOIN veiculos v ON v.id=o.veiculo_id "
        "LEFT JOIN usuarios u ON u.id=o.mecanico_id WHERE o.id=?",
        (oid,), fetchone=True)
    if not o:
        return jsonify({"erro": "OS não encontrada"}), 404
    o = dict(o)
    o["previsao"] = _data_iso(o.get("previsao"))
    o["validade"] = _data_iso(o.get("validade"))
    o["itens"] = query("SELECT * FROM os_itens WHERE os_id=?", (oid,))
    import json as _json
    try: o["os_referencia"] = _json.loads(o.get("os_referencia") or "[]")
    except Exception: o["os_referencia"] = []
    return jsonify(o)


def _km(v):
    """Converte a quilometragem recebida em inteiro >= 0 (ou None se vazia/inválida)."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(v) if v >= 0 else None
    # Texto: aceita "45.000" ou "45000 km" — fica só com os dígitos.
    digitos = "".join(ch for ch in str(v or "") if ch.isdigit())
    return int(digitos) if digitos else None


def _atualizar_km_veiculo(veiculo_id, km):
    """Leva o KM da OS para o cadastro do veículo, só se for maior que o atual."""
    if not veiculo_id or not km:
        return
    query("UPDATE veiculos SET quilometragem=? "
          "WHERE id=? AND (quilometragem IS NULL OR quilometragem < ?)",
          (km, veiculo_id, km), commit=True)


@os_bp.route("/api/os", methods=["POST"])
@login_obrigatorio
def criar():
    d = request.get_json(force=True)
    eh_orc = int(d.get("eh_orcamento", 0))
    # Se um mecânico cria a OS sem escolher responsável, assume ele mesmo —
    # assim a OS aparece na lista dele (que só mostra as próprias).
    mecanico_id = d.get("mecanico_id")
    if session.get("perfil") == "mecanico" and not mecanico_id:
        mecanico_id = session.get("user_id")
    import json as _json
    res = query(
        "INSERT INTO ordens_servico (numero, cliente_id, veiculo_id, mecanico_id, "
        "data, previsao, status, problema, diagnostico, diagnostico_tecnico, horas_trabalhadas, garantia, "
        "observacoes, validade, forma_pagamento, condicoes, obs_finais, eh_orcamento, "
        "desconto, total, criado_em, os_referencia, quilometragem) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (_proximo_numero(eh_orc), d.get("cliente_id"), d.get("veiculo_id"),
         mecanico_id, d.get("data") or now(), _data_iso(d.get("previsao")),
         d.get("status", "aberta"), d.get("problema"), d.get("diagnostico"), d.get("diagnostico_tecnico"),
         d.get("horas_trabalhadas", 0), d.get("garantia"), d.get("observacoes"),
         d.get("validade"), d.get("forma_pagamento"), d.get("condicoes"),
         d.get("obs_finais"), eh_orc, d.get("desconto", 0), 0, now(),
         _json.dumps(d.get("os_referencia") or []), _km(d.get("quilometragem"))),
        commit=True,
    )
    oid = res["_lastid"]
    _salvar_itens(oid, d.get("itens", []))
    _recalcular_total(oid)
    _atualizar_km_veiculo(d.get("veiculo_id"), _km(d.get("quilometragem")))
    registrar_log(session["user_id"], "criar_os", str(oid))
    if not eh_orc and mecanico_id:
        from api.push import evento_os
        evento_os("atribuida", oid, autor=session.get("user_id"), mecanico_id=mecanico_id)
    return jsonify({"ok": True, "id": oid}), 201


@os_bp.route("/api/os/<int:oid>", methods=["PUT"])
@login_obrigatorio
def editar(oid):
    if not _dono_os(oid):
        return jsonify({"erro": "Esta OS pertence a outro mecânico"}), 403
    d = request.get_json(force=True)
    if d.get("status") and d["status"] not in STATUS_VALIDOS:
        return jsonify({"erro": "Status inválido"}), 400
    # Campo que não veio na requisição mantém o valor atual (antes virava NULL).
    atual = query("SELECT * FROM ordens_servico WHERE id=?", (oid,), fetchone=True) or {}
    for k in ("cliente_id", "veiculo_id", "mecanico_id", "previsao", "problema",
              "diagnostico", "diagnostico_tecnico", "garantia", "observacoes",
              "validade", "forma_pagamento", "condicoes", "obs_finais",
              "desconto", "horas_trabalhadas", "quilometragem"):
        if k not in d:
            d[k] = atual.get(k)
    d["quilometragem"] = _km(d.get("quilometragem"))
    d["previsao"] = _data_iso(d.get("previsao"))
    d["validade"] = _data_iso(d.get("validade"))
    query(
        "UPDATE ordens_servico SET cliente_id=?, veiculo_id=?, mecanico_id=?, "
        "previsao=?, status=?, problema=?, diagnostico=?, diagnostico_tecnico=?, horas_trabalhadas=?, "
        "garantia=?, observacoes=?, validade=?, forma_pagamento=?, condicoes=?, "
        "obs_finais=?, desconto=?, quilometragem=? WHERE id=?",
        (d.get("cliente_id"), d.get("veiculo_id"), d.get("mecanico_id"),
         d.get("previsao"), d.get("status", "aberta"), d.get("problema"),
         d.get("diagnostico"), d.get("diagnostico_tecnico"), d.get("horas_trabalhadas", 0), d.get("garantia"),
         d.get("observacoes"), d.get("validade"), d.get("forma_pagamento"),
         d.get("condicoes"), d.get("obs_finais"), d.get("desconto", 0),
         d.get("quilometragem"), oid),
        commit=True,
    )
    _atualizar_km_veiculo(d.get("veiculo_id"), d.get("quilometragem"))
    if "itens" in d:
        query("DELETE FROM os_itens WHERE os_id=?", (oid,), commit=True)
        _salvar_itens(oid, d["itens"])
    if "os_referencia" in d:
        import json as _json
        query("UPDATE ordens_servico SET os_referencia=? WHERE id=?",
              (_json.dumps(d["os_referencia"]), oid), commit=True)
    _recalcular_total(oid)
    # OS concluída pelo mecânico (ou encerrada): o aviso de "orçamento
    # finalizado — feche a OS" já cumpriu seu papel.
    if d.get("status") in ("finalizada_mecanico", "finalizada", "cancelada"):
        query("UPDATE ordens_servico SET orc_finalizado_notif=0 WHERE id=?", (oid,), commit=True)
    # Itens da OS mudaram: leva as alterações para o orçamento gerado dela
    # (só orçamentos ainda não finalizados). Falha aqui não quebra a edição.
    if "itens" in d:
        try:
            eh_orc = query("SELECT eh_orcamento FROM ordens_servico WHERE id=?",
                           (oid,), fetchone=True)
            if eh_orc and eh_orc.get("eh_orcamento") != 1:
                _sincronizar_orcamentos_da_os(oid)
        except Exception:
            import traceback
            traceback.print_exc()
    # Se mecânico preencheu diagnóstico, notifica admin/gerente
    from api.push import evento_os
    if session.get("perfil") == "mecanico" and (d.get("diagnostico") or "").strip():
        query("UPDATE ordens_servico SET diagnostico_notificado=1 WHERE id=? AND (diagnostico_notificado IS NULL OR diagnostico_notificado=0)",
              (oid,), commit=True)
        if not atual.get("diagnostico_notificado"):
            evento_os("diagnostico", oid, autor=session.get("user_id"))
    # Notificações push: OS passou para outro mecânico / cliente aprovou o orçamento
    if atual.get("eh_orcamento") != 1 and d.get("mecanico_id") and             str(d.get("mecanico_id")) != str(atual.get("mecanico_id") or ""):
        evento_os("atribuida", oid, autor=session.get("user_id"), mecanico_id=d.get("mecanico_id"))
    if d.get("status") == "cliente_aprovou" and atual.get("status") != "cliente_aprovou":
        evento_os("orcamento_aprovado", oid, autor=session.get("user_id"))
    registrar_log(session["user_id"], "editar_os", str(oid))
    return jsonify({"ok": True})


def _comissao_do_cadastro(tipo, referencia_id):
    """Lê a % de comissão cadastrada no produto/serviço de origem (ou 0)."""
    if not referencia_id:
        return 0
    tabela = "servicos" if tipo == "servico" else "produtos"
    row = query(f"SELECT comissao_percentual FROM {tabela} WHERE id=?",
                (referencia_id,), fetchone=True)
    return (row.get("comissao_percentual") or 0) if row else 0


def _salvar_itens(oid, itens):
    """Grava a lista de itens (produtos/serviços) de uma OS/orçamento."""
    for it in itens:
        qtd = float(it.get("quantidade", 1) or 0)
        vu = float(it.get("valor_unitario", 0) or 0)
        desc = float(it.get("desconto", 0) or 0)
        subtotal = qtd * vu - desc
        # Congela a % de comissão do item no momento da venda: usa o que o front
        # enviar; se não vier, copia do cadastro (produto/serviço). Assim, mudar
        # a % do cadastro depois não altera comissões de OS já lançadas.
        comissao_pct = it.get("comissao_percentual")
        if comissao_pct is None:
            comissao_pct = _comissao_do_cadastro(it.get("tipo"), it.get("referencia_id"))
        query(
            "INSERT INTO os_itens (os_id, tipo, referencia_id, descricao, codigo, "
            "unidade, quantidade, valor_unitario, desconto, subtotal, comissao_percentual) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (oid, it.get("tipo"), it.get("referencia_id"), it.get("descricao"),
             it.get("codigo"), it.get("unidade"), qtd, vu, desc, subtotal,
             float(comissao_pct or 0)),
            commit=True,
        )


def _gerar_comissoes_os(o, oid):
    """
    Gera as comissões do mecânico responsável pela OS.
    Regras (definidas com o cliente):
      - Só gera se houver mecânico definido; sem mecânico, não gera nada.
      - Base de cálculo: valor cheio do item (quantidade × valor_unitário),
        ANTES do desconto.
      - Usa a % congelada em os_itens.comissao_percentual; itens com % 0 são
        ignorados.
      - Uma pessoa por OS (o mecanico_id).
    """
    mecanico_id = o.get("mecanico_id")
    if not mecanico_id:
        return  # sem mecânico -> sem comissão

    # Idempotência: limpa comissões anteriores desta OS antes de regravar.
    query("DELETE FROM comissoes WHERE origem='os' AND origem_id=?", (oid,), commit=True)

    # Liberada já (comissão na finalização) ou pendente até o pagamento da OS
    from api.comissoes import liberar_ao_gerar
    momento = now()
    liberada_em = liberar_ao_gerar(o, momento)

    itens = query("SELECT * FROM os_itens WHERE os_id=?", (oid,))
    for it in itens:
        pct = float(it.get("comissao_percentual") or 0)
        if pct <= 0:
            continue
        qtd = float(it.get("quantidade") or 0)
        vu = float(it.get("valor_unitario") or 0)
        base = qtd * vu  # valor cheio, antes do desconto
        valor = round(base * pct / 100, 2)
        if valor <= 0:
            continue
        query(
            "INSERT INTO comissoes (usuario_id, origem, origem_id, os_item_id, "
            "base_calculo, percentual, valor, criado_em, liberada_em) VALUES (?,?,?,?,?,?,?,?,?)",
            (mecanico_id, "os", oid, it["id"], round(base, 2), pct, valor, momento, liberada_em),
            commit=True,
        )


@os_bp.route("/api/os/<int:oid>/finalizar", methods=["POST"])
@login_obrigatorio
def finalizar(oid):
    """
    Finalização DEFINITIVA (estágio 2): só disponível para admin/gerente/atendente,
    e somente quando a OS estiver com status 'finalizada_mecanico'.
    Baixa estoque, gera comissões e (opcional) cria conta a receber.
    """
    perfil = session.get("perfil")
    if perfil == "mecanico":
        return jsonify({"erro": "Mecânico não pode fazer a finalização definitiva"}), 403
    if not _dono_os(oid):
        return jsonify({"erro": "Acesso negado a esta OS"}), 403
    o = query("SELECT * FROM ordens_servico WHERE id=?", (oid,), fetchone=True)
    if not o:
        return jsonify({"erro": "Registro não encontrado"}), 404
    if o.get("status") == "finalizada":
        return jsonify({"erro": "Este registro já foi finalizado", "ja_finalizada": True}), 400
    if o.get("status") != "finalizada_mecanico" and o.get("eh_orcamento") != 1:
        return jsonify({"erro": "A OS precisa estar com status 'Finalizada pelo mecânico' para finalizar definitivamente"}), 400

    # Baixa de estoque para itens do tipo produto
    itens = query("SELECT * FROM os_itens WHERE os_id=? AND tipo='produto'", (oid,))
    for it in itens:
        if it.get("referencia_id"):
            try:
                movimentar_estoque(it["referencia_id"], "saida", it["quantidade"],
                                   origem="os", documento=o["numero"])
            except ValueError:
                pass  # produto pode ter sido removido; ignora silenciosamente

    query("UPDATE ordens_servico SET status='finalizada', orc_finalizado_notif=0 WHERE id=?",
          (oid,), commit=True)

    # Gera as comissões do mecânico responsável (não gera para orçamento).
    if o.get("eh_orcamento") != 1:
        _gerar_comissoes_os(o, oid)

    # Gera conta a receber APENAS para orçamentos (eh_orcamento=1).
    # OS real nunca lança no financeiro/caixa, mesmo que o front peça.
    # (forma de pagamento fica em aberto: é o caixa que define ao dar baixa)
    d = request.get_json(silent=True) or {}

    # No modo sem_caixa não gera nenhum lançamento financeiro
    from api.configuracoes import obter_config as _cfg
    if (_cfg().get("modo_financeiro") or "completo") == "sem_caixa":
        registrar_log(session["user_id"], "finalizar_os", str(oid))
        return jsonify({"ok": True, "msg": "OS finalizada (modo sem caixa)",
                        "sem_caixa": True, "financeiro_id": None})

    fin_id = None
    if o.get("eh_orcamento") == 1 and d.get("gerar_financeiro"):
        rfin = query(
            "INSERT INTO financeiro (tipo, descricao, cliente_id, os_id, valor, "
            "vencimento, forma_pagamento, status, criado_em) "
            "VALUES ('receber',?,?,?,?,?,?, 'aberto', ?)",
            (f"Orçamento {o['numero']}", o["cliente_id"], oid, o["total"],
             d.get("vencimento", now()), d.get("forma_pagamento"), now()),
            commit=True,
        )
        fin_id = rfin["_lastid"]
        # Se a forma escolhida for boleto, tenta gerar o boleto automaticamente.
        # Falha aqui (ex.: provedor não configurado) NÃO quebra a finalização —
        # a conta a receber fica criada e o boleto pode ser gerado manualmente.
        forma = (d.get("forma_pagamento") or "").lower()
        if "boleto" in forma:
            try:
                from api.boletos import gerar_boleto_interno
                gerar_boleto_interno(fin_id)
            except Exception:
                pass
    # Gera registro de garantia se a OS tiver prazo de garantia informado
    garantia_texto = (o.get("garantia") or "").strip()
    if garantia_texto and o.get("cliente_id"):
        import re as _re
        from datetime import date as _date, timedelta as _td
        # Tenta extrair número de dias/meses do texto (ex: "3 meses", "90 dias", "6 meses")
        dias_gar = None
        m = _re.search(r"(\d+)\s*(mes|mês|meses)", garantia_texto, _re.IGNORECASE)
        if m:
            dias_gar = int(m.group(1)) * 30
        else:
            m = _re.search(r"(\d+)\s*(dia|dias)", garantia_texto, _re.IGNORECASE)
            if m:
                dias_gar = int(m.group(1))
            else:
                m = _re.search(r"(\d+)\s*(ano|anos)", garantia_texto, _re.IGNORECASE)
                if m:
                    dias_gar = int(m.group(1)) * 365
        if dias_gar:
            hoje = _date.today()
            data_fim = (hoje + _td(days=dias_gar)).isoformat()
            # Evita duplicata para a mesma OS
            existe = query("SELECT id FROM garantias WHERE os_id=?", (oid,), fetchone=True)
            if not existe:
                query(
                    "INSERT INTO garantias (os_id, cliente_id, veiculo_id, descricao, "
                    "data_inicio, data_fim, dias_garantia, status, criado_em) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (oid, o["cliente_id"], o.get("veiculo_id"), garantia_texto,
                     hoje.isoformat(), data_fim, dias_gar, "vigente", now()),
                    commit=True)

    # Se for orçamento, notifica as OS vinculadas para o mecânico finalizar
    if o.get("eh_orcamento") == 1:
        import json as _json
        try:
            refs = _json.loads(o.get("os_referencia") or "[]")
            for ref in refs:
                ref_id = ref.get("id") if isinstance(ref, dict) else ref
                if ref_id:
                    query("UPDATE ordens_servico SET orc_finalizado_notif=1 WHERE id=? AND eh_orcamento=0",
                          (ref_id,), commit=True)
                    from api.push import evento_os
                    evento_os("orcamento_finalizado", int(ref_id), autor=session.get("user_id"))
        except Exception:
            pass

    registrar_log(session["user_id"], "finalizar_os", str(oid))
    return jsonify({"ok": True, "financeiro_id": fin_id})


@os_bp.route("/api/os/<int:oid>/para-orcamento", methods=["POST"])
@login_obrigatorio
def para_orcamento(oid):
    """
    Gera um Orçamento a partir de uma OS para enviar ao cliente aprovar.

    IMPORTANTE: a OS de origem NÃO é convertida nem some da lista de OS. O
    orçamento é uma CÓPIA (registro novo com eh_orcamento=1); a OS continua
    ativa com status 'aguardando_aprovacao', porque o serviço ainda não
    terminou — o orçamento serve apenas para o cliente aprovar.
    """
    perfil = session.get("perfil")
    if perfil == "mecanico":
        return jsonify({"erro": "Mecânico não pode gerar orçamento"}), 403
    o = query("SELECT * FROM ordens_servico WHERE id=?", (oid,), fetchone=True)
    if not o:
        return jsonify({"erro": "OS não encontrada"}), 404
    if o.get("eh_orcamento") == 1:
        return jsonify({"erro": "Este registro já é um orçamento", "ja_orcamento": True}), 400

    import json as _json
    # 1) Cria o registro do orçamento (cópia da OS), com número próprio.
    novo_numero = _proximo_numero(eh_orcamento=1)
    r = query(
        "INSERT INTO ordens_servico (numero, cliente_id, veiculo_id, mecanico_id, "
        "data, previsao, status, problema, diagnostico, horas_trabalhadas, garantia, "
        "observacoes, validade, forma_pagamento, condicoes, obs_finais, eh_orcamento, "
        "desconto, total, criado_em, os_referencia) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (novo_numero, o.get("cliente_id"), o.get("veiculo_id"), o.get("mecanico_id"),
         now(), o.get("previsao"), "aberta", o.get("problema"), o.get("diagnostico"),
         o.get("horas_trabalhadas", 0), o.get("garantia"), o.get("observacoes"),
         o.get("validade"), o.get("forma_pagamento"), o.get("condicoes"),
         o.get("obs_finais"), 1, o.get("desconto", 0), 0, now(),
         _json.dumps([{"id": oid, "numero": o.get("numero"),
                       "cliente": (query("SELECT nome FROM clientes WHERE id=?",
                                         (o.get("cliente_id"),), fetchone=True) or {}).get("nome") or ""}])),
        commit=True,
    )
    orc_id = r["_lastid"]

    # A partir daqui, se algo falhar, apagamos o orçamento recém-criado para
    # não deixar um orçamento "vazio" órfão, e devolvemos a mensagem real do
    # erro (em vez de estourar um 500 genérico no front).
    try:
        # 2) Copia os itens da OS para o orçamento, preenchendo código e valor de
        #    venda a partir do cadastro (na OS as peças ficam com valor_unitario=0
        #    e codigo=null). A peça pode ter sido digitada pelo mecânico sem vínculo
        #    (referencia_id nulo); nesse caso localizamos o produto pelo nome.
        _copiar_itens_os(oid, orc_id)
        _recalcular_total(orc_id)

        # 3) A OS de origem permanece na lista, agora aguardando aprovação do cliente.
        query("UPDATE ordens_servico SET status='aguardando_aprovacao' WHERE id=?",
              (oid,), commit=True)
    except Exception as e:
        # Desfaz o orçamento parcial para não sobrar registro vazio.
        try:
            query("DELETE FROM os_itens WHERE os_id=?", (orc_id,), commit=True)
            query("DELETE FROM ordens_servico WHERE id=?", (orc_id,), commit=True)
        except Exception:
            pass
        import traceback
        traceback.print_exc()
        return jsonify({"erro": f"Falha ao gerar orçamento: {e}"}), 500

    registrar_log(session["user_id"], "os_para_orcamento",
                  f"os={oid} orc={orc_id}")
    return jsonify({
        "ok": True,
        "orcamento_id": orc_id,
        "os_id": oid,
        "orcamento_numero": novo_numero,
        "os_numero": o.get("numero"),
    })


@os_bp.route("/api/os/<int:oid>/avisar-retirada", methods=["POST"])
@login_obrigatorio
def avisar_retirada(oid):
    """Registra que a gerência avisou o cliente que o veículo está pronto."""
    if session.get("perfil") == "mecanico":
        return jsonify({"erro": "Apenas a gerência pode avisar o cliente"}), 403
    o = query("SELECT id, status FROM ordens_servico WHERE id=? AND eh_orcamento=0",
              (oid,), fetchone=True)
    if not o:
        return jsonify({"erro": "OS não encontrada"}), 404
    if o.get("status") not in ("finalizada_mecanico", "finalizada"):
        return jsonify({"erro": "A OS ainda não foi finalizada pelo mecânico"}), 400
    quando = now()
    query("UPDATE ordens_servico SET retirada_avisada_em=? WHERE id=?",
          (quando, oid), commit=True)
    registrar_log(session["user_id"], "avisar_retirada", str(oid))
    return jsonify({"ok": True, "retirada_avisada_em": quando})


@os_bp.route("/api/os/<int:oid>/converter", methods=["POST"])
@login_obrigatorio
def converter_orcamento(oid):
    """Converte um orçamento em Ordem de Serviço (um clique)."""
    query("UPDATE ordens_servico SET eh_orcamento=0, status='aberta' WHERE id=?",
          (oid,), commit=True)
    registrar_log(session["user_id"], "converter_orcamento", str(oid))
    return jsonify({"ok": True})


@os_bp.route("/api/os/<int:oid>", methods=["DELETE"])
@login_obrigatorio
def excluir(oid):
    if not _dono_os(oid):
        return jsonify({"erro": "Esta OS pertence a outro mecânico"}), 403
    # Registros de auditoria ligados à OS impedem a exclusão. Confere ANTES de
    # apagar qualquer coisa, para não deixar a OS pela metade (ex.: sem itens).
    if query("SELECT id FROM notas_fiscais WHERE os_id=? LIMIT 1", (oid,), fetchone=True):
        return jsonify({"erro": "Esta OS tem nota fiscal emitida e não pode ser excluída"}), 400
    if query("SELECT id FROM nps_pesquisas WHERE os_id=? LIMIT 1", (oid,), fetchone=True):
        return jsonify({"erro": "Esta OS tem pesquisa de satisfação (NPS) e não pode ser excluída"}), 400
    # Registros que dependem da OS (chave estrangeira) saem junto com ela
    for tabela in ("os_itens", "os_checklist", "os_fotos", "os_assinaturas", "garantias"):
        query(f"DELETE FROM {tabela} WHERE os_id=?", (oid,), commit=True)
    # Lembrete de revisão continua valendo para o veículo: só perde o vínculo
    query("UPDATE lembretes_revisao SET os_id=NULL WHERE os_id=?", (oid,), commit=True)
    query("DELETE FROM ordens_servico WHERE id=?", (oid,), commit=True)
    registrar_log(session["user_id"], "excluir_os", str(oid))
    return jsonify({"ok": True})


# =========================================================================
# CHECKLIST DE INSPEÇÃO VEICULAR
# =========================================================================

# Itens padrão do checklist organizados por grupo
CHECKLIST_PADRAO = [
    # Lataria exterior
    {"grupo": "Lataria", "item": "Para-choque dianteiro"},
    {"grupo": "Lataria", "item": "Para-choque traseiro"},
    {"grupo": "Lataria", "item": "Capô"},
    {"grupo": "Lataria", "item": "Porta dianteira esquerda"},
    {"grupo": "Lataria", "item": "Porta dianteira direita"},
    {"grupo": "Lataria", "item": "Porta traseira esquerda"},
    {"grupo": "Lataria", "item": "Porta traseira direita"},
    {"grupo": "Lataria", "item": "Para-lama dianteiro esquerdo"},
    {"grupo": "Lataria", "item": "Para-lama dianteiro direito"},
    {"grupo": "Lataria", "item": "Lateral esquerda"},
    {"grupo": "Lataria", "item": "Lateral direita"},
    {"grupo": "Lataria", "item": "Tampa do porta-malas"},
    {"grupo": "Lataria", "item": "Teto"},
    # Vidros e retrovisores
    {"grupo": "Vidros", "item": "Para-brisa dianteiro"},
    {"grupo": "Vidros", "item": "Para-brisa traseiro"},
    {"grupo": "Vidros", "item": "Vidro porta dianteira esquerda"},
    {"grupo": "Vidros", "item": "Vidro porta dianteira direita"},
    {"grupo": "Vidros", "item": "Retrovisor esquerdo"},
    {"grupo": "Vidros", "item": "Retrovisor direito"},
    {"grupo": "Vidros", "item": "Retrovisor interno"},
    # Pneus e rodas
    {"grupo": "Pneus e Rodas", "item": "Pneu dianteiro esquerdo"},
    {"grupo": "Pneus e Rodas", "item": "Pneu dianteiro direito"},
    {"grupo": "Pneus e Rodas", "item": "Pneu traseiro esquerdo"},
    {"grupo": "Pneus e Rodas", "item": "Pneu traseiro direito"},
    {"grupo": "Pneus e Rodas", "item": "Estepe"},
    {"grupo": "Pneus e Rodas", "item": "Calota/Aro dianteiro esquerdo"},
    {"grupo": "Pneus e Rodas", "item": "Calota/Aro dianteiro direito"},
    {"grupo": "Pneus e Rodas", "item": "Calota/Aro traseiro esquerdo"},
    {"grupo": "Pneus e Rodas", "item": "Calota/Aro traseiro direito"},
    # Elétrica
    {"grupo": "Elétrica", "item": "Farol dianteiro esquerdo"},
    {"grupo": "Elétrica", "item": "Farol dianteiro direito"},
    {"grupo": "Elétrica", "item": "Lanterna traseira esquerda"},
    {"grupo": "Elétrica", "item": "Lanterna traseira direita"},
    {"grupo": "Elétrica", "item": "Seta dianteira esquerda"},
    {"grupo": "Elétrica", "item": "Seta dianteira direita"},
    {"grupo": "Elétrica", "item": "Luz de ré"},
    {"grupo": "Elétrica", "item": "Buzina"},
    {"grupo": "Elétrica", "item": "Limpador de para-brisa"},
    # Interior
    {"grupo": "Interior", "item": "Bancos dianteiros"},
    {"grupo": "Interior", "item": "Bancos traseiros"},
    {"grupo": "Interior", "item": "Painel/Dashboard"},
    {"grupo": "Interior", "item": "Volante"},
    {"grupo": "Interior", "item": "Tapetes"},
    {"grupo": "Interior", "item": "Rádio/Central multimídia"},
    {"grupo": "Interior", "item": "Ar-condicionado"},
    # Documentos
    {"grupo": "Documentos", "item": "CRLV (documento do veículo)"},
    {"grupo": "Documentos", "item": "Manual do proprietário"},
    {"grupo": "Documentos", "item": "Chave reserva"},
    {"grupo": "Documentos", "item": "Macaco e chave de roda"},
]


@os_bp.route("/api/os/<int:oid>/checklist", methods=["GET"])
@login_obrigatorio
def get_checklist(oid):
    """Retorna o checklist da OS. Se não existir, retorna o padrão."""
    itens = query("SELECT * FROM os_checklist WHERE os_id=? ORDER BY id", (oid,))
    if itens:
        return jsonify({"os_id": oid, "itens": itens, "existe": True})
    # Retorna o padrão sem gravar (só grava quando o usuário salvar)
    return jsonify({
        "os_id": oid,
        "itens": [{"id": None, "os_id": oid, "item": i["item"],
                   "grupo": i["grupo"], "status": "nao_verificado", "obs": ""}
                  for i in CHECKLIST_PADRAO],
        "existe": False,
    })


@os_bp.route("/api/os/<int:oid>/checklist", methods=["POST"])
@login_obrigatorio
def salvar_checklist(oid):
    """Salva (cria ou substitui) o checklist da OS."""
    o = query("SELECT id FROM ordens_servico WHERE id=?", (oid,), fetchone=True)
    if not o:
        return jsonify({"erro": "OS não encontrada"}), 404
    d = request.get_json(force=True)
    itens = d.get("itens", [])
    if not itens:
        return jsonify({"erro": "Nenhum item enviado"}), 400
    # Remove itens anteriores e regrava
    query("DELETE FROM os_checklist WHERE os_id=?", (oid,), commit=True)
    for it in itens:
        query(
            "INSERT INTO os_checklist (os_id, item, grupo, status, obs, criado_em) "
            "VALUES (?,?,?,?,?,?)",
            (oid, it.get("item"), it.get("grupo"), it.get("status", "nao_verificado"),
             it.get("obs", ""), now()),
            commit=True,
        )
    avariados = sum(1 for i in itens if i.get("status") == "avariado")
    registrar_log(session["user_id"], "salvar_checklist",
                  f"os={oid} itens={len(itens)} avariados={avariados}")
    return jsonify({"ok": True, "itens": len(itens), "avariados": avariados})


@os_bp.route("/api/os/<int:oid>/retorno", methods=["POST"])
@login_obrigatorio
def criar_os_retorno(oid):
    """
    Cria uma OS de retorno vinculada à OS original (garantia).
    Copia cliente, veículo e mecânico da OS original.
    Marca a garantia como acionada se informada.
    """
    os_orig = query("SELECT * FROM ordens_servico WHERE id=?", (oid,), fetchone=True)
    if not os_orig:
        return jsonify({"erro": "OS de origem não encontrada"}), 404

    d = request.get_json(force=True)
    garantia_id = d.get("garantia_id")
    problema = d.get("problema") or f"Retorno de garantia — OS {os_orig.get('numero')}"

    novo_numero = _proximo_numero(eh_orcamento=0)
    res = query(
        "INSERT INTO ordens_servico (numero, cliente_id, veiculo_id, mecanico_id, "
        "data, status, problema, eh_orcamento, os_origem_id, garantia_id, criado_em) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (novo_numero, os_orig["cliente_id"], os_orig.get("veiculo_id"),
         os_orig.get("mecanico_id"), now()[:10], "aberta", problema,
         0, oid, garantia_id, now()),
        commit=True)

    nova_id = res["_lastid"]

    # Marca garantia como acionada
    if garantia_id:
        query("UPDATE garantias SET status='acionada', obs=? WHERE id=?",
              (f"OS de retorno #{novo_numero} aberta", garantia_id), commit=True)

    registrar_log(session["user_id"], "os_retorno",
                  f"os_origem={oid} nova_os={nova_id} garantia={garantia_id}")
    return jsonify({
        "ok": True,
        "os_id": nova_id,
        "os_numero": novo_numero,
        "os_origem": os_orig.get("numero"),
    }), 201


# =========================================================================
# FOTOS DO VEÍCULO NA ENTRADA
# =========================================================================

@os_bp.route("/api/os/<int:oid>/fotos", methods=["GET"])
@login_obrigatorio
def listar_fotos(oid):
    fotos = query("SELECT id, descricao, criado_em FROM os_fotos WHERE os_id=? ORDER BY id",
                  (oid,))
    return jsonify({"fotos": fotos, "total": len(fotos)})


@os_bp.route("/api/os/<int:oid>/fotos/<int:fid>/dados", methods=["GET"])
@login_obrigatorio
def obter_foto(oid, fid):
    """Retorna o base64 de uma foto específica."""
    foto = query("SELECT dados FROM os_fotos WHERE id=? AND os_id=?",
                 (fid, oid), fetchone=True)
    if not foto:
        return jsonify({"erro": "Foto não encontrada"}), 404
    return jsonify({"dados": foto["dados"]})


@os_bp.route("/api/os/<int:oid>/fotos", methods=["POST"])
@login_obrigatorio
def salvar_foto(oid):
    """Salva uma foto em base64. Limita a 10 fotos por OS e ~2MB por foto."""
    o = query("SELECT id FROM ordens_servico WHERE id=?", (oid,), fetchone=True)
    if not o:
        return jsonify({"erro": "OS não encontrada"}), 404

    total = query("SELECT COUNT(*) AS n FROM os_fotos WHERE os_id=?",
                  (oid,), fetchone=True)["n"]
    if total >= 10:
        return jsonify({"erro": "Limite de 10 fotos por OS atingido"}), 400

    d = request.get_json(force=True)
    dados = d.get("dados", "")
    if not dados or not dados.startswith("data:image"):
        return jsonify({"erro": "Imagem inválida"}), 400

    # Limita tamanho (~2MB em base64 = ~1.5MB real)
    if len(dados) > 2_800_000:
        return jsonify({"erro": "Imagem muito grande. Máximo 2MB."}), 400

    res = query(
        "INSERT INTO os_fotos (os_id, dados, descricao, criado_em) VALUES (?,?,?,?)",
        (oid, dados, d.get("descricao", ""), now()), commit=True)
    registrar_log(session["user_id"], "foto_os", f"os={oid}")
    return jsonify({"ok": True, "id": res["_lastid"]}), 201


@os_bp.route("/api/os/<int:oid>/fotos/<int:fid>", methods=["DELETE"])
@login_obrigatorio
def excluir_foto(oid, fid):
    query("DELETE FROM os_fotos WHERE id=? AND os_id=?", (fid, oid), commit=True)
    return jsonify({"ok": True})
