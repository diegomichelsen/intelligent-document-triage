"""
Gera os workflows do n8n em n8n/workflows/ (importados e publicados no `docker compose up`).

    python scripts/gerar_workflows.py

Manter os workflows como código evita JSON editado à mão e garante ids fixos: cada
`docker compose up` reimporta por cima, sem duplicar.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

PASTA = Path(__file__).resolve().parent.parent / "n8n" / "workflows"
API = "http://api:8000"
NS = uuid.UUID("6f1c2a4e-9d1b-4c55-8a51-1f0e3c7d2b90")


def uid(nome: str) -> str:
    return str(uuid.uuid5(NS, nome))


def nota(nome, texto, pos, largura=640, altura=200, cor=None):
    p = {"content": texto, "width": largura, "height": altura}
    if cor:
        p["color"] = cor
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.stickyNote", "typeVersion": 1, "position": pos, "parameters": p}


def webhook(nome, caminho, pos):
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.webhook", "typeVersion": 2, "position": pos,
            "webhookId": uid("hook-" + caminho),
            "parameters": {"httpMethod": "POST", "path": caminho, "options": {}}}


def http(nome, metodo, rota, pos, corpo=None):
    # batching: envia os itens do lote em paralelo (sem ele o n8n chama a API um item por vez)
    p = {"method": metodo, "url": f"{API}{rota}",
         "options": {"timeout": 120000, "batching": {"batch": {"batchSize": 20, "batchInterval": 0}}}}
    if corpo:
        p.update({"sendBody": True, "specifyBody": "json", "jsonBody": corpo})
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": pos, "parameters": p}


def se(nome, esquerda, operador, direita, pos):
    cond = {"id": uid(nome + "-c"), "leftValue": esquerda, "rightValue": direita, "operator": operador}
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.if", "typeVersion": 2.2, "position": pos,
            "parameters": {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                                          "conditions": [cond], "combinator": "and"}, "options": {}}}


def ligar(*pares):
    con: dict = {}
    for origem, destino, *saida in pares:
        idx = saida[0] if saida else 0
        lista = con.setdefault(origem, {"main": []})["main"]
        while len(lista) <= idx:
            lista.append([])
        lista[idx].append({"node": destino, "type": "main", "index": 0})
    return con


def workflow(id_, nome, nos, conexoes):
    return {"id": id_, "name": nome, "active": False, "pinData": {}, "nodes": nos, "connections": conexoes,
            "settings": {"executionOrder": "v1", "timezone": "America/Sao_Paulo", "saveManualExecutions": True,
                         "saveDataSuccessExecution": "all", "saveDataErrorExecution": "all"}}


ID = "={{ JSON.stringify({ id: $json.id }) }}"


def triagem():
    nos = [
        nota("Sobre", "## Triagem inteligente de documentos\n3 canais → normalização + idempotência → extração (PDF/OCR) → agente classificador com RAG → validações e confiança → arquivo automático ou revisão humana → auditoria.\n\n**Como ver rodando:** clique em *Execute workflow* (lote de demonstração) ou use o botão ▶ Executar do simulador em http://localhost:8000 — cada evento vira uma execução na aba *Executions*.",
             [-460, -300], 1060, 220),
        nota("Canais", "### Entrada (webhooks)\nEm produção: Google Drive Trigger, IMAP/Gmail e o webhook do ERP apontam para estes caminhos.", [-460, -40], 400, 640, 7),
        webhook("Google Drive · arquivo criado", "drive", [-400, 100]),
        webhook("E-mail · anexo recebido", "email", [-400, 260]),
        webhook("ERP · documento criado", "erp", [-400, 420]),
        {"id": uid("manual"), "name": "Executar lote de demonstração", "type": "n8n-nodes-base.manualTrigger", "typeVersion": 1,
         "position": [-400, 580], "parameters": {}},
        http("Buscar eventos fictícios", "GET", "/demo/eventos", [-180, 580]),
        http("1. Normalizar + idempotência", "POST", "/ingestao", [60, 260],
             "={{ JSON.stringify({ canal: $json.canal ?? $json.webhookUrl.split('/').pop(), body: $json.body }) }}"),
        {"id": uid("split"), "name": "Um item por arquivo", "type": "n8n-nodes-base.splitOut", "typeVersion": 1,
         "position": [280, 260], "parameters": {"fieldToSplitOut": "documentos", "options": {}}},
        se("Já processado? (hash)", "={{ $json.duplicado }}", {"type": "boolean", "operation": "true", "singleValue": True}, "", [500, 260]),
        http("Ignorar duplicado", "POST", "/duplicado", [740, 60], ID),
        http("2. Extrair texto (PDF/OCR)", "POST", "/extracao", [740, 380], ID),
        http("3. Agente classificador (RAG)", "POST", "/classificacao", [960, 380], ID),
        http("4. Validar + confiança", "POST", "/validacao", [1180, 380], ID),
        se("Confiança alta?", "={{ $json.decisao }}", {"type": "string", "operation": "equals"}, "auto", [1400, 380]),
        http("5a. Arquivar (renomear + mover + índice)", "POST", "/arquivamento", [1640, 240], ID),
        http("5b. Fila de revisão humana", "POST", "/revisao/enfileirar", [1640, 520], ID),
        http("6. Auditoria + métricas", "POST", "/auditoria", [1900, 260], ID),
        nota("Decisão", "### Decisão\nArquiva sozinho só com confiança ≥ 80%, validações ok (CNPJ, CPF, datas, somas) e nenhuma regra da empresa pedindo revisão (ex.: NF acima da alçada).",
             [1340, 720], 460, 150, 5),
    ]
    con = ligar(
        ("Google Drive · arquivo criado", "1. Normalizar + idempotência"),
        ("E-mail · anexo recebido", "1. Normalizar + idempotência"),
        ("ERP · documento criado", "1. Normalizar + idempotência"),
        ("Executar lote de demonstração", "Buscar eventos fictícios"),
        ("Buscar eventos fictícios", "1. Normalizar + idempotência"),
        ("1. Normalizar + idempotência", "Um item por arquivo"),
        ("Um item por arquivo", "Já processado? (hash)"),
        ("Já processado? (hash)", "Ignorar duplicado", 0),
        ("Já processado? (hash)", "2. Extrair texto (PDF/OCR)", 1),
        ("2. Extrair texto (PDF/OCR)", "3. Agente classificador (RAG)"),
        ("3. Agente classificador (RAG)", "4. Validar + confiança"),
        ("4. Validar + confiança", "Confiança alta?"),
        ("Confiança alta?", "5a. Arquivar (renomear + mover + índice)", 0),
        ("Confiança alta?", "5b. Fila de revisão humana", 1),
        ("5a. Arquivar (renomear + mover + índice)", "6. Auditoria + métricas"),
        ("5b. Fila de revisão humana", "6. Auditoria + métricas"),
        ("Ignorar duplicado", "6. Auditoria + métricas"),
    )
    return workflow("docTriagem00001", "Triagem de documentos · ponta a ponta", nos, con)


def revisao():
    nos = [
        nota("Sobre", "## Revisão humana\nO revisor aprova, corrige ou rejeita um documento da fila (botões do simulador ou da sua ferramenta interna). Aprovado/corrigido → arquivado com o nome padrão e auditado.", [-60, -240], 720, 170),
        webhook("Decisão do revisor", "revisao", [0, 0]),
        http("Aplicar decisão + arquivar", "POST", "/revisao/decidir", [240, 0], "={{ JSON.stringify($json.body) }}"),
        http("Auditoria", "POST", "/auditoria", [480, 0], ID),
    ]
    con = ligar(("Decisão do revisor", "Aplicar decisão + arquivar"), ("Aplicar decisão + arquivar", "Auditoria"))
    return workflow("docRevisao00001", "Triagem de documentos · revisão humana", nos, con)


def monitor():
    nos = [
        nota("Sobre", "## Monitor de documentos parados\nA cada 30 min: alerta (Slack) para documento na fila de revisão além do SLA (24 h) ou travado no processamento.", [-60, -240], 720, 170),
        {"id": uid("cron"), "name": "A cada 30 minutos", "type": "n8n-nodes-base.scheduleTrigger", "typeVersion": 1.2, "position": [0, 0],
         "parameters": {"rule": {"interval": [{"field": "minutes", "minutesInterval": 30}]}}},
        webhook("Ao fim de um lote", "monitor", [0, 180]),
        http("Verificar SLA e travamentos", "GET", "/monitor", [260, 80]),
        se("Novos alertas?", "={{ $json.alertas_novos.length }}", {"type": "number", "operation": "gt"}, 0, [500, 80]),
        {"id": uid("slack"), "name": "Alerta enviado (Slack)", "type": "n8n-nodes-base.noOp", "typeVersion": 1, "position": [740, 0], "parameters": {}},
        {"id": uid("ok"), "name": "Tudo em dia", "type": "n8n-nodes-base.noOp", "typeVersion": 1, "position": [740, 180], "parameters": {}},
    ]
    con = ligar(("A cada 30 minutos", "Verificar SLA e travamentos"), ("Ao fim de um lote", "Verificar SLA e travamentos"),
                ("Verificar SLA e travamentos", "Novos alertas?"), ("Novos alertas?", "Alerta enviado (Slack)", 0),
                ("Novos alertas?", "Tudo em dia", 1))
    return workflow("docMonitor00001", "Triagem de documentos · monitor", nos, con)


if __name__ == "__main__":
    PASTA.mkdir(parents=True, exist_ok=True)
    for nome, wf in (("triagem-documentos", triagem()), ("revisao-humana", revisao()), ("monitor-documentos", monitor())):
        (PASTA / f"{nome}.json").write_text(json.dumps(wf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"n8n/workflows/{nome}.json · {len(wf['nodes'])} nós")
