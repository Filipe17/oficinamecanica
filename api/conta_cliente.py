"""
conta_cliente.py — Conta corrente do cliente (saldo a favor).

Cada movimento fica registrado em clientes_conta (nada é apagado):
  - crédito: pagamento a mais numa baixa do Financeiro, estorno de pagamento
    feito com saldo, ou lançamento manual;
  - débito: uso do saldo para pagar (Caixa ou Financeiro) ou lançamento manual.
Saldo = soma dos créditos − soma dos débitos (nunca fica negativo).
"""

from flask import Blueprint, request, jsonify, session

from database.database import query, now, registrar_log
from api.usuarios import login_obrigatorio, perfil_permitido

conta_cliente_bp = Blueprint("conta_cliente", __name__)

ROTULO_ORIGEM = {"manual": "Lançamento manual", "baixa": "Pagamento a mais (Financeiro)",
                 "uso_financeiro": "Usado em baixa no Financeiro", "uso_caixa": "Usado no Caixa",
                 "estorno_caixa": "Estorno de pagamento no Caixa",
                 "fidelidade": "Resgate de pontos de fidelidade"}


def saldo(cliente_id):
    """Saldo a favor do cliente (R$)."""
    if not cliente_id:
        return 0.0
    r = query("SELECT COALESCE(SUM(CASE WHEN tipo='credito' THEN valor ELSE -valor END),0) AS s "
              "FROM clientes_conta WHERE cliente_id=?", (cliente_id,), fetchone=True)
    return round(float((r or {}).get("s") or 0), 2)


def lancar(cliente_id, tipo, valor, descricao, origem, usuario_id=None,
           financeiro_id=None, pagamento_id=None):
    """Grava um movimento. Débito maior que o saldo é recusado (ValueError)."""
    valor = round(float(valor or 0), 2)
    if tipo not in ("credito", "debito") or valor <= 0:
        raise ValueError("Movimento inválido")
    if tipo == "debito" and valor > saldo(cliente_id) + 0.009:
        raise ValueError(f"Saldo do cliente insuficiente (disponível R$ {saldo(cliente_id):.2f})")
    query("INSERT INTO clientes_conta (cliente_id, tipo, valor, descricao, origem, financeiro_id, "
          "pagamento_id, usuario_id, criado_em) VALUES (?,?,?,?,?,?,?,?,?)",
          (cliente_id, tipo, valor, descricao, origem, financeiro_id, pagamento_id,
           usuario_id, now()), commit=True)


@conta_cliente_bp.route("/api/clientes/<int:cid>/conta", methods=["GET"])
@login_obrigatorio
def extrato(cid):
    """Saldo e últimos movimentos da conta corrente do cliente."""
    movs = query(
        "SELECT cc.*, u.nome AS usuario_nome FROM clientes_conta cc "
        "LEFT JOIN usuarios u ON u.id=cc.usuario_id "
        "WHERE cc.cliente_id=? ORDER BY cc.id DESC LIMIT 200", (cid,))
    for m in movs:
        m["origem_rotulo"] = ROTULO_ORIGEM.get(m["origem"], m["origem"])
    return jsonify({"saldo": saldo(cid), "movimentos": movs})


@conta_cliente_bp.route("/api/clientes/<int:cid>/conta", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador", "gerente", "financeiro")
def lancamento_manual(cid):
    """Crédito ou débito manual (ex.: devolução combinada, ajuste)."""
    d = request.get_json(force=True) or {}
    if not query("SELECT id FROM clientes WHERE id=?", (cid,), fetchone=True):
        return jsonify({"erro": "Cliente não encontrado"}), 404
    descricao = (d.get("descricao") or "").strip()
    if not descricao:
        return jsonify({"erro": "Informe o motivo do lançamento"}), 400
    try:
        lancar(cid, d.get("tipo"), d.get("valor"), descricao, "manual", session.get("user_id"))
    except (ValueError, TypeError) as e:
        return jsonify({"erro": str(e) or "Valor inválido"}), 400
    registrar_log(session["user_id"], "conta_cliente_manual",
                  f"cliente={cid} {d.get('tipo')} {d.get('valor')}")
    return jsonify({"ok": True, "saldo": saldo(cid)})
