"""Cadeia de provedores (Gemini -> OpenAI -> PostgreSQL) e histórico de conversas."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import chat
from src.api.services import ai_service, historico_chat

DADOS = [{
    "num_empenho": "2025NE00001", "nome_favorecido": "ACME", "nome_uo": "UO",
    "nome_orgao": "ORGAO", "vl_empenhado": 100.0, "vl_liquidado": 90.0, "vl_pago": 80.0,
    "data_registro_empenho": "2025-01-10",
}]


@pytest.fixture(autouse=True)
def isolado(monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_HISTORICO_DB", str(tmp_path / "hist.sqlite3"))
    ai_service.reiniciar_disjuntores()
    yield
    ai_service.reiniciar_disjuntores()


def responder(monkeypatch, gemini, openai):
    chamadas = {"gemini": 0, "openai": 0}

    def g(**kw):
        chamadas["gemini"] += 1
        return gemini(**kw)

    def o(**kw):
        chamadas["openai"] += 1
        return openai(**kw)

    monkeypatch.setattr(ai_service, "gerar_resposta_gemini", g)
    monkeypatch.setattr(ai_service, "gerar_resposta_openai", o)
    return chamadas


def pedir():
    return ai_service.gerar_resposta("Quais são os maiores empenhos?", "maiores_empenhos", DADOS, {})


def falha(msg):
    def f(**kw):
        raise RuntimeError(msg)
    return f


# ---------------- provedores ----------------

def test_usa_gemini_quando_responde(monkeypatch):
    c = responder(monkeypatch, lambda **kw: "texto do gemini", falha("não deveria chamar"))
    r = pedir()
    assert r == {"resposta": "texto do gemini", "provedor": "gemini"}
    assert c["openai"] == 0


def test_gemini_estrito_para_propagar_falha(monkeypatch):
    recebido = {}

    def g(**kw):
        recebido.update(kw)
        return "ok"

    responder(monkeypatch, g, falha("x"))
    pedir()
    assert recebido["estrito"] is True


def test_cai_para_openai_quando_gemini_falha(monkeypatch):
    responder(monkeypatch, falha("503 UNAVAILABLE"), lambda **kw: "texto da openai")
    assert pedir()["provedor"] == "openai"


def test_cai_para_postgres_quando_ambos_falham(monkeypatch):
    responder(monkeypatch, falha("503 UNAVAILABLE"), falha("insufficient_quota"))
    r = pedir()
    assert r["provedor"] == "postgresql_fallback"
    assert "2025NE00001" in r["resposta"]


def test_sem_creditos_pausa_provedor_e_proximas_perguntas_sao_rapidas(monkeypatch):
    c = responder(monkeypatch, falha("503 UNAVAILABLE"), falha("Error code: 429 insufficient_quota"))
    pedir()
    assert c == {"gemini": 1, "openai": 1}

    pedir()
    pedir()
    # ambos pausados: nenhuma nova chamada de rede
    assert c == {"gemini": 1, "openai": 1}


def test_pausa_de_quota_e_permanente_mais_longa_que_instabilidade():
    assert ai_service._segundos_de_pausa(RuntimeError("429 insufficient_quota")) == ai_service.PAUSA_PERMANENTE
    assert ai_service._segundos_de_pausa(RuntimeError("429 Too Many Requests")) == ai_service.PAUSA_QUOTA
    assert ai_service._segundos_de_pausa(RuntimeError("503 UNAVAILABLE")) == ai_service.PAUSA_INSTAVEL
    assert ai_service._segundos_de_pausa(RuntimeError("Timeout")) == ai_service.PAUSA_INSTAVEL


def test_provedor_volta_depois_da_pausa(monkeypatch):
    c = responder(monkeypatch, falha("503"), lambda **kw: "openai ok")
    pedir()
    assert c["gemini"] == 1
    ai_service._bloqueados_ate["gemini"] = 0.0  # pausa expirada
    pedir()
    assert c["gemini"] == 2


def test_resposta_de_indisponibilidade_conta_como_falha(monkeypatch):
    responder(
        monkeypatch,
        lambda **kw: "O Gemini está temporariamente indisponível.",
        lambda **kw: "texto da openai",
    )
    assert pedir()["provedor"] == "openai"


# ---------------- histórico (módulo) ----------------

def test_salva_e_recupera_conversa_com_dados():
    historico_chat.salvar_mensagem("conv-0000001", "msg-0000001", "Quais são os maiores empenhos?",
                                   resposta="r1", provedor="gemini", intencao="maiores_empenhos",
                                   dados=DADOS, quantidade_resultados=1)
    historico_chat.salvar_mensagem("conv-0000001", "msg-0000002", "E os pendentes?", resposta="r2")

    c = historico_chat.obter_conversa("conv-0000001")
    assert c["titulo"] == "Quais são os maiores empenhos?"
    assert [m["pergunta"] for m in c["mensagens"]] == ["Quais são os maiores empenhos?", "E os pendentes?"]
    assert c["mensagens"][0]["dados"] == DADOS
    assert c["total_mensagens"] == 2


def test_listagem_ordena_pela_mais_recente_e_exclui():
    historico_chat.salvar_mensagem("conv-aaaaaaaa", "msg-aaaaaaaa", "primeira", resposta="x")
    historico_chat.salvar_mensagem("conv-bbbbbbbb", "msg-bbbbbbbb", "segunda", resposta="x")
    historico_chat.salvar_mensagem("conv-aaaaaaaa", "msg-aaaaaaa2", "primeira de novo", resposta="x")

    lista = historico_chat.listar_conversas()
    assert [c["id"] for c in lista] == ["conv-aaaaaaaa", "conv-bbbbbbbb"]
    assert "mensagens" not in lista[0]
    assert "mensagens" in historico_chat.listar_conversas(incluir_mensagens=True)[0]

    assert historico_chat.excluir_conversa("conv-aaaaaaaa") is True
    assert historico_chat.obter_conversa("conv-aaaaaaaa") is None
    assert historico_chat.excluir_todas() == 1


def test_regravar_mesma_mensagem_nao_duplica():
    historico_chat.salvar_mensagem("conv-0000001", "msg-0000001", "pergunta", resposta="a")
    historico_chat.salvar_mensagem("conv-0000001", "msg-0000001", "pergunta", resposta="b")
    c = historico_chat.obter_conversa("conv-0000001")
    assert len(c["mensagens"]) == 1 and c["mensagens"][0]["resposta"] == "b"


@pytest.mark.parametrize("valor,ok", [("conv-12345678", True), ("abc", False), ("a b c d e f g h", False),
                                      ("../../etc/passwd", False), (None, False)])
def test_validacao_de_ids(valor, ok):
    assert historico_chat.id_valido(valor) is ok


# ---------------- histórico (endpoints) ----------------

RESUMO = [{"quantidade_empenhos": 5, "total_empenhado": 10.0, "total_liquidado": 9.0,
           "total_pago": 8.0, "quantidade_nao_pago": 1, "quantidade_pagamento_parcial": 1,
           "quantidade_pago": 3, "quantidade_anomalias": 0}]


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(chat, "executar_consulta", lambda **kw: RESUMO)
    monkeypatch.setattr(chat, "gerar_resposta", lambda **kw: {"resposta": "ok", "provedor": "gemini"})
    app = FastAPI()
    app.include_router(chat.router)
    return TestClient(app)


def test_perguntar_grava_e_devolve_ids(api):
    r = api.post("/api/chat/perguntar", json={
        "pergunta": "Quais são os maiores empenhos?",
        "conversa_id": "conv-12345678", "mensagem_id": "msg-12345678",
    })
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["conversa_id"] == "conv-12345678" and corpo["mensagem_id"] == "msg-12345678"
    # contrato anterior preservado
    for campo in ("resposta", "provedor", "intencao", "quantidade_resultados",
                  "total_pendentes", "dados", "aviso"):
        assert campo in corpo

    c = api.get("/api/chat/conversas/conv-12345678").json()
    assert c["mensagens"][0]["resposta"] == "ok"
    assert c["mensagens"][0]["dados"][0]["quantidade_empenhos"] == 5


def test_perguntar_sem_conversa_cria_id(api):
    r = api.post("/api/chat/perguntar", json={"pergunta": "resumo geral"}).json()
    assert historico_chat.id_valido(r["conversa_id"])
    assert len(api.get("/api/chat/conversas").json()) == 1


def test_id_invalido_e_substituido(api):
    r = api.post("/api/chat/perguntar", json={"pergunta": "resumo geral", "conversa_id": "../x"}).json()
    assert r["conversa_id"] != "../x"


def test_falha_ao_gravar_historico_nao_quebra_resposta(api, monkeypatch):
    def quebra(**kw):
        raise OSError("disco cheio")

    monkeypatch.setattr(chat.historico_chat, "salvar_mensagem", quebra)
    r = api.post("/api/chat/perguntar", json={"pergunta": "resumo geral"})
    assert r.status_code == 200 and r.json()["resposta"] == "ok"


def test_listar_obter_excluir_via_api(api):
    api.post("/api/chat/perguntar", json={"pergunta": "primeira", "conversa_id": "conv-aaaaaaaa"})
    api.post("/api/chat/perguntar", json={"pergunta": "segunda", "conversa_id": "conv-bbbbbbbb"})

    lista = api.get("/api/chat/conversas?incluir_mensagens=true").json()
    assert [c["id"] for c in lista] == ["conv-bbbbbbbb", "conv-aaaaaaaa"]
    assert lista[0]["mensagens"][0]["pergunta"] == "segunda"

    assert api.get("/api/chat/conversas/conv-naoexiste1").status_code == 404
    assert api.get("/api/chat/conversas/x").status_code == 422
    assert api.delete("/api/chat/conversas/conv-aaaaaaaa").status_code == 204
    assert [c["id"] for c in api.get("/api/chat/conversas").json()] == ["conv-bbbbbbbb"]
    assert api.delete("/api/chat/conversas").status_code == 204
    assert api.get("/api/chat/conversas").json() == []


# ---------------- resposta sem IA para tabelas de empenhos ----------------

def test_tabela_de_empenhos_nao_chama_ia(monkeypatch):
    def proibido(**kw):
        raise AssertionError("a IA não deveria ser chamada")

    monkeypatch.setattr(chat, "executar_consulta", lambda **kw: DADOS)
    monkeypatch.setattr(chat, "gerar_resposta", proibido)
    app = FastAPI()
    app.include_router(chat.router)

    r = TestClient(app).post("/api/chat/perguntar", json={"pergunta": "Quais são os maiores empenhos?"})
    corpo = r.json()
    assert r.status_code == 200
    assert corpo["provedor"] == "postgresql"
    assert "2025NE00001" in corpo["resposta"]
    assert corpo["dados"] == DADOS and corpo["intencao"] == "maiores_empenhos"


def test_detecta_tabela_de_empenhos():
    assert chat.tem_tabela_de_empenhos(DADOS) is True
    assert chat.tem_tabela_de_empenhos(RESUMO) is False
    assert chat.tem_tabela_de_empenhos([]) is False
    assert chat.tem_tabela_de_empenhos({"empenhos": DADOS}) is False


def test_resumo_continua_passando_pela_ia(api):
    r = api.post("/api/chat/perguntar", json={"pergunta": "resumo geral"}).json()
    assert r["provedor"] == "gemini"


# ---------------- andamento (streaming) ----------------

def eventos(resp):
    return [__import__("json").loads(l) for l in resp.text.splitlines() if l.strip()]


def test_status_de_cada_provedor_ate_o_postgres(monkeypatch):
    estados = []
    responder(monkeypatch, falha("503 UNAVAILABLE"), falha("Error code: 429 insufficient_quota"))
    ai_service.gerar_resposta("resumo", "resumo", RESUMO, {},
                              ao_status=lambda e, s, d: estados.append((e, s, d)))
    assert estados == [
        ("gemini", "verificando", None),
        ("gemini", "indisponivel", "indisponível no momento"),
        ("openai", "verificando", None),
        ("openai", "indisponivel", "sem créditos ou chave inválida"),
        ("postgresql", "verificando", None),
        ("postgresql", "respondido", None),
    ]


def test_status_para_no_provedor_que_responde(monkeypatch):
    estados = []
    responder(monkeypatch, falha("503"), lambda **kw: "texto")
    ai_service.gerar_resposta("resumo", "resumo", RESUMO, {},
                              ao_status=lambda e, s, d: estados.append((e, s)))
    assert estados == [("gemini", "verificando"), ("gemini", "indisponivel"),
                       ("openai", "verificando"), ("openai", "respondido")]


def test_provedor_em_pausa_aparece_como_pulado(monkeypatch):
    estados = []
    responder(monkeypatch, falha("429 insufficient_quota"), lambda **kw: "texto")
    ai_service.gerar_resposta("resumo", "resumo", RESUMO, {})
    ai_service.gerar_resposta("resumo", "resumo", RESUMO, {},
                              ao_status=lambda e, s, d: estados.append((e, s)))
    assert estados[0] == ("gemini", "pulado")


def test_falha_no_callback_de_status_nao_quebra_a_resposta(monkeypatch):
    def quebra(*a):
        raise ValueError("ui caiu")

    responder(monkeypatch, lambda **kw: "texto", falha("x"))
    r = ai_service.gerar_resposta("resumo", "resumo", RESUMO, {}, ao_status=quebra)
    assert r["provedor"] == "gemini"


def test_stream_envia_status_e_resultado(api, monkeypatch):
    def fake(**kw):
        kw["ao_status"]("gemini", "verificando", None)
        kw["ao_status"]("gemini", "respondido", None)
        return {"resposta": "ok", "provedor": "gemini"}

    monkeypatch.setattr(chat, "gerar_resposta", fake)
    r = api.post("/api/chat/perguntar/stream", json={"pergunta": "resumo geral", "conversa_id": "conv-12345678"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-ndjson")

    ev = eventos(r)
    assert [(e.get("etapa"), e.get("estado")) for e in ev[:-1]] == [
        ("consulta", "verificando"), ("consulta", "respondido"),
        ("gemini", "verificando"), ("gemini", "respondido"),
    ]
    assert ev[-1]["evento"] == "resultado"
    assert ev[-1]["dados"]["provedor"] == "gemini"
    assert ev[-1]["dados"]["conversa_id"] == "conv-12345678"
    # grava o histórico igual ao endpoint normal
    assert api.get("/api/chat/conversas/conv-12345678").status_code == 200


def test_stream_de_tabela_vai_direto_ao_postgres(monkeypatch):
    monkeypatch.setattr(chat, "executar_consulta", lambda **kw: DADOS)
    monkeypatch.setattr(chat, "gerar_resposta", lambda **kw: pytest.fail("sem IA"))
    app = FastAPI()
    app.include_router(chat.router)

    ev = eventos(TestClient(app).post("/api/chat/perguntar/stream",
                                      json={"pergunta": "Quais são os maiores empenhos?"}))
    etapas = [(e.get("etapa"), e.get("estado")) for e in ev if e["evento"] == "status"]
    assert etapas == [("consulta", "verificando"), ("consulta", "respondido"),
                      ("postgresql", "verificando"), ("postgresql", "respondido")]
    assert ev[-1]["dados"]["provedor"] == "postgresql"


def test_stream_informa_erro_da_consulta(monkeypatch):
    from fastapi import HTTPException

    def quebra(**kw):
        raise HTTPException(status_code=500, detail="Não foi possível consultar os dados do chat.")

    monkeypatch.setattr(chat, "executar_consulta", quebra)
    app = FastAPI()
    app.include_router(chat.router)

    ev = eventos(TestClient(app).post("/api/chat/perguntar/stream", json={"pergunta": "resumo geral"}))
    assert ev[-1] == {"evento": "erro", "status": 500,
                      "detalhe": "Não foi possível consultar os dados do chat."}
