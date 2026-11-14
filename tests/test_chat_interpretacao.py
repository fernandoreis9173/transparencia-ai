"""Perguntas conceituais, quantidade pedida, "mais N" e erros de digitação."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import chat
from src.api.services import ai_service, glossario, historico_chat
from src.api.services.gemini_service import classificar_pergunta
from src.api.services.interpretador import (
    eh_continuacao,
    eh_pergunta_conceitual,
    extrair_quantidade,
)


# ---------------- interpretação do texto ----------------

@pytest.mark.parametrize("pergunta", [
    "o que são anomalias?", "O que significa liquidado?", "Explique o que é empenho",
    "Como funciona a situação de pagamento?", "qual a diferença entre empenhado e pago",
    "para que serve a unidade orçamentária",
])
def test_perguntas_conceituais(pergunta):
    assert eh_pergunta_conceitual(pergunta)
    assert classificar_pergunta(pergunta) == "conceito"


@pytest.mark.parametrize("pergunta", [
    "Quais são as anomalias?", "me retorne 10 anomalias", "Quais são os maiores empenhos?",
    "Qual o total empenhado?",
])
def test_pedidos_de_dados_nao_sao_conceituais(pergunta):
    assert not eh_pergunta_conceitual(pergunta)


@pytest.mark.parametrize("pergunta", ["me retorne 10 animalias", "mostre as anomalis", "quero ver anomalias"])
def test_tolera_erro_de_digitacao_em_anomalias(pergunta):
    assert classificar_pergunta(pergunta) == "anomalias"


@pytest.mark.parametrize("pergunta,esperado", [
    ("me retorne 10 anomalias", 10), ("me dê mais 10 anomalias", 10), ("Liste 25 favorecidos", 25),
    ("mostre dez empenhos", 10), ("top 5", 5), ("mais 7", 7), ("20 maiores empenhos", 20),
    ("quais as anomalias de 2025", None), ("Quais são os maiores empenhos?", None),
    ("liste 5000 anomalias", 100),
])
def test_quantidade_pedida(pergunta, esperado):
    assert extrair_quantidade(pergunta) == esperado


@pytest.mark.parametrize("pergunta,esperado", [
    ("me dê mais 10 anomalias", True), ("mais 10", True), ("mostre mais", True),
    ("próximos 10", True), ("continue", True), ("outros 5 empenhos", True),
    ("Quais fornecedores receberam mais?", False), ("Quais são os maiores empenhos?", False),
    ("me retorne 10 anomalias", False),
])
def test_continuacao(pergunta, esperado):
    assert eh_continuacao(pergunta) is esperado


# ---------------- glossário ----------------

def test_glossario_de_anomalia_explica_sem_acusar_fraude():
    termos = glossario.termos_da_pergunta("o que são anomalias?")
    assert "Anomalia" in termos
    assert "não comprova" in termos["Anomalia"].lower()


def test_texto_explicativo_cita_numeros_reais():
    termos = glossario.termos_da_pergunta("o que são anomalias?")
    texto = glossario.texto_explicativo(termos, {"quantidade_anomalias": 48810, "quantidade_empenhos": 949670})
    assert "48.810" in texto and "949.670" in texto


def test_glossario_sem_termo_conhecido_devolve_principais():
    assert "Empenho" in glossario.termos_da_pergunta("o que é isso?")


# ---------------- fluxo completo (consulta simulada) ----------------

LINHAS = [{"num_empenho": f"2025NE{i:05d}", "nome_favorecido": "ACME", "nome_uo": "UO",
           "situacao_pagamento": "PAGO", "vl_empenhado": 100.0, "vl_liquidado": 200.0, "vl_pago": 100.0,
           "diferenca_liquidado_empenhado": 100.0 - i} for i in range(200)]
RESUMO = [{"quantidade_empenhos": 949670, "quantidade_anomalias": 48810, "total_empenhado": 1.0,
           "total_liquidado": 1.0, "total_pago": 1.0}]


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_HISTORICO_DB", str(tmp_path / "h.sqlite3"))
    ai_service.reiniciar_disjuntores()
    chamadas = []

    def consulta(intencao, filtros, pergunta=None, limite=None, deslocamento=0, listar_pagamentos=None):
        chamadas.append({"intencao": intencao, "limite": limite, "deslocamento": deslocamento,
                         "listar": listar_pagamentos})
        if intencao == "resumo":
            return RESUMO
        n = limite or chat.LIMITES_PADRAO.get(intencao, 10)
        return LINHAS[deslocamento:deslocamento + n]

    monkeypatch.setattr(chat, "executar_consulta", consulta)
    monkeypatch.setattr(chat, "contar_total", lambda *a, **k: 48810)
    monkeypatch.setattr(chat, "gerar_resposta",
                        lambda **kw: {"resposta": "explicação da IA", "provedor": "gemini"})
    app = FastAPI()
    app.include_router(chat.router)
    c = TestClient(app)
    c.chamadas = chamadas
    return c


def perguntar(api, texto, conversa="conv-12345678"):
    r = api.post("/api/chat/perguntar", json={"pergunta": texto, "conversa_id": conversa})
    assert r.status_code == 200, r.text
    return r.json()


def test_pergunta_conceitual_explica_e_nao_lista(api):
    r = perguntar(api, "o que são anomalias?")
    assert r["intencao"] == "conceito"
    assert r["dados"] == [] and r["resposta"] == "explicação da IA"
    # só buscou o resumo (números) e não a lista de anomalias
    assert [c["intencao"] for c in api.chamadas] == ["resumo"]


def test_conceito_sem_ia_usa_glossario_local(api, monkeypatch):
    monkeypatch.setattr(chat, "gerar_resposta", ai_service.gerar_resposta)
    monkeypatch.setattr(ai_service, "gerar_resposta_gemini", lambda **kw: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(ai_service, "gerar_resposta_openai", lambda **kw: (_ for _ in ()).throw(RuntimeError("x")))

    r = perguntar(api, "o que são anomalias?")
    assert r["provedor"] == "postgresql_fallback"
    assert "liquidado" in r["resposta"].lower() and "48.810" in r["resposta"]


def test_quantidade_pedida_vira_limite(api):
    r = perguntar(api, "me retorne 10 animalias")
    assert r["intencao"] == "anomalias" and len(r["dados"]) == 10
    assert api.chamadas[-1]["limite"] == 10 and api.chamadas[-1]["deslocamento"] == 0
    assert r["total_resultados"] == 48810


def test_mais_10_continua_de_onde_parou(api):
    primeira = perguntar(api, "me retorne 10 anomalias")
    segunda = perguntar(api, "me dê mais 10 anomalias")
    terceira = perguntar(api, "mais 10")

    assert segunda["deslocamento"] == 10 and terceira["deslocamento"] == 20
    ids = [x["num_empenho"] for r in (primeira, segunda, terceira) for x in r["dados"]]
    assert len(ids) == len(set(ids)) == 30  # sem repetição entre as páginas


def test_mais_sem_numero_repete_o_tamanho_anterior(api):
    perguntar(api, "me retorne 5 anomalias")
    r = perguntar(api, "mostre mais")
    assert len(r["dados"]) == 5 and r["deslocamento"] == 5


def test_mais_com_assunto_diferente_nao_continua(api):
    perguntar(api, "me retorne 10 anomalias")
    r = perguntar(api, "me mostre mais 10 favorecidos")
    assert r["intencao"] == "top_favorecidos" and r["deslocamento"] == 0


def test_mais_sem_conversa_anterior_comeca_do_zero(api):
    r = perguntar(api, "me dê mais 10 anomalias", conversa="conv-nova-0001")
    assert r["deslocamento"] == 0 and len(r["dados"]) == 10


def test_continuacao_fica_restrita_a_propria_conversa(api):
    perguntar(api, "me retorne 10 anomalias", conversa="conv-aaaaaaaa")
    r = perguntar(api, "me dê mais 10 anomalias", conversa="conv-bbbbbbbb")
    assert r["deslocamento"] == 0


def test_pergunta_comparativa_com_mais_nao_e_continuacao(api):
    perguntar(api, "me retorne 10 anomalias")
    r = perguntar(api, "Quais fornecedores receberam mais?")
    assert r["intencao"] == "top_favorecidos" and r["deslocamento"] == 0


def test_historico_guarda_consulta_para_continuar(api):
    perguntar(api, "me retorne 10 anomalias")
    c = historico_chat.ultima_consulta("conv-12345678")
    assert c["intencao"] == "anomalias" and c["linhas"] == 10 and c["deslocamento"] == 0
