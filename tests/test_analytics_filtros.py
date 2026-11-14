import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import analytics
from src.api.routes.analytics import FiltrosAnalytics, montar_filtros

COND_ANOMALIA = "liquidado_maior_que_empenhado = TRUE"

# Endpoints que aplicam o filtro de anomalias (/anomalias tem filtro próprio).
ENDPOINTS = [
    "/api/analytics/resumo",
    "/api/analytics/orgaos",
    "/api/analytics/unidades",
    "/api/analytics/favorecidos",
    "/api/analytics/maiores-empenhos",
    "/api/analytics/evolucao-mensal",
    "/api/analytics/situacao-pagamento",
]


@pytest.fixture
def client(monkeypatch):
    chamadas = []

    def fake_consultar(sql, params=()):
        chamadas.append((sql, tuple(params)))
        if "COUNT(*) AS total" in sql:
            return [{"total": 0}]
        return [{}]

    monkeypatch.setattr(analytics, "consultar", fake_consultar)
    app = FastAPI()
    app.include_router(analytics.router)
    c = TestClient(app)
    c.chamadas = chamadas
    return c


def filtros(**kw):
    base = dict(
        ano_exercicio=None, cod_uo=None, nome_favorecido=None,
        situacao_pagamento=None, apenas_anomalias=None,
    )
    base.update(kw)
    return FiltrosAnalytics(**base)


# ---------------- montar_filtros (função central) ----------------

def test_true_filtra_somente_anomalias():
    where, params = montar_filtros(filtros(apenas_anomalias=True))
    assert COND_ANOMALIA in where and params == ()


@pytest.mark.parametrize("valor", [False, None])
def test_false_e_null_nao_adicionam_condicao(valor):
    where, params = montar_filtros(filtros(apenas_anomalias=valor))
    assert where == "" and params == ()


def test_false_nao_gera_condicao_que_exclua_anomalias():
    where, _ = montar_filtros(filtros(apenas_anomalias=False))
    assert "FALSE" not in where and "IS NULL" not in where
    assert "liquidado_maior_que_empenhado" not in where


def test_filtro_desligado_para_endpoint_de_anomalias():
    where, _ = montar_filtros(
        filtros(apenas_anomalias=True), incluir_filtro_anomalias=False
    )
    assert "liquidado_maior_que_empenhado" not in where


def test_condicoes_iniciais_preservadas():
    where, _ = montar_filtros(
        filtros(apenas_anomalias=False),
        condicoes_iniciais=["data_registro_empenho IS NOT NULL"],
    )
    assert where == " WHERE data_registro_empenho IS NOT NULL"


@pytest.mark.parametrize("anom", [True, False, None])
def test_combinacoes_com_outros_filtros(anom):
    where, params = montar_filtros(filtros(
        apenas_anomalias=anom, ano_exercicio=2025, cod_uo="123",
        situacao_pagamento="PAGO", nome_favorecido="ACME",
    ))
    assert params == (2025, "123", "ACME".join(["%", "%"]), "PAGO")
    for cond in ("ano_exercicio = %s", "cod_uo = %s",
                 "nome_favorecido ILIKE %s", "situacao_pagamento = %s"):
        assert cond in where
    assert (COND_ANOMALIA in where) is (anom is True)


@pytest.mark.parametrize("campo,valor,cond", [
    ("ano_exercicio", 2025, "ano_exercicio = %s"),
    ("cod_uo", "123", "cod_uo = %s"),
    ("situacao_pagamento", "PAGO", "situacao_pagamento = %s"),
])
def test_filtro_isolado_com_anomalias_true(campo, valor, cond):
    where, params = montar_filtros(
        filtros(apenas_anomalias=True, **{campo: valor})
    )
    assert cond in where and COND_ANOMALIA in where and params == (valor,)


# ---------------- endpoints (consistência) ----------------

@pytest.mark.parametrize("url", ENDPOINTS)
@pytest.mark.parametrize("query,esperado", [
    ("?apenas_anomalias=true", True),
    ("?apenas_anomalias=false", False),
    ("", False),  # campo ausente
])
def test_endpoints_tem_semantica_consistente(client, url, query, esperado):
    resp = client.get(url + query)
    assert resp.status_code == 200
    sql, _ = client.chamadas[-1]
    clausulas = sql.split("FROM analytics.vw_despesas_analitica", 1)[1]
    assert (COND_ANOMALIA in clausulas) is esperado
    assert "IS NULL" not in clausulas.replace("data_registro_empenho IS NOT NULL", "")


@pytest.mark.parametrize("url", ENDPOINTS)
def test_endpoints_combinam_anomalias_com_ano_uo_situacao(client, url):
    client.get(url + "?apenas_anomalias=true&ano_exercicio=2025"
               "&cod_uo=123&situacao_pagamento=PAGO")
    sql, params = client.chamadas[-1]
    assert COND_ANOMALIA in sql.split("FROM analytics.vw_despesas_analitica", 1)[1]
    assert params[:3] == (2025, "123", "PAGO")


def test_endpoint_anomalias_sempre_filtra_anomalias(client):
    client.get("/api/analytics/anomalias?apenas_anomalias=false")
    for sql, _ in client.chamadas:
        assert COND_ANOMALIA in sql


# ---------------- /contagens ----------------

def test_contagens_usa_filtros_e_colunas_esperadas(client):
    resp = client.get(
        "/api/analytics/contagens?apenas_anomalias=true&ano_exercicio=2025&cod_uo=123"
    )
    assert resp.status_code == 200
    sql, params = client.chamadas[-1]
    for alias in ("quantidade_registros", "quantidade_empenhos",
                  "quantidade_unidades", "quantidade_orgaos"):
        assert alias in sql
    assert "LIMIT" not in sql
    assert COND_ANOMALIA in sql.split("FROM analytics.vw_despesas_analitica", 1)[1]
    assert params == (2025, "123")


def test_contagens_false_nao_restringe(client):
    client.get("/api/analytics/contagens?apenas_anomalias=false")
    sql, _ = client.chamadas[-1]
    assert COND_ANOMALIA not in sql
