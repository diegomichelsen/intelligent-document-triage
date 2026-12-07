"""
RAG: base de conhecimento com os tipos de documento e as regras da empresa.

Recuperação lexical BM25 (sem dependências) sobre trechos da base. O agente classificador
recebe os trechos mais relevantes como contexto: no modo simulado, o score dos tipos vira a
classificação; no modo Claude, os trechos vão no prompt para fundamentar a resposta.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

STOP = set("a o e de da do das dos em no na nos nas para por com sem um uma os as ao à que se sua seu".split())


def tokens(texto: str) -> list[str]:
    texto = unicodedata.normalize("NFKD", texto.lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return [t for t in re.findall(r"[a-z0-9\-]{2,}", texto) if t not in STOP]


@dataclass
class Trecho:
    id: str
    tipo: str          # tipo de documento a que se refere ("*" = todos)
    categoria: str     # "tipo_documento" | "regra"
    titulo: str
    texto: str


class BaseConhecimento:
    def __init__(self, pasta: Path):
        self.tipos = json.loads((pasta / "tipos_documento.json").read_text(encoding="utf-8"))
        self.regras = json.loads((pasta / "regras_empresa.json").read_text(encoding="utf-8"))
        self.trechos = [
            Trecho(f"TD-{t['tipo']}", t["tipo"], "tipo_documento", t["nome"],
                   f"{t['descricao']} Palavras-chave: {', '.join(t['palavras_chave'])}.")
            for t in self.tipos
        ] + [Trecho(r["id"], r["tipo"], "regra", r["titulo"], r["texto"]) for r in self.regras]
        self._docs = [tokens(f"{t.titulo} {t.texto}") for t in self.trechos]
        self._media = sum(map(len, self._docs)) / len(self._docs)
        df: dict[str, int] = {}
        for d in self._docs:
            for termo in set(d):
                df[termo] = df.get(termo, 0) + 1
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def tipo(self, nome: str) -> dict | None:
        return next((t for t in self.tipos if t["tipo"] == nome), None)

    def _bm25(self, consulta: list[str], i: int, k1: float = 1.4, b: float = 0.75) -> float:
        doc = self._docs[i]
        score = 0.0
        for termo in set(consulta):
            f = doc.count(termo)
            if f:
                score += self._idf.get(termo, 0) * f * (k1 + 1) / (f + k1 * (1 - b + b * len(doc) / self._media))
        return score

    def buscar(self, texto: str, k: int = 3, categoria: str | None = None, tipo: str | None = None) -> list[dict]:
        consulta = tokens(texto)
        resultado = []
        for i, t in enumerate(self.trechos):
            if categoria and t.categoria != categoria:
                continue
            if tipo and t.tipo not in (tipo, "*"):
                continue
            resultado.append({"id": t.id, "tipo": t.tipo, "categoria": t.categoria, "titulo": t.titulo,
                              "texto": t.texto, "score": round(self._bm25(consulta, i), 3)})
        resultado.sort(key=lambda r: (-r["score"], r["id"]))
        return resultado[:k]

    def regras_do_tipo(self, tipo: str) -> list[dict]:
        return [r for r in self.regras if r["tipo"] in (tipo, "*")]
