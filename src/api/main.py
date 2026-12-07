"""
API da triagem: um endpoint por etapa, chamado nó a nó pelo workflow do n8n.

    uvicorn src.api.main:app --port 8000     → http://localhost:8000/docs (Swagger) · http://localhost:8000/ (simulador)

O simulador (docs/index.html servido em /) chama /simulador/disparar, que envia os eventos de
demo para os webhooks reais do n8n (Drive, e-mail, ERP). Cada execução aparece no n8n e o painel
acompanha o progresso lendo /estado. Sem n8n no ar, o mesmo fluxo roda aqui mesmo (modo "api").
"""

from __future__ import annotations

import logging
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.config import VERSAO, Config
from src.ingestao import EventoInvalido
from src.servico import Triagem

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("triagem")

app = FastAPI(title="Triagem inteligente de documentos", version=VERSAO,
              description="Etapas da triagem expostas para o n8n. Dados 100% fictícios.")
_lock_ingestao = threading.Lock()


@lru_cache
def triagem() -> Triagem:
    return Triagem(Config())


class Ingestao(BaseModel):
    canal: str = Field(description="drive | email | erp")
    body: dict[str, Any] = Field(description="payload recebido pelo webhook do canal")


class Doc(BaseModel):
    id: str


class Revisao(BaseModel):
    id: str
    acao: str = Field("aprovar", description="aprovar | corrigir | rejeitar")
    revisor: str = "revisor"
    tipo: str | None = None
    campos: dict[str, Any] | None = None


class Disparo(BaseModel):
    canais: list[str] = ["drive", "email", "erp"]
    reiniciar: bool = True
    intervalo_ms: int = 300


def _doc(fn, doc_id: str, **kw):
    try:
        return fn(doc_id, **kw)
    except KeyError as erro:
        raise HTTPException(404, str(erro)) from erro
    except ValueError as erro:
        raise HTTPException(422, str(erro)) from erro


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "versao": VERSAO}


# ---------------------------------------------------------------- etapas (n8n)
@app.post("/ingestao", summary="1. Normaliza o evento do canal e deduplica por hash")
def ingestao(req: Ingestao) -> dict:
    try:
        with _lock_ingestao:
            return {"documentos": triagem().ingerir(req.canal, req.body)}
    except EventoInvalido as erro:
        triagem()._evento("ingestao", f"Evento rejeitado ({req.canal}): {erro}", "ERROR")
        raise HTTPException(422, str(erro)) from erro


@app.post("/duplicado", summary="Registra o replay/duplicado ignorado")
def duplicado(req: Doc) -> dict:
    return _doc(triagem().registrar_duplicado, req.id)


@app.post("/extracao", summary="2. Texto do PDF ou OCR")
def extracao(req: Doc) -> dict:
    return _doc(triagem().extrair, req.id)


@app.post("/classificacao", summary="3. Agente classificador com RAG")
def classificacao(req: Doc) -> dict:
    return _doc(triagem().classificar, req.id)


@app.post("/validacao", summary="4-5. Validações, confiança por campo e decisão")
def validacao(req: Doc) -> dict:
    return _doc(triagem().validar, req.id)


@app.post("/arquivamento", summary="6. Renomeia, move para a pasta do tipo e atualiza o índice")
def arquivamento(req: Doc) -> dict:
    return _doc(triagem().arquivar, req.id)


@app.post("/revisao/enfileirar", summary="6b. Envia para a fila de revisão humana")
def enfileirar(req: Doc) -> dict:
    return _doc(triagem().enfileirar, req.id)


@app.get("/revisao", summary="Fila de revisão humana")
def fila() -> list[dict]:
    return [triagem().item(d) for d in triagem().estado.listar("revisao")]


@app.post("/revisao/decidir", summary="Aprovar, corrigir ou rejeitar um documento da fila")
def decidir(req: Revisao) -> dict:
    return _doc(triagem().decidir_revisao, req.id, acao=req.acao, revisor=req.revisor, tipo=req.tipo, campos=req.campos)


@app.post("/auditoria", summary="7. Fecha a trilha do documento e devolve as métricas")
def auditoria(req: Doc) -> dict:
    return _doc(triagem().auditar, req.id)


@app.get("/monitor", summary="Documentos parados (SLA da fila e processamento travado) com alerta")
def monitor() -> dict:
    return triagem().monitorar()


@app.get("/metricas")
def metricas() -> dict:
    return triagem().metricas()


@app.get("/estado", summary="Payload completo do painel (mesmo formato do docs/resultado.json)")
def estado() -> dict:
    return triagem().payload()


@app.get("/documentos/{doc_id}")
def documento(doc_id: str) -> dict:
    try:
        return triagem().item(triagem().estado.obter(doc_id))
    except KeyError as erro:
        raise HTTPException(404, str(erro)) from erro


# ---------------------------------------------------------------- demo e simulador
@app.get("/demo/eventos", summary="Eventos fictícios dos 3 canais (usado pelo gatilho manual do n8n)")
def demo_eventos() -> list[dict]:
    return triagem().eventos_demo()


@app.post("/demo/reiniciar", summary="Limpa banco, arquivo e trilha para uma nova demonstração")
def demo_reiniciar() -> dict:
    triagem().reiniciar()
    return {"ok": True}


@app.get("/arquivos/{nome}", summary="Armazenamento fictício (simula Drive/ERP)")
def arquivo(nome: str):
    pasta = (triagem().cfg.pasta_dados / "arquivos").resolve()
    caminho = (pasta / Path(nome).name).resolve()
    if caminho.parent != pasta or not caminho.exists():
        raise HTTPException(404, "Arquivo não encontrado")
    return FileResponse(caminho)


def _n8n_no_ar(cfg: Config) -> bool:
    try:
        return httpx.get(cfg.n8n_webhook_base.rsplit("/webhook", 1)[0] + "/healthz", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def _disparar(eventos: list[dict], via_n8n: bool, intervalo_ms: int) -> None:
    t = triagem()
    for e in eventos:
        try:
            if via_n8n:
                r = httpx.post(f"{t.cfg.n8n_webhook_base}/{e['canal']}", json=e["body"], timeout=10)
                r.raise_for_status()
            else:
                with _lock_ingestao:
                    docs = t.ingerir(e["canal"], e["body"])
                for d in docs:
                    if d["duplicado"]:
                        t.registrar_duplicado(d["id"])
                    else:
                        t.extrair(d["id"]); t.classificar(d["id"])  # noqa: E702
                        v = t.validar(d["id"])
                        t.arquivar(d["id"]) if v["decisao"] == "auto" else t.enfileirar(d["id"])
                    t.auditar(d["id"])
        except Exception as erro:  # noqa: BLE001
            t._evento("sistema", f"Falha ao disparar evento {e['canal']}: {erro}", "ERROR")
        time.sleep(intervalo_ms / 1000)
    if not via_n8n:
        t.monitorar()
        return
    for _ in range(240):  # espera o n8n terminar os documentos e aciona o workflow de monitor
        time.sleep(0.5)
        if t.metricas()["em_processamento"] == 0:
            break
    try:
        httpx.post(f"{t.cfg.n8n_webhook_base}/monitor", json={"origem": "simulador"}, timeout=10)
    except httpx.HTTPError as erro:
        t._evento("sistema", f"Falha ao acionar o monitor no n8n: {erro}", "ERROR")


@app.post("/simulador/disparar", summary="Envia os eventos de demo aos webhooks do n8n (ou processa aqui sem n8n)")
def simulador_disparar(req: Disparo) -> dict:
    t = triagem()
    if req.reiniciar:
        t.reiniciar()
    eventos = [e for e in t.eventos_demo() if e["canal"] in req.canais]
    via_n8n = _n8n_no_ar(t.cfg)
    t._evento("sistema", f"Simulador disparou {len(eventos)} eventos " + ("para os webhooks do n8n" if via_n8n else "direto na API (n8n fora do ar)"))
    threading.Thread(target=_disparar, args=(eventos, via_n8n, req.intervalo_ms), daemon=True).start()
    return {"eventos": len(eventos), "modo": "n8n" if via_n8n else "api",
            "n8n": t.cfg.n8n_webhook_base.rsplit("/webhook", 1)[0]}


@app.post("/simulador/revisao", summary="Decisão do revisor via webhook do n8n (ou direto sem n8n)")
def simulador_revisao(req: Revisao) -> dict:
    t = triagem()
    if _n8n_no_ar(t.cfg):
        httpx.post(f"{t.cfg.n8n_webhook_base}/revisao", json=req.model_dump(), timeout=10).raise_for_status()
        return {"modo": "n8n"}
    return {"modo": "api", **decidir(req)}


@app.get("/", include_in_schema=False)
def raiz():
    return RedirectResponse("/painel/")


app.mount("/painel", StaticFiles(directory=Config().pasta_docs, html=True), name="painel")
