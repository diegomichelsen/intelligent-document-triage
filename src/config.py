"""Configuração 12-factor: tudo vem de variável de ambiente, com padrão seguro para a demo."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

VERSAO = "1.0.0"
RAIZ = Path(__file__).resolve().parent.parent


def _float(nome: str, padrao: float) -> float:
    try:
        return float(os.getenv(nome, padrao))
    except ValueError:
        return padrao


@dataclass(frozen=True)
class Config:
    """Parâmetros da triagem. Caminhos relativos partem da raiz do repositório."""

    pasta_dados: Path = field(default_factory=lambda: Path(os.getenv("PASTA_DADOS", RAIZ / "data")))
    pasta_saida: Path = field(default_factory=lambda: Path(os.getenv("PASTA_SAIDA", RAIZ / "output")))
    pasta_docs: Path = field(default_factory=lambda: Path(os.getenv("PASTA_DOCS", RAIZ / "docs")))
    banco: str = field(default_factory=lambda: os.getenv("BANCO_TRIAGEM", ""))
    limiar_confianca: float = field(default_factory=lambda: _float("LIMIAR_CONFIANCA", 0.80))
    sla_revisao_horas: float = field(default_factory=lambda: _float("SLA_REVISAO_HORAS", 24))
    limite_alcada_nf: float = field(default_factory=lambda: _float("LIMITE_ALCADA_NF", 50000))
    rag_top_k: int = field(default_factory=lambda: int(_float("RAG_TOP_K", 3)))
    atraso_demo_ms: int = field(default_factory=lambda: int(_float("DEMO_ATRASO_MS", 0)))
    data_referencia: str = field(default_factory=lambda: os.getenv("DATA_REFERENCIA", ""))
    ambiente: str = field(default_factory=lambda: os.getenv("AMBIENTE", "local"))
    n8n_webhook_base: str = field(default_factory=lambda: os.getenv("N8N_WEBHOOK_BASE", "http://localhost:5678/webhook"))
    slack_webhook_url: str = field(default_factory=lambda: os.getenv("SLACK_WEBHOOK_URL", ""))

    @property
    def caminho_banco(self) -> Path:
        return Path(self.banco) if self.banco else self.pasta_saida / "triagem.db"

    @property
    def pasta_arquivo(self) -> Path:
        return self.pasta_saida / "arquivo"

    @property
    def pasta_entrada(self) -> Path:
        return self.pasta_saida / "entrada"
