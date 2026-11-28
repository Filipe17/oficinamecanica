"""
relatorios.py — Estatísticas do dashboard, dados de gráficos e relatórios.

Concentra as consultas agregadas usadas pelos cards e gráficos do dashboard,
além dos endpoints de relatórios que o front pode exportar (CSV é gerado aqui;
PDF/Excel podem ser gerados no front a partir do JSON).
"""

from datetime import date
from flask import Blueprint, jsonify, request, Response, session
from database.database import query
from api.usuarios import login_obrigatorio

relatorios_bp = Blueprint("relatorios", __name__)


def _um(sql, params=()):
    """Atalho: retorna o primeiro valor numérico de um COUNT/SUM."""
    r = query(sql, params, fetchone=True)
    if not r:
        return 0
    return list(r.values())[0] or 0


@relatorios_bp.route("/api/dashboard", methods=["GET"])
@login_obrigatorio
def dashboard():
    """Todos os cards do dashboard em uma única resposta (menos requisições)."""
    mes = date.today().strftime("%Y-%m")           # ex.: 2026-07
    hoje = date.today().isoformat()

    cards = {
        "os_abertas": _um("SELECT COUNT(*) FROM ordens_servico "
                          "WHERE eh_orcamento=0 AND status NOT IN ('finalizada','cancelada')"),
        "os_finalizadas": _um("SELECT COUNT(*) FROM ordens_servico "
                             "WHERE status='finalizada'"),
        "veiculos_manutencao": _um("SELECT COUNT(DISTINCT veiculo_id) FROM ordens_servico "
                                  "WHERE status IN ('em_execucao','aguardando_pecas')"),
        "orcamentos_pendentes": _um("SELECT COUNT(*) FROM ordens_servico WHERE eh_orcamento=1"),
        "clientes": _um("SELECT COUNT(*) FROM clientes"),
        "veiculos": _um("SELECT COUNT(*) FROM veiculos"),
        "produtos": _um("SELECT COUNT(*) FROM produtos"),
        "servicos_realizados": _um("SELECT COUNT(*) FROM os_itens WHERE tipo='servico'"),
        "receita_mes": _um("SELECT COALESCE(SUM(valor_pago),0) FROM financeiro "
                          "WHERE tipo='receber' AND status='pago' AND substr(pago_em,1,7)=?", (mes,)),
        "despesa_mes": _um("SELECT COALESCE(SUM(valor_pago),0) FROM financeiro "
                          "WHERE tipo='pagar' AND status='pago' AND substr(pago_em,1,7)=?", (mes,)),
        "contas_receber": _um("SELECT COALESCE(SUM(valor),0) FROM financeiro "
                             "WHERE tipo='receber' AND status IN ('aberto','atrasado')"),
        "contas_pagar": _um("SELECT COALESCE(SUM(valor),0) FROM financeiro "
                           "WHERE tipo='pagar' AND status IN ('aberto','atrasado')"),
        "cobrancas_atraso": _um("SELECT COUNT(*) FROM financeiro "
                               "WHERE tipo='receber' AND status='atrasado'"),
        "itens_estoque": _um("SELECT COUNT(*) FROM produtos WHERE estoque_atual>0"),
        "itens_criticos": _um("SELECT COUNT(*) FROM produtos "
                             "WHERE estoque_minimo>0 AND estoque_atual<=estoque_minimo"),
        "pdv_dia": _um("SELECT COALESCE(SUM(total),0) FROM vendas "
                      "WHERE substr(criado_em,1,10)=?", (hoje,)),
    }
    cards["lucro_mes"] = (cards["receita_mes"] or 0) - (cards["despesa_mes"] or 0)
    return jsonify({"cards": cards})


@relatorios_bp.route("/api/dashboard/graficos", methods=["GET"])
@login_obrigatorio
def graficos():
    """Séries para os gráficos do dashboard."""
    # Ordens por status
    os_status = query(
        "SELECT status, COUNT(*) AS total FROM ordens_servico "
        "WHERE eh_orcamento=0 GROUP BY status")

    # Serviços mais vendidos
    servicos_top = query(
        "SELECT descricao, COUNT(*) AS qtd, SUM(subtotal) AS valor "
        "FROM os_itens WHERE tipo='servico' GROUP BY descricao "
        "ORDER BY qtd DESC LIMIT 8")

    # Produtos mais vendidos (PDV + OS)
    produtos_top = query(
        "SELECT descricao, SUM(quantidade) AS qtd FROM venda_itens "
        "GROUP BY descricao ORDER BY qtd DESC LIMIT 8")

    # Faturamento por mês (vendas + recebimentos)
    faturamento = query(
        "SELECT substr(criado_em,1,7) AS mes, SUM(total) AS total "
        "FROM vendas GROUP BY mes ORDER BY mes LIMIT 12")

    # Entrada x saída de estoque
    estoque_mov = query(
        "SELECT tipo, COUNT(*) AS total FROM estoque_mov GROUP BY tipo")

    return jsonify({
        "os_status": os_status,
        "servicos_top": servicos_top,
        "produtos_top": produtos_top,
        "faturamento": faturamento,
        "estoque_mov": estoque_mov,
    })


# -------------------------------------------------------------------------
# Relatórios exportáveis (CSV gerado no backend)
# -------------------------------------------------------------------------
RELATORIOS = {
    "clientes": "SELECT id, nome, cpf_cnpj, telefone, cidade, estado FROM clientes ORDER BY nome",
    "veiculos": "SELECT id, marca, modelo, placa, ano, cor FROM veiculos ORDER BY id",
    "produtos": "SELECT id, nome, categoria, preco_venda, estoque_atual FROM produtos ORDER BY nome",
    "os": "SELECT id, numero, status, total, data FROM ordens_servico WHERE eh_orcamento=0 ORDER BY id DESC",
    "orcamentos": "SELECT id, numero, status, total, data FROM ordens_servico WHERE eh_orcamento=1 ORDER BY id DESC",
    "vendas": "SELECT id, total, forma_pagamento, criado_em FROM vendas ORDER BY id DESC",
    "financeiro": "SELECT id, tipo, descricao, valor, status, vencimento FROM financeiro ORDER BY vencimento",
}


@relatorios_bp.route("/api/relatorios/<nome>", methods=["GET"])
@login_obrigatorio
def relatorio(nome):
    """Retorna os dados de um relatório em JSON (o front exporta PDF/Excel/CSV)."""
    # "dre" e "comissoes" têm rotas próprias (dre_bp / rota dedicada). Se caírem
    # aqui por ordem de registro do blueprint, devolvemos 404 discreto para não
    # sequestrar essas rotas específicas.
    if nome in ("dre", "comissoes"):
        return jsonify({"erro": "Rota específica"}), 404
    if nome not in RELATORIOS:
        return jsonify({"erro": "Relatório inexistente"}), 404
    dados = query(RELATORIOS[nome])
    return jsonify({"nome": nome, "dados": dados, "total": len(dados)})


@relatorios_bp.route("/api/relatorios/<nome>/csv", methods=["GET"])
@login_obrigatorio
def relatorio_csv(nome):
    """Exporta o relatório diretamente em CSV (download)."""
    if nome not in RELATORIOS:
        return jsonify({"erro": "Relatório inexistente"}), 404
    dados = query(RELATORIOS[nome])
    if not dados:
        return Response("Sem dados", mimetype="text/plain")

    colunas = list(dados[0].keys())
    linhas = [";".join(colunas)]
    for row in dados:
        linhas.append(";".join(str(row.get(c, "")) for c in colunas))
    csv = "\n".join(linhas)
    return Response(csv, mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={nome}.csv"})


@relatorios_bp.route("/api/relatorios/comissoes", methods=["GET"])
@login_obrigatorio
def relatorio_comissoes():
    """
    Comissões por profissional em um período (relatório de leitura).
    Parâmetros de data (opcionais): inicio e fim no formato YYYY-MM-DD.
    Retorna o total por profissional e o detalhamento dos lançamentos.
    """
    inicio = request.args.get("inicio", "").strip()
    fim = request.args.get("fim", "").strip()

    # O período considera a data de LIBERAÇÃO (= finalização da OS, ou o pagamento
    # quando a comissão é no recebimento). Comissões pendentes vêm à parte.
    where = ["co.liberada_em IS NOT NULL"]
    params = []
    if inicio:
        where.append("substr(co.liberada_em,1,10) >= ?")
        params.append(inicio)
    if fim:
        where.append("substr(co.liberada_em,1,10) <= ?")
        params.append(fim)
    clausula = " AND ".join(where)

    # Total por profissional
    resumo = query(
        f"SELECT co.usuario_id, u.nome AS profissional, "
        f"COUNT(*) AS qtd, COALESCE(SUM(co.valor),0) AS total "
        f"FROM comissoes co "
        f"LEFT JOIN usuarios u ON u.id=co.usuario_id "
        f"WHERE {clausula} "
        f"GROUP BY co.usuario_id, u.nome ORDER BY total DESC", params)

    # Detalhamento (cada comissão gerada, com a OS de origem)
    detalhe = query(
        f"SELECT co.id, u.nome AS profissional, co.origem, co.origem_id, "
        f"os.numero AS os_numero, oi.descricao AS item, "
        f"co.base_calculo, co.percentual, co.valor, co.criado_em, co.liberada_em "
        f"FROM comissoes co "
        f"LEFT JOIN usuarios u ON u.id=co.usuario_id "
        f"LEFT JOIN ordens_servico os ON os.id=co.origem_id AND co.origem='os' "
        f"LEFT JOIN os_itens oi ON oi.id=co.os_item_id "
        f"WHERE {clausula} ORDER BY co.id DESC", params)

    # Pendentes (aguardando o pagamento da OS), independentemente do período
    pendentes = query(
        "SELECT u.nome AS profissional, os.numero AS os_numero, co.origem_id, "
        "COUNT(*) AS qtd, COALESCE(SUM(co.valor),0) AS total, MIN(co.criado_em) AS criado_em "
        "FROM comissoes co "
        "LEFT JOIN usuarios u ON u.id=co.usuario_id "
        "LEFT JOIN ordens_servico os ON os.id=co.origem_id AND co.origem='os' "
        "WHERE co.liberada_em IS NULL "
        "GROUP BY u.nome, os.numero, co.origem_id ORDER BY MIN(co.criado_em)")

    from api.comissoes import comissao_no_recebimento
    total_geral = sum(r["total"] for r in resumo)
    return jsonify({
        "resumo": resumo,
        "detalhe": detalhe,
        "total_geral": total_geral,
        "pendentes": pendentes,
        "total_pendente": round(sum(p["total"] for p in pendentes), 2),
        "no_recebimento": comissao_no_recebimento(),
        "periodo": {"inicio": inicio or None, "fim": fim or None},
    })


@relatorios_bp.route("/api/relatorios/comissoes/liberar", methods=["POST"])
@login_obrigatorio
def liberar_comissao_manual():
    """
    Libera na mão as comissões pendentes de uma OS (modo "no recebimento").
    Necessário para OS que nunca terão pagamento registrado no sistema
    (ex.: OS finalizada sem orçamento, recebida por fora).
    """
    from database.database import now, registrar_log
    if session.get("perfil") not in ("administrador", "gerente"):
        return jsonify({"erro": "Só administrador ou gerente pode liberar comissão"}), 403
    oid = (request.get_json(force=True) or {}).get("origem_id")
    r = query("UPDATE comissoes SET liberada_em=? WHERE origem='os' AND origem_id=? AND liberada_em IS NULL",
              (now(), oid), commit=True)
    if not r.get("rowcount"):
        return jsonify({"erro": "Nenhuma comissão pendente para esta OS"}), 400
    registrar_log(session["user_id"], "comissao_liberada_manual", f"os={oid} itens={r['rowcount']}")
    return jsonify({"ok": True, "liberadas": r["rowcount"]})


@relatorios_bp.route("/api/logs", methods=["GET"])
@login_obrigatorio
def logs():
    lista = query(
        "SELECT l.*, u.nome AS usuario_nome FROM logs l "
        "LEFT JOIN usuarios u ON u.id=l.usuario_id "
        "ORDER BY l.id DESC LIMIT 300")
    return jsonify({"dados": lista})
