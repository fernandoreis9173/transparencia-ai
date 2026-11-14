"""
Glossário das despesas públicas, usado nas perguntas conceituais
("o que são anomalias?"). As definições são fixas, redigidas para este
projeto, e servem tanto de contexto para a IA quanto de resposta local
quando nenhum provedor de IA está disponível.
"""
from __future__ import annotations

import re

from src.api.services.interpretador import normalizar

# termo -> (palavras-chave normalizadas, definição)
GLOSSARIO: dict[str, tuple[tuple[str, ...], str]] = {
    "Anomalia": (
        ("anomalia", "anomalias", "animalia", "sinalizado", "sinalizados", "inconsistencia"),
        "Neste painel, é o registro cujo valor liquidado é maior que o valor empenhado "
        "(liquidado > empenhado). É um sinal para verificação: pode refletir reforço ou "
        "anulação de empenho ainda não consolidada, ajuste contábil ou erro de registro. "
        "Não comprova, por si só, irregularidade ou fraude.",
    ),
    "Empenho": (
        ("empenho", "empenhos", "empenhado", "empenhados"),
        "Primeira etapa da despesa pública: o órgão reserva parte do orçamento para pagar "
        "um fornecedor ou serviço. O valor empenhado é o valor reservado, ainda não gasto.",
    ),
    "Liquidação": (
        ("liquidado", "liquidados", "liquidacao"),
        "Segunda etapa: a administração verifica que o bem foi entregue ou o serviço foi "
        "prestado e reconhece a dívida. O valor liquidado é o valor reconhecido como devido.",
    ),
    "Pagamento": (
        ("pago", "pagos", "pagamento", "pagamentos"),
        "Terceira etapa: o dinheiro sai efetivamente dos cofres públicos. O valor pago pode "
        "ser menor que o liquidado (pagamento parcial ou pendente).",
    ),
    "Restos a pagar": (
        ("restos", "resto"),
        "Despesas empenhadas em um exercício que são pagas somente no exercício seguinte. "
        "No painel, o valor pago de restos a pagar é mantido separado do valor pago comum.",
    ),
    "Situação do pagamento": (
        ("situacao", "pendente", "pendentes", "parcial"),
        "Classificação deste painel: NÃO PAGO (nada pago), PAGAMENTO PARCIAL (pago menor "
        "que o liquidado) e PAGO (pagamento igual ou maior que o liquidado).",
    ),
    "Unidade orçamentária (UO)": (
        ("unidade", "unidades", "uo", "orcamentaria"),
        "Subdivisão de um órgão que recebe dotação própria no orçamento, por exemplo uma "
        "secretaria, autarquia ou fundo. Cada empenho pertence a uma unidade.",
    ),
    "Órgão": (
        ("orgao", "orgaos"),
        "Estrutura da administração pública (por exemplo, uma Secretaria de Estado) que "
        "reúne uma ou mais unidades orçamentárias.",
    ),
    "Favorecido": (
        ("favorecido", "favorecidos", "fornecedor", "fornecedores", "beneficiario"),
        "Pessoa física ou jurídica que recebe o pagamento de um empenho.",
    ),
    "Exercício": (
        ("exercicio", "ano"),
        "Ano fiscal ao qual o orçamento e a execução das despesas se referem.",
    ),
}


def termos_da_pergunta(pergunta: str) -> dict[str, str]:
    """Definições relevantes para a pergunta; se nenhuma casar, devolve as principais."""
    texto = normalizar(pergunta)
    palavras = set(re.findall(r"[a-z]+", texto))

    achados = {
        termo: definicao
        for termo, (chaves, definicao) in GLOSSARIO.items()
        if palavras & set(chaves)
    }

    if achados:
        return achados

    return {
        termo: GLOSSARIO[termo][1]
        for termo in ("Empenho", "Liquidação", "Pagamento", "Anomalia")
    }


def texto_explicativo(termos: dict[str, str], resumo: dict | None = None) -> str:
    """Resposta local (sem IA) para uma pergunta conceitual."""
    linhas = []

    for termo, definicao in termos.items():
        linhas.append(f"{termo}: {definicao}")
        linhas.append("")

    if resumo and "Anomalia" in termos:
        anomalias = resumo.get("quantidade_anomalias")
        total = resumo.get("quantidade_empenhos")

        if anomalias is not None and total:
            linhas.append(
                f"Na base consultada há {int(anomalias):,} registros sinalizados "
                f"de um total de {int(total):,}.".replace(",", ".")
            )
            linhas.append(
                'Para ver exemplos, pergunte, por exemplo: "me mostre 10 anomalias".'
            )

    return "\n".join(linhas).strip()
