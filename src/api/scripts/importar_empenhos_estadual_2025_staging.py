from pathlib import Path
import csv
import sys
from decimal import Decimal, InvalidOperation

from src.db.connection import get_connection


# ============================================================
# CONFIGURAÇÕES
# ============================================================

RAIZ = Path(__file__).resolve().parents[3]

PASTA_CSV = RAIZ / "data" / "raw" / "empenhos_estadual_2025"

FONTE_ID = 1
TOTAL_ESPERADO = 949670
ARQUIVOS_ESPERADOS = 130333

COLUNAS = [
    "cnpj_cpf_favorecido",
    "nome_favorecido",
    "ano_exercicio",
    "cod_orgao",
    "cod_uo",
    "cod_funcao",
    "cod_subfuncao",
    "cod_programa",
    "cod_acao",
    "cod_elemento",
    "cod_ug",
    "cod_categoria_despesa",
    "cod_grupo",
    "cod_modalidade_aplicacao",
    "cod_item",
    "cod_fonte",
    "cod_fonte_detalhada",
    "cod_tipo_licitacao",
    "vl_empenhado",
    "vl_liquidado",
    "vl_pago",
    "vl_pago_rp",
    "vl_dotacao_atual",
    "vl_empenhado_inicial",
    "vl_reforco",
    "vl_anulacao",
    "nome_orgao",
    "nome_uo",
    "nome_ug",
    "nome_funcao",
    "nome_subfuncao",
    "nome_programa",
    "nome_acao",
    "nome_elemento",
    "nome_categoria_despesa",
    "nome_grupo",
    "nome_modalidade_aplicacao",
    "nome_item",
    "nome_fonte",
    "num_processo",
    "nome_tipo_licitacao",
    "indicador_restos",
    "data_registro_empenho",
    "num_empenho",
]

COLUNAS_DESTINO = COLUNAS + ["fonte_id"]

COLUNAS_INTEIRAS = {
    "ano_exercicio",
    "cod_orgao",
    "cod_uo",
    "cod_funcao",
    "cod_subfuncao",
    "cod_programa",
    "cod_acao",
    "cod_elemento",
    "cod_ug",
    "cod_categoria_despesa",
    "cod_grupo",
    "cod_modalidade_aplicacao",
    "cod_item",
    "cod_fonte",
    "cod_fonte_detalhada",
    "cod_tipo_licitacao",
}

SQL_COPY = """
COPY staging.despesa_sp (
    {colunas}
)
FROM STDIN
""".format(
    colunas=", ".join(COLUNAS_DESTINO)
)


def main():
    print("=" * 65)
    print("IMPORTAÇÃO DE EMPENHOS ESTADUAIS - STAGING")
    print("=" * 65)

    if not PASTA_CSV.exists():
        raise FileNotFoundError(
            f"Pasta não encontrada: {PASTA_CSV}"
        )

    arquivos = sorted(PASTA_CSV.rglob("*.csv"))

    print(f"Arquivos encontrados: {len(arquivos)}")

    if len(arquivos) != ARQUIVOS_ESPERADOS:
        raise ValueError(
            f"Esperados {ARQUIVOS_ESPERADOS} arquivos, "
            f"encontrados {len(arquivos)}. Carga cancelada."
        )

    total = 0

    # Uma única transação: em caso de erro, tudo será revertido.
    with get_connection() as conn:
        with conn.cursor() as cursor:

            # Protege contra uma carga acidental sobre staging preenchida.
            cursor.execute(
                "SELECT COUNT(*) FROM staging.despesa_sp"
            )
            existentes = cursor.fetchone()[0]

            if existentes != 0:
                raise RuntimeError(
                    f"Staging já possui {existentes} registros. "
                    "Carga cancelada para preservar os dados."
                )

            with cursor.copy(SQL_COPY) as copy:

                for indice, arquivo in enumerate(arquivos, start=1):

                    with arquivo.open(
                        "r",
                        encoding="utf-8-sig",
                        newline=""
                    ) as f:

                        leitor = csv.DictReader(f)

                        if leitor.fieldnames != COLUNAS:
                            raise ValueError(
                                f"Cabeçalho incompatível: {arquivo}"
                            )

                        for numero_linha, registro in enumerate(
                            leitor, start=2
                        ):

                            empenho = (
                                registro.get("num_empenho") or ""
                            ).strip()

                            if not empenho:
                                raise ValueError(
                                    f"num_empenho vazio: "
                                    f"{arquivo}, linha {numero_linha}"
                                )

                            valores = []

                            for coluna in COLUNAS:
                                valor = registro[coluna]

                                if valor is None or valor.strip() == "":
                                    valor = None

                                elif coluna in COLUNAS_INTEIRAS:
                                    try:
                                        numero = Decimal(valor.strip())

                                        if not numero.is_finite() or numero != numero.to_integral_value():
                                            raise ValueError(
                                                f"Valor inteiro inválido: {coluna}={valor}"
                                            )

                                        valor = str(int(numero))

                                    except (InvalidOperation, ValueError) as erro:
                                        raise ValueError(
                                            f"Erro no arquivo {arquivo}, "
                                            f"linha {numero_linha}, "
                                            f"coluna {coluna}: {valor}"
                                        ) from erro

                                valores.append(valor)

                            # Preserva o valor original validado.
                            valores[COLUNAS.index("num_empenho")] = empenho

                            valores.append(FONTE_ID)

                            copy.write_row(tuple(valores))
                            total += 1

                            if total % 10000 == 0:
                                print(
                                    f"Registros enviados: {total:,}"
                                )

                    if indice % 10000 == 0:
                        print(
                            f"Arquivos processados: "
                            f"{indice:,}/{len(arquivos):,}"
                        )

            if total != TOTAL_ESPERADO:
                raise ValueError(
                    f"Quantidade divergente: {total} registros. "
                    f"Esperados: {TOTAL_ESPERADO}. "
                    "A transação será revertida."
                )

            cursor.execute(
                "SELECT COUNT(*) FROM staging.despesa_sp"
            )
            total_banco = cursor.fetchone()[0]

            if total_banco != TOTAL_ESPERADO:
                raise ValueError(
                    f"Contagem divergente no banco: {total_banco}. "
                    "A transação será revertida."
                )

    print("\n" + "=" * 65)
    print("IMPORTAÇÃO CONCLUÍDA")
    print("=" * 65)
    print(f"Arquivos processados: {len(arquivos):,}")
    print(f"Registros importados: {total:,}")
    print(f"Fonte ID: {FONTE_ID}")
    print("Transação confirmada.")


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        print(f"\nERRO: {erro}", file=sys.stderr)
        sys.exit(1)
