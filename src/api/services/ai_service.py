
import logging
import time
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal

from src.api.services.gemini_service import (
    classificar_pergunta,
    gerar_resposta as gerar_resposta_gemini,
)
from src.api.services.glossario import texto_explicativo
from src.api.services.openai_service import gerar_resposta_openai

logger = logging.getLogger(__name__)


def formatar_brl(valor) -> str:
    try:
        numero = float(valor or 0)
    except (TypeError, ValueError):
        return "Não informado"

    numero_formatado = f"{numero:,.2f}"
    numero_formatado = (
        numero_formatado
        .replace(",", "X")
        .replace(".", ",")
        .replace("X", ".")
    )
    return f"R$ {numero_formatado}"


def formatar_data(valor) -> str:
    if isinstance(valor, (date, datetime)):
        return valor.strftime("%d/%m/%Y")
    return str(valor) if valor else "Não informada"


def formatar_quantidade(valor) -> str:
    try:
        return f"{int(valor):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "0"


def gerar_fallback_listagem_pagamentos(dados: dict) -> str:
    total = dados.get("total_encontrado", 0)
    empenhos = dados.get("empenhos", [])

    linhas = [
        f"Foram encontrados {formatar_quantidade(total)} "
        "empenhos pendentes de pagamento.",
        "",
        f"Exibindo os {len(empenhos)} registros retornados, "
        "ordenados pelo valor empenhado:",
        "",
    ]

    for item in empenhos:
        linhas.extend([
            f"Empenho: {item.get('num_empenho', 'Não informado')}",
            f"Favorecido: {item.get('nome_favorecido', 'Não informado')}",
            f"Órgão: {item.get('nome_orgao', 'Não informado')}",
            f"Unidade orçamentária: {item.get('nome_uo', 'Não informada')}",
            f"Data do registro: {formatar_data(item.get('data_registro_empenho'))}",
            f"Valor empenhado: {formatar_brl(item.get('vl_empenhado'))}",
            f"Valor liquidado: {formatar_brl(item.get('vl_liquidado'))}",
            f"Valor pago: {formatar_brl(item.get('vl_pago'))}",
            "",
        ])

    if total > len(empenhos):
        linhas.append(
            f"Observação: foram encontrados {formatar_quantidade(total)} "
            f"registros, mas apenas {len(empenhos)} são exibidos nesta resposta."
        )

    return "\n".join(linhas)


def gerar_fallback_resumo(dados) -> str:
    registro = dados[0] if isinstance(dados, list) and dados else dados

    if not isinstance(registro, dict):
        return "A consulta foi realizada, mas não retornou um resumo disponível."

    linhas = [
        "Resumo da execução das despesas públicas:",
        "",
        f"Quantidade de empenhos: "
        f"{formatar_quantidade(registro.get('quantidade_empenhos'))}",
        f"Total empenhado: {formatar_brl(registro.get('total_empenhado'))}",
        f"Total liquidado: {formatar_brl(registro.get('total_liquidado'))}",
        f"Total pago: {formatar_brl(registro.get('total_pago'))}",
        "",
        "Situação dos pagamentos:",
        f"- Não pagos: {formatar_quantidade(registro.get('quantidade_nao_pago'))}",
        f"- Pagamento parcial: "
        f"{formatar_quantidade(registro.get('quantidade_pagamento_parcial'))}",
        f"- Pagos: {formatar_quantidade(registro.get('quantidade_pago'))}",
        "",
        f"Registros sinalizados para análise: "
        f"{formatar_quantidade(registro.get('quantidade_anomalias'))}",
    ]
    return "\n".join(linhas)


def gerar_fallback_situacao_pagamento(dados) -> str:
    if not isinstance(dados, list) or not dados:
        return "Não foram encontrados registros para os filtros informados."

    nomes = {
        "NAO_PAGO": "Não pago",
        "PAGAMENTO_PARCIAL": "Pagamento parcial",
        "PAGO": "Pago",
    }

    linhas = ["Resumo da situação dos pagamentos:", ""]

    for item in dados:
        situacao = nomes.get(
            item.get("situacao_pagamento"),
            item.get("situacao_pagamento", "Não informada"),
        )
        linhas.extend([
            f"Situação: {situacao}",
            f"Quantidade de empenhos: "
            f"{formatar_quantidade(item.get('quantidade_empenhos'))}",
            f"Total empenhado: {formatar_brl(item.get('total_empenhado'))}",
            f"Total liquidado: {formatar_brl(item.get('total_liquidado'))}",
            f"Total pago: {formatar_brl(item.get('total_pago'))}",
            "",
        ])

    return "\n".join(linhas)


def gerar_fallback_listagem(dados, intencao: str) -> str:
    if not isinstance(dados, list) or not dados:
        return "Não foram encontrados registros para os filtros informados."

    linhas = []

    if intencao == "anomalias":
        linhas.extend([
            "Registros sinalizados para análise:",
            "",
            "O critério utilizado identifica casos em que o valor "
            "liquidado supera o valor empenhado. Isso é um alerta "
            "para verificação, não uma comprovação de irregularidade.",
            "",
        ])
    elif intencao == "maiores_empenhos":
        linhas.extend([
            "Maiores empenhos por valor empenhado:",
            "",
        ])
    elif intencao == "top_favorecidos":
        linhas.extend([
            "Favorecidos com maiores valores empenhados:",
            "",
        ])
    elif intencao == "unidades":
        linhas.extend([
            "Resumo por unidade orçamentária:",
            "",
        ])
    elif intencao == "evolucao_mensal":
        linhas.extend([
            "Evolução mensal das despesas:",
            "",
        ])

    for indice, item in enumerate(dados, start=1):
        if intencao == "anomalias":
            diferenca = item.get("diferenca_liquidado_empenhado")
            linhas.extend([
                f"{indice}. Empenho: {item.get('num_empenho', 'Não informado')}",
                f"   Favorecido: {item.get('nome_favorecido', 'Não informado')}",
                f"   Órgão: {item.get('nome_orgao', 'Não informado')}",
                f"   Valor empenhado: {formatar_brl(item.get('vl_empenhado'))}",
                f"   Valor liquidado: {formatar_brl(item.get('vl_liquidado'))}",
                f"   Diferença liquidado - empenhado: {formatar_brl(diferenca)}",
                "",
            ])

        elif intencao == "maiores_empenhos":
            linhas.extend([
                f"{indice}. Empenho: {item.get('num_empenho', 'Não informado')}",
                f"   Favorecido: {item.get('nome_favorecido', 'Não informado')}",
                f"   Unidade: {item.get('nome_uo', 'Não informada')}",
                f"   Data: {formatar_data(item.get('data_registro_empenho'))}",
                f"   Valor empenhado: {formatar_brl(item.get('vl_empenhado'))}",
                f"   Valor liquidado: {formatar_brl(item.get('vl_liquidado'))}",
                f"   Valor pago: {formatar_brl(item.get('vl_pago'))}",
                "",
            ])

        elif intencao == "top_favorecidos":
            linhas.extend([
                f"{indice}. {item.get('nome_favorecido', 'Não informado')}",
                f"   Quantidade de empenhos: "
                f"{formatar_quantidade(item.get('quantidade_empenhos'))}",
                f"   Total empenhado: {formatar_brl(item.get('total_empenhado'))}",
                f"   Total pago: {formatar_brl(item.get('total_pago'))}",
                "",
            ])

        elif intencao == "unidades":
            linhas.extend([
                f"{indice}. {item.get('nome_uo', 'Não informada')}",
                f"   Código: {item.get('cod_uo', 'Não informado')}",
                f"   Quantidade de empenhos: "
                f"{formatar_quantidade(item.get('quantidade_empenhos'))}",
                f"   Total empenhado: {formatar_brl(item.get('total_empenhado'))}",
                "",
            ])

        elif intencao == "evolucao_mensal":
            linhas.extend([
                f"{indice}. Mês: {formatar_data(item.get('mes'))}",
                f"   Quantidade de empenhos: "
                f"{formatar_quantidade(item.get('quantidade_empenhos'))}",
                f"   Total empenhado: {formatar_brl(item.get('total_empenhado'))}",
                f"   Total liquidado: {formatar_brl(item.get('total_liquidado'))}",
                f"   Total pago: {formatar_brl(item.get('total_pago'))}",
                "",
            ])

    return "\n".join(linhas)


def gerar_fallback(dados, intencao: str) -> str:
    if intencao == "conceito" and isinstance(dados, dict):
        return texto_explicativo(dados.get("glossario") or {}, dados.get("resumo_da_base"))

    if (
        intencao == "situacao_pagamento"
        and isinstance(dados, dict)
        and "total_encontrado" in dados
        and "empenhos" in dados
    ):
        return gerar_fallback_listagem_pagamentos(dados)

    if intencao == "resumo":
        return gerar_fallback_resumo(dados)

    if intencao == "situacao_pagamento":
        return gerar_fallback_situacao_pagamento(dados)

    if intencao in {
        "anomalias",
        "maiores_empenhos",
        "top_favorecidos",
        "unidades",
        "evolucao_mensal",
    }:
        return gerar_fallback_listagem(dados, intencao)

    return (
        "A consulta ao PostgreSQL foi realizada, mas ainda não existe "
        "um formatador específico para essa intenção."
    )


def resposta_indisponivel(resposta: str | None) -> bool:
    mensagem = (resposta or "").strip().casefold()

    return (
        not mensagem
        or "gemini está temporariamente indisponível" in mensagem
        or "não foi possível gerar uma explicação" in mensagem
        or "não foi possível interpretar a pergunta" in mensagem
        or "não foi possível gerar uma resposta" in mensagem
    )


# ------------------------------------------------------------
# Disjuntor por provedor
#
# Quando um provedor falha por motivo que não se resolve em segundos
# (sem créditos, chave inválida, quota esgotada), as próximas perguntas
# pulam esse provedor por um tempo em vez de esperar a falha de novo.
# ------------------------------------------------------------

_bloqueados_ate: dict[str, float] = {}

PAUSA_PERMANENTE = 600   # sem créditos, chave inválida ou sem permissão
PAUSA_QUOTA = 120        # limite de taxa temporário
PAUSA_INSTAVEL = 60      # 503, timeout e falhas de rede


def _segundos_de_pausa(erro: Exception) -> int:
    texto = f"{type(erro).__name__} {erro}".casefold()

    if any(
        marca in texto
        for marca in (
            "insufficient_quota",
            "credit_balance",
            "no credits",
            "billing",
            "api key",
            "api_key",
            "permission_denied",
            "unauthenticated",
            "authenticationerror",
            "não configurad",
            "nao configurad",
        )
    ):
        return PAUSA_PERMANENTE

    if "429" in texto or "resource_exhausted" in texto or "ratelimit" in texto:
        return PAUSA_QUOTA

    return PAUSA_INSTAVEL


def _provedor_pausado(nome: str) -> bool:
    return _bloqueados_ate.get(nome, 0.0) > time.monotonic()


def _motivo_curto(erro: Exception) -> str:
    segundos = _segundos_de_pausa(erro)

    if segundos == PAUSA_PERMANENTE:
        return "sem créditos ou chave inválida"

    if segundos == PAUSA_QUOTA:
        return "limite de uso atingido"

    return "indisponível no momento"


def _pausar_provedor(nome: str, erro: Exception) -> None:
    segundos = _segundos_de_pausa(erro)
    _bloqueados_ate[nome] = time.monotonic() + segundos
    logger.warning(
        "%s indisponível (%s). Será ignorado por %ss.",
        nome,
        type(erro).__name__,
        segundos,
    )


def reiniciar_disjuntores() -> None:
    """Limpa as pausas dos provedores (usado em testes)."""
    _bloqueados_ate.clear()


# Callback de progresso: ao_status(etapa, estado, detalhe)
#   etapa:  "gemini" | "openai" | "postgresql"
#   estado: "verificando" | "indisponivel" | "pulado" | "respondido"
AoStatus = Callable[[str, str, str | None], None]


def gerar_resposta_local(dados: list | dict, intencao: str) -> dict:
    """
    Resposta montada só com os dados do PostgreSQL, sem chamar IA.
    Usada quando a resposta é uma tabela de empenhos (a tabela já traz tudo)
    e como último recurso quando os provedores de IA falham.
    """
    return {
        "resposta": gerar_fallback(dados, intencao),
        "provedor": "postgresql",
    }


def gerar_resposta(
    pergunta: str,
    intencao: str,
    dados: list | dict,
    filtros_aplicados: dict,
    ao_status: AoStatus | None = None,
) -> dict:
    """
    Tenta Gemini, depois OpenAI, e por fim a resposta formatada localmente
    com os dados do PostgreSQL. Cada provedor tem tempo limite, e um
    provedor que falhou por quota, chave ou indisponibilidade fica em
    pausa para que as próximas perguntas respondam rápido.

    ao_status, se informado, recebe o andamento de cada etapa.
    """

    def avisar(etapa: str, estado: str, detalhe: str | None = None) -> None:
        if ao_status is not None:
            try:
                ao_status(etapa, estado, detalhe)
            except Exception:
                logger.exception("Falha ao informar o andamento da resposta.")

    argumentos = {
        "pergunta": pergunta,
        "intencao": intencao,
        "dados": dados,
        "filtros_aplicados": filtros_aplicados,
    }

    provedores = (
        ("gemini", lambda: gerar_resposta_gemini(**argumentos, estrito=True)),
        ("openai", lambda: gerar_resposta_openai(**argumentos)),
    )

    for nome, chamar in provedores:
        if _provedor_pausado(nome):
            logger.info("%s em pausa. Pulando.", nome)
            avisar(nome, "pulado", "em pausa por falhas recentes")
            continue

        avisar(nome, "verificando")

        try:
            resposta = chamar()

            if not resposta_indisponivel(resposta):
                logger.info("Resposta gerada por %s.", nome)
                avisar(nome, "respondido")
                return {"resposta": resposta.strip(), "provedor": nome}

            logger.warning("%s devolveu resposta vazia ou indisponível.", nome)
            erro = RuntimeError("resposta indisponível")
            _pausar_provedor(nome, erro)
            avisar(nome, "indisponivel", _motivo_curto(erro))

        except Exception as erro:
            _pausar_provedor(nome, erro)
            avisar(nome, "indisponivel", _motivo_curto(erro))

    logger.warning("Usando resposta formatada localmente com os dados do PostgreSQL.")
    avisar("postgresql", "verificando")
    resposta_local = {
        "resposta": gerar_fallback(dados, intencao),
        "provedor": "postgresql_fallback",
    }
    avisar("postgresql", "respondido")
    return resposta_local


__all__ = ["classificar_pergunta", "gerar_resposta", "gerar_resposta_local"]
