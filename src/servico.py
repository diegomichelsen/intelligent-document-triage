"""
Serviço de triagem: uma função por etapa, sobre o estado compartilhado (SQLite).

A API expõe cada função como um endpoint para o n8n orquestrar nó a nó; o pipeline em lote
(src/triagem.py) chama as mesmas funções em sequência. Assim o que roda no n8n, no CI e nos
testes é exatamente o mesmo código.

    ingerir → [duplicado?] → extrair → classificar → validar/decidir → arquivar | enfileirar → auditar
"""

from __future__ import annotations

import json
import platform
import shutil
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from src import arquivamento, classificador, extracao, ingestao, validacao
from src.config import VERSAO, Config
from src.estado import Estado, agora
from src.llm import ia_habilitada
from src.observabilidade import LogEstruturado, enviar_alerta
from src.rag import BaseConhecimento

ETAPAS = ["ingestao", "extracao", "classificacao", "validacao", "arquivamento", "revisao", "auditoria"]
NOMES_CANAL = {"drive": "Google Drive", "email": "E-mail (anexos)", "erp": "ERP"}
DOC_PARADO = {
    "id": "DOC-0000", "canal": "drive", "nome_original": "contrato_locacao_galpao.pdf", "mime": "application/pdf",
    "origem": {"canal": "drive", "id_externo": "drv_0000", "pasta": "Entrada/Jurídico",
               "nota": "dado de demonstração: já estava na fila desde ontem"},
    "status": "revisao", "etapa": "revisao", "tipo": "contrato", "confianca_tipo": 0.91, "confianca": 0.62,
    "campos": {"contratada": {"valor": "Galpões Norte Locações Ltda", "confianca": 0.62, "ok": True},
               "numero": {"valor": "CT-2026-009", "confianca": 0.88, "ok": True}},
    "validacoes": [], "decisao": "revisao", "motivos": ["RG-01 · confiança 62% abaixo do limiar 80%", "Assinatura da contratada ilegível"],
}


class Triagem:
    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg or Config()
        self.estado = Estado(self.cfg.caminho_banco)
        self.base = BaseConhecimento(self.cfg.pasta_dados / "base_conhecimento")
        self.log = LogEstruturado(self.cfg.pasta_saida / "auditoria.jsonl")

    # ---------------------------------------------------------------- utilidades
    def _evento(self, etapa: str, mensagem: str, nivel: str = "INFO", doc_id: str | None = None, **dados) -> dict:
        ev = self.estado.registrar_evento(etapa, mensagem, nivel, doc_id, dados)
        self.log(ev)
        return ev

    def _pausa(self) -> None:
        if self.cfg.atraso_demo_ms:
            time.sleep(self.cfg.atraso_demo_ms / 1000)

    def _hoje(self) -> date:
        return date.fromisoformat(self.cfg.data_referencia) if self.cfg.data_referencia else date.today()

    def _alerta(self, tipo: str, mensagem: str, doc_id: str | None = None) -> dict:
        enviado = enviar_alerta(mensagem, self.cfg.slack_webhook_url)
        al = self.estado.registrar_alerta(tipo, mensagem, enviado, doc_id)
        self._evento("alerta", f"{mensagem} (alerta {enviado})", "WARNING", doc_id, tipo=tipo)
        return al

    def resumo(self, doc_id: str) -> dict:
        """Resposta curta dos endpoints: o que o próximo nó do n8n precisa."""
        d = self.estado.obter(doc_id)
        return {"id": d["id"], "nome": d["nome_original"], "canal": d["canal"], "status": d["status"],
                "duplicado": d["status"] == "duplicado", "tipo": d.get("tipo"), "confianca": d.get("confianca"),
                "decisao": d.get("decisao"), "motivos": d.get("motivos") or [], "destino": d.get("destino")}

    # ---------------------------------------------------------------- demo
    def reiniciar(self, com_doc_parado: bool = True) -> None:
        self.estado.limpar()
        for pasta in (self.cfg.pasta_entrada, self.cfg.pasta_arquivo):
            shutil.rmtree(pasta, ignore_errors=True)
        (self.cfg.pasta_saida / "auditoria.jsonl").unlink(missing_ok=True)
        if com_doc_parado:
            ontem = (datetime.now(timezone.utc) - timedelta(hours=26)).isoformat(timespec="milliseconds")
            self.estado.inserir({**DOC_PARADO, "recebido_em": ontem, "enfileirado_em": ontem})
        self._evento("sistema", "Demo reiniciada: banco, arquivo e trilha de auditoria limpos")

    def eventos_demo(self) -> list[dict]:
        """Todos os eventos dos 3 canais, no formato que o nó Webhook do n8n entrega."""
        saida = []
        for canal in ingestao.CANAIS:
            for payload in json.loads((self.cfg.pasta_dados / "eventos" / f"{canal}.json").read_text(encoding="utf-8")):
                saida.append({"canal": canal, "body": payload})
        return saida

    # ---------------------------------------------------------------- 1. ingestão + idempotência
    def ingerir(self, canal: str, payload: dict) -> list[dict]:
        self._pausa()
        itens = ingestao.normalizar(canal, payload)
        docs = []
        for item in itens:
            t0 = time.perf_counter()
            conteudo = ingestao.baixar(item, self.cfg.pasta_dados / "arquivos")
            h = ingestao.hash_conteudo(conteudo)
            doc_id = self.estado.proximo_id()
            original = self.estado.por_hash(h)
            mime = ingestao.mime_de(item)
            base = {"id": doc_id, "hash": h, "canal": canal, "origem": item["origem"], "nome_original": item["nome"],
                    "mime": mime, "recebido_em": agora(), "etapa": "ingestao"}
            ms = round((time.perf_counter() - t0) * 1000)
            if original:
                self.estado.inserir({**base, "status": "duplicado", "duplicado_de": original["id"], "finalizado_em": agora()})
                self._evento("ingestao", f"{item['nome']} via {NOMES_CANAL[canal]}: duplicado de {original['id']} (hash {h[:10]}…), não será reprocessado",
                             "WARNING", doc_id, ms=ms, canal=canal, hash=h[:16], duplicado_de=original["id"])
            else:
                caminho = self.cfg.pasta_entrada / f"{h[:16]}{Path(item['nome']).suffix}"
                caminho.parent.mkdir(parents=True, exist_ok=True)
                caminho.write_bytes(conteudo)
                self.estado.inserir({**base, "status": "recebido", "caminho": str(caminho)})
                self._evento("ingestao", f"{item['nome']} recebido via {NOMES_CANAL[canal]} ({len(conteudo) / 1024:.0f} KB, hash {h[:10]}…)",
                             doc_id=doc_id, ms=ms, canal=canal, hash=h[:16])
            docs.append(self.resumo(doc_id))
        return docs

    def registrar_duplicado(self, doc_id: str) -> dict:
        d = self.estado.obter(doc_id)
        self._evento("auditoria", f"Replay/duplicado ignorado com segurança (original {d['duplicado_de']})", doc_id=doc_id, decisao="duplicado")
        return self.resumo(doc_id)

    # ---------------------------------------------------------------- 2. extração
    def extrair(self, doc_id: str) -> dict:
        self._pausa()
        d = self.estado.obter(doc_id)
        t0 = time.perf_counter()
        try:
            ext = extracao.extrair(Path(d["caminho"]).read_bytes(), d["mime"])
            nivel, msg = "INFO", f"{ext['metodo']}: {ext['caracteres']} caracteres, leitura {ext['confianca_leitura']:.0%}"
        except Exception as erro:  # noqa: BLE001
            ext = {"metodo": "falha", "texto": "", "confianca_leitura": 0.0, "caracteres": 0, "erro": str(erro)}
            nivel, msg = "ERROR", f"Falha na extração: {erro}"
        ms = round((time.perf_counter() - t0) * 1000)
        self.estado.atualizar(doc_id, status="extraido", etapa="extracao", extracao=ext)
        self._evento("extracao", msg, nivel, doc_id, ms=ms, metodo=ext["metodo"], confianca_leitura=ext["confianca_leitura"])
        if nivel == "ERROR":
            self._alerta("falha_etapa", f"{doc_id} ({d['nome_original']}): falha na extração", doc_id)
        return {**self.resumo(doc_id), "metodo": ext["metodo"], "confianca_leitura": ext["confianca_leitura"]}

    # ---------------------------------------------------------------- 3. agente classificador (RAG)
    def classificar(self, doc_id: str) -> dict:
        self._pausa()
        d = self.estado.obter(doc_id)
        ext = d["extracao"]
        t0 = time.perf_counter()
        r = classificador.classificar(ext["texto"], ext["confianca_leitura"], self.base, self.cfg.rag_top_k)
        ms = round((time.perf_counter() - t0) * 1000)
        self.estado.atualizar(doc_id, status="classificado", etapa="classificacao", tipo=r["tipo"],
                              confianca_tipo=r["confianca_tipo"], campos=r["campos"], rag=r["rag"])
        self._evento("classificacao", f"Agente ({r['modo']}) classificou como {r['tipo']} ({r['confianca_tipo']:.0%}); "
                     f"{len(r['campos'])} campos extraídos; RAG: {', '.join(t['id'] for t in r['rag'])}",
                     doc_id=doc_id, ms=ms, tipo=r["tipo"], modo=r["modo"])
        return {**self.resumo(doc_id), "confianca_tipo": r["confianca_tipo"], "campos": list(r["campos"])}

    # ---------------------------------------------------------------- 4/5. validações, confiança e decisão
    def validar(self, doc_id: str) -> dict:
        self._pausa()
        d = self.estado.obter(doc_id)
        t0 = time.perf_counter()
        info = self.base.tipo(d["tipo"]) or {"campos_obrigatorios": []}
        obrig = info["campos_obrigatorios"]
        vals = validacao.validar(d["tipo"], d["campos"] or {}, obrig, self._hoje())
        campos = validacao.aplicar_confianca(d["campos"] or {}, vals)
        conf = validacao.confianca_documento(d["confianca_tipo"] or 0, campos, obrig) if d["tipo"] != "desconhecido" else d["confianca_tipo"] or 0
        regras = self.base.regras_do_tipo(d["tipo"]) if d["tipo"] != "desconhecido" else []
        decisao, motivos, _ = validacao.decidir(d["tipo"], conf, vals, campos, regras,
                                                self.cfg.limiar_confianca, self.cfg.limite_alcada_nf,
                                                d["extracao"].get("confianca_leitura", 1.0))
        if d["extracao"].get("metodo") == "falha":
            motivos = [f"Extração falhou: {d['extracao'].get('erro')}"] + [m for m in motivos if not m.startswith("Leitura")]
            decisao = "revisao"
        ms = round((time.perf_counter() - t0) * 1000)
        self.estado.atualizar(doc_id, status="validado", etapa="validacao", campos=campos, validacoes=vals,
                              confianca=conf, decisao=decisao, motivos=motivos)
        falhas = sum(not v["ok"] for v in vals)
        self._evento("validacao", f"{len(vals) - falhas}/{len(vals)} validações ok · confiança {conf:.0%} → "
                     + ("arquivar automaticamente" if decisao == "auto" else f"revisão humana ({motivos[0]})"),
                     "INFO" if decisao == "auto" else "WARNING", doc_id, ms=ms, decisao=decisao, confianca=conf)
        return self.resumo(doc_id)

    # ---------------------------------------------------------------- 6. arquivamento
    def arquivar(self, doc_id: str, revisor: str | None = None) -> dict:
        self._pausa()
        d = self.estado.obter(doc_id)
        info = self.base.tipo(d["tipo"])
        if info is None:
            raise ValueError(f"{doc_id}: tipo '{d['tipo']}' não pode ser arquivado; corrija o tipo na revisão")
        rel = arquivamento.destino(info, d["campos"] or {}, Path(d["nome_original"]).suffix)
        if d.get("caminho") and Path(d["caminho"]).exists():
            arquivamento.arquivar(Path(d["caminho"]), rel, self.cfg.pasta_arquivo)
        self.estado.atualizar(doc_id, status="arquivado", etapa="arquivamento", destino=rel,
                              nome_final=Path(rel).name, revisor=revisor, finalizado_em=agora())
        arquivamento.gravar_indice(self.estado.listar(), self.cfg.pasta_arquivo)
        self._evento("arquivamento", f"Arquivado em {rel}" + (f" (aprovado por {revisor})" if revisor else ""),
                     doc_id=doc_id, destino=rel, restrito=rel.startswith("restrito/"))
        return self.resumo(doc_id)

    def enfileirar(self, doc_id: str) -> dict:
        self._pausa()
        self.estado.atualizar(doc_id, status="revisao", etapa="revisao", enfileirado_em=agora())
        fila = len(self.estado.listar("revisao"))
        d = self.estado.obter(doc_id)
        self._evento("revisao", f"Na fila de revisão humana (posição {fila}): {'; '.join(d['motivos'])}", "WARNING",
                     doc_id, posicao=fila)
        return {**self.resumo(doc_id), "posicao": fila}

    def decidir_revisao(self, doc_id: str, acao: str, revisor: str = "revisor", tipo: str | None = None,
                        campos: dict | None = None) -> dict:
        d = self.estado.obter(doc_id)
        if d["status"] != "revisao":
            raise ValueError(f"{doc_id} não está na fila de revisão (status {d['status']})")
        if acao == "rejeitar":
            self.estado.atualizar(doc_id, status="rejeitado", etapa="revisao", revisor=revisor, finalizado_em=agora())
            self._evento("revisao", f"Rejeitado por {revisor}", "WARNING", doc_id, acao=acao)
            return self.resumo(doc_id)
        novos = dict(d["campos"] or {})
        for k, v in (campos or {}).items():
            novos[k] = {"valor": classificador.valor_brl(v) if k in classificador.CAMPOS_VALOR and isinstance(v, str) else v,
                        "confianca": 1.0, "ok": True, "corrigido": True}
        self.estado.atualizar(doc_id, tipo=tipo or d["tipo"], campos=novos, decisao="revisado")
        self._evento("revisao", f"{'Corrigido' if campos or tipo else 'Aprovado'} por {revisor}"
                     + (f": {', '.join(campos)}" if campos else ""), doc_id=doc_id, acao=acao)
        return self.arquivar(doc_id, revisor=revisor)

    # ---------------------------------------------------------------- 7. auditoria, métricas e alertas
    def auditar(self, doc_id: str) -> dict:
        d = self.estado.obter(doc_id)
        inicio = datetime.fromisoformat(d["recebido_em"])
        ms = round((datetime.now(timezone.utc) - inicio).total_seconds() * 1000)
        self.estado.atualizar(doc_id, duracao_ms=ms)
        self._evento("auditoria", f"Trilha completa · {d['status']} · {ms} ms ponta a ponta", doc_id=doc_id,
                     status=d["status"], duracao_ms=ms)
        return {**self.resumo(doc_id), "duracao_ms": ms, "metricas": self.metricas()}

    def monitorar(self) -> dict:
        """Documentos parados: na fila além do SLA ou sem concluir o processamento há mais de 10 minutos."""
        agora_dt = datetime.now(timezone.utc)
        novos = []
        for d in self.estado.listar():
            if d["status"] == "revisao" and d.get("enfileirado_em"):
                horas = (agora_dt - datetime.fromisoformat(d["enfileirado_em"])).total_seconds() / 3600
                if horas > self.cfg.sla_revisao_horas and not self.estado.ja_alertado("parado_fila", d["id"]):
                    novos.append(self._alerta("parado_fila", f"{d['id']} ({d['nome_original']}) parado na revisão há {horas:.0f} h (SLA {self.cfg.sla_revisao_horas:.0f} h)", d["id"]))
            elif d["status"] in ("recebido", "extraido", "classificado", "validado"):
                minutos = (agora_dt - datetime.fromisoformat(d["recebido_em"])).total_seconds() / 60
                if minutos > 10 and not self.estado.ja_alertado("parado_processo", d["id"]):
                    novos.append(self._alerta("parado_processo", f"{d['id']} parado na etapa {d['etapa']} há {minutos:.0f} min", d["id"]))
        self._evento("monitor", f"Monitor de documentos parados: {len(novos)} alerta(s) novo(s)", "WARNING" if novos else "INFO")
        return {"alertas_novos": novos, "total_alertas": len(self.estado.alertas())}

    def metricas(self) -> dict:
        docs = self.estado.listar()
        recebidos = [d for d in docs if d["id"] != DOC_PARADO["id"]]
        unicos = [d for d in recebidos if d["status"] != "duplicado"]
        auto = [d for d in unicos if d["status"] == "arquivado" and d["decisao"] == "auto"]
        decididos = [d for d in unicos if d.get("decisao")]
        confs = [d["confianca"] for d in decididos if d.get("confianca") is not None]
        tempos = [d["duracao_ms"] for d in unicos if d.get("duracao_ms")]
        return {
            "recebidos": len(recebidos), "unicos": len(unicos),
            "duplicados_evitados": sum(d["status"] == "duplicado" for d in recebidos),
            "arquivados_auto": len(auto),
            "em_revisao": sum(d["status"] == "revisao" for d in docs),
            "revisados": sum(d.get("decisao") == "revisado" for d in docs),
            "taxa_automacao": round(len(auto) / len(decididos), 3) if decididos else 0.0,
            "confianca_media": round(sum(confs) / len(confs), 3) if confs else 0.0,
            "tempo_medio_ms": round(sum(tempos) / len(tempos)) if tempos else 0,
            "alertas": len(self.estado.alertas()),
            "em_processamento": sum(d["status"] in ("recebido", "extraido", "classificado", "validado") for d in docs),
        }

    # ---------------------------------------------------------------- fluxo completo (sem n8n)
    def processar(self, canal: str, payload: dict) -> list[dict]:
        """O mesmo fluxo do workflow do n8n, em processo: usado pelo lote, pelo CI e pelos testes."""
        finais = []
        for doc in self.ingerir(canal, payload):
            if doc["duplicado"]:
                self.registrar_duplicado(doc["id"])
            else:
                self.extrair(doc["id"])
                self.classificar(doc["id"])
                v = self.validar(doc["id"])
                self.arquivar(doc["id"]) if v["decisao"] == "auto" else self.enfileirar(doc["id"])
            finais.append(self.auditar(doc["id"]))
        return finais

    # ---------------------------------------------------------------- payload do painel
    def payload(self, duracao_ms: int | None = None, etapas_lote: list[dict] | None = None) -> dict:
        docs = self.estado.listar()
        eventos = self.estado.eventos()
        t0 = datetime.fromisoformat(eventos[0]["ts"]) if eventos else datetime.now(timezone.utc)
        rel = lambda ts: max(0, round((datetime.fromisoformat(ts) - t0).total_seconds() * 1000))  # noqa: E731
        linha: dict[str, list] = {}
        etapas: dict[str, list[int]] = {}
        for ev in eventos:
            if ev["doc_id"]:
                linha.setdefault(ev["doc_id"], []).append({"etapa": ev["etapa"], "t_ms": rel(ev["ts"]), "nivel": ev["nivel"]})
            if "ms" in ev["dados"]:
                etapas.setdefault(ev["etapa"], []).append(ev["dados"]["ms"])
        eventos_demo = {canal: len(json.loads((self.cfg.pasta_dados / "eventos" / f"{canal}.json").read_text(encoding="utf-8")))
                        for canal in ingestao.CANAIS}
        m = self.metricas()
        por = lambda chave: {k: sum(1 for d in docs if d["id"] != DOC_PARADO["id"] and (d.get(chave) or "—") == k)  # noqa: E731
                             for k in sorted({d.get(chave) or "—" for d in docs if d["id"] != DOC_PARADO["id"]})}
        return {
            "meta": {"gerado_em": agora(), "versao": VERSAO, "ambiente": self.cfg.ambiente,
                     "modo_ia": "claude" if ia_habilitada() else "simulado", "ocr": "tesseract" if extracao.ocr_disponivel() else "indisponível",
                     "python": platform.python_version(), "duracao_ms": duracao_ms,
                     "parametros": {"limiar_confianca": self.cfg.limiar_confianca, "sla_revisao_horas": self.cfg.sla_revisao_horas,
                                    "limite_alcada_nf": self.cfg.limite_alcada_nf, "rag_top_k": self.cfg.rag_top_k}},
            "fontes": [{"canal": c, "nome": NOMES_CANAL[c], "eventos": eventos_demo[c],
                        "arquivos": sum(1 for d in docs if d["canal"] == c and d["id"] != DOC_PARADO["id"])} for c in ingestao.CANAIS],
            "kpis": m,
            "distribuicao": {"por_tipo": por("tipo"), "por_canal": por("canal"), "por_status": por("status")},
            "etapas": [{"etapa": e, "execucoes": len(v), "ms_medio": round(sum(v) / len(v)), "ms_total": sum(v)} for e, v in etapas.items()]
                      + (etapas_lote or []),
            "itens": [self.item(d, linha.get(d["id"], [])) for d in docs],
            "fila_revisao": [d["id"] for d in docs if d["status"] == "revisao"],
            "alertas": self.estado.alertas(),
            "entregas": [
                {"canal": "Arquivo", "detalhe": f"{m['arquivados_auto'] + m['revisados']} documentos renomeados e movidos", "status": "ok"},
                {"canal": "Índice", "detalhe": "output/arquivo/indice.json", "status": "ok"},
                {"canal": "Fila de revisão", "detalhe": f"{m['em_revisao']} documento(s) aguardando", "status": "ok"},
                {"canal": "Slack", "detalhe": f"{m['alertas']} alerta(s)", "status": "slack" if self.cfg.slack_webhook_url else "simulado"},
            ],
            "eventos": [{"seq": e["seq"], "t_ms": rel(e["ts"]), "doc_id": e["doc_id"], "etapa": e["etapa"],
                         "nivel": e["nivel"], "mensagem": e["mensagem"]} for e in eventos],
        }

    def _destino_previsto(self, d: dict) -> str | None:
        info = self.base.tipo(d.get("tipo") or "")
        return arquivamento.destino(info, d.get("campos") or {}, Path(d["nome_original"]).suffix) if info else None

    def item(self, d: dict, linha: list | None = None) -> dict:
        return {**self._item(d, linha or []), "destino_previsto": d.get("destino") or self._destino_previsto(d)}

    @staticmethod
    def _item(d: dict, linha: list) -> dict:
        campos = {}
        for k, c in (d.get("campos") or {}).items():
            valor = validacao.mascarar_cpf(c["valor"]) if k == "cpf" else c["valor"]
            campos[k] = {**c, "valor": valor}
        ext = d.get("extracao") or {}
        return {
            "id": d["id"], "canal": d["canal"], "nome_original": d["nome_original"], "origem": d["origem"],
            "hash": (d.get("hash") or "")[:16], "status": d["status"], "etapa": d.get("etapa"), "duplicado_de": d.get("duplicado_de"),
            "metodo": ext.get("metodo"), "confianca_leitura": ext.get("confianca_leitura"),
            "texto": (ext.get("texto") or "")[:600] if d.get("tipo") != "documento_pessoal" else "(oculto: documento pessoal)",
            "tipo": d.get("tipo"), "confianca_tipo": d.get("confianca_tipo"), "confianca": d.get("confianca"),
            "campos": campos, "validacoes": d.get("validacoes") or [], "rag": [{k: t[k] for k in ("id", "titulo", "score")} for t in d.get("rag") or []],
            "decisao": d.get("decisao"), "motivos": d.get("motivos") or [], "destino": d.get("destino"),
            "revisor": d.get("revisor"), "duracao_ms": d.get("duracao_ms"), "linha_do_tempo": linha,
        }


def versao_python() -> str:
    return sys.version.split()[0]
