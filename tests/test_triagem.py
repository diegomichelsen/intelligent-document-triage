"""Testes das regras de negócio, do pipeline ponta a ponta, da API (como o n8n chama) e dos workflows."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from src import arquivamento, ingestao, validacao
from src.classificador import classificar, extrair_campos
from src.config import RAIZ, Config
from src.extracao import extrair, ocr_disponivel
from src.rag import BaseConhecimento
from src.servico import Triagem

DADOS = RAIZ / "data"
GABARITO = json.loads((DADOS / "gabarito.json").read_text(encoding="utf-8"))
BASE = BaseConhecimento(DADOS / "base_conhecimento")
HOJE = date(2026, 12, 7)
precisa_ocr = pytest.mark.skipif(not ocr_disponivel(), reason="Tesseract não instalado")


@pytest.fixture
def cfg(tmp_path, monkeypatch) -> Config:
    monkeypatch.setenv("MODO_IA", "simulado")
    docs = tmp_path / "docs"
    docs.mkdir()
    shutil.copy(RAIZ / "docs" / "index.html", docs / "index.html")
    return replace(Config(), pasta_saida=tmp_path / "output", pasta_docs=docs, banco="", data_referencia="2026-12-07",
                   atraso_demo_ms=0, slack_webhook_url="")


@pytest.fixture
def triagem(cfg) -> Triagem:
    t = Triagem(cfg)
    t.reiniciar()
    return t


# ---------------------------------------------------------------- validações
def test_cnpj_valido_e_invalido():
    assert validacao.cnpj_valido("11.222.333/0001-81")
    assert not validacao.cnpj_valido("11.222.333/0001-82")
    assert not validacao.cnpj_valido("11.111.111/1111-11")
    assert not validacao.cnpj_valido("123")


def test_cpf_valido_invalido_e_mascara():
    assert validacao.cpf_valido("529.982.247-25")
    assert not validacao.cpf_valido("529.982.247-26")
    assert validacao.mascarar_cpf("529.982.247-25") == "***.982.***-**"


def _nf(itens, total, data="05/03/2026"):
    c = lambda v: {"valor": v, "confianca": 0.99}  # noqa: E731
    return {"numero": c("1"), "data_emissao": c(data), "emitente": c("X"), "cnpj_emitente": c("11.222.333/0001-81"),
            "cnpj_destinatario": c("11.222.333/0001-81"), "valor_total": c(total),
            "itens": c([{"descricao": "a", "valor": v} for v in itens])}


def test_soma_dos_itens_confere_e_diverge():
    obrig = BASE.tipo("nota_fiscal")["campos_obrigatorios"]
    ok = validacao.validar("nota_fiscal", _nf([100.0, 50.5], 150.5), obrig, HOJE)
    assert all(v["ok"] for v in ok)
    ruim = validacao.validar("nota_fiscal", _nf([100.0, 50.0], 160.0), obrig, HOJE)
    assert [v["regra"] for v in ruim if not v["ok"]] == ["soma_itens"]


def test_data_futura_e_campo_obrigatorio_ausente():
    campos = _nf([10.0], 10.0, data="01/01/2030")
    del campos["numero"]
    falhas = {v["regra"] for v in validacao.validar("nota_fiscal", campos, BASE.tipo("nota_fiscal")["campos_obrigatorios"], HOJE) if not v["ok"]}
    assert falhas == {"data_nao_futura", "obrigatorio"}


def test_contrato_sem_vigencia_vai_para_revisao():
    c = lambda v: {"valor": v, "confianca": 0.99}  # noqa: E731
    campos = {"data_assinatura": c("01/03/2026")}
    vals = validacao.validar("contrato", campos, [], HOJE)
    assert any(v["regra"] == "vigencia" and not v["ok"] for v in vals)


def test_confianca_penaliza_campo_reprovado():
    campos = validacao.aplicar_confianca({"cnpj": {"valor": "x", "confianca": 0.9}},
                                         [{"campo": "cnpj", "regra": "cnpj_dv", "ok": False, "mensagem": ""}])
    assert campos["cnpj"]["confianca"] == pytest.approx(0.27)
    assert validacao.confianca_documento(0.9, campos, ["cnpj"]) == pytest.approx(0.243)


def test_decisao_alcada_desconhecido_limiar_e_leitura():
    regras = BASE.regras_do_tipo("nota_fiscal")
    campos = {"valor_total": {"valor": 60000.0, "confianca": 0.99}}
    assert validacao.decidir("nota_fiscal", 0.95, [], campos, regras, 0.8, 50000)[0] == "revisao"
    assert validacao.decidir("nota_fiscal", 0.95, [], {"valor_total": {"valor": 900.0}}, regras, 0.8, 50000)[0] == "auto"
    assert validacao.decidir("nota_fiscal", 0.79, [], {}, regras, 0.8, 50000)[0] == "revisao"
    assert validacao.decidir("desconhecido", 0.95, [], {}, [], 0.8, 50000)[0] == "revisao"
    decisao, motivos, _ = validacao.decidir("nota_fiscal", 0.95, [], {}, regras, 0.8, 50000, confianca_leitura=0.3)
    assert decisao == "revisao" and motivos[0].startswith("Leitura")
    assert validacao.decidir("documento_pessoal", 0.9, [], {}, BASE.regras_do_tipo("documento_pessoal"), 0.8, 50000)[2] is True


# ---------------------------------------------------------------- ingestão e idempotência
def test_normalizar_os_tres_canais():
    for canal in ingestao.CANAIS:
        for evento in json.loads((DADOS / "eventos" / f"{canal}.json").read_text(encoding="utf-8")):
            itens = ingestao.normalizar(canal, evento)
            assert itens and all(i["origem"]["canal"] == canal and i["origem"]["id_externo"] for i in itens)
    email = json.loads((DADOS / "eventos" / "email.json").read_text(encoding="utf-8"))[0]
    assert len(ingestao.normalizar("email", email)) == 2  # um registro por anexo


@pytest.mark.parametrize("canal,payload", [
    ("fax", {}), ("drive", {"arquivo": {"nome": "a.pdf"}}), ("email", {"mensagem": {"id": "1", "de": "x", "anexos": []}}),
    ("erp", {"documento": {"id": "1"}}), ("email", {"mensagem": {"id": "1", "de": "x", "anexos": [{"nome": "a.pdf"}]}}),
])
def test_eventos_invalidos_sao_rejeitados(canal, payload):
    with pytest.raises(ingestao.EventoInvalido):
        ingestao.normalizar(canal, payload)


def test_replay_do_webhook_e_idempotente(triagem):
    evento = json.loads((DADOS / "eventos" / "drive.json").read_text(encoding="utf-8"))[1]
    primeiro = triagem.processar("drive", evento)[0]
    replay = triagem.processar("drive", evento)[0]
    assert primeiro["status"] == "arquivado"
    assert replay["status"] == "duplicado"
    assert triagem.estado.obter(replay["id"])["duplicado_de"] == primeiro["id"]
    assert len(list(triagem.cfg.pasta_arquivo.rglob("*.pdf"))) == 1  # não arquivou duas vezes


def test_anexo_em_base64(triagem):
    import base64

    conteudo = (DADOS / "arquivos" / "nfse_000123_nimbus.pdf").read_bytes()
    evento = {"evento": "email.recebido", "mensagem": {"id": "m1", "de": "a@b.exemplo", "anexos": [
        {"nome": "nf.pdf", "mimeType": "application/pdf", "conteudo_base64": base64.b64encode(conteudo).decode()}]}}
    assert triagem.processar("email", evento)[0]["status"] == "arquivado"


def test_url_fora_da_pasta_de_arquivos_e_bloqueada(tmp_path):
    with pytest.raises(ingestao.EventoInvalido):
        ingestao.baixar({"url": "/arquivos/../../etc/passwd"}, DADOS / "arquivos")


# ---------------------------------------------------------------- extração, RAG e classificador
def test_extracao_de_pdf_com_texto():
    r = extrair((DADOS / "arquivos" / "contrato_ponte_alta.pdf").read_bytes(), "application/pdf")
    assert r["metodo"] == "pdf-texto" and "CONTRATANTE" in r["texto"] and r["confianca_leitura"] == 0.99


@precisa_ocr
def test_ocr_de_documento_escaneado():
    r = extrair((DADOS / "arquivos" / "scan_nf_000877_lumen.jpg").read_bytes(), "image/jpeg")
    assert r["metodo"] == "ocr" and "000877" in r["texto"] and r["confianca_leitura"] > 0.8


@pytest.mark.parametrize("arquivo,tipo", [
    ("nfse_000123_nimbus.pdf", "nota_fiscal"), ("contrato_ponte_alta.pdf", "contrato"),
    ("comprovante_pix_vale_verde.pdf", "comprovante_pagamento"), ("erp_ata_comite.pdf", "desconhecido"),
])
def test_rag_e_classificador_simulado(arquivo, tipo, monkeypatch):
    monkeypatch.setenv("MODO_IA", "simulado")
    texto = extrair((DADOS / "arquivos" / arquivo).read_bytes(), "application/pdf")["texto"]
    r = classificar(texto, 0.99, BASE)
    assert r["tipo"] == tipo and r["modo"] == "simulado"
    if tipo != "desconhecido":
        assert r["rag"][0]["tipo"] == tipo
        assert set(BASE.tipo(tipo)["campos_obrigatorios"]) <= set(r["campos"])


def test_extracao_de_campos_tolera_erros_de_ocr():
    texto = "Número da nota 000877\nCNP) do prestador: 59.407.816/0001-87\nValor total da nota: RS 7.500,00"
    c = extrair_campos("nota_fiscal", texto, 0.9)
    assert c["numero"]["valor"] == "000877" and c["cnpj_emitente"]["valor"] == "59.407.816/0001-87"
    assert c["valor_total"]["valor"] == 7500.0


# ---------------------------------------------------------------- arquivamento
def test_nome_padrao_data_tipo_parte_numero():
    info = BASE.tipo("nota_fiscal")
    campos = {"data_emissao": {"valor": "05/03/2026"}, "emitente": {"valor": "Nimbus Cloud Hosting Ltda"}, "numero": {"valor": "000123"}}
    assert arquivamento.destino(info, campos, ".pdf") == \
        "financeiro/notas-fiscais/2026/03/2026-03-05_nota_fiscal_nimbus-cloud-hosting_000123.pdf"
    assert arquivamento.slug("Vale Verde Logística S.A.") == "vale-verde-logistica"


# ---------------------------------------------------------------- pipeline ponta a ponta
@precisa_ocr
def test_pipeline_acerta_o_gabarito_e_publica_o_painel(cfg):
    from src.triagem import executar

    payload = executar(cfg, enviar=False)
    por_nome: dict[str, list] = {}
    for item in payload["itens"]:
        por_nome.setdefault(item["nome_original"], []).append(item)
    for nome, esperado in ((k, v) for k, v in GABARITO.items() if not k.startswith("_")):
        item = next(i for i in por_nome[nome] if i["status"] != "duplicado")
        assert item["tipo"] == esperado["tipo"], nome
        assert item["decisao"] == esperado["decisao"], nome
    assert [i["nome_original"] for i in payload["itens"] if i["status"] == "duplicado"] == GABARITO["_duplicados"]
    k = payload["kpis"]
    assert (k["recebidos"], k["unicos"], k["duplicados_evitados"], k["arquivados_auto"]) == (16, 15, 1, 10)
    assert k["taxa_automacao"] == pytest.approx(10 / 15, abs=1e-3)
    assert any(a["tipo"] == "parado_fila" for a in payload["alertas"])  # documento parado desde ontem
    # LGPD: CPF nunca aparece completo no painel nem no índice
    html = (cfg.pasta_docs / "index.html").read_text(encoding="utf-8")
    indice = (cfg.pasta_arquivo / "indice.json").read_text(encoding="utf-8")
    assert '"cpf"' in html and "***." in html and "***." in indice
    assert '<script id="dados" type="application/json">' in html
    assert json.loads((cfg.pasta_docs / "resultado.json").read_text(encoding="utf-8"))["kpis"] == k
    assert (cfg.pasta_saida / "triagem.xlsx").exists()
    linhas = (cfg.pasta_saida / "auditoria.jsonl").read_text(encoding="utf-8").splitlines()
    assert all({"ts", "etapa", "nivel", "mensagem"} <= set(json.loads(x)) for x in linhas)
    restritos = list((cfg.pasta_arquivo / "restrito").rglob("*.*"))
    assert len(restritos) == 1 and "documento_pessoal" in restritos[0].name


def test_revisao_humana_aprova_corrige_e_rejeita(triagem):
    erp = json.loads((DADOS / "eventos" / "erp.json").read_text(encoding="utf-8"))
    ata = next(e for e in erp if "ata" in e["documento"]["nome"])
    doc = triagem.processar("erp", ata)[0]
    assert doc["status"] == "revisao"
    with pytest.raises(ValueError):
        triagem.arquivar(doc["id"])  # tipo desconhecido não arquiva sem correção
    r = triagem.decidir_revisao(doc["id"], "corrigir", revisor="ana", tipo="contrato",
                                campos={"numero": "CT-2026-099", "contratada": "Comitê", "data_assinatura": "30/03/2026"})
    assert r["status"] == "arquivado" and r["destino"].startswith("juridico/contratos/2026/03/2026-03-30_contrato_comite_CT-2026-099")
    assert triagem.estado.obter(doc["id"])["revisor"] == "ana"
    r2 = triagem.decidir_revisao("DOC-0000", "rejeitar", revisor="ana")
    assert r2["status"] == "rejeitado"


def test_monitor_alerta_documento_parado_uma_vez(triagem):
    assert len(triagem.monitorar()["alertas_novos"]) == 1
    assert triagem.monitorar()["alertas_novos"] == []


# ---------------------------------------------------------------- API (encadeada como o n8n faz)
def test_api_encadeada_como_o_workflow_do_n8n(cfg, monkeypatch):
    from fastapi.testclient import TestClient

    from src.api import main

    t = Triagem(cfg)
    t.reiniciar()
    monkeypatch.setattr(main, "triagem", lambda: t)
    api = TestClient(main.app)
    evento = json.loads((DADOS / "eventos" / "email.json").read_text(encoding="utf-8"))[0]
    docs = api.post("/ingestao", json={"canal": "email", "body": evento}).json()["documentos"]
    assert len(docs) == 2 and not any(d["duplicado"] for d in docs)
    for d in docs:
        for rota in ("/extracao", "/classificacao"):
            assert api.post(rota, json={"id": d["id"]}).status_code == 200
        v = api.post("/validacao", json={"id": d["id"]}).json()
        rota = "/arquivamento" if v["decisao"] == "auto" else "/revisao/enfileirar"
        api.post(rota, json={"id": d["id"]}).raise_for_status()
        assert api.post("/auditoria", json={"id": d["id"]}).json()["status"] == "arquivado"
    replay = api.post("/ingestao", json={"canal": "email", "body": evento}).json()["documentos"]
    assert all(d["duplicado"] for d in replay)
    assert api.post("/ingestao", json={"canal": "drive", "body": {}}).status_code == 422
    assert api.post("/extracao", json={"id": "DOC-9999"}).status_code == 404
    assert api.get("/estado").json()["kpis"]["duplicados_evitados"] == 2
    assert len(api.get("/demo/eventos").json()) == 14
    assert api.get("/arquivos/..%2F..%2Fsrc%2Fconfig.py").status_code == 404


def test_workflows_do_n8n_chamam_rotas_que_existem():
    from src.api.main import app

    rotas = {(m, r.path) for r in app.routes for m in getattr(r, "methods", [])}
    for arquivo in (RAIZ / "n8n" / "workflows").glob("*.json"):
        wf = json.loads(arquivo.read_text(encoding="utf-8"))
        nomes = {n["name"] for n in wf["nodes"]}
        for origem, saidas in wf["connections"].items():
            assert origem in nomes
            assert all(c["node"] in nomes for saida in saidas["main"] for c in saida)
        for n in wf["nodes"]:
            if n["type"] == "n8n-nodes-base.httpRequest":
                caminho = n["parameters"]["url"].replace("http://api:8000", "")
                assert (n["parameters"]["method"], caminho) in rotas, (arquivo.name, caminho)
            if n["type"] == "n8n-nodes-base.webhook":
                assert n["parameters"]["path"] in ("drive", "email", "erp", "revisao", "monitor") and n["webhookId"]
    principal = json.loads((RAIZ / "n8n" / "workflows" / "triagem-documentos.json").read_text(encoding="utf-8"))
    assert principal["id"] == "docTriagem00001"


def test_dados_de_demo_sao_reprodutiveis(tmp_path):
    from src.gerar_dados import gerar

    gerar(tmp_path)
    a = extrair((tmp_path / "arquivos" / "nfse_000123_nimbus.pdf").read_bytes(), "application/pdf")["texto"]
    b = extrair((DADOS / "arquivos" / "nfse_000123_nimbus.pdf").read_bytes(), "application/pdf")["texto"]
    assert a == b
    assert sorted(p.name for p in (tmp_path / "arquivos").iterdir()) == sorted(p.name for p in (DADOS / "arquivos").iterdir())
    assert json.loads((tmp_path / "gabarito.json").read_text()) == GABARITO
    assert Path(tmp_path / "eventos" / "erp.json").read_text() == (DADOS / "eventos" / "erp.json").read_text()
