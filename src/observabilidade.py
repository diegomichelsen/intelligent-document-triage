"""
7. Auditoria e observabilidade: log estruturado (JSON por linha), execução cronometrada e alertas.

- Cada etapa de cada documento vira um evento no banco (trilha de auditoria) e uma linha JSON
  em output/auditoria.jsonl, pronta para Loki/Datadog/CloudWatch.
- Alertas (falha de etapa, documento parado na fila além do SLA) vão para o Slack quando
  SLACK_WEBHOOK_URL existe; sem ela o envio é simulado e registrado, sem quebrar o job.
"""

from __future__ import annotations

import json
import logging
import time
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger("triagem")


class LogEstruturado:
    """Grava um JSON por linha (append) e espelha no logger padrão."""

    def __init__(self, caminho: Path):
        self.caminho = caminho
        caminho.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, evento: dict) -> None:
        with self.caminho.open("a", encoding="utf-8") as f:
            f.write(json.dumps(evento, ensure_ascii=False) + "\n")
        nivel = getattr(logging, evento.get("nivel", "INFO"), logging.INFO)
        log.log(nivel, "[%s] %s%s", evento["etapa"], f"{evento['doc_id']} · " if evento.get("doc_id") else "", evento["mensagem"])


def enviar_alerta(mensagem: str, slack_webhook_url: str) -> str:
    """Retorna 'slack' quando enviado ou 'simulado' quando não há webhook (ou ele falhou)."""
    if not slack_webhook_url:
        return "simulado"
    try:
        import httpx

        httpx.post(slack_webhook_url, json={"text": f":rotating_light: Triagem de documentos · {mensagem}"}, timeout=10).raise_for_status()
        return "slack"
    except Exception as erro:  # noqa: BLE001
        log.warning("Falha ao enviar alerta ao Slack (%s): registrado como simulado", erro)
        return "simulado"


class Execucao:
    """Mede o tempo de cada etapa macro de uma execução em lote."""

    def __init__(self):
        self.inicio = time.perf_counter()
        self.etapas: list[dict] = []

    @contextmanager
    def etapa(self, nome: str):
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.etapas.append({"etapa": nome, "ms": round((time.perf_counter() - t0) * 1000)})

    @property
    def duracao_ms(self) -> int:
        return round((time.perf_counter() - self.inicio) * 1000)
