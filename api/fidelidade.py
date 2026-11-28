"""
fidelidade.py — Programa de fidelidade (pontos por serviço pago).

Regras (Configurações → Programa de fidelidade; desativado por padrão):
  - o cliente ganha 1 ponto a cada "fidelidade_reais_por_ponto" reais pagos,
    quando a OS/orçamento fica totalmente pago (Caixa ou baixa no Financeiro);
  - o que foi pago com saldo a favor não gera pontos (evita ponto sobre ponto);
  - estorno do pagamento devolve os pontos daquela OS;
  - resgate converte pontos em saldo a favor (conta corrente), usando
    "fidelidade_valor_ponto" reais por ponto, a partir de um mínimo de pontos.
Cada movimento fica em fidelidade_mov (nada é apagado).
"""

import math

from flask import Blueprint, request, jsonify, session

from database.database import query, now, registrar_log
from api.usuarios import login_obrigatorio, perfil_permitido

fidelidade_bp = Blueprint("fidelidade", __name__)
PERFIS_RESGATE = ("administrador", "gerente", "financeiro", "atendente", "caixa")
ROTULO = {"ganho": "Pontos ganhos", "estorno": "Estorno de pagamento", "resgate": "Resgate em saldo",
          "ajuste": "Ajuste manual"}


def regras():
    """Configuração atual do programa (valores com padrão seguro)."""
    from api.configuracoes import obter_config
    cfg = obter_config()

    def num(chave, padrao):
        try:
            v = float(str(cfg.get(chave) or padrao).replace(",", "."))
            return v if v > 0 else padrao
        except ValueError:
            return padrao
    return {
        "ativo": str(cfg.get("fidelidade_ativo") or "0") == "1",
        "reais_por_ponto": num("fidelidade_reais_por_ponto", 10.0),
        "valor_ponto": num("fidelidade_valor_ponto", 0.10),
        "minimo_resgate": int(num("fidelidade_minimo_resgate", 100)),
    }


def _brl(v):
    """1234.5 -> 'R$ 1.234,50' (descrições do extrato em formato brasileiro)."""
    return "R$ " + f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pontos(cliente_id):
    if not cliente_id:
        return 0
    r = query("SELECT COALESCE(SUM(pontos),0) AS p FROM fidelidade_mov WHERE cliente_id=?",
              (cliente_id,), fetchone=True)
    return int((r or {}).get("p") or 0)


def _lancar(cliente_id, tipo, qtd, descricao, os_id=None, usuario_id=None, valor_base=None):
    query("INSERT INTO fidelidade_mov (cliente_id, tipo, pontos, descricao, os_id, valor_base, "
          "usuario_id, criado_em) VALUES (?,?,?,?,?,?,?,?)",
          (cliente_id, tipo, int(qtd), descricao, os_id, valor_base, usuario_id, now()), commit=True)


def pontos_da_os(os_id):
    """Pontos ainda vigentes de uma OS (ganho menos estornos)."""
    r = query("SELECT COALESCE(SUM(pontos),0) AS p FROM fidelidade_mov "
              "WHERE os_id=? AND tipo IN ('ganho','estorno')", (os_id,), fetchone=True)
    return int((r or {}).get("p") or 0)


def creditar_pagamento(os_id):
    """Chamada quando a OS/orçamento fica totalmente pago. Retorna os pontos dados."""
    reg = regras()
    if not reg["ativo"] or not os_id:
        return 0
    if query("SELECT id FROM fidelidade_mov WHERE os_id=? AND tipo='ganho'", (os_id,), fetchone=True) \
            and pontos_da_os(os_id) > 0:
        return 0  # já pontuou e não foi estornado
    o = query("SELECT numero, cliente_id FROM ordens_servico WHERE id=?", (os_id,), fetchone=True)
    if not o or not o.get("cliente_id"):
        return 0
    pago = query("SELECT COALESCE(SUM(valor_pago),0) AS v FROM financeiro WHERE tipo='receber' AND os_id=?",
                 (os_id,), fetchone=True)["v"] or 0
    # Parte paga com saldo a favor (Caixa ou Financeiro) não pontua
    com_saldo = query(
        "SELECT COALESCE(SUM(cc.valor),0) AS v FROM clientes_conta cc "
        "JOIN financeiro f ON f.id=cc.financeiro_id "
        "WHERE f.os_id=? AND cc.tipo='debito' AND cc.origem IN ('uso_caixa','uso_financeiro')",
        (os_id,), fetchone=True)["v"] or 0
    devolvido = query(  # saldo devolvido em estorno anterior desta mesma OS
        "SELECT COALESCE(SUM(cc.valor),0) AS v FROM clientes_conta cc "
        "JOIN financeiro f ON f.id=cc.financeiro_id "
        "WHERE f.os_id=? AND cc.tipo='credito' AND cc.origem='estorno_caixa'", (os_id,), fetchone=True)["v"] or 0
    base = round(float(pago) - (float(com_saldo) - float(devolvido)), 2)
    qtd = math.floor(base / reg["reais_por_ponto"] + 1e-9) if base > 0 else 0
    if qtd <= 0:
        return 0
    _lancar(o["cliente_id"], "ganho", qtd, f"{o['numero'] or 'OS'} paga ({_brl(base)})", os_id, valor_base=base)
    return qtd


def estornar_pagamento(os_id):
    """Pagamento estornado: retira os pontos que aquela OS tinha dado."""
    vigentes = pontos_da_os(os_id)
    if vigentes <= 0:
        return 0
    o = query("SELECT numero, cliente_id FROM ordens_servico WHERE id=?", (os_id,), fetchone=True) or {}
    cli = o.get("cliente_id") or query("SELECT cliente_id FROM fidelidade_mov WHERE os_id=? LIMIT 1",
                                       (os_id,), fetchone=True)["cliente_id"]
    _lancar(cli, "estorno", -vigentes, f"Estorno do pagamento de {o.get('numero') or 'OS'}", os_id)
    return vigentes


# =========================================================================
# Rotas
# =========================================================================

@fidelidade_bp.route("/api/clientes/<int:cid>/fidelidade", methods=["GET"])
@login_obrigatorio
def extrato(cid):
    reg = regras()
    saldo = pontos(cid)
    movs = query("SELECT m.*, u.nome AS usuario_nome, o.numero AS os_numero FROM fidelidade_mov m "
                 "LEFT JOIN usuarios u ON u.id=m.usuario_id "
                 "LEFT JOIN ordens_servico o ON o.id=m.os_id "
                 "WHERE m.cliente_id=? ORDER BY m.id DESC LIMIT 200", (cid,))
    for m in movs:
        m["tipo_rotulo"] = ROTULO.get(m["tipo"], m["tipo"])
    return jsonify({"pontos": saldo, "valor_equivalente": round(max(saldo, 0) * reg["valor_ponto"], 2),
                    "regras": reg, "movimentos": movs})


@fidelidade_bp.route("/api/clientes/<int:cid>/fidelidade/resgatar", methods=["POST"])
@login_obrigatorio
@perfil_permitido(*PERFIS_RESGATE)
def resgatar(cid):
    """Converte pontos em saldo a favor do cliente."""
    reg = regras()
    if not reg["ativo"]:
        return jsonify({"erro": "O programa de fidelidade está desativado"}), 400
    try:
        qtd = int((request.get_json(force=True) or {}).get("pontos") or 0)
    except (TypeError, ValueError):
        return jsonify({"erro": "Quantidade de pontos inválida"}), 400
    disponivel = pontos(cid)
    if qtd < reg["minimo_resgate"]:
        return jsonify({"erro": f"O resgate mínimo é de {reg['minimo_resgate']} pontos"}), 400
    if qtd > disponivel:
        return jsonify({"erro": f"O cliente tem só {disponivel} pontos"}), 400
    valor = round(qtd * reg["valor_ponto"], 2)
    if valor <= 0:
        return jsonify({"erro": "Valor do resgate inválido"}), 400
    from api import conta_cliente
    _lancar(cid, "resgate", -qtd, f"Resgate de {qtd} pontos em {_brl(valor)} de saldo", usuario_id=session.get("user_id"))
    conta_cliente.lancar(cid, "credito", valor, f"Resgate de {qtd} pontos de fidelidade", "fidelidade",
                         session.get("user_id"))
    registrar_log(session["user_id"], "fidelidade_resgate", f"cliente={cid} pontos={qtd} valor={valor}")
    return jsonify({"ok": True, "valor": valor, "pontos": pontos(cid)})


@fidelidade_bp.route("/api/clientes/<int:cid>/fidelidade", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador", "gerente")
def ajuste(cid):
    """Ajuste manual de pontos (positivo ou negativo), sempre com motivo."""
    d = request.get_json(force=True) or {}
    try:
        qtd = int(d.get("pontos") or 0)
    except (TypeError, ValueError):
        return jsonify({"erro": "Quantidade de pontos inválida"}), 400
    motivo = (d.get("descricao") or "").strip()
    if not qtd or not motivo:
        return jsonify({"erro": "Informe os pontos (diferente de zero) e o motivo"}), 400
    if qtd < 0 and -qtd > pontos(cid):
        return jsonify({"erro": f"O cliente tem só {pontos(cid)} pontos"}), 400
    _lancar(cid, "ajuste", qtd, motivo, usuario_id=session.get("user_id"))
    registrar_log(session["user_id"], "fidelidade_ajuste", f"cliente={cid} pontos={qtd}")
    return jsonify({"ok": True, "pontos": pontos(cid)})
