import pytest

from src.api.routes import chat
from src.api.routes.chat import FiltrosChat
from src.api.services.gemini_service import classificar_pergunta


class FakeCursor:
    def __init__(self, registro):
        self.registro = registro

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params=()):
        self.registro.append((sql, tuple(params)))

    description = None

    def fetchone(self):
        return (0,)


class FakeConn:
    def __init__(self, registro):
        self.registro = registro

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return FakeCursor(self.registro)


@pytest.fixture
def sql_executado(monkeypatch):
    registro = []
    monkeypatch.setattr(chat, "get_connection", lambda: FakeConn(registro))
    return registro


def consulta(intencao, pergunta="", **filtros):
    return chat.executar_consulta(
        intencao=intencao, filtros=FiltrosChat(**filtros), pergunta=pergunta
    )


# ---------------- apenas_anomalias ----------------

def test_apenas_anomalias_true_usa_coluna_existente():
    where, params = chat.montar_where(FiltrosChat(apenas_anomalias=True), "resumo")
    assert "liquidado_maior_que_empenhado = TRUE" in where
    assert "flag_anomalia" not in where
    assert params == ()


def test_apenas_anomalias_false_nao_restringe():
    where, params = chat.montar_where(FiltrosChat(apenas_anomalias=False), "resumo")
    assert where == "" and params == ()


def test_apenas_anomalias_ausente_nao_restringe():
    where, params = chat.montar_where(FiltrosChat(), "resumo")
    assert where == "" and params == ()


def test_intencao_anomalias_filtra_sem_duplicar_condicao():
    where, _ = chat.montar_where(FiltrosChat(apenas_anomalias=True), "anomalias")
    assert where.count("liquidado_maior_que_empenhado") == 1


def test_resumo_com_anomalias_chega_ao_sql(sql_executado):
    consulta("resumo", apenas_anomalias=True)
    sql, _ = sql_executado[0]
    assert "d.liquidado_maior_que_empenhado = TRUE" in sql


# ---------------- maiores empenhos ----------------

def test_maiores_empenhos_select_com_virgula_e_limite(sql_executado):
    consulta("maiores_empenhos")
    sql, params = sql_executado[0]
    assert "situacao_pagamento,\n" in sql
    assert "situacao_pagamento\n                    vl_empenhado" not in sql
    assert "vl_empenhado," in sql
    assert "ORDER BY vl_empenhado DESC NULLS LAST, id" in sql
    assert "LIMIT %s OFFSET %s" in sql
    assert params[-2:] == (10, 0)


# ---------------- listagem de pendentes ----------------

PERGUNTA_LISTAGEM = "Quais empenhos estão pendentes?"


def test_listagem_sem_filtro_usa_nao_pago(sql_executado):
    consulta("situacao_pagamento", PERGUNTA_LISTAGEM)
    sql, params = sql_executado[0]
    assert params == ("NAO_PAGO", 10, 0)
    assert sql.count("situacao_pagamento = %s") == 1
    assert "LIMIT %s OFFSET %s" in sql


def test_listagem_com_filtro_nao_pago_sem_duplicar(sql_executado):
    consulta("situacao_pagamento", PERGUNTA_LISTAGEM, situacao_pagamento="NAO_PAGO")
    sql, params = sql_executado[0]
    assert params == ("NAO_PAGO", 10, 0)
    assert sql.count("situacao_pagamento = %s") == 1


@pytest.mark.parametrize("situacao", ["PAGO", "PAGAMENTO_PARCIAL"])
def test_listagem_com_filtro_conflitante_prevalece_filtro(sql_executado, situacao):
    consulta("situacao_pagamento", PERGUNTA_LISTAGEM, situacao_pagamento=situacao)
    sql, params = sql_executado[0]
    assert params == (situacao, 10, 0)
    assert "NAO_PAGO" not in params
    assert sql.count("situacao_pagamento = %s") == 1


def test_contagem_usa_a_mesma_regra_da_listagem(sql_executado):
    chat.contar_empenhos_pendentes(FiltrosChat(situacao_pagamento="PAGO"))
    chat.contar_empenhos_pendentes(FiltrosChat())
    assert sql_executado[0][1] == ("PAGO",)
    assert sql_executado[1][1] == ("NAO_PAGO",)


def test_listagem_combina_com_outros_filtros(sql_executado):
    consulta(
        "situacao_pagamento", PERGUNTA_LISTAGEM,
        ano_exercicio=2025, cod_uo="123", apenas_anomalias=True,
    )
    sql, params = sql_executado[0]
    assert params == (2025, "123", "NAO_PAGO", 10, 0)
    assert "liquidado_maior_que_empenhado = TRUE" in sql


def test_pergunta_quantitativa_continua_agrupada(sql_executado):
    consulta("situacao_pagamento", "Como está a situação dos pagamentos?",
             situacao_pagamento="PAGO")
    sql, params = sql_executado[0]
    assert "GROUP BY situacao_pagamento" in sql
    assert params == ("PAGO",)


def test_outras_intencoes_nao_alteram_filtro_de_situacao(sql_executado):
    consulta("resumo", situacao_pagamento="PAGO")
    consulta("top_favorecidos", situacao_pagamento="PAGO")
    assert sql_executado[0][1] == ("PAGO",)
    assert sql_executado[1][1] == ("PAGO", 10, 0)


# ---------------- classificação de intenção ----------------

@pytest.mark.parametrize("pergunta,esperado", [
    ("Como está a situação dos pagamentos?", "situacao_pagamento"),
    ("Quais pagamentos estão pendentes?", "situacao_pagamento"),
    ("Quantos empenhos foram pagos?", "situacao_pagamento"),
    ("Quais são as anomalias?", "anomalias"),
    ("Mostre a evolução mensal das despesas", "evolucao_mensal"),
    ("Quais fornecedores receberam mais?", "top_favorecidos"),
    ("Quais são os maiores empenhos?", "maiores_empenhos"),
    ("Quais unidades orçamentárias gastaram mais?", "unidades"),
    ("Qual é o resumo geral das despesas?", "resumo"),
])
def test_classificacao_de_intencao(pergunta, esperado):
    assert classificar_pergunta(pergunta) == esperado


# ---------------- quantidade e paginação ----------------

def test_limite_e_deslocamento_sao_parametrizados(sql_executado):
    chat.executar_consulta("anomalias", FiltrosChat(), "x", limite=10, deslocamento=20)
    sql, params = sql_executado[0]
    assert params[-2:] == (10, 20)
    assert "ORDER BY diferenca_liquidado_empenhado DESC, id" in sql


def test_anomalias_traz_situacao_do_pagamento(sql_executado):
    consulta("anomalias")
    sql, _ = sql_executado[0]
    assert "situacao_pagamento," in sql


def test_limite_padrao_de_anomalias_e_20(sql_executado):
    consulta("anomalias")
    assert sql_executado[0][1][-2:] == (20, 0)


def test_limite_maximo_100_e_deslocamento_nao_negativo(sql_executado):
    chat.executar_consulta("maiores_empenhos", FiltrosChat(), "x", limite=5000, deslocamento=-3)
    assert sql_executado[0][1][-2:] == (100, 0)


def test_forcar_listagem_de_pendentes_sem_palavra_de_listagem(sql_executado):
    chat.executar_consulta("situacao_pagamento", FiltrosChat(), "mais 10", limite=10,
                           deslocamento=10, listar_pagamentos=True)
    sql, params = sql_executado[0]
    assert "GROUP BY situacao_pagamento" not in sql
    assert params == ("NAO_PAGO", 10, 10)
