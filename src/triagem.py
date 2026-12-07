"""
Triagem inteligente de documentos: execução em lote (CI, agendamento e geração do painel).

Uso:
    python -m src.triagem                 # processa os eventos de demo dos 3 canais
    python -m src.triagem --sem-envio     # não tenta enviar alerta ao Slack

Etapas por documento (as mesmas que o workflow do n8n chama na API):
    1. Ingestão (Drive, e-mail, ERP) + idempotência por SHA-256
    2. Extração: texto do PDF ou OCR (Tesseract)
    3. Agente classificador com RAG (tipos de documento + regras da empresa)
    4. Validações (CNPJ, CPF, datas, somas) e confiança por campo
    5. Decisão: arquivar automaticamente × fila de revisão humana
    6. Arquivamento: renomeia (data_tipo_parte_numero), move para a pasta do tipo, atualiza o índice
    7. Auditoria: log estruturado, métricas e alertas (falhas e documentos parados)

Gera:
    output/arquivo/...            documentos arquivados + indice.json
    output/triagem.xlsx           relatório (documentos, fila de revisão, alertas)
    output/auditoria.jsonl        log estruturado (um JSON por linha)
    output/execucao.log           log da execução
    docs/resultado.json           payload do painel (também embutido em docs/index.html)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from dataclasses import replace

from src.config import Config
from src.observabilidade import Execucao
from src.servico import Triagem

log = logging.getLogger("triagem")


def gerar_excel(payload: dict, caminho) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    abas = {
        "Documentos": (["ID", "Canal", "Arquivo original", "Status", "Tipo", "Confiança", "Decisão", "Destino", "Motivos"],
                       [[i["id"], i["canal"], i["nome_original"], i["status"], i["tipo"], i["confianca"], i["decisao"],
                         i["destino"], "; ".join(i["motivos"])] for i in payload["itens"]]),
        "Fila de revisão": (["ID", "Arquivo", "Tipo", "Confiança", "Motivos"],
                            [[i["id"], i["nome_original"], i["tipo"], i["confianca"], "; ".join(i["motivos"])]
                             for i in payload["itens"] if i["status"] == "revisao"]),
        "Alertas": (["Quando", "Tipo", "Documento", "Mensagem", "Envio"],
                    [[a["ts"], a["tipo"], a["doc_id"], a["mensagem"], a["enviado"]] for a in payload["alertas"]]),
    }
    for n, (titulo, (cab, linhas)) in enumerate(abas.items()):
        ws = wb.active if n == 0 else wb.create_sheet()
        ws.title = titulo
        ws.append(cab)
        for linha in linhas:
            ws.append(linha)
        for c in ws[1]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="4338CA")
        ws.freeze_panes = "A2"
        for i, col in enumerate(ws.columns, 1):
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(10, *(len(str(c.value or "")) + 2 for c in col)))
    caminho.parent.mkdir(parents=True, exist_ok=True)
    wb.save(caminho)


def publicar_painel(payload: dict, cfg: Config) -> None:
    dados = json.dumps(payload, ensure_ascii=False, indent=1)
    (cfg.pasta_docs / "resultado.json").write_text(dados + "\n", encoding="utf-8")
    html = cfg.pasta_docs / "index.html"
    if html.exists():
        texto = html.read_text(encoding="utf-8")
        seguro = dados.replace("</", "<\\/")
        embutido = f'<!--DATA_START--><script id="dados" type="application/json">{seguro}</script><!--DATA_END-->'
        novo = re.sub(r"<!--DATA_START-->.*?<!--DATA_END-->", lambda _m: embutido, texto, flags=re.S)
        html.write_text(novo, encoding="utf-8")


def executar(cfg: Config | None = None, enviar: bool = True) -> dict:
    cfg = cfg or Config()
    if not enviar:
        cfg = replace(cfg, slack_webhook_url="")
    ex = Execucao()
    t = Triagem(cfg)
    with ex.etapa("lote: preparar"):
        t.reiniciar()
        eventos = t.eventos_demo()
    log.info("Processando %d eventos de %s", len(eventos), ", ".join(sorted({e["canal"] for e in eventos})))
    for canal in ("drive", "email", "erp"):
        with ex.etapa(f"lote: canal {canal}"):
            for e in (e for e in eventos if e["canal"] == canal):
                t.processar(canal, e["body"])
    with ex.etapa("lote: monitor"):
        t.monitorar()
    payload = t.payload(duracao_ms=ex.duracao_ms, etapas_lote=ex.etapas)
    with ex.etapa("lote: entregas"):
        gerar_excel(payload, cfg.pasta_saida / "triagem.xlsx")
        publicar_painel(payload, cfg)
    k = payload["kpis"]
    log.info("Concluído: %d recebidos · %d automáticos · %d em revisão · %d duplicado(s) · automação %.0f%% · %d ms",
             k["recebidos"], k["arquivados_auto"], k["em_revisao"], k["duplicados_evitados"], k["taxa_automacao"] * 100, ex.duracao_ms)
    return payload


def configurar_log(cfg: Config) -> None:
    cfg.pasta_saida.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S")
    raiz = logging.getLogger()
    raiz.setLevel(logging.INFO)
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(cfg.pasta_saida / "execucao.log", mode="w", encoding="utf-8")):
        h.setFormatter(fmt)
        raiz.addHandler(h)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--sem-envio", action="store_true", help="não envia alertas ao Slack (registra como simulado)")
    args = parser.parse_args()
    cfg = Config()
    configurar_log(cfg)
    os.environ.setdefault("PYTHONHASHSEED", "0")
    try:
        executar(cfg, enviar=not args.sem_envio)
        return 0
    except Exception:  # noqa: BLE001
        log.exception("Falha na execução da triagem")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
