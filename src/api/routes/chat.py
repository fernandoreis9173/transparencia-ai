
import json
import logging
import queue
import threading
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.db.connection import get_connection
from src.api.services import historico_chat
from src.api.services.glossario import termos_da_pergunta
from src.api.services.interpretador import eh_continuacao, extrair_quantidade
from src.api.services.ai_service import (
    classificar_pergunta,
    gerar_resposta,
    gerar_resposta_local,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/chat",
    tags=["Chat com IA"],
)


class FiltrosChat(BaseModel):
    ano_exercicio: int | None = Field(
        default=None, ge=2000, le=2100
    )
    cod_uo: str | None = Field(default=None, max_length=30)
    nome_favorecido: str | None = Field(
        default=None, max_length=200
    )
    situacao_pagamento: (
        Literal["NAO_PAGO", "PAGAMENTO_PARCIAL", "PAGO"] | None
    ) = None
    apenas_anomalias: bool | None = None


class PerguntaChat(BaseModel):
    pergunta: str = Field(min_length=2, max_length=1000)
    filtros: FiltrosChat = Field(default_factory=FiltrosChat)
    # Opcionais: identificam a conversa/mensagem para o histórico.
    # Sem conversa_id, o servidor cria uma nova e devolve o id.
    conversa_id: str | None = Field(default=None, max_length=64)
    mensagem_id: str | None = Field(default=None, max_length=64)


def montar_where(
    filtros: FiltrosChat,
    intencao: str,
) -> tuple[str, tuple]:
    condicoes = []
    parametros = []

    if filtros.ano_exercicio is not None:
        condicoes.append("ano_exercicio = %s")
        parametros.append(filtros.ano_exercicio)

    if filtros.cod_uo and filtros.cod_uo.strip():
        condicoes.append("cod_uo = %s")
        parametros.append(filtros.cod_uo.strip())

    if filtros.nome_favorecido and filtros.nome_favorecido.strip():
        condicoes.append("nome_favorecido ILIKE %s")
        parametros.append(
            f"%{filtros.nome_favorecido.strip()}%"
        )

    if filtros.situacao_pagamento:
        condicoes.append("situacao_pagamento = %s")
        parametros.append(filtros.situacao_pagamento)

    # Quando a intenção é consultar anomalias,
    # retorna somente registros sinalizados para verificação.
    if intencao == "anomalias":
        condicoes.append(
            "liquidado_maior_que_empenhado = TRUE"
        )

    # Para outras intenções, aplica o filtro de anomalias
    # somente quando o usuário marcar essa opção.
    # apenas_anomalias=False (padrão do dashboard) significa "sem
    # restrição por anomalias": nenhuma condição é adicionada.
    elif filtros.apenas_anomalias is True:
        condicoes.append("d.liquidado_maior_que_empenhado = TRUE")

    where = (
        " WHERE " + " AND ".join(condicoes)
        if condicoes
        else ""
    )

    return where, tuple(parametros)



def aplicar_condicao_listagem_pagamentos(
    where: str,
    parametros: tuple,
    filtros: FiltrosChat,
) -> tuple[str, tuple]:
    """
    Regra da listagem de empenhos por situação de pagamento.

    - Sem filtro explícito de situação: a listagem mostra os
      pendentes (NAO_PAGO).
    - Com filtro explícito (NAO_PAGO, PAGAMENTO_PARCIAL ou PAGO):
      o filtro do usuário prevalece e é o único critério de situação,
      já aplicado por montar_where. Nunca se combinam duas condições
      de situação, o que zeraria o resultado.
    """
    if filtros.situacao_pagamento:
        return where, parametros

    condicao_pendente = "situacao_pagamento = %s"

    if where:
        where += f" AND {condicao_pendente}"
    else:
        where = f" WHERE {condicao_pendente}"

    return where, (*parametros, "NAO_PAGO")


def contar_empenhos_pendentes(
    filtros: FiltrosChat,
) -> int:
    where, parametros = montar_where(
        filtros,
        "situacao_pagamento",
    )

    where, parametros = aplicar_condicao_listagem_pagamentos(
        where, parametros, filtros
    )

    sql = f"""
        SELECT COUNT(*)
        FROM analytics.vw_despesas_analitica AS d
        {where}
    """

    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(sql, parametros)
            resultado = cursor.fetchone()
            return int(resultado[0]) if resultado else 0


# Quantidade de linhas devolvida por padrão em cada tipo de listagem.
LIMITES_PADRAO = {
    "anomalias": 20,
    "maiores_empenhos": 10,
    "top_favorecidos": 10,
    "unidades": 10,
    "listagem_pagamentos": 10,
}

# Intenções que devolvem uma lista paginável de linhas.
INTENCOES_PAGINAVEIS = ("anomalias", "maiores_empenhos", "top_favorecidos", "unidades")


def eh_listagem_pagamentos(intencao: str, pergunta: str | None) -> bool:
    return intencao == "situacao_pagamento" and any(
        termo in (pergunta or "").casefold() for termo in TERMOS_LISTAGEM
    )


def executar_consulta(
    intencao: str,
    filtros: FiltrosChat,
    pergunta: str | None = None,
    limite: int | None = None,
    deslocamento: int = 0,
    listar_pagamentos: bool | None = None,
) -> list[dict]:
    """
    Executa exclusivamente consultas SQL predefinidas.
    Nenhum SQL é gerado pelo modelo de IA.

    limite e deslocamento paginam as listagens (anomalias, maiores empenhos,
    favorecidos, unidades e empenhos pendentes). Sem limite, vale o padrão
    de cada tipo; o máximo é 100.

    Para perguntas de listagem sobre pagamentos, retorna
    os empenhos individualmente. Para perguntas quantitativas,
    mantém o agrupamento por situação.
    """
    where, parametros = montar_where(filtros, intencao)

    texto_pergunta = (pergunta or "").casefold()
    deslocamento = max(int(deslocamento or 0), 0)

    def limite_de(tipo: str) -> int:
        return max(1, min(int(limite or LIMITES_PADRAO[tipo]), 100))

    termos_listagem = (
        "quais",
        "liste",
        "listar",
        "mostre os",
        "mostrar os",
        "identifique",
        "detalhe os",
    )

    detalhar_pagamentos = intencao == "situacao_pagamento" and (
        listar_pagamentos
        if listar_pagamentos is not None
        else any(termo in texto_pergunta for termo in termos_listagem)
    )

    # Consulta específica para listar empenhos pendentes.
    if detalhar_pagamentos:
        sql = """
            SELECT
                num_empenho,
                data_registro_empenho,
                ano_exercicio,
                nome_orgao,
                cod_uo,
                nome_uo,
                nome_favorecido,
                situacao_pagamento,
                vl_empenhado,
                vl_liquidado,
                vl_pago
            FROM analytics.vw_despesas_analitica AS d
        """

        # Sem filtro explícito de situação, lista os não pagos;
        # com filtro explícito, ele prevalece (ver a função).
        where, parametros = aplicar_condicao_listagem_pagamentos(
            where, parametros, filtros
        )

        sql += where
        sql += """
            ORDER BY vl_empenhado DESC NULLS LAST, id
            LIMIT %s OFFSET %s
        """
        parametros = (*parametros, limite_de("listagem_pagamentos"), deslocamento)

    else:
        consultas = {
            "resumo": """
                SELECT
                    COUNT(*) AS quantidade_empenhos,
                    COUNT(DISTINCT ano_exercicio)
                        AS quantidade_exercicios,
                    COALESCE(SUM(vl_empenhado), 0)
                        AS total_empenhado,
                    COALESCE(SUM(vl_liquidado), 0)
                        AS total_liquidado,
                    COALESCE(SUM(vl_pago), 0)
                        AS total_pago,
                    COALESCE(SUM(vl_pago_rp), 0)
                        AS total_pago_restos_a_pagar,
                    COUNT(*) FILTER (
                        WHERE situacao_pagamento = 'NAO_PAGO'
                    ) AS quantidade_nao_pago,
                    COUNT(*) FILTER (
                        WHERE situacao_pagamento = 'PAGAMENTO_PARCIAL'
                    ) AS quantidade_pagamento_parcial,
                    COUNT(*) FILTER (
                        WHERE situacao_pagamento = 'PAGO'
                    ) AS quantidade_pago,
                    COUNT(*) FILTER (
                        WHERE liquidado_maior_que_empenhado = TRUE
                    ) AS quantidade_anomalias
                FROM analytics.vw_despesas_analitica AS d
            """,

            "top_favorecidos": """
                SELECT
                    nome_favorecido,
                    COUNT(*) AS quantidade_empenhos,
                    COALESCE(SUM(vl_empenhado), 0)
                        AS total_empenhado,
                    COALESCE(SUM(vl_liquidado), 0)
                        AS total_liquidado,
                    COALESCE(SUM(vl_pago), 0)
                        AS total_pago
                FROM analytics.vw_despesas_analitica AS d
            """,

            "situacao_pagamento": """
                SELECT
                    situacao_pagamento,
                    COUNT(*) AS quantidade_empenhos,
                    COALESCE(SUM(vl_empenhado), 0)
                        AS total_empenhado,
                    COALESCE(SUM(vl_liquidado), 0)
                        AS total_liquidado,
                    COALESCE(SUM(vl_pago), 0)
                        AS total_pago
                FROM analytics.vw_despesas_analitica AS d
            """,

            "anomalias": """
                SELECT
                    num_empenho,
                    data_registro_empenho,
                    nome_orgao,
                    nome_uo,
                    nome_favorecido,
                    situacao_pagamento,
                    vl_empenhado,
                    vl_liquidado,
                    vl_pago,
                    vl_liquidado - vl_empenhado
                        AS diferenca_liquidado_empenhado
                FROM analytics.vw_despesas_analitica AS d
            """,

            "maiores_empenhos": """
                SELECT
                    num_empenho,
                    data_registro_empenho,
                    nome_orgao,
                    nome_uo,
                    nome_favorecido,
                    situacao_pagamento,
                    vl_empenhado,
                    vl_liquidado,
                    vl_pago
                FROM analytics.vw_despesas_analitica AS d
            """,

            "evolucao_mensal": """
                SELECT
                    DATE_TRUNC(
                        'month', data_registro_empenho
                    )::date AS mes,
                    COUNT(*) AS quantidade_empenhos,
                    COALESCE(SUM(vl_empenhado), 0)
                        AS total_empenhado,
                    COALESCE(SUM(vl_liquidado), 0)
                        AS total_liquidado,
                    COALESCE(SUM(vl_pago), 0)
                        AS total_pago
                FROM analytics.vw_despesas_analitica AS d
            """,

            "unidades": """
                SELECT
                    cod_uo,
                    nome_uo,
                    COUNT(*) AS quantidade_empenhos,
                    COALESCE(SUM(vl_empenhado), 0)
                        AS total_empenhado,
                    COALESCE(SUM(vl_liquidado), 0)
                        AS total_liquidado,
                    COALESCE(SUM(vl_pago), 0)
                        AS total_pago
                FROM analytics.vw_despesas_analitica AS d
            """,
        }

        sql = consultas.get(intencao)

        if sql is None:
            raise HTTPException(
                status_code=400,
                detail="Tipo de consulta não permitido.",
            )

        if intencao == "anomalias":
            # A intenção de anomalias já possui seu próprio filtro.
            pass

        elif intencao == "evolucao_mensal":
            if where:
                where += " AND data_registro_empenho IS NOT NULL"
            else:
                where = " WHERE data_registro_empenho IS NOT NULL"

        sql += where

        if intencao == "top_favorecidos":
            # Ranking padrão: maiores valores empenhados.
            sql += """
                GROUP BY nome_favorecido
                ORDER BY total_empenhado DESC, nome_favorecido
                LIMIT %s OFFSET %s
            """
            parametros = (*parametros, limite_de("top_favorecidos"), deslocamento)

        elif intencao == "situacao_pagamento":
            sql += """
                GROUP BY situacao_pagamento
                ORDER BY quantidade_empenhos DESC
            """

        elif intencao == "anomalias":
            sql += """
                ORDER BY diferenca_liquidado_empenhado DESC, id
                LIMIT %s OFFSET %s
            """
            parametros = (*parametros, limite_de("anomalias"), deslocamento)

        elif intencao == "maiores_empenhos":
            sql += """
                ORDER BY vl_empenhado DESC NULLS LAST, id
                LIMIT %s OFFSET %s
            """
            parametros = (*parametros, limite_de("maiores_empenhos"), deslocamento)

        elif intencao == "evolucao_mensal":
            sql += """
                GROUP BY DATE_TRUNC(
                    'month', data_registro_empenho
                )::date
                ORDER BY mes
            """

        elif intencao == "unidades":
            sql += """
                GROUP BY cod_uo, nome_uo
                ORDER BY total_empenhado DESC, cod_uo
                LIMIT %s OFFSET %s
            """
            parametros = (*parametros, limite_de("unidades"), deslocamento)

    try:
        with get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, parametros)

                if cursor.description is None:
                    return []

                colunas = [
                    coluna.name
                    for coluna in cursor.description
                ]

                return [
                    dict(zip(colunas, linha))
                    for linha in cursor.fetchall()
                ]

    except Exception as erro:
        print(f"Erro na consulta do chat: {erro}")

        raise HTTPException(
            status_code=500,
            detail="Não foi possível consultar os dados do chat.",
        ) from erro



TERMOS_LISTAGEM = (
    "quais",
    "liste",
    "listar",
    "mostre os",
    "mostrar os",
    "identifique",
    "detalhe os",
)


def tem_tabela_de_empenhos(dados) -> bool:
    """
    Verdadeiro quando o resultado traz empenhos individuais. Nesses casos a
    tabela já mostra tudo e o texto da IA seria descartado, então a resposta
    é montada direto com os dados do PostgreSQL, sem chamar Gemini nem GPT.
    """
    return isinstance(dados, list) and any(
        isinstance(item, dict) and item.get("num_empenho") is not None
        for item in dados
    )


def contar_total(
    intencao: str,
    filtros: FiltrosChat,
    listagem_pagamentos: bool,
) -> int | None:
    """Total de registros que atendem aos filtros, ignorando a paginação."""
    if listagem_pagamentos:
        return contar_empenhos_pendentes(filtros)

    if intencao not in ("anomalias", "maiores_empenhos"):
        return None

    where, parametros = montar_where(filtros, intencao)

    sql = (
        "SELECT COUNT(*) FROM analytics.vw_despesas_analitica AS d"
        + where
    )

    with get_connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(sql, parametros)
            resultado = cursor.fetchone()
            return int(resultado[0]) if resultado else 0


def definir_paginacao(pergunta: str, intencao: str, conversa_id: str | None):
    """
    Decide o que consultar a partir do texto: quantidade pedida ("10 anomalias")
    e continuação ("mais 10", "próximos"), que retoma a última listagem da
    conversa a partir de onde parou.

    Devolve (intencao, limite, deslocamento, listar_pagamentos).
    """
    limite = extrair_quantidade(pergunta)

    if eh_continuacao(pergunta) and historico_chat.id_valido(conversa_id):
        anterior = historico_chat.ultima_consulta(conversa_id)

        # Só continua a listagem anterior se a pergunta não pedir outro assunto.
        if (
            anterior
            and anterior.get("intencao") in INTENCOES_PAGINAVEIS + ("situacao_pagamento",)
            and intencao in ("resumo", anterior["intencao"])
        ):
            return (
                anterior["intencao"],
                limite or anterior.get("limite"),
                int(anterior.get("deslocamento", 0)) + int(anterior.get("linhas", 0)),
                anterior.get("listagem_pagamentos"),
            )

    return intencao, limite, 0, None


def processar_pergunta(payload: PerguntaChat, emitir=None) -> dict:
    """
    Executa a consulta, gera a resposta e grava o histórico.

    emitir, se informado, recebe eventos de andamento (dicts) para o
    endpoint de streaming.
    """

    def avisar(etapa: str, estado: str, detalhe: str | None = None) -> None:
        if emitir is not None:
            emitir({
                "evento": "status",
                "etapa": etapa,
                "estado": estado,
                "detalhe": detalhe,
            })

    pergunta = payload.pergunta.strip()

    if len(pergunta) < 2:
        raise HTTPException(
            status_code=422,
            detail="Digite uma pergunta válida.",
        )

    conversa_id = (
        payload.conversa_id
        if historico_chat.id_valido(payload.conversa_id)
        else historico_chat.novo_id()
    )
    mensagem_id = (
        payload.mensagem_id
        if historico_chat.id_valido(payload.mensagem_id)
        else historico_chat.novo_id()
    )

    intencao = classificar_pergunta(pergunta)
    filtros_aplicados = payload.filtros.model_dump(exclude_none=True)

    avisar("consulta", "verificando")

    total_pendentes = None
    total_resultados = None
    deslocamento = 0
    limite_usado = None
    listagem_pagamentos = False

    if intencao == "conceito":
        # Pergunta conceitual: explica com o glossário e, para anomalias,
        # cita os números reais da base. Não lista registros.
        termos = termos_da_pergunta(pergunta)
        resumo_base = None

        if "Anomalia" in termos:
            linhas = executar_consulta("resumo", payload.filtros, pergunta)
            resumo_base = linhas[0] if linhas else None

        dados = []
        dados_para_ia = {"glossario": termos, "resumo_da_base": resumo_base}
        avisar("consulta", "respondido")
    else:
        intencao, limite, deslocamento, listar = definir_paginacao(
            pergunta, intencao, conversa_id
        )

        if intencao == "situacao_pagamento":
            listagem_pagamentos = (
                bool(listar)
                if listar is not None
                else eh_listagem_pagamentos(intencao, pergunta)
            )

        dados = executar_consulta(
            intencao=intencao,
            filtros=payload.filtros,
            pergunta=pergunta,
            limite=limite,
            deslocamento=deslocamento,
            listar_pagamentos=listagem_pagamentos if intencao == "situacao_pagamento" else None,
        )

        total_resultados = contar_total(intencao, payload.filtros, listagem_pagamentos)
        limite_usado = limite or LIMITES_PADRAO.get(
            "listagem_pagamentos" if listagem_pagamentos else intencao
        )
        avisar("consulta", "respondido")

        if listagem_pagamentos:
            total_pendentes = total_resultados

            dados_para_ia = {
                "total_encontrado": total_pendentes,
                "quantidade_exibida": len(dados),
                "empenhos": dados,
            }
        else:
            dados_para_ia = dados

    if tem_tabela_de_empenhos(dados):
        # Resposta quase instantânea: sem IA.
        avisar("postgresql", "verificando")
        resultado_ia = gerar_resposta_local(dados_para_ia, intencao)
        avisar("postgresql", "respondido")
    else:
        resultado_ia = gerar_resposta(
            pergunta=pergunta,
            intencao=intencao,
            dados=dados_para_ia,
            filtros_aplicados=filtros_aplicados,
            ao_status=avisar,
        )

    consulta = None

    if intencao in INTENCOES_PAGINAVEIS or listagem_pagamentos:
        consulta = {
            "intencao": intencao,
            "limite": limite_usado,
            "deslocamento": deslocamento,
            "linhas": len(dados),
            "total": total_resultados,
            "listagem_pagamentos": listagem_pagamentos,
        }

    resposta = {
        "resposta": resultado_ia["resposta"],
        "provedor": resultado_ia["provedor"],
        "intencao": intencao,
        "quantidade_resultados": len(dados),
        "total_pendentes": total_pendentes,
        "total_resultados": total_resultados,
        "deslocamento": deslocamento,
        "dados": dados,
        "aviso": None,
        "conversa_id": conversa_id,
        "mensagem_id": mensagem_id,
    }

    # Falha ao gravar o histórico nunca impede a resposta.
    try:
        historico_chat.salvar_mensagem(
            conversa_id=conversa_id,
            mensagem_id=mensagem_id,
            pergunta=pergunta,
            resposta=resposta["resposta"],
            provedor=resposta["provedor"],
            aviso=resposta["aviso"],
            intencao=intencao,
            dados=jsonable_encoder(dados),
            quantidade_resultados=len(dados),
            total_pendentes=total_pendentes,
            consulta=consulta,
        )
    except Exception:
        logger.exception("Não foi possível gravar o histórico da conversa.")

    return resposta


@router.post("/perguntar")
def perguntar(payload: PerguntaChat):
    return processar_pergunta(payload)


@router.post("/perguntar/stream")
def perguntar_com_andamento(payload: PerguntaChat):
    """
    Mesma resposta de /perguntar, enviada como NDJSON (uma linha JSON por
    evento) para o chat mostrar o andamento:

      {"evento": "status", "etapa": "gemini", "estado": "verificando"}
      {"evento": "resultado", "dados": {...resposta de /perguntar...}}
      {"evento": "erro", "status": 500, "detalhe": "..."}

    etapas: consulta, gemini, openai, postgresql
    estados: verificando, indisponivel, pulado, respondido
    """
    fila: queue.Queue = queue.Queue()

    def trabalho() -> None:
        try:
            resposta = processar_pergunta(payload, emitir=fila.put)
            fila.put({"evento": "resultado", "dados": jsonable_encoder(resposta)})
        except HTTPException as erro:
            fila.put({
                "evento": "erro",
                "status": erro.status_code,
                "detalhe": erro.detail,
            })
        except Exception:
            logger.exception("Falha ao processar a pergunta do chat.")
            fila.put({
                "evento": "erro",
                "status": 500,
                "detalhe": "Não foi possível processar a pergunta.",
            })
        finally:
            fila.put(None)

    threading.Thread(target=trabalho, daemon=True).start()

    def eventos():
        while True:
            item = fila.get()

            if item is None:
                break

            yield json.dumps(item, ensure_ascii=False) + "\n"

    return StreamingResponse(
        eventos(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ============================================================
# HISTÓRICO DAS CONVERSAS
# ============================================================

@router.get("/conversas")
def listar_conversas(
    limite: int = Query(default=30, ge=1, le=100),
    incluir_mensagens: bool = False,
):
    """Conversas salvas, da mais recente para a mais antiga."""
    return historico_chat.listar_conversas(
        limite=limite, incluir_mensagens=incluir_mensagens
    )


@router.get("/conversas/{conversa_id}")
def obter_conversa(conversa_id: str):
    if not historico_chat.id_valido(conversa_id):
        raise HTTPException(status_code=422, detail="Identificador inválido.")

    conversa = historico_chat.obter_conversa(conversa_id)

    if conversa is None:
        raise HTTPException(status_code=404, detail="Conversa não encontrada.")

    return conversa


@router.delete("/conversas/{conversa_id}", status_code=204)
def excluir_conversa(conversa_id: str):
    if not historico_chat.id_valido(conversa_id):
        raise HTTPException(status_code=422, detail="Identificador inválido.")

    historico_chat.excluir_conversa(conversa_id)


@router.delete("/conversas", status_code=204)
def excluir_todas_as_conversas():
    historico_chat.excluir_todas()
