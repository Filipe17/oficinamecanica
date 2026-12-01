"""
push.py — Notificações push no navegador e no celular (Web Push com VAPID).

Cada aparelho em que o usuário ativa as notificações vira uma "inscrição"
(endpoint + chaves) guardada em push_inscricoes. Quando acontece um evento
(OS atribuída ao mecânico, orçamento aprovado, diagnóstico, orçamento
finalizado), o sistema chama notificar(...) e o aviso chega mesmo com o
sistema fechado — no PC (Chrome/Edge) e no celular (Android; no iPhone só com
o app instalado na tela de início).

Chaves VAPID: usa VAPID_PRIVATE_KEY (PEM) do ambiente, se houver; senão gera
um par na primeira vez e guarda em Configurações (push_vapid_privada).
O envio roda em segundo plano: nunca atrasa nem derruba a requisição.
"""
import base64
import json
import threading

from flask import Blueprint, request, jsonify, session

from database.database import query, now
from api.usuarios import login_obrigatorio

push_bp = Blueprint("push", __name__)

_trava = threading.Lock()
_vapid_cache = {}


# -------------------------------------------------------------------------
# Chaves VAPID
# -------------------------------------------------------------------------
def _cfg(chave):
    r = query("SELECT valor FROM configuracoes WHERE chave=?", (chave,), fetchone=True)
    return (r or {}).get("valor") or ""


def _salvar_cfg(chave, valor):
    if query("SELECT id FROM configuracoes WHERE chave=?", (chave,), fetchone=True):
        query("UPDATE configuracoes SET valor=? WHERE chave=?", (valor, chave), commit=True)
    else:
        query("INSERT INTO configuracoes (chave, valor) VALUES (?,?)", (chave, valor), commit=True)


def _vapid():
    """Objeto Vapid (chave privada) e a chave pública em base64url para o navegador."""
    if _vapid_cache:
        return _vapid_cache["vapid"], _vapid_cache["publica"]
    import os
    from py_vapid import Vapid
    from cryptography.hazmat.primitives import serialization
    with _trava:
        if _vapid_cache:
            return _vapid_cache["vapid"], _vapid_cache["publica"]
        pem = (os.getenv("VAPID_PRIVATE_KEY") or "").replace("\\n", "\n").strip() or _cfg("push_vapid_privada")
        if pem:
            v = Vapid.from_pem(pem.encode())
        else:
            v = Vapid()
            v.generate_keys()
            pem = v.private_pem().decode()
            _salvar_cfg("push_vapid_privada", pem)
        bruto = v.public_key.public_bytes(serialization.Encoding.X962,
                                          serialization.PublicFormat.UncompressedPoint)
        publica = base64.urlsafe_b64encode(bruto).decode().rstrip("=")
        _vapid_cache.update(vapid=v, publica=publica)
        return v, publica


def _contato():
    """'sub' do VAPID: e-mail da empresa ou o endereço do sistema."""
    email = (_cfg("empresa_email") or "").strip()
    if email and "@" in email:
        return "mailto:" + email
    origem = _cfg("push_origem")
    return origem if origem.startswith("https://") else "https://localhost"   # só em testes locais


# -------------------------------------------------------------------------
# Envio
# -------------------------------------------------------------------------
def _enviar(inscricoes, carga):
    from pywebpush import webpush, WebPushException
    try:
        vapid, _ = _vapid()
    except Exception as e:
        print("[push] sem chave VAPID:", e)
        return
    sub = _contato()
    for i in inscricoes:
        info = {"endpoint": i["endpoint"], "keys": {"p256dh": i["p256dh"], "auth": i["auth"]}}
        try:
            webpush(info, data=json.dumps(carga, ensure_ascii=False), vapid_private_key=vapid,
                    vapid_claims={"sub": sub}, ttl=86400, timeout=10)
            query("UPDATE push_inscricoes SET ultimo_envio=? WHERE id=?", (now(), i["id"]), commit=True)
        except WebPushException as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status in (404, 410):     # aparelho desinscrito ou expirado: remove
                query("DELETE FROM push_inscricoes WHERE id=?", (i["id"],), commit=True)
            else:
                print("[push] falha ao enviar:", status, str(e)[:200])
        except Exception as e:
            print("[push] erro:", str(e)[:200])


def notificar(titulo, corpo, url="/sistema/", usuarios=None, perfis=None, exceto=None, tag=None):
    """
    Manda a notificação para os aparelhos dos usuários indicados (ids) e/ou de
    todos os usuários ativos dos perfis indicados. 'exceto' tira quem causou o
    evento (não faz sentido avisar a própria pessoa). Nunca levanta erro.
    """
    try:
        filtros, params = [], []
        ids = [int(u) for u in (usuarios or []) if u]
        if ids:
            filtros.append(f"u.id IN ({','.join('?' * len(ids))})")
            params += ids
        if perfis:
            filtros.append(f"u.perfil IN ({','.join('?' * len(perfis))})")
            params += list(perfis)
        if not filtros:
            return
        sql = ("SELECT p.id, p.endpoint, p.p256dh, p.auth FROM push_inscricoes p "
               "JOIN usuarios u ON u.id=p.usuario_id "
               f"WHERE u.ativo=1 AND ({' OR '.join(filtros)})")
        if exceto:
            sql += " AND u.id<>?"
            params.append(int(exceto))
        inscricoes = query(sql, tuple(params))
        if not inscricoes:
            return
        carga = {"titulo": titulo, "corpo": corpo, "url": url, "tag": tag or url}
        threading.Thread(target=_enviar, args=(inscricoes, carga), daemon=True).start()
    except Exception as e:
        print("[push] não foi possível preparar o envio:", str(e)[:200])


def _resumo_os(oid):
    o = query("SELECT o.numero, o.eh_orcamento, o.mecanico_id, c.nome AS cliente, v.placa, v.modelo "
              "FROM ordens_servico o LEFT JOIN clientes c ON c.id=o.cliente_id "
              "LEFT JOIN veiculos v ON v.id=o.veiculo_id WHERE o.id=?", (oid,), fetchone=True) or {}
    veic = " ".join(x for x in (o.get("modelo"), o.get("placa")) if x)
    texto = " — ".join(x for x in (o.get("cliente"), veic) if x)
    return o, texto


def evento_os(tipo, oid, autor=None, mecanico_id=None):
    """Eventos da OS/orçamento que geram notificação push."""
    try:
        o, texto = _resumo_os(oid)
        if not o:
            return
        num = o.get("numero") or str(oid)
        if tipo == "atribuida":
            notificar(f"Nova OS para você: {num}", texto or "Abra o sistema para ver os detalhes.",
                      f"/sistema/ordem_servico?abrir={oid}", usuarios=[mecanico_id], exceto=autor,
                      tag=f"os-{oid}")
        elif tipo == "orcamento_aprovado":
            destino = {"usuarios": [o["mecanico_id"]]} if o.get("mecanico_id") else {"perfis": ["mecanico"]}
            notificar(f"Orçamento aprovado: {num}", (texto + " — " if texto else "") + "o cliente aprovou.",
                      f"/sistema/orcamentos?abrir={oid}", exceto=autor, tag=f"orc-{oid}", **destino)
        elif tipo == "diagnostico":
            notificar(f"Diagnóstico registrado: {num}", texto or "O mecânico preencheu o diagnóstico.",
                      f"/sistema/ordem_servico?abrir={oid}", perfis=["administrador", "gerente", "atendente"],
                      exceto=autor, tag=f"diag-{oid}")
        elif tipo == "orcamento_finalizado":
            if o.get("mecanico_id"):
                notificar(f"Orçamento finalizado: {num}", (texto + " — " if texto else "") + "pode fechar a OS.",
                          f"/sistema/ordem_servico?abrir={oid}", usuarios=[o["mecanico_id"]], exceto=autor,
                          tag=f"fin-{oid}")
    except Exception as e:
        print("[push] evento falhou:", str(e)[:200])


def _resumo_agendamento(aid):
    a = query("SELECT a.*, c.nome AS cliente, v.placa, v.modelo, s.descricao AS servico "
              "FROM agendamentos a LEFT JOIN clientes c ON c.id=a.cliente_id "
              "LEFT JOIN veiculos v ON v.id=a.veiculo_id LEFT JOIN servicos s ON s.id=a.servico_id "
              "WHERE a.id=?", (aid,), fetchone=True) or {}
    if not a:
        return a, "", ""
    d = str(a.get("data") or "")[:10]
    quando = (f"{d[8:10]}/{d[5:7]}" if len(d) == 10 else d) + (f" às {a['hora']}" if a.get("hora") else "")
    veic = " ".join(x for x in (a.get("modelo"), a.get("placa")) if x)
    texto = " — ".join(x for x in (a.get("cliente"), veic, a.get("servico") or a.get("descricao")) if x)
    return a, quando, texto


def evento_agendamento(tipo, aid, autor=None, antes=None):
    """
    Avisa o mecânico do agendamento: novo (ou passado para ele), remarcado,
    confirmado ou cancelado. 'antes' é o registro antes da edição.
    """
    try:
        a, quando, texto = _resumo_agendamento(aid)
        if not a or not a.get("mecanico_id"):
            return
        mec, url, tag = a["mecanico_id"], "/sistema/agendamentos", f"agenda-{aid}"
        antes = antes or {}
        if tipo == "salvo":
            if str(antes.get("mecanico_id") or "") != str(mec):
                tipo = "novo"
            elif a.get("status") != antes.get("status") and a.get("status") in ("confirmado", "cancelado"):
                tipo = a["status"]
            elif (a.get("data"), a.get("hora")) != (antes.get("data"), antes.get("hora")):
                tipo = "remarcado"
            else:
                return
        titulos = {"novo": f"Novo agendamento: {quando}", "remarcado": f"Agendamento remarcado: {quando}",
                   "confirmado": f"Cliente confirmou: {quando}", "cancelado": f"Agendamento cancelado: {quando}"}
        if tipo in titulos:
            notificar(titulos[tipo], texto or "Abra a agenda para ver os detalhes.", url,
                      usuarios=[mec], exceto=autor, tag=tag)
    except Exception as e:
        print("[push] agendamento falhou:", str(e)[:200])


def lembrar_agendamentos(minutos=60):
    """
    Push de lembrete para os agendamentos que começam na próxima hora
    (horário de Brasília). Vai para o mecânico; sem mecânico, para a recepção.
    Cada agendamento é lembrado uma vez só.
    """
    from datetime import datetime, timedelta, timezone
    agora = datetime.now(timezone(timedelta(hours=-3))).replace(tzinfo=None)
    limite = agora + timedelta(minutes=minutos)
    lista = query("SELECT id, data, hora, mecanico_id FROM agendamentos WHERE data=? AND status IN ('agendado','confirmado') "
                  "AND hora IS NOT NULL AND hora<>'' AND (lembrete_enviado IS NULL OR lembrete_enviado='')",
                  (agora.date().isoformat(),))
    enviados = 0
    for ag in lista:
        try:
            inicio = datetime.fromisoformat(f"{str(ag['data'])[:10]} {str(ag['hora'])[:5]}")
        except ValueError:
            continue
        if not (agora <= inicio <= limite):
            continue
        a, quando, texto = _resumo_agendamento(ag["id"])
        faltam = max(1, int((inicio - agora).total_seconds() // 60))
        destino = {"usuarios": [ag["mecanico_id"]]} if ag.get("mecanico_id") else {"perfis": ["administrador", "gerente", "atendente"]}
        notificar(f"Daqui a {faltam} min: agendamento às {str(ag['hora'])[:5]}", texto or "Veja a agenda.",
                  "/sistema/agendamentos", tag=f"lembrete-{ag['id']}", **destino)
        query("UPDATE agendamentos SET lembrete_enviado=? WHERE id=?", (now(), ag["id"]), commit=True)
        enviados += 1
    return enviados


def _iniciar_lembretes():
    import time
    def _loop():
        time.sleep(120)
        while True:
            try:
                lembrar_agendamentos()
            except Exception as e:
                print("[push] lembrete de agendamento falhou:", str(e)[:200])
            time.sleep(300)      # confere a cada 5 minutos
    threading.Thread(target=_loop, daemon=True, name="lembrete-agenda").start()


_iniciar_lembretes()


# -------------------------------------------------------------------------
# Rotas
# -------------------------------------------------------------------------
@push_bp.route("/api/push/chave", methods=["GET"])
@login_obrigatorio
def chave_publica():
    try:
        _, publica = _vapid()
    except Exception as e:
        return jsonify({"erro": f"Notificações indisponíveis: {e}"}), 500
    return jsonify({"chave": publica})


@push_bp.route("/api/push/inscrever", methods=["POST"])
@login_obrigatorio
def inscrever():
    d = request.get_json(silent=True) or {}
    endpoint = (d.get("endpoint") or "").strip()
    chaves = d.get("keys") or {}
    if not endpoint.startswith("https://") or not chaves.get("p256dh") or not chaves.get("auth"):
        return jsonify({"erro": "Inscrição inválida"}), 400
    navegador = (request.headers.get("User-Agent") or "")[:300]
    if query("SELECT id FROM push_inscricoes WHERE endpoint=?", (endpoint,), fetchone=True):
        # Mesmo aparelho: passa a ser do usuário que está logado agora
        query("UPDATE push_inscricoes SET usuario_id=?, p256dh=?, auth=?, navegador=? WHERE endpoint=?",
              (session["user_id"], chaves["p256dh"], chaves["auth"], navegador, endpoint), commit=True)
    else:
        query("INSERT INTO push_inscricoes (usuario_id, endpoint, p256dh, auth, navegador, criado_em) "
              "VALUES (?,?,?,?,?,?)",
              (session["user_id"], endpoint, chaves["p256dh"], chaves["auth"], navegador, now()), commit=True)
    origem = (request.headers.get("Origin") or "").strip()
    if origem.startswith("https://") and _cfg("push_origem") != origem:
        _salvar_cfg("push_origem", origem)
    return jsonify({"ok": True})


@push_bp.route("/api/push/cancelar", methods=["POST"])
@login_obrigatorio
def cancelar():
    endpoint = ((request.get_json(silent=True) or {}).get("endpoint") or "").strip()
    if endpoint:
        query("DELETE FROM push_inscricoes WHERE endpoint=? AND usuario_id=?",
              (endpoint, session["user_id"]), commit=True)
    return jsonify({"ok": True})


@push_bp.route("/api/push/status", methods=["POST"])
@login_obrigatorio
def status():
    """Diz se este aparelho (endpoint) está inscrito para o usuário logado."""
    endpoint = ((request.get_json(silent=True) or {}).get("endpoint") or "").strip()
    ativo = bool(endpoint) and bool(query(
        "SELECT id FROM push_inscricoes WHERE endpoint=? AND usuario_id=?",
        (endpoint, session["user_id"]), fetchone=True))
    total = query("SELECT COUNT(*) AS n FROM push_inscricoes WHERE usuario_id=?",
                  (session["user_id"],), fetchone=True)["n"]
    return jsonify({"ativo": ativo, "aparelhos": total})


@push_bp.route("/api/push/teste", methods=["POST"])
@login_obrigatorio
def teste():
    if not query("SELECT id FROM push_inscricoes WHERE usuario_id=? LIMIT 1",
                 (session["user_id"],), fetchone=True):
        return jsonify({"erro": "Ative as notificações neste aparelho primeiro"}), 400
    notificar("Notificações ativadas ✅", "É assim que os avisos do sistema vão aparecer.",
              "/sistema/", usuarios=[session["user_id"]], tag="teste")
    return jsonify({"ok": True})
