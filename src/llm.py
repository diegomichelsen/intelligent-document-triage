"""
Cliente do Claude usado pelo agente classificador.

Sem ANTHROPIC_API_KEY (ou com MODO_IA=simulado) o pipeline usa as regras determinísticas
de src/classificador.py: a demo e o CI rodam sem credenciais e sem custo.
"""

from __future__ import annotations

import json
import logging
import os

log = logging.getLogger("triagem")

MODELO_PADRAO = "claude-opus-5-5"


def ia_habilitada() -> bool:
    modo = (os.getenv("MODO_IA") or "auto").lower()
    if modo == "simulado":
        return False
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


def chamar_claude(sistema: str, conteudo: str, schema: dict) -> dict:
    """Uma chamada ao Claude com saída estruturada (JSON validado pelo schema)."""
    import anthropic  # import tardio: o modo simulado não precisa do SDK

    cliente = anthropic.Anthropic()
    resposta = cliente.beta.messages.create(
        model=os.getenv("MODELO_IA") or MODELO_PADRAO,
        max_tokens=16000,
        system=sistema,
        messages=[{"role": "user", "content": conteudo}],
        output_config={"effort": os.getenv("ESFORCO_IA") or "medium",
                       "format": {"type": "json_schema", "schema": schema}},
        # Se o modelo recusar a solicitação, o próprio servidor refaz em um modelo de fallback.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resposta.stop_reason == "refusal":
        raise RuntimeError("O modelo recusou a solicitação")
    texto = next(b.text for b in resposta.content if b.type == "text")
    log.debug("Claude: %s tokens de entrada, %s de saída", resposta.usage.input_tokens, resposta.usage.output_tokens)
    return json.loads(texto)
