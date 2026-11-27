"""
veiculos.py — CRUD de veículos, vinculados a um cliente.
Mesma estrutura em camadas dos demais módulos.
"""

from flask import Blueprint, request, jsonify, session
from database.database import query, now, registrar_log
from api.usuarios import login_obrigatorio

veiculos_bp = Blueprint("veiculos", __name__)


@veiculos_bp.route("/api/veiculos", methods=["GET"])
@login_obrigatorio
def listar():
    q = request.args.get("q", "").strip().upper()
    pagina = max(int(request.args.get("pagina", 1)), 1)
    por_pagina = min(int(request.args.get("por_pagina", 20)), 100)

    # JOIN para trazer o nome do cliente junto (evita chamadas extras no front)
    base = ("SELECT v.*, c.nome AS cliente_nome FROM veiculos v "
            "LEFT JOIN clientes c ON c.id = v.cliente_id")
    where, params = "", []
    if q:
        where = "WHERE UPPER(v.placa) LIKE ? OR UPPER(v.modelo) LIKE ? OR UPPER(v.marca) LIKE ? OR UPPER(c.nome) LIKE ?"
        termo = f"%{q}%"
        params = [termo, termo, termo, termo]

    total = query(f"SELECT COUNT(*) AS n FROM veiculos v "
                  f"LEFT JOIN clientes c ON c.id=v.cliente_id {where}",
                  params, fetchone=True)["n"]
    offset = (pagina - 1) * por_pagina
    lista = query(f"{base} {where} ORDER BY v.id DESC LIMIT ? OFFSET ?",
                  params + [por_pagina, offset])
    return jsonify({
        "dados": lista, "total": total, "pagina": pagina,
        "por_pagina": por_pagina,
        "paginas": (total + por_pagina - 1) // por_pagina,
    })


@veiculos_bp.route("/api/veiculos/<int:vid>", methods=["GET"])
@login_obrigatorio
def detalhe(vid):
    v = query("SELECT * FROM veiculos WHERE id=?", (vid,), fetchone=True)
    if not v:
        return jsonify({"erro": "Veículo não encontrado"}), 404
    v["manutencoes"] = query(
        "SELECT id, numero, data, status, total FROM ordens_servico "
        "WHERE veiculo_id=? ORDER BY id DESC", (vid,))
    return jsonify(v)


@veiculos_bp.route("/api/veiculos", methods=["POST"])
@login_obrigatorio
def criar():
    d = request.get_json(force=True)
    res = query(
        "INSERT INTO veiculos (cliente_id, marca, modelo, ano, motor, combustivel, "
        "placa, renavam, cor, quilometragem, chassi, criado_em) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (d.get("cliente_id"), d.get("marca"), d.get("modelo"), d.get("ano"),
         d.get("motor"), d.get("combustivel"), d.get("placa"), d.get("renavam"),
         d.get("cor"), d.get("quilometragem", 0), d.get("chassi"), now()),
        commit=True,
    )
    registrar_log(session["user_id"], "criar_veiculo", d.get("placa"))
    return jsonify({"ok": True, "id": res["_lastid"]}), 201


@veiculos_bp.route("/api/veiculos/<int:vid>", methods=["PUT"])
@login_obrigatorio
def editar(vid):
    d = request.get_json(force=True)
    query(
        "UPDATE veiculos SET cliente_id=?, marca=?, modelo=?, ano=?, motor=?, "
        "combustivel=?, placa=?, renavam=?, cor=?, quilometragem=?, chassi=? WHERE id=?",
        (d.get("cliente_id"), d.get("marca"), d.get("modelo"), d.get("ano"),
         d.get("motor"), d.get("combustivel"), d.get("placa"), d.get("renavam"),
         d.get("cor"), d.get("quilometragem", 0), d.get("chassi"), vid),
        commit=True,
    )
    registrar_log(session["user_id"], "editar_veiculo", str(vid))
    return jsonify({"ok": True})


@veiculos_bp.route("/api/veiculos/<int:vid>", methods=["DELETE"])
@login_obrigatorio
def excluir(vid):
    query("DELETE FROM veiculos WHERE id=?", (vid,), commit=True)
    registrar_log(session["user_id"], "excluir_veiculo", str(vid))
    return jsonify({"ok": True})


@veiculos_bp.route("/api/veiculos/<int:vid>/historico", methods=["GET"])
@login_obrigatorio
def historico_veiculo(vid):
    """
    Retorna o histórico completo do veículo:
    - Todas as OS (abertas e finalizadas)
    - Peças trocadas por OS
    - Serviços realizados por OS
    - Quilometragem registrada em cada OS
    - Evolução de quilometragem
    """
    veiculo = query("SELECT * FROM veiculos WHERE id=?", (vid,), fetchone=True)
    if not veiculo:
        return jsonify({"erro": "Veículo não encontrado"}), 404

    # Todas as OS do veículo ordenadas por data (OS antigas têm quilometragem NULL)
    os_list = query(
        "SELECT o.id, o.numero, o.data, o.status, o.total, o.problema, "
        "o.diagnostico, o.horas_trabalhadas, o.garantia, o.quilometragem, "
        "o.obs_finais, o.mecanico_id, o.eh_orcamento, "
        "u.nome AS mecanico_nome "
        "FROM ordens_servico o "
        "LEFT JOIN usuarios u ON u.id = o.mecanico_id "
        "WHERE o.veiculo_id=? AND o.eh_orcamento=0 "
        "ORDER BY o.data DESC, o.id DESC",
        (vid,))

    # Para cada OS, carrega os itens (peças e serviços)
    for os in os_list:
        itens = query(
            "SELECT tipo, descricao, quantidade, valor_unitario, subtotal, codigo "
            "FROM os_itens WHERE os_id=? ORDER BY tipo, descricao",
            (os["id"],))
        os["pecas"]   = [i for i in itens if i["tipo"] == "produto"]
        os["servicos_realizados"] = [i for i in itens if i["tipo"] == "servico"]

    # Estatísticas gerais — OS canceladas aparecem na linha do tempo,
    # mas não entram nos totais (não houve serviço nem gasto).
    validas        = [o for o in os_list if o.get("status") != "cancelada"]
    total_os       = len(validas)
    total_gasto    = sum(float(o.get("total") or 0) for o in validas)
    total_pecas    = sum(len(o["pecas"]) for o in validas)
    total_servicos = sum(len(o["servicos_realizados"]) for o in validas)

    # Evolução de quilometragem (só OS com km registrado)
    kms = [{"data": o["data"], "km": o["quilometragem"], "os": o["numero"]}
           for o in validas if o.get("quilometragem")]
    kms.sort(key=lambda x: x["data"] or "")

    # Média de km rodados por mês entre a primeira e a última leitura
    km_mes = None
    if len(kms) >= 2:
        from datetime import datetime as _dt
        try:
            d0 = _dt.fromisoformat(str(kms[0]["data"])[:10])
            d1 = _dt.fromisoformat(str(kms[-1]["data"])[:10])
            meses = (d1 - d0).days / 30.44
            if meses >= 1:
                km_mes = round((kms[-1]["km"] - kms[0]["km"]) / meses)
        except ValueError:
            pass

    return jsonify({
        "veiculo": veiculo,
        "os_list": os_list,
        "stats": {
            "total_os": total_os,
            "total_gasto": round(total_gasto, 2),
            "total_pecas": total_pecas,
            "total_servicos": total_servicos,
            "primeira_os": validas[-1]["data"] if validas else None,
            "ultima_os": validas[0]["data"] if validas else None,
            "km_mes": km_mes,
        },
        "evolucao_km": kms,
    })
