"""
Estado compartilhado da triagem em SQLite: documentos, hashes (idempotência), fila de revisão,
índice do arquivo e trilha de eventos. A API (chamada pelo n8n) e o pipeline em lote usam o mesmo banco.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS documentos (
    id TEXT PRIMARY KEY,
    hash TEXT,
    canal TEXT NOT NULL,
    origem TEXT NOT NULL,          -- registro da origem (JSON): evento, remetente, pasta, id externo
    nome_original TEXT NOT NULL,
    mime TEXT,
    caminho TEXT,
    status TEXT NOT NULL,          -- recebido | duplicado | extraido | classificado | validado | arquivado | revisao | erro
    duplicado_de TEXT,
    etapa TEXT,
    extracao TEXT,                 -- JSON: metodo, caracteres, confianca_ocr, texto
    tipo TEXT,
    confianca_tipo REAL,
    campos TEXT,                   -- JSON: {campo: {valor, confianca}}
    rag TEXT,                      -- JSON: trechos recuperados
    validacoes TEXT,               -- JSON
    confianca REAL,
    decisao TEXT,                  -- auto | revisao
    motivos TEXT,                  -- JSON
    destino TEXT,
    nome_final TEXT,
    revisor TEXT,
    recebido_em TEXT NOT NULL,
    enfileirado_em TEXT,
    finalizado_em TEXT,
    duracao_ms INTEGER DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_hash_original ON documentos(hash) WHERE duplicado_de IS NULL AND hash IS NOT NULL;
CREATE TABLE IF NOT EXISTS eventos (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    doc_id TEXT,
    etapa TEXT NOT NULL,
    nivel TEXT NOT NULL,
    mensagem TEXT NOT NULL,
    dados TEXT
);
CREATE TABLE IF NOT EXISTS alertas (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    tipo TEXT NOT NULL,
    doc_id TEXT,
    mensagem TEXT NOT NULL,
    enviado TEXT NOT NULL
);
"""

CAMPOS_JSON = {"origem", "extracao", "campos", "rag", "validacoes", "motivos"}


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Estado:
    def __init__(self, caminho: Path | str):
        self.caminho = Path(caminho)
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._con = sqlite3.connect(self.caminho, check_same_thread=False, isolation_level=None)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.executescript(ESQUEMA)

    @contextmanager
    def transacao(self):
        with self._lock:
            self._con.execute("BEGIN IMMEDIATE")
            try:
                yield self._con
                self._con.execute("COMMIT")
            except Exception:
                self._con.execute("ROLLBACK")
                raise

    def limpar(self) -> None:
        with self.transacao() as c:
            for tabela in ("documentos", "eventos", "alertas"):
                c.execute(f"DELETE FROM {tabela}")
            c.execute("DELETE FROM sqlite_sequence")

    # ---------------------------------------------------------------- documentos
    def inserir(self, doc: dict) -> None:
        dados = {k: json.dumps(v, ensure_ascii=False) if k in CAMPOS_JSON else v for k, v in doc.items()}
        colunas = ", ".join(dados)
        with self.transacao() as c:
            c.execute(f"INSERT INTO documentos ({colunas}) VALUES ({', '.join('?' * len(dados))})", list(dados.values()))

    def atualizar(self, doc_id: str, **campos) -> None:
        dados = {k: json.dumps(v, ensure_ascii=False) if k in CAMPOS_JSON else v for k, v in campos.items()}
        sets = ", ".join(f"{k} = ?" for k in dados)
        with self.transacao() as c:
            c.execute(f"UPDATE documentos SET {sets} WHERE id = ?", [*dados.values(), doc_id])

    @staticmethod
    def _linha(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        d = dict(row)
        for k in CAMPOS_JSON:
            if d.get(k):
                d[k] = json.loads(d[k])
        return d

    def obter(self, doc_id: str) -> dict:
        with self._lock:
            row = self._con.execute("SELECT * FROM documentos WHERE id = ?", (doc_id,)).fetchone()
        doc = self._linha(row)
        if doc is None:
            raise KeyError(f"Documento não encontrado: {doc_id}")
        return doc

    def por_hash(self, hash_: str) -> dict | None:
        with self._lock:
            row = self._con.execute(
                "SELECT * FROM documentos WHERE hash = ? AND duplicado_de IS NULL", (hash_,)).fetchone()
        return self._linha(row)

    def listar(self, status: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM documentos", ()
        if status:
            sql, args = sql + " WHERE status = ?", (status,)
        with self._lock:
            rows = self._con.execute(sql + " ORDER BY recebido_em, id", args).fetchall()
        return [self._linha(r) for r in rows]

    def proximo_id(self) -> str:
        with self._lock:
            n = self._con.execute("SELECT MAX(CAST(SUBSTR(id, 5) AS INTEGER)) FROM documentos").fetchone()[0]
        return f"DOC-{(n or 0) + 1:04d}"

    # ---------------------------------------------------------------- eventos e alertas
    def registrar_evento(self, etapa: str, mensagem: str, nivel: str = "INFO", doc_id: str | None = None,
                         dados: dict | None = None) -> dict:
        ev = {"ts": agora(), "doc_id": doc_id, "etapa": etapa, "nivel": nivel, "mensagem": mensagem,
              "dados": dados or {}}
        with self.transacao() as c:
            cur = c.execute("INSERT INTO eventos (ts, doc_id, etapa, nivel, mensagem, dados) VALUES (?,?,?,?,?,?)",
                            (ev["ts"], doc_id, etapa, nivel, mensagem, json.dumps(ev["dados"], ensure_ascii=False)))
            ev["seq"] = cur.lastrowid
        return ev

    def eventos(self, desde: int = 0) -> list[dict]:
        with self._lock:
            rows = self._con.execute("SELECT * FROM eventos WHERE seq > ? ORDER BY seq", (desde,)).fetchall()
        return [{**dict(r), "dados": json.loads(r["dados"] or "{}")} for r in rows]

    def registrar_alerta(self, tipo: str, mensagem: str, enviado: str, doc_id: str | None = None) -> dict:
        al = {"ts": agora(), "tipo": tipo, "doc_id": doc_id, "mensagem": mensagem, "enviado": enviado}
        with self.transacao() as c:
            c.execute("INSERT INTO alertas (ts, tipo, doc_id, mensagem, enviado) VALUES (?,?,?,?,?)",
                      (al["ts"], tipo, doc_id, mensagem, enviado))
        return al

    def alertas(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._con.execute("SELECT * FROM alertas ORDER BY seq").fetchall()]

    def ja_alertado(self, tipo: str, doc_id: str) -> bool:
        with self._lock:
            return self._con.execute("SELECT 1 FROM alertas WHERE tipo = ? AND doc_id = ?", (tipo, doc_id)).fetchone() is not None
