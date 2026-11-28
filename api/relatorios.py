"""
relatorios.py — Estatísticas do dashboard, dados de gráficos e relatórios.

Concentra as consultas agregadas usadas pelos cards e gráficos do dashboard,
além dos endpoints de relatórios que o front pode exportar (CSV é gerado aqui;
PDF/Excel podem ser gerados no front a partir do JSON).
"""

from datetime import date, timedelta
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


def _meses(qtd):
    """Lista dos últimos `qtd` meses no formato YYYY-MM, do mais antigo ao atual."""
    hoje = date.today()
    a, m = hoje.year, hoje.month
    saida = []
    for _ in range(qtd):
        saida.append(f"{a:04d}-{m:02d}")
        m -= 1
        if m == 0:
            a, m = a - 1, 12
    return saida[::-1]


def _por_mes(sql, params=()):
    """Executa um SELECT mes, total ... e devolve {mes: total}."""
    return {r["mes"]: float(r["total"] or 0) for r in query(sql, params) if r.get("mes")}


@relatorios_bp.route("/api/dashboard", methods=["GET"])
@login_obrigatorio
def dashboard():
    """
    Tudo o que o Dashboard mostra, numa única resposta:
      - agendamentos do mês e clientes por sexo;
      - indicadores financeiros e da oficina;
      - listas de atenção (cobranças em atraso, estoque crítico);
      - séries dos gráficos (6 meses) e próximos agendamentos.
    Receita = contas a receber pagas no financeiro (inclui OS e orçamentos)
    + vendas do PDV, que não passam pelo financeiro.
    """
    from api.financeiro import _marcar_atrasados
    _marcar_atrasados()

    hoje = date.today()
    hoje_iso = hoje.isoformat()
    semana_fim = (hoje + timedelta(days=6)).isoformat()
    meses = _meses(6)
    mes = meses[-1]
    ini_6m = meses[0]

    # ---- Séries mensais (6 meses) ----
    recebido = _por_mes(
        "SELECT substr(pago_em,1,7) AS mes, SUM(valor_pago) AS total FROM financeiro "
        "WHERE tipo='receber' AND status IN ('pago','parcial') AND substr(pago_em,1,7)>=? "
        "GROUP BY substr(pago_em,1,7)", (ini_6m,))
    pago = _por_mes(
        "SELECT substr(pago_em,1,7) AS mes, SUM(valor_pago) AS total FROM financeiro "
        "WHERE tipo='pagar' AND status IN ('pago','parcial') AND substr(pago_em,1,7)>=? "
        "GROUP BY substr(pago_em,1,7)", (ini_6m,))
    pdv = _por_mes(
        "SELECT substr(criado_em,1,7) AS mes, SUM(total) AS total FROM vendas "
        "WHERE substr(criado_em,1,7)>=? GROUP BY substr(criado_em,1,7)", (ini_6m,))
    os_fat = _por_mes(
        "SELECT substr(COALESCE(pago_em, data, criado_em),1,7) AS mes, SUM(total) AS total "
        "FROM ordens_servico WHERE status='finalizada' "
        "AND substr(COALESCE(pago_em, data, criado_em),1,7)>=? "
        "GROUP BY substr(COALESCE(pago_em, data, criado_em),1,7)", (ini_6m,))

    entradas = [round(recebido.get(m, 0) + pdv.get(m, 0), 2) for m in meses]
    saidas = [round(pago.get(m, 0), 2) for m in meses]
    faturamento = [round(os_fat.get(m, 0) + pdv.get(m, 0), 2) for m in meses]

    receita, receita_ant = entradas[-1], entradas[-2]
    despesa = saidas[-1]

    # ---- Financeiro e oficina ----
    receber = query(
        "SELECT COUNT(*) AS qtd, COALESCE(SUM(valor - COALESCE(valor_pago,0)),0) AS total "
        "FROM financeiro WHERE tipo='receber' AND status IN ('aberto','parcial','atrasado')",
        fetchone=True) or {}
    atraso = query(
        "SELECT COUNT(*) AS qtd, COALESCE(SUM(valor - COALESCE(valor_pago,0)),0) AS total "
        "FROM financeiro WHERE tipo='receber' AND status='atrasado'", fetchone=True) or {}

    financeiro = {
        "receita_mes": receita,
        "receita_mes_anterior": receita_ant,
        "lucro_mes": round(receita - despesa, 2),
        "a_receber": round(float(receber.get("total") or 0), 2),
        "a_receber_qtd": int(receber.get("qtd") or 0),
        "atraso_total": round(float(atraso.get("total") or 0), 2),
        "atraso_qtd": int(atraso.get("qtd") or 0),
        "os_abertas": _um("SELECT COUNT(*) FROM ordens_servico "
                          "WHERE eh_orcamento=0 AND status NOT IN ('finalizada','cancelada')"),
        "os_aguardando_pecas": _um("SELECT COUNT(*) FROM ordens_servico "
                                   "WHERE eh_orcamento=0 AND status='aguardando_pecas'"),
    }

    # ---- Agendamentos do mês ----
    ag = query(
        "SELECT COUNT(*) AS total, COUNT(DISTINCT cliente_id) AS clientes, "
        "SUM(CASE WHEN status='compareceu' THEN 1 ELSE 0 END) AS vieram, "
        "SUM(CASE WHEN status='faltou' THEN 1 ELSE 0 END) AS faltaram "
        "FROM agendamentos WHERE substr(data,1,7)=? AND status<>'cancelado'",
        (mes,), fetchone=True) or {}
    agendamentos = {
        "mes": int(ag.get("total") or 0),
        "clientes": int(ag.get("clientes") or 0),
        "vieram": int(ag.get("vieram") or 0),
        "faltaram": int(ag.get("faltaram") or 0),
        "semana": _um("SELECT COUNT(*) FROM agendamentos WHERE data>=? AND data<=? "
                      "AND status IN ('agendado','confirmado')", (hoje_iso, semana_fim)),
    }

    # ---- Clientes por sexo ----
    sx = query(
        "SELECT SUM(CASE WHEN sexo='F' THEN 1 ELSE 0 END) AS f, "
        "SUM(CASE WHEN sexo='M' THEN 1 ELSE 0 END) AS m, COUNT(*) AS total FROM clientes",
        fetchone=True) or {}
    sexo = {"feminino": int(sx.get("f") or 0), "masculino": int(sx.get("m") or 0),
            "total": int(sx.get("total") or 0)}

    # ---- Listas de atenção ----
    atrasados = query(
        "SELECT f.id, COALESCE(c.nome, f.descricao) AS nome, f.vencimento, "
        "(f.valor - COALESCE(f.valor_pago,0)) AS falta FROM financeiro f "
        "LEFT JOIN clientes c ON c.id=f.cliente_id "
        "WHERE f.tipo='receber' AND f.status='atrasado' ORDER BY f.vencimento LIMIT 5")
    criticos = query(
        "SELECT id, nome, estoque_atual, estoque_minimo FROM produtos "
        "WHERE estoque_minimo>0 AND estoque_atual<=estoque_minimo "
        "ORDER BY estoque_atual, nome LIMIT 5")

    # ---- Gráficos de barras ----
    os_status = query(
        "SELECT status, COUNT(*) AS total FROM ordens_servico "
        "WHERE eh_orcamento=0 AND status<>'cancelada' GROUP BY status ORDER BY COUNT(*) DESC")
    servicos_top = query(
        "SELECT i.descricao, COUNT(*) AS qtd FROM os_itens i "
        "JOIN ordens_servico o ON o.id=i.os_id "
        "WHERE i.tipo='servico' AND o.status<>'cancelada' "
        "GROUP BY i.descricao ORDER BY COUNT(*) DESC LIMIT 6")

    # ---- Próximos agendamentos ----
    proximos = query(
        "SELECT a.id, a.data, a.hora, a.status, a.descricao, c.nome AS cliente, c.sexo, "
        "v.modelo AS veiculo_modelo, v.placa AS veiculo_placa, s.descricao AS servico "
        "FROM agendamentos a "
        "LEFT JOIN clientes c ON c.id=a.cliente_id "
        "LEFT JOIN veiculos v ON v.id=a.veiculo_id "
        "LEFT JOIN servicos s ON s.id=a.servico_id "
        "WHERE a.data>=? AND a.status IN ('agendado','confirmado') "
        "ORDER BY a.data, a.hora LIMIT 10", (hoje_iso,))

    return jsonify({
        "agendamentos": agendamentos,
        "sexo": sexo,
        "financeiro": financeiro,
        "atrasados": atrasados,
        "criticos": criticos,
        "meses": meses,
        "fluxo": {"entradas": entradas, "saidas": saidas},
        "faturamento": faturamento,
        "os_status": os_status,
        "servicos_top": servicos_top,
        "proximos": proximos,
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
