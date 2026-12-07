"""
suporte.py — OS de Suporte ao Sistema (ponte com o SysAdmin da DevSystem).

A oficina abre OS de suporte, desenvolvimento, financeiro, RH etc. para a
DevSystem. Elas ficam guardadas no SysAdmin (outro sistema, em outra rede):
este módulo só repassa os pedidos para lá, autenticado pela chave do cliente.

    Configurações → Suporte DevSystem:
        suporte_url    endereço do SysAdmin (ex.: https://sysadmin.exemplo.com)
        suporte_token  chave de integração gerada no SysAdmin (fica mascarada)

A chave nunca vai para o navegador: quem conversa com o SysAdmin é o servidor.

Também consulta a situação da mensalidade (GET /api/integracao/situacao do
SysAdmin): mostra aviso quando está atrasada e trava o sistema se o SysAdmin
disser "bloqueado" (ver "Situação da mensalidade" abaixo).
"""
import http.client
import json
import threading
import time
import urllib.error
import urllib.request

from flask import Blueprint, request, jsonify, session

from database.database import query, registrar_log
from api.usuarios import login_obrigatorio

suporte_bp = Blueprint("suporte", __name__)

TIMEOUT = 15
INTERVALO_AVISO = 300          # confere respostas novas a cada 5 min
_cache = {"t": 0.0, "lista": None}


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
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
        raise ErroSuporte("Não foi possível falar com o suporte agora. Tente de novo em instantes.", 503)
    except ValueError:  # respondeu algo que não é JSON (página de erro de um proxy, endereço errado...)
        raise ErroSuporte("O endereço do suporte não respondeu como o painel da DevSystem.", 502)


def _lista(max_idade=60):
    """Lista de OS do cliente, guardada por até max_idade segundos (evita chamar o
    painel a cada página aberta só para mostrar o número no menu)."""
    if _cache["lista"] is not None and time.time() - _cache["t"] < max_idade:
        return _cache["lista"]
    lista = _chamar("GET", "/chamados") or []
    _cache.update(t=time.time(), lista=lista)
    return lista


def _invalidar():
    _cache["t"] = 0.0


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
    return _resposta(lambda: _lista(max_idade=0))


@suporte_bp.route("/api/suporte/resumo", methods=["GET"])
@login_obrigatorio
def resumo():
    """Quantas OS têm resposta nova da DevSystem (número no menu)."""
    url, token = _cfg()
    if not url or not token:
        return jsonify({"configurado": False, "novas": 0})
    try:
        lista = _lista()
    except ErroSuporte as e:
        return jsonify({"configurado": True, "novas": 0, "erro": str(e)})
    novas = [x for x in lista if not x.get("lido_cliente") and x.get("status") != "cancelada"]
    return jsonify({"configurado": True, "novas": len(novas),
                    "aguardando": sum(1 for x in lista if x.get("status") in ("aguardando_cliente", "resolvida"))})


@suporte_bp.route("/api/suporte/chamados", methods=["POST"])
@login_obrigatorio
def criar():
    d = request.get_json(silent=True) or {}
    nome, email = _usuario()
    corpo = {"departamento_id": d.get("departamento_id"), "titulo": d.get("titulo"), "descricao": d.get("descricao"),
             "prioridade": d.get("prioridade") or "normal", "anexos": (d.get("anexos") or [])[:3],
             "solicitante_nome": nome, "solicitante_email": email, "sistema": "Oficina"}

    def enviar():
        _invalidar()
        r = _chamar("POST", "/chamados", corpo)
        registrar_log(session["user_id"], "suporte_os_aberta", f"OS #{r.get('id')}: {(d.get('titulo') or '')[:60]}")
        return r
    return _resposta(enviar)


@suporte_bp.route("/api/suporte/chamados/<int:chid>", methods=["GET"])
@login_obrigatorio
def detalhe(chid):
    _invalidar()        # abrir a OS marca como lida no painel: o número do menu muda
    return _resposta(lambda: _chamar("GET", f"/chamados/{chid}"))


@suporte_bp.route("/api/suporte/chamados/<int:chid>/mensagens", methods=["POST"])
@login_obrigatorio
def responder(chid):
    d = request.get_json(silent=True) or {}
    nome, _ = _usuario()
    return _resposta(lambda: _chamar("POST", f"/chamados/{chid}/mensagens",
                                     {"texto": d.get("texto"), "anexos": (d.get("anexos") or [])[:3], "autor_nome": nome}))


@suporte_bp.route("/api/suporte/chamados/<int:chid>/encerrar", methods=["POST"])
@login_obrigatorio
def encerrar(chid):
    """Quem encerra (conclui) a OS é a oficina: a DevSystem só marca "Resolvida"."""
    nome, _ = _usuario()

    def enviar():
        _invalidar()
        r = _chamar("POST", f"/chamados/{chid}/encerrar", {"autor_nome": nome})
        registrar_log(session["user_id"], "suporte_os_encerrada", f"OS #{chid}")
        return r
    return _resposta(enviar)


# -------------------------------------------------------------------------
# Situação da mensalidade (aviso e bloqueio por atraso)
# -------------------------------------------------------------------------
# O SysAdmin diz se a oficina está em dia, em aviso (mensalidade atrasada) ou
# bloqueada. A consulta roda em segundo plano a cada 10 min; a última resposta
# fica guardada em configurações e continua valendo por até 7 dias se o painel
# não responder (depois disso o sistema volta a abrir normalmente).
#
# Vínculo: depois que o SysAdmin respondeu uma vez, o endereço fica guardado
# (suporte_vinculo, fora das configurações editáveis). A partir daí, apagar a
# chave, usar uma chave recusada ou trocar o endereço BLOQUEIA o sistema até a
# chave certa voltar: só o painel fora do ar (mesmo endereço) usa os 7 dias.
SITUACAO_INTERVALO = 600
SITUACAO_VALIDADE = 7 * 86400
_situacao = {"t": 0.0, "dados": None, "atualizando": False}
_situacao_lock = threading.Lock()
_EM_DIA = {"estado": "em_dia"}

# Com o sistema bloqueado, só isto continua funcionando: entrar/sair, as
# configurações, o suporte (para falar com a DevSystem) e a própria situação.
_LIVRES = ("/api/login", "/api/logout", "/api/me", "/api/health", "/api/configuracoes",
           "/api/sistema/situacao", "/api/esqueci-senha", "/api/suporte", "/api/push")


def _situacao_salva():
    linha = query("SELECT valor FROM configuracoes WHERE chave='suporte_situacao'", fetchone=True)
    try:
        s = json.loads((linha or {}).get("valor") or "null")
    except Exception:
        s = None
    if not s or time.time() - float(s.get("t") or 0) > SITUACAO_VALIDADE:
        return None
    return s.get("dados")


def _gravar(chave, valor):
    if query("SELECT 1 AS x FROM configuracoes WHERE chave=?", (chave,), fetchone=True):
        query("UPDATE configuracoes SET valor=? WHERE chave=?", (valor, chave), commit=True)
    else:
        query("INSERT INTO configuracoes (chave, valor) VALUES (?,?)", (chave, valor), commit=True)


def _guardar_situacao(dados):
    _gravar("suporte_situacao", json.dumps({"t": time.time(), "dados": dados}))


def _vinculo():
    """{'url', 't'} do SysAdmin que já respondeu a situação; None se nunca respondeu."""
    linha = query("SELECT valor FROM configuracoes WHERE chave='suporte_vinculo'", fetchone=True)
    try:
        v = json.loads((linha or {}).get("valor") or "null")
    except Exception:
        v = None
    return v if isinstance(v, dict) and v.get("url") else None


def _guardar_vinculo(url):
    v = _vinculo()
    if not v or v["url"] != url:
        _gravar("suporte_vinculo", json.dumps({"url": url, "t": time.time()}))


# Guardadas fora da restauração de backup: um backup antigo não desfaz o vínculo.
PROTEGIDAS = ("suporte_vinculo", "suporte_situacao")


def ler_protegidas():
    linhas = query("SELECT chave, valor FROM configuracoes WHERE chave IN ('suporte_vinculo','suporte_situacao')")
    return {l["chave"]: l["valor"] for l in linhas}


def repor_protegidas(salvas):
    for chave, valor in (salvas or {}).items():
        if chave in PROTEGIDAS and valor:
            _gravar(chave, valor)
    _situacao["t"] = 0.0


def verificar_logo():
    """Configurações do suporte mudaram: confere a situação na próxima requisição."""
    _situacao["t"] = 0.0


_MSG_VINCULO = {
    "sem_chave": "A chave do suporte DevSystem foi apagada.",
    "chave_recusada": "A chave do suporte DevSystem não é mais aceita.",
    "outro_endereco": "O endereço do suporte DevSystem foi trocado.",
}


def _bloqueio_vinculo(motivo):
    return {"estado": "bloqueado", "motivo": "sem_vinculo", "detalhe": motivo, "dias_atraso": 0,
            "total_em_aberto": 0, "bloqueio_em": None, "liberado_ate": None, "cobrancas": [],
            "mensagem": _MSG_VINCULO[motivo] + " Peça a chave à DevSystem e cole em "
                        "Configurações → Suporte DevSystem para liberar o sistema."}


def atualizar_situacao():
    """Pergunta ao SysAdmin agora. Se não der, mantém a última resposta guardada
    (ou bloqueia, se a ligação com um SysAdmin que já respondeu foi desfeita)."""
    try:
        url, token = _cfg()
        vinculo = _vinculo()
        motivo = None
        if not (url and token):
            motivo = "sem_chave"
        else:
            try:
                dados = _chamar("GET", "/situacao")
            except ErroSuporte as e:
                if e.status == 409:            # chave recusada (401) ou endereço inválido
                    motivo = "chave_recusada" if url.startswith(("https://", "http://")) else "outro_endereco"
                elif vinculo and url != vinculo["url"]:
                    motivo = "outro_endereco"  # endereço novo que não responde
                else:
                    raise                      # painel fora do ar: vale a última situação
            else:
                if isinstance(dados, dict) and dados.get("estado") in ("em_dia", "aviso", "bloqueado"):
                    _guardar_situacao(dados)
                    _guardar_vinculo(url)
                    _situacao.update(t=time.time(), dados=dados)
                    return dados
                if vinculo and url != vinculo["url"]:
                    motivo = "outro_endereco"  # responde, mas não é o SysAdmin
        if motivo and vinculo:
            dados = _bloqueio_vinculo(motivo)
        else:
            dados = _situacao_salva() or _EM_DIA
    except ErroSuporte:
        dados = _situacao_salva() or _EM_DIA
    except Exception as e:
        print(f"[SUPORTE] Erro ao consultar a situação: {e}")
        dados = _situacao.get("dados") or _EM_DIA
    _situacao.update(t=time.time(), dados=dados)
    return dados


def situacao_atual():
    """Situação em memória; se estiver velha, atualiza em segundo plano (sem segurar a tela)."""
    agora = time.time()
    if _situacao["dados"] is None:
        try:
            _situacao.update(t=0.0, dados=_situacao_salva() or _EM_DIA)
        except Exception:
            return _EM_DIA
    if agora - _situacao["t"] > SITUACAO_INTERVALO:
        with _situacao_lock:
            if not _situacao["atualizando"]:
                _situacao["atualizando"] = True

                def _rodar():
                    try:
                        atualizar_situacao()
                    finally:
                        _situacao["atualizando"] = False
                threading.Thread(target=_rodar, daemon=True, name="suporte-situacao").start()
    return _situacao["dados"]


@suporte_bp.route("/api/sistema/situacao", methods=["GET"])
@login_obrigatorio
def rota_situacao():
    """Aviso/bloqueio para a tela. ?verificar=1 pergunta ao SysAdmin na hora (botão "Já paguei")."""
    dados = atualizar_situacao() if request.args.get("verificar") == "1" else situacao_atual()
    return jsonify(dados)


@suporte_bp.before_app_request
def _trava_bloqueio():
    """Com o sistema bloqueado, as ações (API) respondem 423; as telas mostram o aviso de bloqueio."""
    p = request.path
    if not p.startswith("/api/") or any(p == x or p.startswith(x + "/") for x in _LIVRES):
        return None
    s = situacao_atual()
    if s.get("estado") != "bloqueado":
        return None
    return jsonify({"erro": s.get("mensagem") or "Sistema bloqueado. Fale com a DevSystem.", "bloqueado": True}), 423


# -------------------------------------------------------------------------
# Aviso de resposta: confere o painel em segundo plano e manda push
# -------------------------------------------------------------------------
_ROTULO = {"aberta": "Aberta", "em_analise": "Em análise", "em_andamento": "Em andamento",
           "aguardando_cliente": "Aguardando sua resposta", "resolvida": "Resolvida — confirme e encerre",
           "concluida": "Concluída", "cancelada": "Cancelada"}


def _destinatarios():
    """Administradores e perfis com acesso ao módulo Suporte ao Sistema."""
    from api.permissoes import nivel_de
    perfis = {"administrador"}
    for r in query("SELECT DISTINCT perfil FROM usuarios WHERE ativo=1"):
        if r["perfil"] and nivel_de(r["perfil"], "suporte") > 0:
            perfis.add(r["perfil"])
    return sorted(perfis)


def verificar_respostas():
    """
    Avisa (push) as OS com resposta nova da DevSystem ainda não vistas.
    Guarda em configurações a data da última novidade já avisada de cada OS,
    para não repetir o aviso. Na primeira vez só registra (não avisa o passado).
    """
    url, token = _cfg()
    if not url or not token:
        return 0
    lista = _lista(max_idade=0)
    linha = query("SELECT valor FROM configuracoes WHERE chave='suporte_avisos'", fetchone=True)
    primeira = linha is None
    try:
        avisados = json.loads((linha or {}).get("valor") or "{}")
    except Exception:
        avisados = {}
    from api.push import notificar
    enviados, novo_estado = 0, {}
    for x in lista:
        chave, quando = str(x.get("id")), str(x.get("atualizado_em") or "")
        if x.get("lido_cliente") or x.get("status") == "cancelada":
            continue
        novo_estado[chave] = quando
        if primeira or avisados.get(chave) == quando:
            continue
        notificar(f"Resposta do suporte: OS #{x.get('id')}",
                  f"{x.get('titulo') or ''} — {_ROTULO.get(x.get('status'), x.get('status'))}",
                  f"/sistema/suporte?abrir={x.get('id')}", perfis=_destinatarios(), tag=f"suporte-{x.get('id')}")
        enviados += 1
    valor = json.dumps(novo_estado)
    if primeira:
        query("INSERT INTO configuracoes (chave, valor) VALUES (?,?)", ("suporte_avisos", valor), commit=True)
    else:
        query("UPDATE configuracoes SET valor=? WHERE chave='suporte_avisos'", (valor,), commit=True)
    return enviados


def _iniciar_aviso():
    def _loop():
        time.sleep(90)  # deixa o servidor terminar de subir
        while True:
            try:
                n = verificar_respostas()
                if n:
                    print(f"[SUPORTE] {n} aviso(s) de resposta enviado(s)")
            except ErroSuporte:
                pass        # painel fora do ar ou chave errada: tenta de novo depois
            except Exception as e:
                print(f"[SUPORTE] Erro ao conferir respostas: {e}")
            time.sleep(INTERVALO_AVISO)
    threading.Thread(target=_loop, daemon=True, name="suporte-avisos").start()


_iniciar_aviso()
