"""
usuarios.py — Autenticação, sessão e gestão de usuários.

Camadas:
    Rotas (Flask Blueprint)  ->  Regras de negócio (funções _*)  ->  database.py

Autenticação por sessão (cookie assinado do Flask). O front envia/recebe JSON
via fetch(). O decorador @login_obrigatorio protege rotas; @perfil_permitido
restringe por nível de acesso (administrador, gerente, etc.).
"""

from functools import wraps
from flask import Blueprint, request, jsonify, session
from werkzeug.security import check_password_hash, generate_password_hash

from database.database import query, now, registrar_log, buscar_usuario_login

usuarios_bp = Blueprint("usuarios", __name__)


# -------------------------------------------------------------------------
# Decoradores de segurança (reutilizáveis por todos os módulos)
# -------------------------------------------------------------------------
def login_obrigatorio(func):
    """Bloqueia acesso a quem não está autenticado."""
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"erro": "Não autenticado"}), 401
        return func(*args, **kwargs)
    return wrapper


def perfil_permitido(*perfis):
    """
    Restringe a rota a determinados perfis.
    Administrador tem acesso total automaticamente.
    Uso: @perfil_permitido("administrador", "financeiro")
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            perfil = session.get("perfil")
            if perfil != "administrador" and perfil not in perfis:
                return jsonify({"erro": "Sem permissão para esta ação"}), 403
            return func(*args, **kwargs)
        return wrapper
    return decorator


# -------------------------------------------------------------------------
# Limite de tentativas de login (contra adivinhação de senha)
# -------------------------------------------------------------------------
# 5 erros para o mesmo usuário a partir do mesmo IP, ou 20 erros do mesmo IP,
# dentro de 15 minutos, bloqueiam por 15 minutos. O usuário é contado junto
# com o IP para que ninguém consiga trancar o admin de fora só errando a senha.
# Vale para o login do sistema e o do Caixa.
LIMITE_POR_USUARIO = 5
LIMITE_POR_IP = 20
JANELA_MINUTOS = 15
BLOQUEIO_MINUTOS = 15


def _ip_cliente():
    """
    IP real de quem acessa. Atrás do proxy do Railway ele vem no
    X-Forwarded-For, e o proxy acrescenta o IP verdadeiro no FIM da lista —
    o começo pode ter sido enviado pelo próprio atacante, então usamos o último.
    """
    xff = request.headers.get("X-Forwarded-For", "")
    return (xff.split(",")[-1].strip() if xff else request.remote_addr) or "desconhecido"


def _chaves_login(login):
    ip = _ip_cliente()
    return [f"u:{(login or '').strip().lower()}|{ip}", f"ip:{ip}"]


def login_bloqueado(login):
    """Minutos de bloqueio restantes (0 = pode tentar)."""
    from datetime import datetime
    agora = now()
    restante = 0
    for chave in _chaves_login(login):
        r = query("SELECT bloqueado_ate FROM login_tentativas WHERE chave=?", (chave,), fetchone=True)
        if r and r.get("bloqueado_ate") and r["bloqueado_ate"] > agora:
            fim = datetime.strptime(r["bloqueado_ate"], "%Y-%m-%d %H:%M:%S")
            restante = max(restante, int((fim - datetime.now()).total_seconds() // 60) + 1)
    return restante


def registrar_falha_login(login):
    from datetime import datetime, timedelta
    agora_dt = datetime.now()
    agora = agora_dt.strftime("%Y-%m-%d %H:%M:%S")
    janela = (agora_dt - timedelta(minutes=JANELA_MINUTOS)).strftime("%Y-%m-%d %H:%M:%S")
    for chave, limite in zip(_chaves_login(login), (LIMITE_POR_USUARIO, LIMITE_POR_IP)):
        r = query("SELECT id, falhas, primeira_falha FROM login_tentativas WHERE chave=?", (chave,), fetchone=True)
        if not r:
            query("INSERT INTO login_tentativas (chave, falhas, primeira_falha, bloqueado_ate) VALUES (?,?,?,?)",
                  (chave, 1, agora, None), commit=True)
            continue
        # Fora da janela: recomeça a contagem
        falhas = 1 if (r.get("primeira_falha") or "") < janela else int(r["falhas"] or 0) + 1
        primeira = agora if falhas == 1 else r["primeira_falha"]
        bloqueio = ((agora_dt + timedelta(minutes=BLOQUEIO_MINUTOS)).strftime("%Y-%m-%d %H:%M:%S")
                    if falhas >= limite else None)
        query("UPDATE login_tentativas SET falhas=?, primeira_falha=?, bloqueado_ate=? WHERE id=?",
              (0 if bloqueio else falhas, primeira, bloqueio, r["id"]), commit=True)
        if bloqueio:
            registrar_log(None, "login_bloqueado", f"{chave} por {BLOQUEIO_MINUTOS} min")


def registrar_sucesso_login(login):
    """Login certo zera a contagem do usuário (a do IP continua valendo)."""
    query("DELETE FROM login_tentativas WHERE chave=?", (_chaves_login(login)[0],), commit=True)


def resposta_bloqueio(minutos):
    return jsonify({"erro": f"Muitas tentativas de login. Tente de novo em {minutos} minuto(s)."}), 429


# -------------------------------------------------------------------------
# Regras de negócio
# -------------------------------------------------------------------------
def _autenticar(login, senha):
    """
    Valida credenciais e retorna o usuário (sem o hash) ou None.
    Aceita o nome de usuário (ex.: "admin") ou o e-mail.
    """
    u = buscar_usuario_login(login)
    if u and u.get("ativo") == 1 and check_password_hash(u["senha_hash"], senha):
        u.pop("senha_hash", None)
        return u
    return None


def _login_livre(login, uid=None):
    """True se nenhum OUTRO usuário já usa esse nome de login."""
    r = query("SELECT id FROM usuarios WHERE LOWER(usuario)=?", (login,), fetchone=True)
    return not r or r["id"] == uid


def _gerar_login(email):
    """Cria um login a partir do e-mail (joao@x.com -> joao, joao2, joao3...)."""
    base = (email or "").split("@")[0].strip().lower() or "usuario"
    login, n = base, 2
    while not _login_livre(login):
        login, n = f"{base}{n}", n + 1
    return login


# -------------------------------------------------------------------------
# Rotas de autenticação
# -------------------------------------------------------------------------
@usuarios_bp.route("/api/login", methods=["POST"])
def login():
    dados = request.get_json(force=True)
    # O campo da tela ainda se chama "email", mas recebe o usuário ou o e-mail
    login_digitado = dados.get("usuario") or dados.get("email", "")
    bloqueio = login_bloqueado(login_digitado)
    if bloqueio:
        return resposta_bloqueio(bloqueio)
    u = _autenticar(login_digitado, dados.get("senha", ""))
    if not u:
        registrar_falha_login(login_digitado)
        return jsonify({"erro": "Usuário ou senha inválidos"}), 401
    registrar_sucesso_login(login_digitado)

    # Grava a sessão
    session.permanent = bool(dados.get("lembrar"))
    session["user_id"] = u["id"]
    session["nome"] = u["nome"]
    session["perfil"] = u["perfil"]

    registrar_log(u["id"], "login", f"Usuário {u['nome']} entrou no sistema")
    return jsonify({"ok": True, "usuario": u})


@usuarios_bp.route("/api/logout", methods=["POST"])
def logout():
    uid = session.get("user_id")
    session.clear()
    if uid:
        registrar_log(uid, "logout", "Usuário saiu")
    return jsonify({"ok": True})


@usuarios_bp.route("/api/me", methods=["GET"])
def me():
    """Retorna o usuário logado — usado pelo front para validar a sessão."""
    if not session.get("user_id"):
        return jsonify({"autenticado": False}), 401
    # Importação tardia evita dependência circular com o módulo de permissões.
    from api.permissoes import permissoes_do_perfil
    return jsonify({
        "autenticado": True,
        "usuario": {
            "id": session["user_id"],
            "nome": session["nome"],
            "perfil": session["perfil"],
        },
        "permissoes": permissoes_do_perfil(session["perfil"]),
    })


# -------------------------------------------------------------------------
# CRUD de usuários (somente administrador)
# -------------------------------------------------------------------------
@usuarios_bp.route("/api/usuarios", methods=["GET"])
@login_obrigatorio
@perfil_permitido("administrador", "gerente")
def listar_usuarios():
    lista = query("SELECT id, nome, usuario, email, perfil, ativo, criado_em "
                  "FROM usuarios ORDER BY nome")
    return jsonify(lista)


@usuarios_bp.route("/api/usuarios", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador")
def criar_usuario():
    d = request.get_json(force=True)
    if not d.get("email") or not d.get("senha"):
        return jsonify({"erro": "E-mail e senha são obrigatórios"}), 400

    # Login: o informado na tela ou, se vier vazio, gerado a partir do e-mail
    login = (d.get("usuario") or "").strip().lower()
    if login:
        if not _login_livre(login):
            return jsonify({"erro": f"O usuário '{login}' já está em uso"}), 400
    else:
        login = _gerar_login(d.get("email"))

    res = query(
        "INSERT INTO usuarios (nome, usuario, email, senha_hash, perfil, ativo, criado_em) "
        "VALUES (?,?,?,?,?,?,?)",
        (d.get("nome"), login, d.get("email"),
         generate_password_hash(d["senha"]),
         d.get("perfil", "atendente"), int(d.get("ativo", 1)), now()),
        commit=True,
    )
    registrar_log(session["user_id"], "criar_usuario", d.get("email"))
    return jsonify({"ok": True, "id": res["_lastid"]}), 201


@usuarios_bp.route("/api/usuarios/<int:uid>", methods=["PUT"])
@login_obrigatorio
@perfil_permitido("administrador")
def editar_usuario(uid):
    d = request.get_json(force=True)
    # Troca o login apenas se enviado
    login = (d.get("usuario") or "").strip().lower()
    if login:
        if not _login_livre(login, uid):
            return jsonify({"erro": f"O usuário '{login}' já está em uso"}), 400
        query("UPDATE usuarios SET usuario=? WHERE id=?", (login, uid), commit=True)
    # Atualiza a senha apenas se enviada
    if d.get("senha"):
        query("UPDATE usuarios SET nome=?, email=?, perfil=?, ativo=?, senha_hash=? WHERE id=?",
              (d.get("nome"), d.get("email"), d.get("perfil"),
               int(d.get("ativo", 1)), generate_password_hash(d["senha"]), uid),
              commit=True)
    else:
        query("UPDATE usuarios SET nome=?, email=?, perfil=?, ativo=? WHERE id=?",
              (d.get("nome"), d.get("email"), d.get("perfil"),
               int(d.get("ativo", 1)), uid),
              commit=True)
    registrar_log(session["user_id"], "editar_usuario", str(uid))
    return jsonify({"ok": True})


@usuarios_bp.route("/api/usuarios/<int:uid>", methods=["DELETE"])
@login_obrigatorio
@perfil_permitido("administrador")
def excluir_usuario(uid):
    # Desativa em vez de apagar (mantém histórico/logs íntegros)
    query("UPDATE usuarios SET ativo=0 WHERE id=?", (uid,), commit=True)
    registrar_log(session["user_id"], "desativar_usuario", str(uid))
    return jsonify({"ok": True})
