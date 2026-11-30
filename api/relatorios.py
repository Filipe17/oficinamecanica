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


def _ler_data(texto, padrao):
    """Converte 'YYYY-MM-DD' em date; usa o padrão se vier vazio ou inválido."""
    try:
        return date.fromisoformat(str(texto)[:10])
    except (TypeError, ValueError):
        return padrao


def _periodo():
    """
    Período do filtro do Dashboard (?inicio=&fim=). Padrão: 1º de janeiro do
    ano atual até hoje. Se vierem invertidas, as datas são trocadas.
    """
    hoje = date.today()
    ini = _ler_data(request.args.get("inicio"), date(hoje.year, 1, 1))
    fim = _ler_data(request.args.get("fim"), hoje)
    if ini > fim:
        ini, fim = fim, ini
    return ini, fim


def _baldes(ini, fim):
    """
    Eixo dos gráficos de tempo: por dia quando o período tem até 62 dias,
    senão por mês. Devolve (tamanho da chave em substr, lista de chaves).
    """
    if (fim - ini).days <= 62:
        dias = [(ini + timedelta(days=i)).isoformat() for i in range((fim - ini).days + 1)]
        return 10, dias
    chaves, a, m = [], ini.year, ini.month
    while (a, m) <= (fim.year, fim.month):
        chaves.append(f"{a:04d}-{m:02d}")
        m += 1
        if m == 13:
            a, m = a + 1, 1
    return 7, chaves


def _serie(sql, params=()):
    """Executa um SELECT chave, total ... e devolve {chave: total}."""
    return {r["chave"]: float(r["total"] or 0) for r in query(sql, params) if r.get("chave")}


def _ler_id(nome):
    """Lê um id inteiro positivo da query string (ou None)."""
    try:
        v = int(request.args.get(nome) or 0)
        return v if v > 0 else None
    except ValueError:
        return None


class _Filtro:
    """
    Filtros de cliente, veículo, OS e orçamento do Dashboard.

    Cada método devolve um trecho " AND ..." e seus parâmetros para uma
    tabela. OS e orçamento são linhas de ordens_servico (eh_orcamento 0/1);
    escolhidos os dois, valem os dois. O PDV não tem veículo nem OS, então
    some das contas quando um desses filtros está ativo.
    """

    def __init__(self):
        self.cliente = _ler_id("cliente_id")
        self.veiculo = _ler_id("veiculo_id")
        self.ids = [i for i in (_ler_id("os_id"), _ler_id("orcamento_id")) if i]
        self.ativo = bool(self.cliente or self.veiculo or self.ids)

    def _ids_sql(self):
        return ",".join("?" * len(self.ids))

    def ordens(self, p="o"):
        """Para ordens_servico com o apelido `p`."""
        c, a = [], []
        if self.cliente:
            c.append(f"{p}.cliente_id=?"); a.append(self.cliente)
        if self.veiculo:
            c.append(f"{p}.veiculo_id=?"); a.append(self.veiculo)
        if self.ids:
            c.append(f"{p}.id IN ({self._ids_sql()})"); a += self.ids
        return "".join(" AND " + x for x in c), tuple(a)

    def financeiro(self, p="f"):
        c, a = [], []
        if self.cliente:
            c.append(f"{p}.cliente_id=?"); a.append(self.cliente)
        if self.veiculo:
            c.append(f"{p}.os_id IN (SELECT id FROM ordens_servico WHERE veiculo_id=?)"); a.append(self.veiculo)
        if self.ids:
            c.append(f"{p}.os_id IN ({self._ids_sql()})"); a += self.ids
        return "".join(" AND " + x for x in c), tuple(a)

    def vendas(self, p="vd"):
        if self.veiculo or self.ids:
            return " AND 1=0", ()
        if self.cliente:
            return f" AND {p}.cliente_id=?", (self.cliente,)
        return "", ()

    def agendamentos(self, p="a"):
        c, a = [], []
        if self.cliente:
            c.append(f"{p}.cliente_id=?"); a.append(self.cliente)
        if self.veiculo:
            c.append(f"{p}.veiculo_id=?"); a.append(self.veiculo)
        if self.ids:
            c.append(f"{p}.os_id IN ({self._ids_sql()})"); a += self.ids
        return "".join(" AND " + x for x in c), tuple(a)

    def clientes(self, p="c"):
        c, a = [], []
        if self.cliente:
            c.append(f"{p}.id=?"); a.append(self.cliente)
        if self.veiculo:
            c.append(f"{p}.id IN (SELECT cliente_id FROM veiculos WHERE id=?)"); a.append(self.veiculo)
        if self.ids:
            c.append(f"{p}.id IN (SELECT cliente_id FROM ordens_servico WHERE id IN ({self._ids_sql()}))")
            a += self.ids
        return "".join(" AND " + x for x in c), tuple(a)

    def produtos(self, p="p"):
        """Só os produtos usados nas OS/orçamentos que passam no filtro."""
        if not self.ativo:
            return "", ()
        sql_o, a = self.ordens("o2")
        return (f" AND {p}.id IN (SELECT i2.referencia_id FROM os_itens i2 "
                f"JOIN ordens_servico o2 ON o2.id=i2.os_id WHERE i2.tipo='produto'{sql_o})"), a

    def so_os(self, p="o"):
        """Ordens que contam como OS: as OS e, se escolhido, o orçamento do filtro."""
        if self.ids:
            return f" AND ({p}.eh_orcamento=0 OR {p}.id IN ({self._ids_sql()}))", tuple(self.ids)
        return f" AND {p}.eh_orcamento=0", ()


def _receita_despesa(ini, fim, flt):
    """Receita (financeiro recebido + PDV) e despesa paga entre ini e fim."""
    i, f = ini.isoformat(), fim.isoformat()
    sf, af = flt.financeiro("f")
    sv, av = flt.vendas("vd")
    rec = _um("SELECT COALESCE(SUM(f.valor_pago),0) FROM financeiro f WHERE f.tipo='receber' "
              f"AND f.status IN ('pago','parcial') AND substr(f.pago_em,1,10) BETWEEN ? AND ?{sf}",
              (i, f) + af)
    pdv = _um("SELECT COALESCE(SUM(vd.total),0) FROM vendas vd "
              f"WHERE substr(vd.criado_em,1,10) BETWEEN ? AND ?{sv}", (i, f) + av)
    desp = _um("SELECT COALESCE(SUM(f.valor_pago),0) FROM financeiro f WHERE f.tipo='pagar' "
               f"AND f.status IN ('pago','parcial') AND substr(f.pago_em,1,10) BETWEEN ? AND ?{sf}",
               (i, f) + af)
    return round(float(rec) + float(pdv), 2), round(float(desp), 2)


@relatorios_bp.route("/api/dashboard", methods=["GET"])
@login_obrigatorio
def dashboard():
    """
    Tudo o que o Dashboard mostra, numa única resposta.

    Filtro de período (?inicio=YYYY-MM-DD&fim=YYYY-MM-DD; padrão: início do
    ano até hoje) vale para: agendamentos e comparecimento, receita e lucro
    (comparados com o período anterior de mesmo tamanho), gráficos de fluxo e
    faturamento, OS por status e serviços mais vendidos.
    Mostram a situação de agora, sem período: a receber, em atraso, OS em
    aberto, listas de atenção, clientes por sexo e próximos agendamentos.

    Filtros ?cliente_id=, ?veiculo_id=, ?os_id= e ?orcamento_id= valem para
    todos os blocos (ver _Filtro).
    Receita = contas a receber pagas no financeiro (inclui OS e orçamentos)
    + vendas do PDV, que não passam pelo financeiro.
    """
    from api.financeiro import _marcar_atrasados
    _marcar_atrasados()

    flt = _Filtro()
    hoje = date.today()
    hoje_iso = hoje.isoformat()
    semana_fim = (hoje + timedelta(days=6)).isoformat()
    ini, fim = _periodo()
    i_iso, f_iso = ini.isoformat(), fim.isoformat()
    per = (i_iso, f_iso)

    sf, af = flt.financeiro("f")
    sv, av = flt.vendas("vd")
    so, ao = flt.ordens("o")
    sa, aa = flt.agendamentos("a")
    sc, ac = flt.clientes("c")
    sos, aos = flt.so_os("o")

    # ---- Séries dos gráficos de tempo ----
    tam, chaves = _baldes(ini, fim)
    k_pago = f"substr(f.pago_em,1,{tam})"
    k_venda = f"substr(vd.criado_em,1,{tam})"
    k_os = f"substr(COALESCE(o.pago_em, o.data, o.criado_em),1,{tam})"
    recebido = _serie(
        f"SELECT {k_pago} AS chave, SUM(f.valor_pago) AS total FROM financeiro f "
        "WHERE f.tipo='receber' AND f.status IN ('pago','parcial') "
        f"AND substr(f.pago_em,1,10) BETWEEN ? AND ?{sf} GROUP BY {k_pago}", per + af)
    pago = _serie(
        f"SELECT {k_pago} AS chave, SUM(f.valor_pago) AS total FROM financeiro f "
        "WHERE f.tipo='pagar' AND f.status IN ('pago','parcial') "
        f"AND substr(f.pago_em,1,10) BETWEEN ? AND ?{sf} GROUP BY {k_pago}", per + af)
    pdv = _serie(
        f"SELECT {k_venda} AS chave, SUM(vd.total) AS total FROM vendas vd "
        f"WHERE substr(vd.criado_em,1,10) BETWEEN ? AND ?{sv} GROUP BY {k_venda}", per + av)
    os_fat = _serie(
        f"SELECT {k_os} AS chave, SUM(o.total) AS total FROM ordens_servico o "
        "WHERE o.status='finalizada' "
        f"AND substr(COALESCE(o.pago_em, o.data, o.criado_em),1,10) BETWEEN ? AND ?{so} GROUP BY {k_os}",
        per + ao)

    entradas = [round(recebido.get(k, 0) + pdv.get(k, 0), 2) for k in chaves]
    saidas = [round(pago.get(k, 0), 2) for k in chaves]
    faturamento = [round(os_fat.get(k, 0) + pdv.get(k, 0), 2) for k in chaves]

    # ---- Receita e lucro do período, contra o período anterior ----
    receita, despesa = _receita_despesa(ini, fim, flt)
    dur = (fim - ini).days + 1
    ant_fim = ini - timedelta(days=1)
    ant_ini = ant_fim - timedelta(days=dur - 1)
    receita_ant, _ = _receita_despesa(ant_ini, ant_fim, flt)

    # ---- Situação atual (sem período) ----
    receber = query(
        "SELECT COUNT(*) AS qtd, COALESCE(SUM(f.valor - COALESCE(f.valor_pago,0)),0) AS total "
        f"FROM financeiro f WHERE f.tipo='receber' AND f.status IN ('aberto','parcial','atrasado'){sf}",
        af, fetchone=True) or {}
    atraso = query(
        "SELECT COUNT(*) AS qtd, COALESCE(SUM(f.valor - COALESCE(f.valor_pago,0)),0) AS total "
        f"FROM financeiro f WHERE f.tipo='receber' AND f.status='atrasado'{sf}",
        af, fetchone=True) or {}

    financeiro = {
        "receita": receita,
        "receita_anterior": receita_ant,
        "lucro": round(receita - despesa, 2),
        "a_receber": round(float(receber.get("total") or 0), 2),
        "a_receber_qtd": int(receber.get("qtd") or 0),
        "atraso_total": round(float(atraso.get("total") or 0), 2),
        "atraso_qtd": int(atraso.get("qtd") or 0),
        "os_abertas": _um("SELECT COUNT(*) FROM ordens_servico o "
                          f"WHERE o.status NOT IN ('finalizada','cancelada'){sos}{so}", aos + ao),
        "os_aguardando_pecas": _um("SELECT COUNT(*) FROM ordens_servico o "
                                   f"WHERE o.status='aguardando_pecas'{sos}{so}", aos + ao),
    }

    # ---- Agendamentos do período ----
    ag = query(
        "SELECT COUNT(*) AS total, COUNT(DISTINCT a.cliente_id) AS clientes, "
        "SUM(CASE WHEN a.status='compareceu' THEN 1 ELSE 0 END) AS vieram, "
        "SUM(CASE WHEN a.status='faltou' THEN 1 ELSE 0 END) AS faltaram "
        "FROM agendamentos a WHERE substr(a.data,1,10) BETWEEN ? AND ? "
        f"AND a.status<>'cancelado'{sa}", per + aa, fetchone=True) or {}
    agendamentos = {
        "total": int(ag.get("total") or 0),
        "clientes": int(ag.get("clientes") or 0),
        "vieram": int(ag.get("vieram") or 0),
        "faltaram": int(ag.get("faltaram") or 0),
        "semana": _um("SELECT COUNT(*) FROM agendamentos a WHERE a.data>=? AND a.data<=? "
                      f"AND a.status IN ('agendado','confirmado'){sa}", (hoje_iso, semana_fim) + aa),
    }

    # ---- Clientes por sexo (cadastrados; com filtro, os clientes do filtro) ----
    sx = query(
        "SELECT SUM(CASE WHEN c.sexo='F' THEN 1 ELSE 0 END) AS f, "
        "SUM(CASE WHEN c.sexo='M' THEN 1 ELSE 0 END) AS m, COUNT(*) AS total "
        f"FROM clientes c WHERE 1=1{sc}", ac, fetchone=True) or {}
    sexo = {"feminino": int(sx.get("f") or 0), "masculino": int(sx.get("m") or 0),
            "total": int(sx.get("total") or 0)}

    # ---- Listas de atenção ----
    atrasados = query(
        "SELECT f.id, COALESCE(c.nome, f.descricao) AS nome, f.vencimento, "
        "(f.valor - COALESCE(f.valor_pago,0)) AS falta FROM financeiro f "
        "LEFT JOIN clientes c ON c.id=f.cliente_id "
        f"WHERE f.tipo='receber' AND f.status='atrasado'{sf} ORDER BY f.vencimento LIMIT 5", af)
    sp, ap = flt.produtos("p")
    criticos = query(
        "SELECT p.id, p.nome, p.estoque_atual, p.estoque_minimo FROM produtos p "
        f"WHERE p.estoque_minimo>0 AND p.estoque_atual<=p.estoque_minimo{sp} "
        "ORDER BY p.estoque_atual, p.nome LIMIT 5", ap)
    clientes_filtro = None
    if flt.ativo:
        clientes_filtro = [r["id"] for r in query(f"SELECT c.id FROM clientes c WHERE 1=1{sc}", ac)]

    # ---- Gráficos de barras (OS abertas no período) ----
    os_status = query(
        "SELECT o.status, COUNT(*) AS total FROM ordens_servico o "
        "WHERE o.status<>'cancelada' "
        f"AND substr(COALESCE(o.data, o.criado_em),1,10) BETWEEN ? AND ?{sos}{so} "
        "GROUP BY o.status ORDER BY COUNT(*) DESC", per + aos + ao)
    servicos_top = query(
        "SELECT i.descricao, COUNT(*) AS qtd FROM os_itens i "
        "JOIN ordens_servico o ON o.id=i.os_id "
        "WHERE i.tipo='servico' AND o.status<>'cancelada' "
        f"AND substr(COALESCE(o.data, o.criado_em),1,10) BETWEEN ? AND ?{so} "
        "GROUP BY i.descricao ORDER BY COUNT(*) DESC LIMIT 6", per + ao)

    # ---- Agendamentos do período (tabela; mais recentes primeiro) ----
    proximos = query(
        "SELECT a.id, a.data, a.hora, a.status, a.descricao, c.nome AS cliente, c.sexo, "
        "v.modelo AS veiculo_modelo, v.placa AS veiculo_placa, s.descricao AS servico "
        "FROM agendamentos a "
        "LEFT JOIN clientes c ON c.id=a.cliente_id "
        "LEFT JOIN veiculos v ON v.id=a.veiculo_id "
        "LEFT JOIN servicos s ON s.id=a.servico_id "
        f"WHERE substr(a.data,1,10) BETWEEN ? AND ? AND a.status<>'cancelado'{sa} "
        "ORDER BY a.data DESC, a.hora DESC LIMIT 50", per + aa)

    # ---- Última atualização dos dados (maior atualizado_em das tabelas principais) ----
    from database.database import TABELAS_COM_ATUALIZACAO
    carimbos = [query(f"SELECT MAX(atualizado_em) AS m FROM {t}", fetchone=True) for t in TABELAS_COM_ATUALIZACAO]
    atualizado_em = max((str(c["m"]) for c in carimbos if c and c.get("m")), default=None)

    # ---- Período dos dados: menor e maior data dos próprios registros ----
    # (data da OS/orçamento, vencimento da conta, data do agendamento e data
    # da venda no PDV). Cadastros (clientes, produtos...) não entram.
    datas_registros = (
        ("ordens_servico", "COALESCE(data, criado_em)"),
        ("financeiro", "vencimento"),
        ("agendamentos", "data"),
        ("vendas", "criado_em"),
    )
    extremos = [query(f"SELECT MIN(substr({col},1,10)) AS mn, MAX(substr({col},1,10)) AS mx "
                      f"FROM {t} WHERE {col} IS NOT NULL AND {col}<>''", fetchone=True)
                for t, col in datas_registros]
    criado_min = min((str(c["mn"]) for c in extremos if c and c.get("mn")), default=None)
    criado_max = max((str(c["mx"]) for c in extremos if c and c.get("mx")), default=None)

    return jsonify({
        "atualizado_em": atualizado_em,
        "dados_periodo": {"inicio": criado_min, "fim": criado_max},
        "periodo": {"inicio": i_iso, "fim": f_iso, "dias": dur,
                    "anterior_inicio": ant_ini.isoformat(), "anterior_fim": ant_fim.isoformat()},
        "filtro": {"ativo": flt.ativo, "clientes": clientes_filtro,
                   "pdv_excluido": bool(flt.veiculo or flt.ids)},
        "agendamentos": agendamentos,
        "sexo": sexo,
        "financeiro": financeiro,
        "atrasados": atrasados,
        "criticos": criticos,
        "eixo": {"tipo": "dia" if tam == 10 else "mes", "chaves": chaves},
        "fluxo": {"entradas": entradas, "saidas": saidas},
        "faturamento": faturamento,
        "os_status": os_status,
        "servicos_top": servicos_top,
        "proximos": proximos,
    })


@relatorios_bp.route("/api/dashboard/opcoes", methods=["GET"])
@login_obrigatorio
def dashboard_opcoes():
    """
    Opções dos filtros do Dashboard. Com ?cliente_id= os veículos, OS e
    orçamentos ficam só os desse cliente; com ?veiculo_id=, OS e orçamentos
    só os desse veículo.
    """
    cid, vid = _ler_id("cliente_id"), _ler_id("veiculo_id")
    clientes = query("SELECT id, nome FROM clientes ORDER BY nome LIMIT 2000")

    sql_v, a_v = "", ()
    if cid:
        sql_v, a_v = " WHERE v.cliente_id=?", (cid,)
    veiculos = query(
        "SELECT v.id, v.placa, v.modelo, v.marca, v.cliente_id FROM veiculos v"
        f"{sql_v} ORDER BY v.placa LIMIT 2000", a_v)

    c, a = [], []
    if cid:
        c.append("o.cliente_id=?"); a.append(cid)
    if vid:
        c.append("o.veiculo_id=?"); a.append(vid)
    extra = "".join(" AND " + x for x in c)

    def ordens(eh_orc):
        return query(
            "SELECT o.id, o.numero, o.status, o.cliente_id, o.veiculo_id, "
            "c.nome AS cliente, v.placa FROM ordens_servico o "
            "LEFT JOIN clientes c ON c.id=o.cliente_id "
            "LEFT JOIN veiculos v ON v.id=o.veiculo_id "
            f"WHERE o.eh_orcamento=?{extra} ORDER BY o.id DESC LIMIT 500", (eh_orc,) + tuple(a))

    return jsonify({"clientes": clientes, "veiculos": veiculos,
                    "os": ordens(0), "orcamentos": ordens(1)})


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
