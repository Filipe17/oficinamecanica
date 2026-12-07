"""Mensalidade do sistema: aviso, bloqueio (423), rotas livres, SysAdmin fora do ar e vínculo da chave."""
import json

import pytest

from conftest import SUP, config, query

ATRASADA = {"referencia": "2026-11", "valor": 150, "vencimento": "2026-11-10",
            "pix_copia_cola": "000201...6304ABCD", "pix_qr": None, "link_pagamento": None}


def situacao(c):
    return c.get("/api/sistema/situacao?verificar=1").get_json()


def envelhecer_situacao(dias):
    linha = json.loads(query("SELECT valor FROM configuracoes WHERE chave='suporte_situacao'", fetchone=True)["valor"])
    linha["t"] -= dias * 86400
    config("suporte_situacao", json.dumps(linha))


# ── estados vindos do SysAdmin ──

def test_sem_suporte_configurado_fica_livre(admin):
    assert situacao(admin)["estado"] == "em_dia"
    assert admin.get("/api/clientes").status_code == 200


def test_em_dia(admin, sysadmin):
    assert situacao(admin)["estado"] == "em_dia"
    assert admin.get("/api/clientes").status_code == 200


def test_aviso_nao_trava(admin, sysadmin):
    sysadmin.situacao = {"estado": "aviso", "mensagem": "Mensalidade atrasada", "cobrancas": [ATRASADA]}
    s = situacao(admin)
    assert s["estado"] == "aviso" and s["cobrancas"][0]["pix_copia_cola"]
    assert admin.get("/api/clientes").status_code == 200


def test_bloqueado_trava_as_acoes(admin, sysadmin):
    sysadmin.situacao = {"estado": "bloqueado", "motivo": "atraso", "mensagem": "Sistema bloqueado: atraso",
                         "cobrancas": [ATRASADA]}
    assert situacao(admin)["estado"] == "bloqueado"
    r = admin.get("/api/clientes")
    assert r.status_code == 423 and r.get_json()["bloqueado"] and "atraso" in r.get_json()["erro"]
    assert admin.post("/api/os", json={}).status_code == 423


@pytest.mark.parametrize("rota", ["/api/me", "/api/configuracoes", "/api/suporte/status", "/api/suporte/chamados",
                                  "/api/health", "/api/sistema/situacao"])
def test_bloqueado_deixa_livres(admin, sysadmin, rota):
    sysadmin.situacao = {"estado": "bloqueado", "motivo": "suspenso", "cobrancas": []}
    situacao(admin)
    assert admin.get(rota).status_code != 423


def test_paginas_continuam_abrindo_bloqueado(admin, sysadmin):
    """O bloqueio é só da API: as páginas abrem e a tela de bloqueio é desenhada pelo navegador."""
    sysadmin.situacao = {"estado": "bloqueado", "cobrancas": []}
    situacao(admin)
    assert admin.get("/sistema/dashboard").status_code == 200


def test_pagou_libera_no_ja_paguei(admin, sysadmin):
    sysadmin.situacao = {"estado": "bloqueado", "cobrancas": [ATRASADA]}
    assert situacao(admin)["estado"] == "bloqueado"
    sysadmin.situacao = {"estado": "em_dia", "cobrancas": []}
    assert situacao(admin)["estado"] == "em_dia"
    assert admin.get("/api/clientes").status_code == 200


def test_resposta_estranha_e_ignorada(admin, sysadmin):
    sysadmin.situacao = {"estado": "em_dia", "cobrancas": []}
    situacao(admin)
    sysadmin.situacao = {"estado": "qualquer"}
    assert situacao(admin)["estado"] == "em_dia", "mantém a última situação válida"


def test_sysadmin_antigo_sem_a_rota(admin, sysadmin):
    sysadmin.situacao = None
    assert situacao(admin)["estado"] == "em_dia"


# ── SysAdmin fora do ar ──

def test_fora_do_ar_mantem_a_ultima_situacao_por_7_dias(admin, sysadmin):
    sysadmin.situacao = {"estado": "bloqueado", "cobrancas": []}
    situacao(admin)
    sysadmin.parar()
    assert situacao(admin)["estado"] == "bloqueado", "queda do painel não libera na hora"
    envelhecer_situacao(6)
    assert situacao(admin)["estado"] == "bloqueado"
    envelhecer_situacao(2)
    assert situacao(admin)["estado"] == "em_dia", "mais de 7 dias sem resposta: libera"


def test_contrato_cancelado_403_usa_a_ultima_situacao(admin, sysadmin):
    situacao(admin)
    sysadmin.cancelado = True
    assert situacao(admin)["estado"] == "em_dia"


# ── vínculo: chave apagada/recusada ou endereço trocado ──

def test_primeira_resposta_cria_o_vinculo(admin, sysadmin):
    assert SUP._vinculo() is None
    situacao(admin)
    assert SUP._vinculo()["url"] == sysadmin.url


@pytest.mark.parametrize("url, token, detalhe", [
    ("{url}", "", "sem_chave"),
    ("", "chave-boa", "sem_chave"),
    ("{url}", "chave-errada", "chave_recusada"),
    ("http://127.0.0.1:1", "chave-boa", "outro_endereco"),
    ("ftp://x", "chave-boa", "outro_endereco"),
])
def test_desfazer_a_ligacao_bloqueia(admin, sysadmin, url, token, detalhe):
    situacao(admin)  # cria o vínculo
    r = admin.post("/api/configuracoes", json={"suporte_url": url.format(url=sysadmin.url), "suporte_token": token})
    assert r.status_code == 200, "Configurações continua salvando"
    s = situacao(admin)
    assert (s["estado"], s["motivo"], s["detalhe"]) == ("bloqueado", "sem_vinculo", detalhe)
    assert "Configurações" in s["mensagem"]
    assert admin.get("/api/clientes").status_code == 423
    assert admin.get("/api/configuracoes").status_code == 200

    # a chave certa de volta libera
    admin.post("/api/configuracoes", json={"suporte_url": sysadmin.url, "suporte_token": "chave-boa"})
    assert situacao(admin)["estado"] == "em_dia"
    assert admin.get("/api/clientes").status_code == 200


def test_sem_vinculo_nao_bloqueia_por_chave_apagada(admin, sysadmin):
    """Oficina que nunca recebeu resposta do SysAdmin (instalação nova) não é travada."""
    config("suporte_token", "chave-errada")
    assert situacao(admin)["estado"] == "em_dia"


def test_trocar_de_endereco_com_a_chave_certa_atualiza_o_vinculo(admin, sysadmin):
    situacao(admin)
    novo = type(sysadmin)()  # outro SysAdmin (ex.: domínio novo), mesma chave
    try:
        admin.post("/api/configuracoes", json={"suporte_url": novo.url, "suporte_token": "chave-boa"})
        assert situacao(admin)["estado"] == "em_dia"
        assert SUP._vinculo()["url"] == novo.url
    finally:
        novo.parar()


def test_restaurar_backup_nao_desfaz_o_vinculo(admin, sysadmin):
    situacao(admin)
    guardadas = SUP.ler_protegidas()
    config("suporte_vinculo", None)
    config("suporte_situacao", None)
    SUP.repor_protegidas(guardadas)
    assert SUP._vinculo()["url"] == sysadmin.url
    assert SUP._situacao_salva()["estado"] == "em_dia"


def test_vinculo_nao_e_editavel_pelas_configuracoes(admin, sysadmin):
    situacao(admin)
    admin.post("/api/configuracoes", json={"suporte_vinculo": "", "suporte_situacao": ""})
    assert SUP._vinculo()["url"] == sysadmin.url
    dados = admin.get("/api/configuracoes").get_json()
    assert dados.get("suporte_token") != "chave-boa", "a chave volta mascarada"
