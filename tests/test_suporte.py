"""Suporte ao Sistema: a ponte entre a tela da oficina e a API de integração do SysAdmin."""
from conftest import query


def test_sem_configuracao(admin):
    assert admin.get("/api/suporte/status").get_json() == {"configurado": False}
    assert admin.get("/api/suporte/resumo").get_json()["configurado"] is False
    r = admin.get("/api/suporte/chamados")
    assert r.status_code == 409 and "Configurações" in r.get_json()["erro"]


def test_exige_login(sysadmin):
    from conftest import S
    c = S.app.test_client()
    assert c.get("/api/suporte/chamados").status_code == 401
    assert c.get("/api/sistema/situacao").status_code == 401


def test_status_conectado(admin, sysadmin):
    assert admin.get("/api/suporte/status").get_json() == {"configurado": True, "conectado": True, "cliente": "OFICINA TESTE"}
    assert sysadmin.pedidos[-1]["auth"] == "Bearer chave-boa", "a chave vai só no cabeçalho, pelo servidor"


def test_chave_recusada(admin, sysadmin):
    sysadmin.chave = "outra"
    j = admin.get("/api/suporte/status").get_json()
    assert j["conectado"] is False and "chave" in j["erro"].lower()
    assert admin.get("/api/suporte/chamados").status_code == 409


def test_painel_fora_do_ar(admin, sysadmin):
    sysadmin.parar()
    r = admin.get("/api/suporte/chamados")
    assert r.status_code == 503 and r.get_json()["erro"]


def test_abrir_os_manda_os_dados_da_oficina(admin, sysadmin):
    r = admin.post("/api/suporte/chamados", json={"titulo": "Erro na nota", "descricao": "Detalhes", "prioridade": "alta",
                                                  "departamento_id": 1, "anexos": ["a", "b", "c", "d"]})
    assert r.status_code == 200 and r.get_json()["id"] == 77
    corpo = sysadmin.pedidos[-1]["corpo"]
    assert sysadmin.pedidos[-1]["path"] == "/api/integracao/chamados"
    assert corpo["titulo"] == "Erro na nota" and corpo["prioridade"] == "alta" and corpo["sistema"] == "Oficina"
    assert corpo["solicitante_nome"] == "Administrador" and len(corpo["anexos"]) == 3, "no máximo 3 imagens"
    log = query("SELECT acao FROM logs ORDER BY id DESC LIMIT 1", fetchone=True)
    assert log and log["acao"] == "suporte_os_aberta"


def test_erro_do_painel_chega_na_tela(admin, sysadmin):
    r = admin.post("/api/suporte/chamados", json={"descricao": "sem título"})
    assert r.status_code == 400 and r.get_json()["erro"] == "Informe o título."


def test_responder_e_encerrar(admin, sysadmin):
    assert admin.post("/api/suporte/chamados/5/mensagens", json={"texto": "Ainda não funciona"}).status_code == 200
    p = sysadmin.pedidos[-1]
    assert p["path"] == "/api/integracao/chamados/5/mensagens" and p["corpo"]["texto"] == "Ainda não funciona"
    assert p["corpo"]["autor_nome"] == "Administrador"
    assert admin.post("/api/suporte/chamados/5/encerrar").status_code == 200
    assert sysadmin.pedidos[-1]["path"] == "/api/integracao/chamados/5/encerrar"
    assert admin.get("/api/suporte/chamados/5").get_json()["id"] == 5


def test_resumo_conta_as_novidades(admin, sysadmin):
    sysadmin.chamados = [
        {"id": 1, "status": "em_andamento", "lido_cliente": False, "atualizado_em": "1"},
        {"id": 2, "status": "resolvida", "lido_cliente": True, "atualizado_em": "1"},
        {"id": 3, "status": "cancelada", "lido_cliente": False, "atualizado_em": "1"},
        {"id": 4, "status": "aguardando_cliente", "lido_cliente": False, "atualizado_em": "1"},
    ]
    j = admin.get("/api/suporte/resumo").get_json()
    assert (j["novas"], j["aguardando"]) == (2, 2)


def test_departamentos(admin, sysadmin):
    assert admin.get("/api/suporte/departamentos").get_json() == [{"id": 1, "nome": "Suporte"}]


def test_resposta_que_nao_e_json(admin, sysadmin):
    """Endereço que responde HTML (página de erro de proxy): mensagem clara, sem erro 500."""
    sysadmin.responder = lambda *a: (200, b"<html><body>Application not found</body></html>")
    r = admin.get("/api/suporte/chamados")
    assert r.status_code == 502 and "painel" in r.get_json()["erro"]
    assert admin.get("/api/suporte/status").get_json()["conectado"] is False
