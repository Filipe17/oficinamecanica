"""
suporte.py — OS de Suporte ao Sistema (ponte com o SysAdmin da DevSystem).

A oficina abre OS de suporte, desenvolvimento, financeiro, RH etc. para a
DevSystem. Elas ficam guardadas no SysAdmin (outro sistema, em outra rede):
este módulo só repassa os pedidos para lá, autenticado pela chave do cliente.

    Configurações → Suporte DevSystem:
        suporte_url    endereço do SysAdmin (ex.: https://sysadmin.exemplo.com)
        suporte_token  chave de integração gerada no SysAdmin (fica mascarada)

A chave nunca vai para o navegador: quem conversa com o SysAdmin é o servidor.
"""
import json
import urllib.error
import urllib.request

from flask import Blueprint, request, jsonify, session

from database.database import query, registrar_log
from api.usuarios import login_obrigatorio

suporte_bp = Blueprint("suporte", __name__)

TIMEOUT = 15


def _cfg():
    linhas = query("SELECT chave, valor FROM configuracoes WHERE chave IN ('suporte_url','suporte_token')")
    c = {l["chave"]: (l["valor"] or "").strip() for l in linhas}
    return c.get("suporte_url", "").rstrip("/"), c.get("suporte_token", "")


class ErroSuporte(Exception):
    def __init__(self, msg, status=502):
        super().__init__(msg)
        self.status = status


def _chamar(metodo, caminho, corpo=None):
    """Chama a API de integração do SysAdmin e devolve o JSON."""
    url, token = _cfg()
    if not url or not token:
        raise ErroSuporte("O suporte ainda não foi configurado. Peça ao administrador para preencher "
                          "Configurações → Suporte DevSystem.", 409)
    if not url.startswith(("https://", "http://")):
        raise ErroSuporte("Endereço do suporte inválido (deve começar com https://).", 409)
    dados = json.dumps(corpo).encode("utf-8") if corpo is not None else None
    req = urllib.request.Request(url + "/api/integracao" + caminho, data=dados, method=metodo, headers={
        "Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json",
        "User-Agent": "DevSystem-Oficina/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("msg")
        except Exception:
            msg = None
        if e.code == 401:
            raise ErroSuporte("A chave do suporte não foi aceita. Confira em Configurações → Suporte DevSystem.", 409)
        raise ErroSuporte(msg or f"O suporte respondeu com erro ({e.code}).", e.code if e.code < 500 else 502)
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ErroSuporte("Não foi possível falar com o suporte agora. Tente de novo em instantes.", 503)


def _resposta(fn):
    try:
        return jsonify(fn())
    except ErroSuporte as e:
        return jsonify({"erro": str(e)}), e.status


def _usuario():
    u = query("SELECT nome, email FROM usuarios WHERE id=?", (session.get("user_id"),), fetchone=True) or {}
    return u.get("nome") or session.get("nome") or "", u.get("email") or ""


@suporte_bp.route("/api/suporte/status", methods=["GET"])
@login_obrigatorio
def status():
    url, token = _cfg()
    if not url or not token:
        return jsonify({"configurado": False})
    try:
        r = _chamar("GET", "/ping")
        return jsonify({"configurado": True, "conectado": True, "cliente": r.get("cliente")})
    except ErroSuporte as e:
        return jsonify({"configurado": True, "conectado": False, "erro": str(e)})


@suporte_bp.route("/api/suporte/departamentos", methods=["GET"])
@login_obrigatorio
def departamentos():
    return _resposta(lambda: _chamar("GET", "/departamentos"))


@suporte_bp.route("/api/suporte/chamados", methods=["GET"])
@login_obrigatorio
def listar():
    return _resposta(lambda: _chamar("GET", "/chamados"))


@suporte_bp.route("/api/suporte/chamados", methods=["POST"])
@login_obrigatorio
def criar():
    d = request.get_json(silent=True) or {}
    nome, email = _usuario()
    corpo = {"departamento_id": d.get("departamento_id"), "titulo": d.get("titulo"), "descricao": d.get("descricao"),
             "prioridade": d.get("prioridade") or "normal", "anexos": (d.get("anexos") or [])[:3],
             "solicitante_nome": nome, "solicitante_email": email, "sistema": "Oficina"}

    def enviar():
        r = _chamar("POST", "/chamados", corpo)
        registrar_log(session["user_id"], "suporte_os_aberta", f"OS #{r.get('id')}: {(d.get('titulo') or '')[:60]}")
        return r
    return _resposta(enviar)


@suporte_bp.route("/api/suporte/chamados/<int:chid>", methods=["GET"])
@login_obrigatorio
def detalhe(chid):
    return _resposta(lambda: _chamar("GET", f"/chamados/{chid}"))


@suporte_bp.route("/api/suporte/chamados/<int:chid>/mensagens", methods=["POST"])
@login_obrigatorio
def responder(chid):
    d = request.get_json(silent=True) or {}
    nome, _ = _usuario()
    return _resposta(lambda: _chamar("POST", f"/chamados/{chid}/mensagens",
                                     {"texto": d.get("texto"), "anexos": (d.get("anexos") or [])[:3], "autor_nome": nome}))
