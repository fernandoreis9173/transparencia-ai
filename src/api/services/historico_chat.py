"""
Histórico das conversas do assistente.

Fica em um arquivo SQLite local (data/chat/chat_historico.sqlite3), separado
do PostgreSQL das despesas: nenhuma tabela ou view do banco analítico é
criada ou alterada. O caminho pode ser trocado com CHAT_HISTORICO_DB.

O aplicativo não tem login, então o histórico é compartilhado por quem
acessa esta API.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
CAMINHO_PADRAO = RAIZ / "data" / "chat" / "chat_historico.sqlite3"

MAX_CONVERSAS = 100
MAX_MENSAGENS_POR_CONVERSA = 200
PADRAO_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversas (
    id TEXT PRIMARY KEY,
    titulo TEXT NOT NULL,
    criada_em REAL NOT NULL,
    atualizada_em REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS mensagens (
    id TEXT PRIMARY KEY,
    conversa_id TEXT NOT NULL REFERENCES conversas(id) ON DELETE CASCADE,
    ordem INTEGER NOT NULL,
    pergunta TEXT NOT NULL,
    resposta TEXT,
    provedor TEXT,
    aviso TEXT,
    erro TEXT,
    intencao TEXT,
    dados_json TEXT,
    quantidade_resultados INTEGER,
    total_pendentes INTEGER,
    criada_em REAL NOT NULL,
    consulta_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_mensagens_conversa ON mensagens (conversa_id, ordem);
"""


def caminho_banco() -> Path:
    return Path(os.getenv("CHAT_HISTORICO_DB") or CAMINHO_PADRAO)


def _conectar() -> sqlite3.Connection:
    caminho = caminho_banco()
    caminho.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(caminho, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(_SCHEMA)

    # Bancos criados antes da coluna consulta_json.
    colunas = {linha["name"] for linha in conn.execute("PRAGMA table_info(mensagens)")}

    if "consulta_json" not in colunas:
        conn.execute("ALTER TABLE mensagens ADD COLUMN consulta_json TEXT")
        conn.commit()

    return conn


def id_valido(valor: str | None) -> bool:
    return bool(valor and PADRAO_ID.match(valor))


def novo_id() -> str:
    return uuid.uuid4().hex


def _titulo(pergunta: str) -> str:
    limpo = re.sub(r"\s+", " ", pergunta).strip()
    return limpo if len(limpo) <= 60 else f"{limpo[:57]}..."


def salvar_mensagem(
    conversa_id: str,
    mensagem_id: str,
    pergunta: str,
    resposta: str | None = None,
    provedor: str | None = None,
    aviso: str | None = None,
    erro: str | None = None,
    intencao: str | None = None,
    dados: list | None = None,
    quantidade_resultados: int | None = None,
    total_pendentes: int | None = None,
    consulta: dict | None = None,
) -> None:
    """Grava a pergunta/resposta, criando a conversa na primeira mensagem."""
    agora = time.time()

    with closing(_conectar()) as conn, conn:
        existe = conn.execute(
            "SELECT 1 FROM conversas WHERE id = ?", (conversa_id,)
        ).fetchone()

        if not existe:
            conn.execute(
                "INSERT INTO conversas (id, titulo, criada_em, atualizada_em) VALUES (?, ?, ?, ?)",
                (conversa_id, _titulo(pergunta), agora, agora),
            )

        ordem = conn.execute(
            "SELECT COALESCE(MAX(ordem), -1) + 1 FROM mensagens WHERE conversa_id = ?",
            (conversa_id,),
        ).fetchone()[0]

        conn.execute(
            """
            INSERT OR REPLACE INTO mensagens
                (id, conversa_id, ordem, pergunta, resposta, provedor, aviso, erro,
                 intencao, dados_json, quantidade_resultados, total_pendentes, criada_em, consulta_json)
            VALUES (?, ?, COALESCE((SELECT ordem FROM mensagens WHERE id = ?), ?),
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mensagem_id, conversa_id, mensagem_id, ordem, pergunta, resposta, provedor,
                aviso, erro, intencao,
                json.dumps(dados, ensure_ascii=False, default=str) if dados is not None else None,
                quantidade_resultados, total_pendentes, agora,
                json.dumps(consulta, ensure_ascii=False) if consulta is not None else None,
            ),
        )
        conn.execute(
            "UPDATE conversas SET atualizada_em = ? WHERE id = ?", (agora, conversa_id)
        )

        # Mantém o arquivo pequeno: descarta as conversas e mensagens mais antigas.
        conn.execute(
            """
            DELETE FROM conversas WHERE id IN (
                SELECT id FROM conversas ORDER BY atualizada_em DESC LIMIT -1 OFFSET ?
            )
            """,
            (MAX_CONVERSAS,),
        )
        conn.execute(
            """
            DELETE FROM mensagens WHERE conversa_id = ? AND id IN (
                SELECT id FROM mensagens WHERE conversa_id = ?
                ORDER BY ordem DESC LIMIT -1 OFFSET ?
            )
            """,
            (conversa_id, conversa_id, MAX_MENSAGENS_POR_CONVERSA),
        )


def _mensagem_para_dict(linha: sqlite3.Row) -> dict:
    return {
        "id": linha["id"],
        "pergunta": linha["pergunta"],
        "resposta": linha["resposta"],
        "provedor": linha["provedor"],
        "aviso": linha["aviso"],
        "erro": linha["erro"],
        "intencao": linha["intencao"],
        "dados": json.loads(linha["dados_json"]) if linha["dados_json"] else [],
        "quantidade_resultados": linha["quantidade_resultados"],
        "total_pendentes": linha["total_pendentes"],
        "criada_em": linha["criada_em"],
        "consulta": json.loads(linha["consulta_json"]) if linha["consulta_json"] else None,
    }


def ultima_consulta(conversa_id: str) -> dict | None:
    """Parâmetros da última consulta paginável da conversa (para \"mais 10\")."""
    with closing(_conectar()) as conn:
        linha = conn.execute(
            """
            SELECT consulta_json FROM mensagens
            WHERE conversa_id = ? AND consulta_json IS NOT NULL
            ORDER BY ordem DESC LIMIT 1
            """,
            (conversa_id,),
        ).fetchone()

    return json.loads(linha["consulta_json"]) if linha else None


def listar_conversas(limite: int = 30, incluir_mensagens: bool = False) -> list[dict]:
    with closing(_conectar()) as conn:
        conversas = conn.execute(
            """
            SELECT c.*, (SELECT COUNT(*) FROM mensagens m WHERE m.conversa_id = c.id) AS total_mensagens
            FROM conversas c
            ORDER BY c.atualizada_em DESC
            LIMIT ?
            """,
            (limite,),
        ).fetchall()

        resultado = []

        for c in conversas:
            item = {
                "id": c["id"],
                "titulo": c["titulo"],
                "criada_em": c["criada_em"],
                "atualizada_em": c["atualizada_em"],
                "total_mensagens": c["total_mensagens"],
            }

            if incluir_mensagens:
                item["mensagens"] = [
                    _mensagem_para_dict(m)
                    for m in conn.execute(
                        "SELECT * FROM mensagens WHERE conversa_id = ? ORDER BY ordem",
                        (c["id"],),
                    )
                ]

            resultado.append(item)

        return resultado


def obter_conversa(conversa_id: str) -> dict | None:
    with closing(_conectar()) as conn:
        c = conn.execute("SELECT * FROM conversas WHERE id = ?", (conversa_id,)).fetchone()

        if c is None:
            return None

        mensagens = [
            _mensagem_para_dict(m)
            for m in conn.execute(
                "SELECT * FROM mensagens WHERE conversa_id = ? ORDER BY ordem", (conversa_id,)
            )
        ]

        return {
            "id": c["id"],
            "titulo": c["titulo"],
            "criada_em": c["criada_em"],
            "atualizada_em": c["atualizada_em"],
            "total_mensagens": len(mensagens),
            "mensagens": mensagens,
        }


def excluir_conversa(conversa_id: str) -> bool:
    with closing(_conectar()) as conn, conn:
        return conn.execute("DELETE FROM conversas WHERE id = ?", (conversa_id,)).rowcount > 0


def excluir_todas() -> int:
    with closing(_conectar()) as conn, conn:
        return conn.execute("DELETE FROM conversas").rowcount
