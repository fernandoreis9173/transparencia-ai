"""
Interpretação local das perguntas do chat (sem IA):

- pergunta conceitual ("o que são anomalias?")
- quantidade pedida ("me retorne 10 anomalias")
- continuação ("me dê mais 10", "próximos")
- tolerância a erros de digitação ("animalias")
"""
from __future__ import annotations

import difflib
import re
import unicodedata

LIMITE_MAXIMO = 100


def normalizar(texto: str) -> str:
    """Minúsculas, sem acentos e com espaços normalizados."""
    texto = unicodedata.normalize("NFD", texto.casefold())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", texto).strip()


# ------------------------------------------------------------
# Erros de digitação
# ------------------------------------------------------------

def tem_termo_aproximado(texto_normalizado: str, termos: tuple[str, ...], corte: float = 0.8) -> bool:
    """
    Verdadeiro se alguma palavra do texto é igual ou muito parecida com um dos
    termos (por exemplo, "animalias" para "anomalias").
    """
    palavras = re.findall(r"[a-z]{4,}", texto_normalizado)

    return any(
        difflib.get_close_matches(palavra, termos, n=1, cutoff=corte)
        for palavra in palavras
    )


# ------------------------------------------------------------
# Perguntas conceituais
# ------------------------------------------------------------

_PADROES_CONCEITO = (
    r"\bo que (e|sao|significa|significam|quer dizer|querem dizer)\b",
    r"\bo que seria\b",
    r"\bque (e|sao) (isso|isto)\b",
    r"\b(explique|explica|explicar|explique-me|defina|definir|conceito de|significado de)\b",
    r"\bcomo (funciona|funcionam|e calculad[oa]s?|sao calculad[oa]s?)\b",
    r"\bqual (e )?(o|a) (significado|diferenca|conceito)\b",
    r"\bdiferenca entre\b",
    r"\bpara que serve\b",
)


def eh_pergunta_conceitual(pergunta: str) -> bool:
    texto = normalizar(pergunta)
    return any(re.search(p, texto) for p in _PADROES_CONCEITO)


# ------------------------------------------------------------
# Quantidade pedida
# ------------------------------------------------------------

_NUMEROS_POR_EXTENSO = {
    "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5,
    "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12,
    "quinze": 15, "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50,
    "cem": 100, "cento": 100,
}

_SUBSTANTIVOS = (
    r"(anomalias?|animalias?|empenhos?|registros?|favorecidos?|fornecedores?|"
    r"unidades?|resultados?|linhas?|itens?|pagamentos?|despesas?|beneficiarios?)"
)


def extrair_quantidade(pergunta: str) -> int | None:
    """
    Número de itens pedido ("10 anomalias", "dez empenhos", "mais 20").
    Só considera números colados a um substantivo ou a "mais"/"top", para não
    confundir com anos ou códigos. Devolve None se não houver.
    """
    texto = normalizar(pergunta)

    for padrao in (
        rf"(?<![\d.,/])(\d{{1,5}})(?![\d.,/])\s+(?:\w+\s+){{0,2}}?{_SUBSTANTIVOS}\b",
        r"\b(?:mais|top|primeiros?|ultimos?|proximos?|proximas?)\s+(\d{1,5})(?![\d.,/])",
    ):
        achado = re.search(padrao, texto)

        if achado:
            numero = int(achado.group(1))

            if 1900 <= numero <= 2100:  # parece um ano, não uma quantidade
                continue

            return max(1, min(numero, LIMITE_MAXIMO))

    palavras = "|".join(_NUMEROS_POR_EXTENSO)

    achado = re.search(
        rf"\b(?:mais|top|primeiros?|proximos?|proximas?)?\s*({palavras})\s+(?:\w+\s+){{0,2}}?{_SUBSTANTIVOS}\b",
        texto,
    )

    if achado:
        return _NUMEROS_POR_EXTENSO[achado.group(1)]

    return None


# ------------------------------------------------------------
# Continuação ("mais 10", "próximos")
# ------------------------------------------------------------

_PADROES_CONTINUACAO = (
    r"\bmais\s+\d{1,3}\b",
    rf"\bmais\s+(?:(?:\d{{1,3}}|{'|'.join(_NUMEROS_POR_EXTENSO)})\s+)?{_SUBSTANTIVOS}\b",
    rf"\b(?:outros|outras)\s+(?:(?:\d{{1,3}}|{'|'.join(_NUMEROS_POR_EXTENSO)})\s+)?{_SUBSTANTIVOS}\b",
    r"\b(proximos|proximas|seguintes|continue|continua|prossiga)\b",
    r"\b(mostre|mostra|veja|ver|quero|me de|me mostre|exiba)\s+mais\b",
    r"\bmais\s*$",
)


def eh_continuacao(pergunta: str) -> bool:
    """
    Pedido para ver mais itens da consulta anterior. "Quais fornecedores
    receberam mais?" NÃO é continuação: "mais" ali não pede novos itens.
    """
    texto = normalizar(pergunta)

    if re.search(r"\b(receberam|recebeu|gastaram|gastou|pagaram|pagou)\s+mais\b", texto):
        return False

    return any(re.search(p, texto) for p in _PADROES_CONTINUACAO)
