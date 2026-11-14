"""Paginação de /api/analytics/anomalias.

Testes unitários usam um dataset simulado (com empates na ordenação).
Os de integração só leem o PostgreSQL e são pulados sem conexão.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.routes import analytics

URL = "/api/analytics/anomalias"
CAMPOS = {
    "ano_exercicio", "num_empenho", "data_registro_empenho", "nome_orgao",
    "nome_uo", "cpf_cnpj_favorecido", "nome_favorecido", "vl_empenhado",
    "vl_liquidado", "vl_pago", "diferenca_liquidado_empenhado",
    "percentual_liquidado", "liquidado_maior_que_empenhado",
}
TOTAL = 120


def dataset(n=TOTAL):
    # diferenças repetidas (empates) para exercitar o desempate por id
    return [
        {"id": i, "num_empenho": f"NE{i % 7}", "diferenca_liquidado_empenhado": 100 - (i // 10),
         **{c: None for c in CAMPOS - {"num_empenho", "diferenca_liquidado_empenhado"}}}
        for i in range(1, n + 1)
    ]


@pytest.fixture
def api(monkeypatch):
    linhas = sorted(dataset(), key=lambda r: (-r["diferenca_liquidado_empenhado"], r["id"]))
    chamadas = []

    def fake_consultar(sql, params=()):
        params = tuple(params)
        chamadas.append((sql, params))
        if "COUNT(*) AS total" in sql:
            return [{"total": len(linhas)}]
        limit, offset = params[-2:]
        return linhas[offset:offset + limit]

    monkeypatch.setattr(analytics, "consultar", fake_consultar)
    app = FastAPI()
    app.include_router(analytics.router)
    c = TestClient(app)
    c.chamadas = chamadas
    return c


def pagina(api, **q):
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    r = api.get(URL + ("?" + qs if qs else ""))
    assert r.status_code == 200, r.text
    return r.json()


def test_primeira_pagina_e_limit_padrao(api):
    d = pagina(api)
    assert d["limit"] == 50 and d["offset"] == 0
    assert len(d["items"]) == 50 and d["total"] == TOTAL and d["has_next"] is True


def test_segunda_pagina(api):
    d = pagina(api, offset=50)
    assert d["offset"] == 50 and len(d["items"]) == 50 and d["has_next"] is True


def test_ultima_pagina(api):
    d = pagina(api, offset=100)
    assert len(d["items"]) == 20 and d["has_next"] is False and d["total"] == TOTAL


def test_pagina_exatamente_no_fim_nao_tem_proxima(api):
    d = pagina(api, limit=60, offset=60)
    assert len(d["items"]) == 60 and d["has_next"] is False


def test_pagina_vazia_alem_do_total(api):
    d = pagina(api, offset=500)
    assert d["items"] == [] and d["total"] == TOTAL and d["has_next"] is False


@pytest.mark.parametrize("limit", [1, 100])
def test_limit_minimo_e_maximo(api, limit):
    assert len(pagina(api, limit=limit)["items"]) == limit


@pytest.mark.parametrize("q", ["limit=101", "limit=0", "limit=-1", "offset=-1", "limit=abc"])
def test_parametros_invalidos_retornam_422(api, q):
    assert api.get(f"{URL}?{q}").status_code == 422


def test_offset_zero_explicito(api):
    assert pagina(api, offset=0)["items"][0]["id"] == pagina(api)["items"][0]["id"]


def test_total_independe_do_tamanho_da_pagina(api):
    totais = {pagina(api, limit=l, offset=o)["total"] for l, o in [(1, 0), (7, 30), (100, 100), (50, 999)]}
    assert totais == {TOTAL}


def test_sem_duplicatas_e_soma_nao_ultrapassa_total(api):
    ids, offset = [], 0
    while True:
        d = pagina(api, limit=25, offset=offset)
        ids += [r["id"] for r in d["items"]]
        if not d["has_next"]:
            break
        offset += 25
    assert len(ids) == len(set(ids)) == TOTAL <= d["total"]


def test_ordenacao_deterministica_com_empates(api):
    a = [r["id"] for r in pagina(api, limit=100)["items"]]
    b = [r["id"] for r in pagina(api, limit=100)["items"]]
    assert a == b
    chaves = [(-r["diferenca_liquidado_empenhado"], r["id"]) for r in pagina(api, limit=100)["items"]]
    assert chaves == sorted(chaves)


def test_sql_desempata_por_id_e_usa_mesmo_where(api):
    pagina(api, ano_exercicio=2025, cod_uo="123", situacao_pagamento="PAGO")
    (sql_total, p_total), (sql_itens, p_itens) = api.chamadas
    assert "ORDER BY diferenca_liquidado_empenhado DESC, id ASC" in sql_itens
    assert "LIMIT %s OFFSET %s" in sql_itens
    assert "LIMIT" not in sql_total
    assert p_itens == p_total + (50, 0)
    assert p_total == (2025, "123", "PAGO")
    where = lambda s: s.split("FROM analytics.vw_despesas_analitica", 1)[1].split("ORDER BY")[0].replace(";", "").strip()
    assert where(sql_total) == where(sql_itens)


def test_sempre_somente_anomalias_mesmo_com_false(api):
    pagina(api, apenas_anomalias="false")
    for sql, _ in api.chamadas:
        assert "liquidado_maior_que_empenhado = TRUE" in sql


def test_campos_e_metadados_do_contrato(api):
    d = pagina(api, limit=1)
    assert set(d) == {"items", "total", "limit", "offset", "has_next"}
    assert CAMPOS <= set(d["items"][0])


# ---------------- integração (somente leitura) ----------------

@pytest.fixture
def real(monkeypatch):
    from src.db import connection
    try:
        connection.get_connection().close()
    except Exception:
        pytest.skip("PostgreSQL indisponível")

    def ro():
        c = connection.get_connection()
        c.read_only = True
        return c

    monkeypatch.setattr(analytics, "get_connection", ro)
    app = FastAPI()
    app.include_router(analytics.router)
    return TestClient(app)


def test_integracao_paginas_consecutivas_sem_repeticao(real):
    p1 = real.get(URL).json()
    p2 = real.get(URL + "?offset=50").json()
    assert p1["total"] == p2["total"] == 48810
    assert len(p1["items"]) == len(p2["items"]) == 50 and p1["has_next"]
    chave = lambda r: tuple(r.get(k) for k in ("num_empenho", "nome_uo", "cpf_cnpj_favorecido", "vl_empenhado", "vl_liquidado"))
    assert not {chave(r) for r in p1["items"]} & {chave(r) for r in p2["items"]}
    difs = [r["diferenca_liquidado_empenhado"] for r in p1["items"] + p2["items"]]
    assert difs == sorted(difs, reverse=True)


def test_integracao_ultima_pagina_e_filtros(real):
    ult = real.get(URL + "?limit=100&offset=48800").json()
    assert len(ult["items"]) == 10 and ult["has_next"] is False
    f = real.get(URL + "?situacao_pagamento=PAGO&ano_exercicio=2025").json()
    assert 0 < f["total"] < 48810
    assert all(r["liquidado_maior_que_empenhado"] for r in f["items"])
