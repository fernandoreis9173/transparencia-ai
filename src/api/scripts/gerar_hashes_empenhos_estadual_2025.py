import hashlib
import json
from pathlib import Path

from src.db.connection import get_connection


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

TAMANHO_LOTE = 5000


def gerar_hash(valores):
    conteudo = json.dumps(
        valores,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(conteudo.encode("utf-8")).hexdigest()


def main():
    conn = get_connection()

    try:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM staging.despesa_sp"
            )
            total_staging = cursor.fetchone()[0]

            cursor.execute(
                "SELECT COUNT(*) FROM staging.despesa_sp_hash"
            )
            total_hashes = cursor.fetchone()[0]

        if total_staging != 949670:
            raise RuntimeError(
                f"Esperados 949670 registros, encontrados {total_staging}."
            )

        if total_hashes != 0:
            raise RuntimeError(
                f"A tabela auxiliar já possui {total_hashes} hashes. "
                "A operação foi interrompida para evitar duplicação."
            )

        colunas_sql = ", ".join(
            f'"{coluna}"' for coluna in COLUNAS
        )

        sql_select = f"""
            SELECT id_staging, {colunas_sql}
            FROM staging.despesa_sp
            ORDER BY id_staging
        """

        processados = 0

        with conn.cursor(name="cursor_hashes") as leitura:
            leitura.execute(sql_select)

            while True:
                lote = leitura.fetchmany(TAMANHO_LOTE)

                if not lote:
                    break

                valores_insert = []

                for linha in lote:
                    id_staging = linha[0]
                    dados_origem = list(linha[1:])

                    hash_origem = gerar_hash(dados_origem)

                    valores_insert.append(
                        (id_staging, hash_origem)
                    )

                with conn.cursor() as gravacao:
                    gravacao.executemany(
                        """
                        INSERT INTO staging.despesa_sp_hash (
                            id_staging,
                            registro_origem_hash
                        )
                        VALUES (%s, %s)
                        """,
                        valores_insert,
                    )

                processados += len(lote)

                print(
                    f"Processados: {processados:,} / "
                    f"{total_staging:,}"
                )

        conn.commit()

        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT
                    COUNT(*),
                    COUNT(DISTINCT id_staging),
                    COUNT(DISTINCT registro_origem_hash)
                FROM staging.despesa_sp_hash
            """)

            total, ids_distintos, hashes_distintos = (
                cursor.fetchone()
            )

        print("\n========== RESULTADO ==========")
        print(f"Registros na staging: {total_staging:,}")
        print(f"Hashes gerados: {total:,}")
        print(f"IDs distintos: {ids_distintos:,}")
        print(f"Hashes distintos: {hashes_distintos:,}")

        if total != total_staging:
            raise RuntimeError(
                "A quantidade de hashes não corresponde à staging."
            )

        if ids_distintos != total_staging:
            raise RuntimeError("Existem IDs de staging repetidos.")

        if hashes_distintos != total_staging:
            raise RuntimeError(
                "Foram encontrados hashes repetidos. "
                "A carga deve ser investigada antes de continuar."
            )

        print("\nValidação concluída com sucesso.")

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


if __name__ == "__main__":
    main()
