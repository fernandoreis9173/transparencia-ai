import json
import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

API_KEY = os.getenv("OPENAI_API_KEY")
MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
TIMEOUT_SEGUNDOS = float(os.getenv("OPENAI_TIMEOUT", "10"))


def gerar_resposta_openai(
    pergunta: str,
    intencao: str,
    dados: list | dict,
    filtros_aplicados: dict,
) -> str:
    if not API_KEY:
        raise RuntimeError("OPENAI_API_KEY não configurada.")

    # max_retries=0: o SDK tentaria de novo sozinho (com espera), somando
    # dezenas de segundos antes de falhar. Quem decide o fallback é o ai_service.
    cliente = OpenAI(api_key=API_KEY, timeout=TIMEOUT_SEGUNDOS, max_retries=0)

    contexto = {
        "pergunta": pergunta,
        "intencao": intencao,
        "filtros_aplicados": filtros_aplicados,
        "dados_postgresql": dados,
    }

    instrucoes = f"""
Você é um assistente de análise de despesas públicas.

Responda em português brasileiro, com clareza e objetividade.
Utilize exclusivamente os dados fornecidos no contexto. Em perguntas conceituais
(intenção "conceito"), explique com base no glossário que acompanha os dados.
Não invente valores, órgãos, datas ou conclusões.
Diferencie quantidade de registros de valores monetários.
Se os dados não forem suficientes, informe essa limitação.
Não afirme que uma anomalia comprova fraude ou irregularidade.
Informe valores monetários em reais quando apropriado.

Contexto:
{json.dumps(contexto, ensure_ascii=False, default=str)}
"""

    resposta = cliente.responses.create(
        model=MODEL,
        input=instrucoes,
    )

    texto = (resposta.output_text or "").strip()

    if not texto:
        raise RuntimeError("A OpenAI retornou uma resposta vazia.")

    return texto
