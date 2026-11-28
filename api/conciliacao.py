"""
conciliacao.py — Conciliação bancária (extrato OFX × financeiro).

Fluxo:
  1. Importa o extrato OFX exportado pelo banco (texto). Transações repetidas
     (mesmo FITID na mesma conta) são ignoradas, então reimportar é seguro.
  2. Para cada transação o sistema sugere o lançamento JÁ BAIXADO no financeiro
     com o mesmo valor (crédito = conta a receber, débito = conta a pagar;
     cartão compara pelo valor líquido) e data de pagamento a até 3 dias.
  3. O usuário confirma a sugestão, escolhe outro lançamento, cria um
     lançamento a partir da transação (ex.: tarifa) ou ignora (ex.: transferência
     entre contas). Tudo pode ser desfeito.
"""

import hashlib
import re
from datetime import date, timedelta

from flask import Blueprint, request, jsonify, session

from database.database import query, now, registrar_log
from api.usuarios import login_obrigatorio, perfil_permitido

conciliacao_bp = Blueprint("conciliacao", __name__)
PERFIS = ("administrador", "gerente", "financeiro")
JANELA_AUTO = 3      # dias de diferença aceitos na sugestão automática
JANELA_MANUAL = 15   # dias considerados na escolha manual
LIMITE_ARQUIVO = 5_000_000  # ~5 MB de texto


# =========================================================================
# Leitura do OFX (v1 SGML e v2 XML)
# =========================================================================

def _tag(bloco, nome):
    """Valor de <NOME>valor (SGML sem fechamento) ou <NOME>valor</NOME> (XML)."""
    m = re.search(rf"<{nome}>\s*([^<\r\n]*)", bloco, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def _data_ofx(v):
    """20261127120000[-3:BRT] -> 2026-11-27."""
    v = re.sub(r"\D", "", v or "")[:8]
    if len(v) != 8:
        return None
    try:
        return date(int(v[:4]), int(v[4:6]), int(v[6:8])).isoformat()
    except ValueError:
        return None


def _valor_ofx(v):
    """Aceita -1234.56, 1234,56 e 1.234,56."""
    v = (v or "").strip().replace(" ", "")
    if "," in v and "." in v:
        v = v.replace(".", "").replace(",", ".")
    else:
        v = v.replace(",", ".")
    return round(float(v), 2)


def ler_ofx(texto):
    """Extrai conta, período, saldo e transações de um OFX. ValueError se inválido."""
    if "<OFX>" not in texto.upper():
        raise ValueError("Arquivo não parece ser um OFX (exporte o extrato do banco no formato OFX/Money)")
    transacoes = []
    for bloco in re.findall(r"<STMTTRN>(.*?)(?=</STMTTRN>|<STMTTRN>|</BANKTRANLIST>)",
                            texto, re.IGNORECASE | re.DOTALL):
        data = _data_ofx(_tag(bloco, "DTPOSTED"))
        try:
            valor = _valor_ofx(_tag(bloco, "TRNAMT"))
        except ValueError:
            continue
        if not data or not valor:
            continue
        descricao = " ".join(x for x in (_tag(bloco, "NAME"), _tag(bloco, "MEMO")) if x) or _tag(bloco, "TRNTYPE")
        fitid = _tag(bloco, "FITID") or hashlib.md5(f"{data}|{valor}|{descricao}".encode()).hexdigest()
        transacoes.append({"fitid": fitid, "data": data, "valor": valor,
                           "descricao": descricao[:250], "documento": _tag(bloco, "CHECKNUM")})
    if not transacoes:
        raise ValueError("Nenhuma transação encontrada no arquivo")
    m = re.search(r"<LEDGERBAL>(.*?)(?:</LEDGERBAL>|<AVAILBAL>|$)", texto, re.IGNORECASE | re.DOTALL)
    saldo = _tag(m.group(1), "BALAMT") if m else ""
    try:
        saldo = _valor_ofx(saldo) if saldo else None
    except ValueError:
        saldo = None
    datas = sorted(t["data"] for t in transacoes)
    return {
        "banco": _tag(texto, "BANKID") or _tag(texto, "ORG"),
        "conta": _tag(texto, "ACCTID"),
        "inicio": _data_ofx(_tag(texto, "DTSTART")) or datas[0],
        "fim": _data_ofx(_tag(texto, "DTEND")) or datas[-1],
        "saldo_final": saldo,
        "transacoes": transacoes,
    }


# =========================================================================
# Sugestões (lançamentos baixados com o mesmo valor e data próxima)
# =========================================================================

def _candidatos(t, janela, valor_exato=True):
    """Lançamentos baixados e ainda não conciliados que podem ser esta transação."""
    tipo = "receber" if t["valor"] > 0 else "pagar"
    d = date.fromisoformat(t["data"])
    ini, fim = (d - timedelta(days=janela)).isoformat(), (d + timedelta(days=janela)).isoformat()
    lista = query(
        "SELECT f.id, f.tipo, f.descricao, f.valor, f.valor_pago, f.pago_em, f.forma_pagamento, "
        "f.cartao_valor_liquido, c.nome AS cliente_nome, fo.nome AS fornecedor_nome "
        "FROM financeiro f "
        "LEFT JOIN clientes c ON c.id=f.cliente_id "
        "LEFT JOIN fornecedores fo ON fo.id=f.fornecedor_id "
        "WHERE f.tipo=? AND f.status IN ('pago','parcial') AND f.pago_em IS NOT NULL "
        "AND substr(f.pago_em,1,10) BETWEEN ? AND ? "
        "AND f.id NOT IN (SELECT financeiro_id FROM conciliacao_transacoes "
        "                 WHERE financeiro_id IS NOT NULL AND id<>?)",
        (tipo, ini, fim, t["id"]))
    alvo = abs(t["valor"])
    saida = []
    for f in lista:
        # Cartão cai no banco pelo valor líquido (descontada a taxa da maquininha)
        valores = {round(float(f["valor_pago"] or 0), 2)}
        if f.get("cartao_valor_liquido"):
            valores.add(round(float(f["cartao_valor_liquido"]), 2))
        bate = any(abs(v - alvo) <= 0.01 for v in valores)
        if valor_exato and not bate:
            continue
        f["valor_bate"] = bate
        f["dias"] = abs((date.fromisoformat(str(f["pago_em"])[:10]) - d).days)
        f["nome"] = f["cliente_nome"] if f["tipo"] == "receber" else f["fornecedor_nome"]
        saida.append(f)
    saida.sort(key=lambda f: (not f["valor_bate"], f["dias"], f["id"]))
    return saida


def _sugestao(t, ja_usados=()):
    """Melhor candidato só quando não há empate (mesmo valor e mesma distância)."""
    cands = [c for c in _candidatos(t, JANELA_AUTO) if c["id"] not in ja_usados]
    if not cands:
        return None
    if len(cands) > 1 and cands[1]["dias"] == cands[0]["dias"]:
        return None  # ambíguo: deixa o usuário escolher
    return cands[0]


def _transacao(tid):
    return query("SELECT * FROM conciliacao_transacoes WHERE id=?", (tid,), fetchone=True)


# =========================================================================
# Rotas
# =========================================================================

@conciliacao_bp.route("/api/financeiro/conciliacao/importar", methods=["POST"])
@login_obrigatorio
@perfil_permitido(*PERFIS)
def importar():
    d = request.get_json(force=True) or {}
    texto = d.get("conteudo") or ""
    if not texto.strip():
        return jsonify({"erro": "Selecione o arquivo OFX do extrato"}), 400
    if len(texto) > LIMITE_ARQUIVO:
        return jsonify({"erro": "Arquivo muito grande (máx. ~5 MB)"}), 400
    try:
        ext = ler_ofx(texto)
    except ValueError as e:
        return jsonify({"erro": str(e)}), 400

    conta = ext["conta"] or "sem-conta"
    novos = repetidos = 0
    res = query("INSERT INTO conciliacao_extratos (banco, conta, arquivo, inicio, fim, saldo_final, "
                "usuario_id, criado_em) VALUES (?,?,?,?,?,?,?,?)",
                (ext["banco"], conta, (d.get("arquivo") or "")[:200], ext["inicio"], ext["fim"],
                 ext["saldo_final"], session.get("user_id"), now()), commit=True)
    eid = res["_lastid"]
    for t in ext["transacoes"]:
        if query("SELECT id FROM conciliacao_transacoes WHERE conta=? AND fitid=?",
                 (conta, t["fitid"]), fetchone=True):
            repetidos += 1
            continue
        query("INSERT INTO conciliacao_transacoes (extrato_id, conta, fitid, data, valor, descricao, "
              "documento, status, criado_em) VALUES (?,?,?,?,?,?,?, 'pendente', ?)",
              (eid, conta, t["fitid"], t["data"], t["valor"], t["descricao"], t["documento"], now()),
              commit=True)
        novos += 1
    if not novos:
        query("DELETE FROM conciliacao_extratos WHERE id=?", (eid,), commit=True)
        return jsonify({"ok": True, "extrato_id": None, "novos": 0, "repetidos": repetidos,
                        "msg": "Todas as transações deste arquivo já tinham sido importadas"})
    registrar_log(session["user_id"], "conciliacao_importar", f"extrato {eid}: {novos} novas, {repetidos} repetidas")
    return jsonify({"ok": True, "extrato_id": eid, "novos": novos, "repetidos": repetidos})


@conciliacao_bp.route("/api/financeiro/conciliacao/extratos", methods=["GET"])
@login_obrigatorio
@perfil_permitido(*PERFIS)
def extratos():
    lista = query(
        "SELECT e.*, u.nome AS usuario_nome, "
        "(SELECT COUNT(*) FROM conciliacao_transacoes t WHERE t.extrato_id=e.id) AS total, "
        "(SELECT COUNT(*) FROM conciliacao_transacoes t WHERE t.extrato_id=e.id AND t.status='pendente') AS pendentes "
        "FROM conciliacao_extratos e LEFT JOIN usuarios u ON u.id=e.usuario_id "
        "ORDER BY e.id DESC LIMIT 100")
    return jsonify({"dados": lista})


@conciliacao_bp.route("/api/financeiro/conciliacao/extratos/<int:eid>", methods=["GET"])
@login_obrigatorio
@perfil_permitido(*PERFIS)
def extrato(eid):
    e = query("SELECT * FROM conciliacao_extratos WHERE id=?", (eid,), fetchone=True)
    if not e:
        return jsonify({"erro": "Extrato não encontrado"}), 404
    trans = query(
        "SELECT t.*, f.descricao AS fin_descricao, f.tipo AS fin_tipo, f.valor_pago AS fin_valor, "
        "f.pago_em AS fin_pago_em, u.nome AS conciliado_por_nome FROM conciliacao_transacoes t "
        "LEFT JOIN financeiro f ON f.id=t.financeiro_id "
        "LEFT JOIN usuarios u ON u.id=t.conciliado_por "
        "WHERE t.extrato_id=? ORDER BY t.data, t.id", (eid,))
    usados = set()
    for t in trans:
        t["sugestao"] = None
        if t["status"] == "pendente":
            s = _sugestao(t, usados)
            if s:
                usados.add(s["id"])
                t["sugestao"] = {k: s[k] for k in ("id", "descricao", "valor_pago", "pago_em", "nome", "dias")}
    resumo = {
        "total": len(trans),
        "conciliadas": sum(1 for t in trans if t["status"] == "conciliada"),
        "ignoradas": sum(1 for t in trans if t["status"] == "ignorada"),
        "pendentes": sum(1 for t in trans if t["status"] == "pendente"),
        "com_sugestao": sum(1 for t in trans if t["sugestao"]),
        "entradas": round(sum(t["valor"] for t in trans if t["valor"] > 0), 2),
        "saidas": round(-sum(t["valor"] for t in trans if t["valor"] < 0), 2),
    }
    return jsonify({"extrato": e, "transacoes": trans, "resumo": resumo})


@conciliacao_bp.route("/api/financeiro/conciliacao/extratos/<int:eid>/auto", methods=["POST"])
@login_obrigatorio
@perfil_permitido(*PERFIS)
def conciliar_automatico(eid):
    """Aplica todas as sugestões sem ambiguidade deste extrato."""
    usados, feitas = set(), 0
    for t in query("SELECT * FROM conciliacao_transacoes WHERE extrato_id=? AND status='pendente' "
                   "ORDER BY data, id", (eid,)):
        s = _sugestao(t, usados)
        if not s:
            continue
        usados.add(s["id"])
        r = query("UPDATE conciliacao_transacoes SET status='conciliada', financeiro_id=?, "
                  "conciliado_por=?, conciliado_em=? WHERE id=? AND status='pendente'",
                  (s["id"], session.get("user_id"), now(), t["id"]), commit=True)
        feitas += r.get("rowcount") or 0
    registrar_log(session["user_id"], "conciliacao_auto", f"extrato {eid}: {feitas}")
    return jsonify({"ok": True, "conciliadas": feitas})


@conciliacao_bp.route("/api/financeiro/conciliacao/transacoes/<int:tid>/candidatos", methods=["GET"])
@login_obrigatorio
@perfil_permitido(*PERFIS)
def candidatos(tid):
    """Lançamentos para escolha manual: mesmo tipo, até 15 dias; valor diferente vem depois."""
    t = _transacao(tid)
    if not t:
        return jsonify({"erro": "Transação não encontrada"}), 404
    return jsonify({"dados": _candidatos(t, JANELA_MANUAL, valor_exato=False)[:30]})


@conciliacao_bp.route("/api/financeiro/conciliacao/transacoes/<int:tid>/conciliar", methods=["POST"])
@login_obrigatorio
@perfil_permitido(*PERFIS)
def conciliar(tid):
    t = _transacao(tid)
    if not t:
        return jsonify({"erro": "Transação não encontrada"}), 404
    if t["status"] != "pendente":
        return jsonify({"erro": "Esta transação já foi tratada (desfaça antes de mudar)"}), 400
    fid = (request.get_json(force=True) or {}).get("financeiro_id")
    f = query("SELECT id, tipo, status FROM financeiro WHERE id=?", (fid,), fetchone=True)
    if not f:
        return jsonify({"erro": "Lançamento não encontrado"}), 404
    if f["tipo"] != ("receber" if t["valor"] > 0 else "pagar"):
        return jsonify({"erro": "Crédito no banco concilia com conta a receber; débito, com conta a pagar"}), 400
    if query("SELECT id FROM conciliacao_transacoes WHERE financeiro_id=?", (fid,), fetchone=True):
        return jsonify({"erro": "Este lançamento já está conciliado com outra transação"}), 400
    query("UPDATE conciliacao_transacoes SET status='conciliada', financeiro_id=?, conciliado_por=?, "
          "conciliado_em=? WHERE id=?", (fid, session.get("user_id"), now(), tid), commit=True)
    registrar_log(session["user_id"], "conciliacao_manual", f"transacao {tid} -> financeiro {fid}")
    return jsonify({"ok": True})


@conciliacao_bp.route("/api/financeiro/conciliacao/transacoes/<int:tid>/criar", methods=["POST"])
@login_obrigatorio
@perfil_permitido(*PERFIS)
def criar_lancamento(tid):
    """Cria no financeiro um lançamento já baixado a partir da transação (ex.: tarifa, rendimento)."""
    t = _transacao(tid)
    if not t:
        return jsonify({"erro": "Transação não encontrada"}), 404
    if t["status"] != "pendente":
        return jsonify({"erro": "Esta transação já foi tratada"}), 400
    d = request.get_json(force=True) or {}
    tipo = "receber" if t["valor"] > 0 else "pagar"
    valor = abs(t["valor"])
    res = query(
        "INSERT INTO financeiro (tipo, descricao, valor, valor_pago, vencimento, pago_em, "
        "forma_pagamento, categoria, status, criado_em) VALUES (?,?,?,?,?,?,?,?, 'pago', ?)",
        (tipo, (d.get("descricao") or t["descricao"] or "Lançamento do extrato")[:250], valor, valor,
         t["data"], f"{t['data']} 12:00:00", "transferencia", d.get("categoria") or None, now()),
        commit=True)
    fid = res["_lastid"]
    query("UPDATE conciliacao_transacoes SET status='conciliada', financeiro_id=?, conciliado_por=?, "
          "conciliado_em=? WHERE id=?", (fid, session.get("user_id"), now(), tid), commit=True)
    registrar_log(session["user_id"], "conciliacao_criar", f"transacao {tid} -> novo financeiro {fid}")
    return jsonify({"ok": True, "financeiro_id": fid})


@conciliacao_bp.route("/api/financeiro/conciliacao/transacoes/<int:tid>/ignorar", methods=["POST"])
@login_obrigatorio
@perfil_permitido(*PERFIS)
def ignorar(tid):
    r = query("UPDATE conciliacao_transacoes SET status='ignorada', conciliado_por=?, conciliado_em=? "
              "WHERE id=? AND status='pendente'", (session.get("user_id"), now(), tid), commit=True)
    if not r.get("rowcount"):
        return jsonify({"erro": "Transação não encontrada ou já tratada"}), 400
    return jsonify({"ok": True})


@conciliacao_bp.route("/api/financeiro/conciliacao/transacoes/<int:tid>/desfazer", methods=["POST"])
@login_obrigatorio
@perfil_permitido(*PERFIS)
def desfazer(tid):
    """Volta a transação para pendente (o lançamento criado a partir dela continua no financeiro)."""
    r = query("UPDATE conciliacao_transacoes SET status='pendente', financeiro_id=NULL, "
              "conciliado_por=NULL, conciliado_em=NULL WHERE id=? AND status<>'pendente'",
              (tid,), commit=True)
    if not r.get("rowcount"):
        return jsonify({"erro": "Transação não encontrada ou já pendente"}), 400
    registrar_log(session["user_id"], "conciliacao_desfazer", f"transacao {tid}")
    return jsonify({"ok": True})


@conciliacao_bp.route("/api/financeiro/conciliacao/extratos/<int:eid>", methods=["DELETE"])
@login_obrigatorio
@perfil_permitido("administrador", "gerente")
def excluir_extrato(eid):
    """Remove o extrato importado e suas transações (não mexe no financeiro)."""
    query("DELETE FROM conciliacao_transacoes WHERE extrato_id=?", (eid,), commit=True)
    query("DELETE FROM conciliacao_extratos WHERE id=?", (eid,), commit=True)
    registrar_log(session["user_id"], "conciliacao_excluir_extrato", str(eid))
    return jsonify({"ok": True})
