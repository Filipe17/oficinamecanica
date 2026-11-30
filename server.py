"""
server.py — Ponto de entrada da aplicação.

Responsabilidades:
    - Criar o app Flask.
    - Servir as páginas HTML (pasta pages/) e os arquivos estáticos (static/).
    - Registrar todos os Blueprints da API (camada de rotas).
    - Inicializar o banco de dados.
    - Endpoints utilitários: backup do banco e verificação de saúde.

Arquitetura em camadas:
    server.py (rotas HTTP)  ->  api/*.py (regras de negócio)  ->  database.py (dados)

Execução local:
    pip install -r requirements.txt
    python server.py
    Acesse http://localhost:5000  (admin / admin123)
"""

import os
import re
import shutil
from datetime import datetime, timedelta

from flask import Flask, send_from_directory, jsonify, session, redirect, request

from database.database import init_db, SQLITE_PATH, query
from api.usuarios import usuarios_bp, login_obrigatorio, perfil_permitido
from api.clientes import clientes_bp
from api.veiculos import veiculos_bp
from api.produtos import produtos_bp
from api.estoque import estoque_bp
from api.ordem_servico import os_bp
from api.financeiro import financeiro_bp
from api.pdv import pdv_bp
from api.xml import xml_bp
from api.relatorios import relatorios_bp
from api.dre import dre_bp
from api.nfe import nfe_bp
from api.agendamentos import agendamentos_bp
from api.nps import nps_bp
from api.boletos import boletos_bp
from api.cartao import cartao_bp
from api.cheques import cheques_bp
from api.permissoes import permissoes_bp, nivel_de
from api.configuracoes import configuracoes_bp
from api.caixa import caixa_bp
from api.servicos import servicos_bp
from api.recuperar_senha import bp as recuperar_senha_bp
from api.conta_cliente import conta_cliente_bp
from api.conciliacao import conciliacao_bp
from api.fidelidade import fidelidade_bp

# Diretórios base
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PAGES_DIR = os.path.join(BASE_DIR, "pages")
STATIC_DIR = os.path.join(BASE_DIR, "static")
BACKUP_DIR = os.path.join(BASE_DIR, "backup")

# -------------------------------------------------------------------------
# Criação do app
# -------------------------------------------------------------------------
app = Flask(__name__, static_folder=None)   # static próprio, tratado abaixo

# Railway (sempre HTTPS) e produção em geral (Railway ou PostgreSQL configurado)
NO_RAILWAY = bool(os.getenv("RAILWAY_ENVIRONMENT") or os.getenv("RAILWAY_ENVIRONMENT_NAME")
                  or os.getenv("RAILWAY_PROJECT_ID"))
EM_PRODUCAO = NO_RAILWAY or bool(os.getenv("DATABASE_URL"))


def _chave_secreta():
    """
    Chave que assina o cookie de sessão e o token do Caixa. Quem souber a
    chave consegue se passar por qualquer usuário, então NUNCA usamos um texto
    fixo: sem SECRET_KEY (ou com o texto de exemplo), gera uma chave aleatória
    e guarda em .secret_key. No Railway esse arquivo some a cada deploy (todos
    precisam entrar de novo) — por isso o aviso pede para definir SECRET_KEY.
    """
    import secrets
    exemplos = {"", "troque-esta-chave-em-producao", "troque-esta-chave-por-uma-aleatoria-e-longa"}
    chave = (os.getenv("SECRET_KEY") or "").strip()
    if chave not in exemplos:
        if len(chave) < 16:
            print("[SEGURANÇA] SECRET_KEY muito curta: use pelo menos 32 caracteres aleatórios.")
        return chave
    arquivo = os.path.join(BASE_DIR, ".secret_key")
    try:
        with open(arquivo, encoding="utf-8") as f:
            salva = f.read().strip()
        if len(salva) >= 32:
            chave = salva
    except OSError:
        pass
    if not chave:
        chave = secrets.token_hex(32)
        try:
            with open(arquivo, "w", encoding="utf-8") as f:
                f.write(chave)
            os.chmod(arquivo, 0o600)
        except OSError:
            pass  # sem disco gravável: vale só enquanto o processo estiver no ar
    if EM_PRODUCAO:
        print("=" * 70)
        print("[SEGURANÇA] SECRET_KEY não definida. Usando chave aleatória temporária:")
        print("            a cada deploy/reinício todos terão que entrar de novo.")
        print("            Defina SECRET_KEY nas variáveis do Railway (texto longo e aleatório).")
        print("=" * 70)
    return chave


app.secret_key = _chave_secreta()
app.permanent_session_lifetime = timedelta(days=30)   # "lembrar acesso"
# Cookie da sessão: não vai em requisições disparadas por outros sites (CSRF),
# não é lido por JavaScript e, em produção (HTTPS), só trafega criptografado.
app.config.update(
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_HTTPONLY=True,
    # Secure só no Railway (HTTPS); fora dele pode ser forçado com SESSION_COOKIE_SECURE=1
    SESSION_COOKIE_SECURE=(os.getenv("SESSION_COOKIE_SECURE", "1" if NO_RAILWAY else "0") == "1"),
)

# Registro dos Blueprints (cada módulo cuida de um domínio)
for bp in (usuarios_bp, clientes_bp, veiculos_bp, produtos_bp, estoque_bp,
           os_bp, financeiro_bp, pdv_bp, xml_bp, relatorios_bp, dre_bp, nfe_bp, agendamentos_bp, boletos_bp, cartao_bp, cheques_bp, permissoes_bp, nps_bp,
           configuracoes_bp, caixa_bp, servicos_bp, recuperar_senha_bp, conta_cliente_bp, conciliacao_bp, fidelidade_bp):
    app.register_blueprint(bp)


# -------------------------------------------------------------------------
# Controle de acesso por perfil (configurável pelo administrador)
# -------------------------------------------------------------------------
# Cada rota é associada a um "módulo"; o nível do perfil naquele módulo
# (0=sem acesso, 1=visualizar, 2=completo) define o que é permitido.
# As regras vêm da tabela "permissoes" (tela de Permissões do admin).

# Prefixo de API -> módulo
_MODULO_API = [
    ("/api/dashboard", "dashboard"),
    ("/api/clientes", "clientes"),
    ("/api/veiculos", "veiculos"),
    ("/api/servicos", "servicos"),
    ("/api/produtos", "produtos"),
    ("/api/produtos/etiquetas", "produtos"),
    ("/api/fornecedores", "fornecedores"),
    ("/api/estoque", "estoque"),
    ("/api/xml", "xml"),
    ("/api/financeiro", "financeiro"),
    ("/api/boletos", "financeiro"),
    ("/api/cartao", "cartao"),
    ("/api/cheques", "cheques"),
    ("/api/cobrancas", "financeiro"),
    ("/api/mala-direta", "financeiro"),
    ("/api/pdv", "pdv"),
    ("/api/caixa", "caixa"),
    ("/api/relatorios", "relatorios"),
    ("/api/notas", "notas_fiscais"),
    ("/api/agendamentos", "agendamentos"),
    ("/api/nps", "nps"),
    ("/api/lembretes", "agendamentos"),
    ("/api/garantias", "agendamentos"),
    ("/api/usuarios", "usuarios"),
    ("/api/logs", "logs"),
]
# Página HTML -> módulo (OS e Orçamentos são módulos separados)
_MODULO_PAGINA = {
    "dashboard": "dashboard", "clientes": "clientes", "veiculos": "veiculos",
    "ordem_servico": "ordem_servico", "orcamentos": "orcamentos",
    "servicos": "servicos", "produtos": "produtos", "etiquetas": "produtos", "fornecedores": "fornecedores", "estoque": "estoque",
    "xml": "xml", "financeiro": "financeiro", "cobrancas": "financeiro", "mala_direta": "financeiro",
    "pdv": "pdv", "caixa": "caixa", "relatorios": "relatorios", "notas_fiscais": "notas_fiscais", "agendamentos": "agendamentos", "lembretes": "lembretes", "garantias": "agendamentos", "nps": "nps", "cartao": "cartao", "cheques": "cheques", "usuarios": "usuarios", "logs": "logs",
}
_SEMPRE_LIBERADO = ("/api/me", "/api/logout", "/api/login", "/api/health", "/", "/login")

# As telas do sistema ficam em /sistema/... e o Caixa em /caixa. Assim cada um
# vira um app separado ao instalar (PWA): os escopos não se sobrepõem, e o
# Caixa não abre dentro da janela do sistema.
SISTEMA = "/sistema"


def _sem_prefixo(caminho):
    """/sistema/clientes -> /clientes (para as regras de acesso das telas)."""
    if caminho == SISTEMA or caminho.startswith(SISTEMA + "/"):
        return caminho[len(SISTEMA):] or "/"
    return caminho


def _modulo_os(path, metodo):
    """
    /api/os atende OS e Orçamentos (mesma tabela, flag eh_orcamento). Aqui
    descobrimos a qual módulo a requisição pertence, para aplicar a permissão
    certa (ex.: mecânico tem OS mas não Orçamento).
    """
    if path == "/api/os":
        if metodo == "GET":
            return "orcamentos" if request.args.get("orcamento") == "1" else "ordem_servico"
        corpo = request.get_json(silent=True) or {}
        try:
            eh = int(corpo.get("eh_orcamento", 0) or 0)
        except (TypeError, ValueError):
            eh = 0
        return "orcamentos" if eh == 1 else "ordem_servico"
    m = re.match(r"^/api/os/(\d+)", path)
    if m:
        row = query("SELECT eh_orcamento FROM ordens_servico WHERE id=?",
                    (int(m.group(1)),), fetchone=True)
        if row and row.get("eh_orcamento") == 1:
            return "orcamentos"
    return "ordem_servico"


@app.before_request
def _controle_acesso():
    if request.path.startswith("/static/"):
        return
    # O Caixa tem login próprio (token no cabeçalho) e não usa a sessão do ERP.
    if request.path == "/caixa" or request.path.startswith("/api/caixa"):
        return
    perfil = session.get("perfil")
    if not perfil or perfil == "administrador":
        return                       # não logado (rotas tratam) ou admin (tudo)
    caminho = _sem_prefixo(request.path)
    if caminho in _SEMPRE_LIBERADO:
        return
    # Lista de mecânicos: liberada a qualquer usuário logado (só nomes)
    if request.path == "/api/os/mecanicos":
        return

    # A tela de Permissões é exclusiva do administrador.
    if caminho == "/permissoes" or request.path.startswith("/api/permissoes"):
        if request.path.startswith("/api/"):
            return jsonify({"erro": "Acesso não permitido"}), 403
        return redirect(SISTEMA + "/dashboard")

    # A página de Configurações é exclusiva do administrador (a leitura da API
    # de configurações continua liberada, pois o recibo/menu precisam dela).
    if caminho == "/configuracoes":
        return redirect(SISTEMA + "/dashboard")

    if request.path.startswith("/api/"):
        if request.path == "/api/os" or request.path.startswith("/api/os/"):
            modulo = _modulo_os(request.path, request.method)
        else:
            modulo = next((m for pref, m in _MODULO_API
                           if request.path == pref or request.path.startswith(pref + "/")), None)
        if modulo is None:
            return                   # rota não mapeada segue as travas próprias
        nivel = nivel_de(perfil, modulo)
        if nivel == 0:
            return jsonify({"erro": "Acesso não permitido para o seu perfil"}), 403
        if request.method in ("POST", "PUT", "DELETE", "PATCH") and nivel < 2:
            return jsonify({"erro": "Você só tem permissão de visualização aqui"}), 403
        return
    else:
        modulo = _MODULO_PAGINA.get(caminho.strip("/"))
        if modulo and nivel_de(perfil, modulo) == 0:
            # Redireciona para a primeira página que o perfil pode acessar
            return redirect(_primeira_pagina_permitida())
        return


# -------------------------------------------------------------------------
# Servir páginas HTML
# -------------------------------------------------------------------------
def _primeira_pagina_permitida():
    """
    Retorna a primeira página que o perfil do usuário tem permissão de acessar.
    Usado no redirecionamento pós-login e ao tentar acessar uma página proibida.
    """
    from api.permissoes import nivel_de as _nivel
    perfil = session.get("perfil")
    if not perfil or perfil == "administrador":
        return SISTEMA + "/dashboard"
    # Ordem de preferência: dashboard -> ordem_servico -> clientes -> agendamentos
    # -> produtos -> financeiro -> relatorios
    candidatos = [
        ("dashboard",      "dashboard"),
        ("ordem_servico",  "ordem_servico"),
        ("agendamentos",   "agendamentos"),
        ("clientes",       "clientes"),
        ("veiculos",       "veiculos"),
        ("produtos",       "produtos"),
        ("servicos",       "servicos"),
        ("estoque",        "estoque"),
        ("financeiro",     "financeiro"),
        ("relatorios",     "relatorios"),
        ("orcamentos",     "orcamentos"),
    ]
    for pagina, modulo in candidatos:
        if _nivel(perfil, modulo) > 0:
            return f"{SISTEMA}/{pagina}"
    return SISTEMA + "/login"


@app.route("/")
@app.route(SISTEMA)
@app.route(SISTEMA + "/")
def raiz():
    # Sem sessão -> login; com sessão -> primeira página permitida
    if session.get("user_id"):
        return redirect(_primeira_pagina_permitida())
    return redirect(SISTEMA + "/login")


def _nome_empresa():
    try:
        from database.database import query
        linha = query("SELECT valor FROM configuracoes WHERE chave='empresa_nome'", fetchone=True)
        return ((linha or {}).get("valor") or "").strip()
    except Exception:
        return ""


def _manifesto(dados, icone):
    """Monta a resposta do manifesto do app (PWA)."""
    dados.update({
        "lang": "pt-BR",
        "display": "standalone",
        "background_color": "#ffffff",
        "icons": [
            {"src": f"/static/img/{icone}-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
            {"src": f"/static/img/{icone}-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
        ],
    })
    resp = jsonify(dados)
    resp.headers["Content-Type"] = "application/manifest+json"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/manifest.webmanifest")
def manifest_app():
    """Manifesto do sistema: permite instalar no PC e no celular."""
    empresa = _nome_empresa()
    return _manifesto({
        "id": "/",
        "name": f"{empresa} — DevSystem" if empresa else "DevSystem Oficina",
        "short_name": empresa[:20] or "DevSystem",
        "description": "Gestão da oficina: agendamentos, OS, clientes, estoque e financeiro.",
        "start_url": SISTEMA + "/",
        "scope": SISTEMA + "/",
        "theme_color": "#1e40af",
    }, "app-icon")


@app.route("/caixa.webmanifest")
def manifest_caixa():
    """Manifesto do Caixa: app separado, com nome e ícone próprios."""
    empresa = _nome_empresa()
    return _manifesto({
        "id": "/caixa",
        "name": f"Caixa — {empresa}" if empresa else "Caixa — DevSystem",
        "short_name": "Caixa",
        "description": "Sistema de Caixa: recebimentos, pagamentos e movimentações.",
        "start_url": "/caixa",
        "scope": "/caixa",
        "theme_color": "#047857",
    }, "app-icon-caixa")


@app.route("/sw.js")
def service_worker():
    """Service worker na raiz para valer em todas as páginas do sistema."""
    resp = send_from_directory(os.path.join(STATIC_DIR, "js"), "sw.js")
    resp.headers["Content-Type"] = "application/javascript"
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@app.route("/caixa")
def pagina_caixa():
    """Caixa: app separado, com login próprio (fora de /sistema)."""
    return send_from_directory(PAGES_DIR, "caixa.html")


@app.route(SISTEMA + "/<pagina>")
def pagina(pagina):
    """
    Serve pages/<pagina>.html. Todas exigem login, exceto a de login.
    O front carrega os dados via fetch() após a página abrir (SPA leve).
    """
    if pagina == "caixa":
        return redirect("/caixa")
    arquivo = f"{pagina}.html"
    caminho = os.path.join(PAGES_DIR, arquivo)
    if not os.path.exists(caminho):
        return "Página não encontrada", 404
    if pagina != "login" and not session.get("user_id"):
        return redirect(SISTEMA + "/login")
    return send_from_directory(PAGES_DIR, arquivo)


@app.route("/<pagina>")
def pagina_antiga(pagina):
    """Endereços antigos (/clientes, /login...) seguem para /sistema/..."""
    if not os.path.exists(os.path.join(PAGES_DIR, f"{pagina}.html")):
        return "Página não encontrada", 404
    destino = f"{SISTEMA}/{pagina}"
    if request.query_string:
        destino += "?" + request.query_string.decode("utf-8", "ignore")
    return redirect(destino)


@app.route("/static/<path:caminho>")
def estaticos(caminho):
    """Serve CSS, JS, imagens da pasta static/."""
    return send_from_directory(STATIC_DIR, caminho)


# -------------------------------------------------------------------------
# Utilitários
# -------------------------------------------------------------------------
@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "hora": datetime.now().isoformat()})


@app.route("/api/backup", methods=["POST"])
@login_obrigatorio
@perfil_permitido("administrador")
def backup():
    """Copia o arquivo do banco para backup/ com carimbo de data/hora (SQLite)."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    carimbo = datetime.now().strftime("%Y%m%d_%H%M%S")
    destino = os.path.join(BACKUP_DIR, f"banco_{carimbo}.db")
    if os.path.exists(SQLITE_PATH):
        shutil.copy2(SQLITE_PATH, destino)
        return jsonify({"ok": True, "arquivo": os.path.basename(destino)})
    return jsonify({"erro": "Banco não encontrado (modo PostgreSQL?)"}), 400


# -------------------------------------------------------------------------
# Inicialização
# -------------------------------------------------------------------------
# Cria as tabelas e o usuário admin (se necessário) já na importação do módulo.
# Isso é essencial em produção: servidores WSGI como o gunicorn importam
# "server:app" e NÃO executam o bloco __main__ abaixo.
init_db()

if __name__ == "__main__":
    # Execução local (servidor de desenvolvimento do Flask).
    porta = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "1") == "1"
    print("=" * 55)
    print(f" ERP Oficina rodando em http://localhost:{porta}")
    print(" Login padrão: admin  /  admin123")
    print("=" * 55)
    app.run(host="0.0.0.0", port=porta, debug=debug)
