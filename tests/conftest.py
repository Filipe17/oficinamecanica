"""Base dos testes automáticos do Sistema Oficina.

Os testes usam um banco SQLite temporário, criado do zero a cada execução e
apagado no fim: o banco de trabalho (database/banco.db) e o PostgreSQL de
produção nunca são tocados. O SysAdmin é simulado por um servidor HTTP local.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

# Banco SQLite temporário (definido antes de importar o sistema)
os.environ["DB_ENGINE"] = "sqlite"
for _v in ("DATABASE_URL", "RAILWAY_ENVIRONMENT", "RAILWAY_ENVIRONMENT_NAME", "RAILWAY_PROJECT_ID"):
    os.environ.pop(_v, None)
os.environ.setdefault("SECRET_KEY", "chave-dos-testes-" + "x" * 32)
_PASTA = tempfile.mkdtemp(prefix="oficina-testes-")

import database.database as DB  # noqa: E402
DB.SQLITE_PATH = os.path.join(_PASTA, "teste.db")

import server as S  # noqa: E402  (cria as tabelas e o admin no banco temporário)
import api.suporte as SUP  # noqa: E402
from database.database import query  # noqa: E402

S.SQLITE_PATH = DB.SQLITE_PATH


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_PASTA, ignore_errors=True)


CHAVES_SUPORTE = ("suporte_url", "suporte_token", "suporte_situacao", "suporte_vinculo", "suporte_avisos")


@pytest.fixture(autouse=True)
def suporte_limpo():
    """Cada teste começa sem o suporte configurado e sem situação guardada."""
    def limpar():
        for k in CHAVES_SUPORTE:
            query("DELETE FROM configuracoes WHERE chave=?", (k,), commit=True)
        SUP._situacao.update(t=0.0, dados=None, atualizando=False)
        SUP._cache.update(t=0.0, lista=None)
    limpar()
    yield
    limpar()


def config(chave, valor):
    """Grava (ou apaga, com None) uma linha de configurações."""
    if valor is None:
        query("DELETE FROM configuracoes WHERE chave=?", (chave,), commit=True)
    else:
        SUP._gravar(chave, valor)


@pytest.fixture
def admin():
    """test_client logado como o administrador padrão."""
    u = query("SELECT id, nome, perfil FROM usuarios WHERE usuario='admin'", fetchone=True)
    c = S.app.test_client()
    with c.session_transaction() as s:
        s["user_id"], s["perfil"], s["nome"] = u["id"], u["perfil"], u["nome"]
    return c


class SysAdminFalso:
    """Faz o papel do SysAdmin. Ajuste os atributos durante o teste:
    chave (Bearer aceito), situacao (resposta de /situacao; None = rota inexistente, como numa versão antiga),
    chamados (lista de OS) e cancelado (responde 403)."""

    def __init__(self):
        self.chave = "chave-boa"
        self.situacao = {"estado": "em_dia", "cobrancas": []}
        self.chamados = []
        self.cancelado = False
        self.pedidos = []
        dono = self

        class H(BaseHTTPRequestHandler):
            def _tratar(self, metodo):
                n = int(self.headers.get("Content-Length", 0) or 0)
                corpo = json.loads(self.rfile.read(n) or b"null") if n else None
                dono.pedidos.append({"metodo": metodo, "path": self.path, "corpo": corpo,
                                     "auth": self.headers.get("Authorization")})
                code, obj = dono.responder(metodo, self.path, corpo, self.headers.get("Authorization"))
                html = isinstance(obj, bytes)  # bytes = página crua (ex.: erro de proxy)
                b = obj if html else json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "text/html" if html else "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                self._tratar("GET")

            def do_POST(self):
                self._tratar("POST")

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def responder(self, metodo, path, corpo, auth):
        if auth != f"Bearer {self.chave}":
            return 401, {"ok": False, "msg": "Chave de integração inválida."}
        if self.cancelado:
            return 403, {"ok": False, "msg": "Contrato cancelado: fale com o suporte por telefone."}
        p = path.removeprefix("/api/integracao")
        if p == "/ping":
            return 200, {"ok": True, "cliente": "OFICINA TESTE"}
        if p == "/situacao":
            return (404, {"ok": False, "msg": "não encontrado"}) if self.situacao is None else (200, self.situacao)
        if p == "/departamentos":
            return 200, [{"id": 1, "nome": "Suporte"}]
        if p == "/chamados" and metodo == "GET":
            return 200, self.chamados
        if p == "/chamados" and metodo == "POST":
            if not (corpo or {}).get("titulo"):
                return 400, {"ok": False, "msg": "Informe o título."}
            return 201, {"ok": True, "id": 77}
        if p.startswith("/chamados/"):
            return 200, {"ok": True} if metodo == "POST" else {"id": int(p.split("/")[2]), "mensagens": []}
        return 404, {"ok": False, "msg": "não encontrado"}

    def parar(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def sysadmin():
    """SysAdmin falso já configurado em Configurações → Suporte DevSystem."""
    s = SysAdminFalso()
    config("suporte_url", s.url)
    config("suporte_token", s.chave)
    yield s
    try:
        s.parar()
    except Exception:
        pass


def esperar(cond, segundos=5):
    fim = time.time() + segundos
    while time.time() < fim:
        if cond():
            return True
        time.sleep(0.05)
    return False
