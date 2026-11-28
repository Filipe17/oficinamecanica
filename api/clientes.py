"""
clientes.py — CRUD de clientes com busca, ordenação e paginação.

Padrão seguido por vários módulos:
    GET    /api/clientes            -> lista (aceita ?q=, ?pagina=, ?por_pagina=, ?ordem=)
    GET    /api/clientes/<id>       -> detalhe (+ veículos + histórico de OS)
    POST   /api/clientes            -> cria
    PUT    /api/clientes/<id>       -> atualiza
    DELETE /api/clientes/<id>       -> remove
"""

from flask import Blueprint, request, jsonify, session
from database.database import query, now, registrar_log
from api.usuarios import login_obrigatorio

clientes_bp = Blueprint("clientes", __name__)

# Colunas que podem ser usadas na ordenação (evita SQL injection no ORDER BY)
ORDENAVEIS = {"nome", "cidade", "criado_em", "id"}


@clientes_bp.route("/api/clientes", methods=["GET"])
@login_obrigatorio
def listar():
    q = request.args.get("q", "").strip().upper()
    pagina = max(int(request.args.get("pagina", 1)), 1)
    por_pagina = min(int(request.args.get("por_pagina", 20)), 100)
    ordem = request.args.get("ordem", "nome")
    ordem = ordem if ordem in ORDENAVEIS else "nome"

    where, params = "", []
    if q:
        where = "WHERE UPPER(nome) LIKE ? OR UPPER(cpf_cnpj) LIKE ? OR UPPER(telefone) LIKE ? OR UPPER(cidade) LIKE ?"
        termo = f"%{q}%"
        params = [termo, termo, termo, termo]

    total = query(f"SELECT COUNT(*) AS n FROM clientes {where}",
                  params, fetchone=True)["n"]

    offset = (pagina - 1) * por_pagina
    lista = query(
        f"SELECT * FROM clientes {where} ORDER BY {ordem} LIMIT ? OFFSET ?",
        params + [por_pagina, offset],
    )
    # Calcula saldo devedor (contas abertas+atrasadas) para cada cliente
    for c in lista:
        if float(c.get("limite_credito") or 0) > 0:
            r = query(
                "SELECT COALESCE(SUM(valor),0) AS saldo FROM financeiro "
                "WHERE cliente_id=? AND tipo='receber' AND status IN ('aberto','atrasado','parcial')",
                (c["id"],), fetchone=True)
            c["saldo_devedor"] = round(float(r["saldo"] or 0), 2)
        else:
            c["saldo_devedor"] = None
    # Saldo a favor (conta corrente) dos clientes desta página
    if lista:
        ids = [c["id"] for c in lista]
        saldos = {r["cliente_id"]: round(float(r["s"] or 0), 2) for r in query(
            "SELECT cliente_id, SUM(CASE WHEN tipo='credito' THEN valor ELSE -valor END) AS s "
            f"FROM clientes_conta WHERE cliente_id IN ({','.join('?' * len(ids))}) GROUP BY cliente_id",
            ids)}
        pts = {r["cliente_id"]: int(r["p"] or 0) for r in query(
            "SELECT cliente_id, SUM(pontos) AS p FROM fidelidade_mov "
            f"WHERE cliente_id IN ({','.join('?' * len(ids))}) GROUP BY cliente_id", ids)}
        for c in lista:
            c["saldo_conta"] = saldos.get(c["id"], 0.0)
            c["pontos_fidelidade"] = pts.get(c["id"], 0)
    return jsonify({
        "dados": lista,
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "paginas": (total + por_pagina - 1) // por_pagina,
    })


@clientes_bp.route("/api/clientes/<int:cid>", methods=["GET"])
@login_obrigatorio
def detalhe(cid):
    cliente = query("SELECT * FROM clientes WHERE id=?", (cid,), fetchone=True)
    if not cliente:
        return jsonify({"erro": "Cliente não encontrado"}), 404
    cliente["veiculos"] = query("SELECT * FROM veiculos WHERE cliente_id=?", (cid,))
    cliente["historico"] = query(
        "SELECT id, numero, data, status, total FROM ordens_servico "
        "WHERE cliente_id=? ORDER BY id DESC LIMIT 20", (cid,))
    # Saldo devedor atual
    r = query(
        "SELECT COALESCE(SUM(valor),0) AS saldo FROM financeiro "
        "WHERE cliente_id=? AND tipo='receber' AND status IN ('aberto','atrasado','parcial')",
        (cid,), fetchone=True)
    cliente["saldo_devedor"] = round(float(r["saldo"] or 0), 2)
    limite = float(cliente.get("limite_credito") or 0)
    cliente["credito_disponivel"] = round(max(limite - cliente["saldo_devedor"], 0), 2) if limite > 0 else None
    cliente["limite_atingido"] = limite > 0 and cliente["saldo_devedor"] >= limite
    return jsonify(cliente)


def _sexo(d):
    """Normaliza o sexo do cliente: F, M ou None (não informado)."""
    v = (d.get("sexo") or "").strip().upper()[:1]
    return v if v in ("F", "M") else None


@clientes_bp.route("/api/clientes", methods=["POST"])
@login_obrigatorio
def criar():
    d = request.get_json(force=True)
    if not d.get("nome"):
        return jsonify({"erro": "Nome é obrigatório"}), 400
    res = query(
        "INSERT INTO clientes (tipo, cpf_cnpj, nome, telefone, whatsapp, email, "
        "cep, endereco, numero, bairro, cidade, estado, observacoes, limite_credito, data_nascimento, sexo, criado_em) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (d.get("tipo", "PF"), d.get("cpf_cnpj"), d.get("nome"), d.get("telefone"),
         d.get("whatsapp"), d.get("email"), d.get("cep"), d.get("endereco"),
         d.get("numero"), d.get("bairro"), d.get("cidade"), d.get("estado"),
         d.get("observacoes"), float(d.get("limite_credito") or 0), d.get("data_nascimento") or None, _sexo(d), now()),
        commit=True,
    )
    registrar_log(session["user_id"], "criar_cliente", d.get("nome"))
    return jsonify({"ok": True, "id": res["_lastid"]}), 201


@clientes_bp.route("/api/clientes/<int:cid>", methods=["PUT"])
@login_obrigatorio
def editar(cid):
    d = request.get_json(force=True)
    query(
        "UPDATE clientes SET tipo=?, cpf_cnpj=?, nome=?, telefone=?, whatsapp=?, "
        "email=?, cep=?, endereco=?, numero=?, bairro=?, cidade=?, estado=?, "
        "observacoes=?, limite_credito=?, data_nascimento=?, sexo=? WHERE id=?",
        (d.get("tipo", "PF"), d.get("cpf_cnpj"), d.get("nome"), d.get("telefone"),
         d.get("whatsapp"), d.get("email"), d.get("cep"), d.get("endereco"),
         d.get("numero"), d.get("bairro"), d.get("cidade"), d.get("estado"),
         d.get("observacoes"), float(d.get("limite_credito") or 0), d.get("data_nascimento") or None, _sexo(d), cid),
        commit=True,
    )
    registrar_log(session["user_id"], "editar_cliente", str(cid))
    return jsonify({"ok": True})


@clientes_bp.route("/api/clientes/<int:cid>", methods=["DELETE"])
@login_obrigatorio
def excluir(cid):
    query("DELETE FROM clientes WHERE id=?", (cid,), commit=True)
    registrar_log(session["user_id"], "excluir_cliente", str(cid))
    return jsonify({"ok": True})


@clientes_bp.route("/api/clientes/<int:cid>/credito", methods=["GET"])
@login_obrigatorio
def situacao_credito(cid):
    """
    Retorna a situação de crédito do cliente:
    limite, saldo devedor, crédito disponível e se atingiu o limite.
    Usado pela OS e pelo financeiro antes de criar novas contas.
    """
    c = query("SELECT id, nome, limite_credito FROM clientes WHERE id=?",
              (cid,), fetchone=True)
    if not c:
        return jsonify({"erro": "Cliente não encontrado"}), 404
    limite = float(c.get("limite_credito") or 0)
    r = query(
        "SELECT COALESCE(SUM(valor),0) AS saldo FROM financeiro "
        "WHERE cliente_id=? AND tipo='receber' AND status IN ('aberto','atrasado','parcial')",
        (cid,), fetchone=True)
    saldo = round(float(r["saldo"] or 0), 2)
    disponivel = round(max(limite - saldo, 0), 2) if limite > 0 else None
    return jsonify({
        "cliente_id": cid,
        "nome": c["nome"],
        "limite_credito": limite,
        "saldo_devedor": saldo,
        "credito_disponivel": disponivel,
        "tem_limite": limite > 0,
        "limite_atingido": limite > 0 and saldo >= limite,
        "limite_proximo": limite > 0 and saldo >= (limite * 0.8),  # >= 80% usado
    })


# =========================================================================
# ANIVERSARIANTES
# =========================================================================

@clientes_bp.route("/api/clientes/aniversariantes", methods=["GET"])
@login_obrigatorio
def aniversariantes():
    """
    Retorna clientes que fazem aniversário hoje ou nos próximos N dias.
    Requer campo data_nascimento preenchido.
    """
    dias = int(request.args.get("dias", 0))  # 0 = só hoje, 7 = próximos 7 dias
    from datetime import date, timedelta

    hoje = date.today()
    lista = query(
        "SELECT id, nome, telefone, whatsapp, email, data_nascimento, parabens_enviado_ano "
        "FROM clientes WHERE data_nascimento IS NOT NULL AND data_nascimento != '' "
        "ORDER BY nome")

    aniversariantes = []
    for c in lista:
        try:
            dn = c["data_nascimento"][:10]  # YYYY-MM-DD
            mes_dia = dn[5:]  # MM-DD
            # Compara só mês e dia
            for delta in range(dias + 1):
                alvo = hoje + timedelta(days=delta)
                alvo_str = alvo.strftime("%m-%d")
                if mes_dia == alvo_str:
                    ano_nasc = int(dn[:4])
                    idade = alvo.year - ano_nasc
                    c["idade"] = idade
                    c["dias_para_aniversario"] = delta
                    c["data_aniversario"] = alvo.isoformat()
                    c["parabens_enviado"] = c.get("parabens_enviado_ano") == alvo.year
                    aniversariantes.append(c)
                    break
        except Exception:
            continue

    aniversariantes.sort(key=lambda x: x["dias_para_aniversario"])
    return jsonify({"dados": aniversariantes, "total": len(aniversariantes)})


@clientes_bp.route("/api/clientes/<int:cid>/parabens", methods=["POST"])
@login_obrigatorio
def enviar_parabens(cid):
    """Envia email de parabéns via SMTP para o cliente (botão do Dashboard)."""
    from api.configuracoes import obter_config

    c = query("SELECT * FROM clientes WHERE id=?", (cid,), fetchone=True)
    if not c:
        return jsonify({"erro": "Cliente não encontrado"}), 404

    email_dest = ((request.get_json(silent=True) or {}).get("email") or c.get("email") or "").strip()
    if not email_dest:
        return jsonify({"erro": "Cliente sem email cadastrado"}), 400

    cfg = obter_config()
    smtp = _smtp_cfg(cfg)
    if not smtp:
        return jsonify({"erro": "Configure o SMTP em Configurações"}), 400

    hoje = _agora_br().date()
    try:
        srv = _abrir_smtp(smtp)
        srv.sendmail(smtp["remetente"], [email_dest],
                     _email_parabens(cfg, smtp, c, email_dest, hoje).as_string())
        srv.quit()
    except Exception as e:
        return jsonify({"erro": f"Falha ao enviar email: {e}"}), 500

    # Marca o ano para o envio automático não mandar de novo hoje
    query("UPDATE clientes SET parabens_enviado_ano=? WHERE id=?", (hoje.year, cid), commit=True)
    _registrar_comunicacao_parabens(cid, email_dest, session.get("user_id"), automatico=False)
    registrar_log(session["user_id"], "parabens_email", f"cliente={cid}")
    return jsonify({"ok": True, "enviado_para": email_dest})



# =========================================================================
# HISTÓRICO DE COMUNICAÇÕES
# =========================================================================

@clientes_bp.route("/api/clientes/<int:cid>/comunicacoes", methods=["GET"])
@login_obrigatorio
def listar_comunicacoes(cid):
    lista = query(
        "SELECT cc.*, u.nome AS usuario_nome "
        "FROM clientes_comunicacoes cc "
        "LEFT JOIN usuarios u ON u.id=cc.usuario_id "
        "WHERE cc.cliente_id=? ORDER BY cc.id DESC", (cid,))
    return jsonify({"dados": lista, "total": len(lista)})


@clientes_bp.route("/api/clientes/<int:cid>/comunicacoes", methods=["POST"])
@login_obrigatorio
def registrar_comunicacao(cid):
    d = request.get_json(force=True)
    canal = d.get("canal", "outro")
    if not d.get("descricao"):
        return jsonify({"erro": "Descrição é obrigatória"}), 400
    query(
        "INSERT INTO clientes_comunicacoes (cliente_id, canal, assunto, descricao, usuario_id, criado_em) "
        "VALUES (?,?,?,?,?,?)",
        (cid, canal, d.get("assunto",""), d.get("descricao"), session["user_id"], now()),
        commit=True)
    registrar_log(session["user_id"], "comunicacao_cliente", f"cliente={cid} canal={canal}")
    return jsonify({"ok": True}), 201


@clientes_bp.route("/api/clientes/comunicacoes/<int:mid>", methods=["DELETE"])
@login_obrigatorio
def excluir_comunicacao(mid):
    query("DELETE FROM clientes_comunicacoes WHERE id=?", (mid,), commit=True)
    return jsonify({"ok": True})


# =========================================================================
# PARABÉNS POR EMAIL — funções comuns ao envio manual e ao automático
# =========================================================================
from datetime import datetime as _dt, timedelta as _td, timezone as _tz

# Horário de Brasília (o Brasil não tem horário de verão desde 2019). O servidor
# no Railway roda em UTC, então "9h" precisa ser calculado neste fuso.
FUSO_BR = _tz(_td(hours=-3))
HORA_ENVIO_PARABENS = 9          # a partir das 9h (Brasília)
INTERVALO_VERIFICACAO = 30 * 60  # confere a cada 30 min (reenvia o que faltou após um restart)


def _agora_br():
    return _dt.now(FUSO_BR)


def _smtp_cfg(cfg):
    """Dados do SMTP das Configurações, ou None se não estiver configurado."""
    host = (cfg.get("smtp_host") or "").strip()
    usuario = (cfg.get("smtp_usuario") or "").strip()
    senha = (cfg.get("smtp_senha") or "").strip()
    if not host or not usuario or not senha:
        return None
    return {
        "host": host, "porta": int(cfg.get("smtp_porta") or 587),
        "usuario": usuario, "senha": senha,
        "ssl": str(cfg.get("smtp_ssl", "")).lower() in ("1", "true", "sim"),
        "remetente": cfg.get("smtp_email_remetente") or usuario,
        "nome_remetente": cfg.get("smtp_nome_remetente") or cfg.get("empresa_nome") or "Oficina",
    }


def _abrir_smtp(s):
    import smtplib
    srv = smtplib.SMTP_SSL(s["host"], s["porta"], timeout=15) if s["ssl"] \
        else smtplib.SMTP(s["host"], s["porta"], timeout=15)
    if not s["ssl"]:
        srv.starttls()
    srv.login(s["usuario"], s["senha"])
    return srv


def _email_parabens(cfg, smtp, cliente, email_dest, hoje):
    """Monta a mensagem de parabéns (mesmo layout no manual e no automático)."""
    from email.mime.text import MIMEText
    from email.mime.multipart import MIMEMultipart
    from html import escape

    empresa = escape(cfg.get("empresa_nome") or "Oficina")
    tel = escape(cfg.get("empresa_telefone") or "")
    nome = escape(((cliente.get("nome") or "").split() or ["Cliente"])[0].title())
    idade = None
    try:
        idade = hoje.year - int(str(cliente.get("data_nascimento") or "")[:4])
    except ValueError:
        pass
    frase_idade = (f"Neste dia especial em que você completa <strong>{idade} anos</strong>,<br>"
                   if idade and 0 < idade < 120 else "Neste dia especial, ")

    html = f"""<div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto">
      <div style="background:linear-gradient(135deg,#0d9488,#0f766e);padding:30px 24px;
        border-radius:12px 12px 0 0;text-align:center">
        <div style="font-size:3rem;margin-bottom:8px">🎂</div>
        <h2 style="color:#fff;margin:0;font-size:1.4rem">Feliz Aniversário, {nome}!</h2>
        <p style="color:#ccfbf1;margin:6px 0 0">De toda a equipe da {empresa}</p>
      </div>
      <div style="background:#fff;padding:28px 24px;border:1px solid #e0e0e0;
        border-top:none;border-radius:0 0 12px 12px;text-align:center">
        <p style="font-size:1.05rem;color:#333;line-height:1.7">
          {frase_idade}gostaríamos de desejar muita saúde, alegria e prosperidade!<br>
          Obrigado por confiar em nossos serviços. É sempre um prazer atendê-lo(a)! 🚗✨
        </p>
        {f'<p style="margin-top:16px;color:#555">Qualquer necessidade, estamos à disposição:<br><strong>{tel}</strong></p>' if tel else ""}
        <hr style="border:none;border-top:1px solid #eee;margin:20px 0">
        <p style="font-size:11px;color:#aaa">{empresa} — {hoje.strftime("%d/%m/%Y")}</p>
      </div>
    </div>"""

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"🎂 Feliz Aniversário, {nome}! — {cfg.get('empresa_nome') or 'Oficina'}"
    msg["From"] = f"{smtp['nome_remetente']} <{smtp['remetente']}>"
    msg["To"] = email_dest
    msg.attach(MIMEText(html, "html", "utf-8"))
    return msg


def _registrar_comunicacao_parabens(cid, email, usuario_id, automatico, erro=None):
    """Deixa o envio no histórico de comunicações do cliente."""
    assunto = "Parabéns por email" + (" (automático)" if automatico else "")
    descricao = (f"Falha ao enviar para {email}: {erro}" if erro
                 else f"Email de aniversário enviado para {email}")
    query("INSERT INTO clientes_comunicacoes (cliente_id, canal, assunto, descricao, usuario_id, criado_em) "
          "VALUES (?,?,?,?,?,?)", (cid, "email", assunto, descricao, usuario_id, now()), commit=True)


# =========================================================================
# ENVIO AUTOMÁTICO DE PARABÉNS
# =========================================================================

def _datas_aniversario_hoje(hoje):
    """MM-DD que fazem aniversário hoje (29/02 comemora em 28/02 em ano não bissexto)."""
    datas = [hoje.strftime("%m-%d")]
    bissexto = hoje.year % 4 == 0 and (hoje.year % 100 != 0 or hoje.year % 400 == 0)
    if datas[0] == "02-28" and not bissexto:
        datas.append("02-29")
    return datas


def _disparar_parabens():
    """
    Envia o email de parabéns aos aniversariantes de hoje que ainda não
    receberam neste ano. Pode ser chamada várias vezes ao dia: cada cliente é
    "reservado" com um UPDATE atômico em parabens_enviado_ano antes do envio,
    então não há email duplicado (nem com dois processos rodando).
    Retorna um resumo {enviados, falhas, motivo}.
    """
    import smtplib
    from api.configuracoes import obter_config
    cfg = obter_config()
    if str(cfg.get("parabens_auto", "1")) == "0":
        return {"enviados": 0, "falhas": 0, "motivo": "desativado"}
    agora = _agora_br()
    if agora.hour < HORA_ENVIO_PARABENS:
        return {"enviados": 0, "falhas": 0, "motivo": "antes do horário"}
    smtp = _smtp_cfg(cfg)
    if not smtp:
        return {"enviados": 0, "falhas": 0, "motivo": "SMTP não configurado"}

    hoje = agora.date()
    datas = _datas_aniversario_hoje(hoje)
    pendentes = query(
        "SELECT id, nome, email, data_nascimento, parabens_enviado_ano FROM clientes "
        "WHERE email IS NOT NULL AND email != '' "
        "AND data_nascimento IS NOT NULL AND data_nascimento != '' "
        f"AND SUBSTR(data_nascimento, 6, 5) IN ({','.join('?' * len(datas))}) "
        "AND (parabens_enviado_ano IS NULL OR parabens_enviado_ano < ?)",
        (*datas, hoje.year))
    if not pendentes:
        return {"enviados": 0, "falhas": 0, "motivo": "nenhum pendente"}

    try:
        srv = _abrir_smtp(smtp)
    except Exception as e:
        # Servidor de email fora: nada é marcado, tenta de novo na próxima verificação
        print(f"[PARABÉNS] Erro SMTP: {e}")
        return {"enviados": 0, "falhas": 0, "motivo": f"erro SMTP: {e}"}

    enviados = falhas = 0
    try:
        for c in pendentes:
            reserva = query(
                "UPDATE clientes SET parabens_enviado_ano=? WHERE id=? "
                "AND (parabens_enviado_ano IS NULL OR parabens_enviado_ano < ?)",
                (hoje.year, c["id"], hoje.year), commit=True)
            if not reserva.get("rowcount"):
                continue  # outro processo já enviou
            email = c["email"].strip()
            try:
                srv.sendmail(smtp["remetente"], [email],
                             _email_parabens(cfg, smtp, c, email, hoje).as_string())
                _registrar_comunicacao_parabens(c["id"], email, None, automatico=True)
                enviados += 1
            except smtplib.SMTPServerDisconnected as e:
                # Conexão caiu: desfaz a reserva e para; a próxima verificação retoma
                query("UPDATE clientes SET parabens_enviado_ano=? WHERE id=?",
                      (c.get("parabens_enviado_ano"), c["id"]), commit=True)
                print(f"[PARABÉNS] Conexão SMTP caiu: {e}")
                break
            except Exception as e:
                # Fica marcado mesmo com falha (ex.: email inválido) para não
                # tentar a cada 30 min; a falha aparece no histórico do cliente.
                _registrar_comunicacao_parabens(c["id"], email, None, automatico=True, erro=e)
                falhas += 1
    finally:
        try:
            srv.quit()
        except Exception:
            pass
    print(f"[PARABÉNS] {hoje}: {enviados} enviado(s), {falhas} falha(s)")
    return {"enviados": enviados, "falhas": falhas, "motivo": "ok"}


def _enviar_parabens_automatico():
    """Thread que confere os aniversariantes a cada 30 min (envia a partir das 9h)."""
    import threading, time

    def _loop():
        time.sleep(60)  # deixa o servidor terminar de subir
        while True:
            try:
                _disparar_parabens()
            except Exception as e:
                print(f"[PARABÉNS] Erro: {e}")
            time.sleep(INTERVALO_VERIFICACAO)

    threading.Thread(target=_loop, daemon=True, name="parabens-diario").start()


# Inicia o agendador automático junto com o módulo
_enviar_parabens_automatico()
