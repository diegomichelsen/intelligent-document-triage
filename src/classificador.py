"""
3. Agente classificador com RAG: identifica o tipo do documento e extrai os campos do tipo.

Modo simulado (padrão, sem ANTHROPIC_API_KEY): o tipo vem do score BM25 do texto contra a base
de tipos (RAG) e os campos vêm de padrões por tipo, tolerantes a erros comuns de OCR.
Modo Claude: os trechos recuperados vão no prompt e o modelo devolve tipo, campos e confianças
em JSON estruturado. Nos dois modos as validações (src/validacao.py) são determinísticas.
"""

from __future__ import annotations

import logging
import re

from src.llm import chamar_claude, ia_habilitada
from src.rag import BaseConhecimento

log = logging.getLogger("triagem")

SCORE_MINIMO_TIPO = 6.0
DINHEIRO = r"R\s?[\$S5]\s*([\d\.]+,\d{2})"
CNPJ = r"(\d{2}\.?\d{3}\.?\d{3}\s?/\s?\d{4}-?\d{2})"
DATA = r"(\d{2}/\d{2}/\d{4})"
CPF = r"(\d{3}\.?\d{3}\.?\d{3}-?\d{2})"

PADROES: dict[str, dict[str, str]] = {
    "nota_fiscal": {
        "numero": r"N[úu]mero da nota:?\s*(\d+)",
        "data_emissao": rf"Data de emiss[ãa]o:?\s*{DATA}",
        "emitente": r"Prestador:?\s*(.+)",
        "cnpj_emitente": rf"CN\S{{0,3}}\s*do prestador:?\s*{CNPJ}",
        "destinatario": r"Tomador:?\s*(.+)",
        "cnpj_destinatario": rf"CN\S{{0,3}}\s*do tomador:?\s*{CNPJ}",
        "valor_total": rf"Valor total da nota:?\s*{DINHEIRO}",
    },
    "contrato": {
        "numero": r"CONTRATO.*?N\s?[º°o0]\s*([A-Z]{2}-\d{4}-\d+)",
        "contratante": r"CONTRATANTE:?\s*(.+)",
        "cnpj_contratante": rf"CN\S{{0,3}}\s*da contratante:?\s*{CNPJ}",
        "contratada": r"CONTRATADA:?\s*(.+)",
        "cnpj_contratada": rf"CN\S{{0,3}}\s*da contratada:?\s*{CNPJ}",
        "valor_total": rf"Valor total do contrato:?\s*{DINHEIRO}",
        "data_assinatura": rf"Data de assinatura:?\s*{DATA}",
        "vigencia_fim": rf"Vig[êe]ncia at[ée]:?\s*{DATA}",
    },
    "comprovante_pagamento": {
        "id_transacao": r"ID da transa[çc][ãa]o:?\s*([A-Z0-9]{8,})",
        "data_pagamento": rf"Data do pagamento:?\s*{DATA}",
        "pagador": r"Pagador:?\s*(.+)",
        "cnpj_pagador": rf"CN\S{{0,3}}\s*do pagador:?\s*{CNPJ}",
        "recebedor": r"Recebedor:?\s*(.+)",
        "cnpj_recebedor": rf"CN\S{{0,3}}\s*do recebedor:?\s*{CNPJ}",
        "valor_pago": rf"Valor pago:?\s*{DINHEIRO}",
    },
    "documento_pessoal": {
        "nome": r"Nome:?\s*(.+)",
        "rg": r"Registro geral:?\s*([\d\.\-xX]{7,})",
        "cpf": rf"CPF:?\s*{CPF}",
        "data_nascimento": rf"Data de nascimento:?\s*{DATA}",
        "data_expedicao": rf"Data de expedi[çc][ãa]o:?\s*{DATA}",
    },
}
CAMPOS_VALOR = {"valor_total", "valor_pago"}


def valor_brl(texto: str) -> float:
    return float(texto.replace(".", "").replace(",", "."))


def extrair_campos(tipo: str, texto: str, confianca_leitura: float) -> dict:
    campos: dict[str, dict] = {}
    for campo, padrao in PADROES.get(tipo, {}).items():
        m = re.search(padrao, texto, flags=re.IGNORECASE)
        if not m:
            continue
        valor: object = m.group(1).strip()
        if campo in CAMPOS_VALOR:
            valor = valor_brl(valor)
        elif campo.startswith("cnpj"):
            valor = re.sub(r"\s", "", valor)
        campos[campo] = {"valor": valor, "confianca": round(confianca_leitura, 3)}
    if tipo == "nota_fiscal":
        itens = [{"descricao": d.strip(), "valor": valor_brl(v)}
                 for d, v in re.findall(rf"Item\s*\d+:?\s*(.+?)\s*-\s*{DINHEIRO}", texto, flags=re.IGNORECASE)]
        if itens:
            campos["itens"] = {"valor": itens, "confianca": round(confianca_leitura, 3)}
    return campos


def classificar(texto: str, confianca_leitura: float, base: BaseConhecimento, top_k: int = 3) -> dict:
    trechos = base.buscar(texto, k=top_k + 1, categoria="tipo_documento")
    if ia_habilitada():
        try:
            return _classificar_claude(texto, confianca_leitura, base, trechos)
        except Exception as erro:  # noqa: BLE001 - degradação segura para o modo simulado
            log.warning("Claude indisponível (%s): usando o classificador simulado", erro)
    return _classificar_simulado(texto, confianca_leitura, trechos, top_k)


def _classificar_simulado(texto: str, confianca_leitura: float, trechos: list[dict], top_k: int) -> dict:
    melhor = trechos[0]
    segundo = trechos[1]["score"] if len(trechos) > 1 else 0.0
    if melhor["score"] < SCORE_MINIMO_TIPO:
        tipo, conf_tipo = "desconhecido", round(min(0.5, melhor["score"] / SCORE_MINIMO_TIPO * 0.5), 3)
    else:
        margem = (melhor["score"] - segundo) / melhor["score"]
        conf_tipo = round(min(0.99, 0.6 + 0.4 * margem) * (0.5 + 0.5 * confianca_leitura), 3)
        tipo = melhor["tipo"]
    return {"tipo": tipo, "confianca_tipo": conf_tipo, "modo": "simulado",
            "campos": extrair_campos(tipo, texto, confianca_leitura) if tipo != "desconhecido" else {},
            "rag": trechos[:top_k],
            "justificativa": f"Maior similaridade com '{melhor['titulo']}' (score {melhor['score']}, segundo {segundo})."}


SCHEMA = {
    "type": "object",
    "properties": {
        "tipo": {"type": "string", "enum": ["nota_fiscal", "contrato", "comprovante_pagamento", "documento_pessoal", "desconhecido"]},
        "confianca_tipo": {"type": "number"},
        "campos": {"type": "array", "items": {"type": "object", "properties": {
            "campo": {"type": "string"}, "valor": {"type": "string"}, "confianca": {"type": "number"}},
            "required": ["campo", "valor", "confianca"], "additionalProperties": False}},
        "itens": {"type": "array", "items": {"type": "object", "properties": {
            "descricao": {"type": "string"}, "valor": {"type": "number"}},
            "required": ["descricao", "valor"], "additionalProperties": False}},
        "justificativa": {"type": "string"},
    },
    "required": ["tipo", "confianca_tipo", "campos", "itens", "justificativa"],
    "additionalProperties": False,
}


def _classificar_claude(texto: str, confianca_leitura: float, base: BaseConhecimento, trechos: list[dict]) -> dict:
    contexto = "\n".join(f"- [{t['id']}] {t['titulo']}: {t['texto']}" for t in trechos)
    campos_por_tipo = "\n".join(f"- {t}: {', '.join(p)}" for t, p in PADROES.items())
    sistema = (
        "Você é o agente de triagem de documentos de uma empresa. Classifique o documento em um dos tipos da base "
        "e extraia os campos do tipo. Use apenas o texto do documento; não invente valores. Datas em DD/MM/AAAA, "
        "valores em reais no formato 1234.56, CNPJ/CPF como aparecem. Se não corresponder a nenhum tipo, use "
        "'desconhecido'. A confiança (0 a 1) deve refletir a legibilidade do trecho de onde o valor saiu.\n\n"
        f"Base de conhecimento recuperada (RAG):\n{contexto}\n\nCampos por tipo:\n{campos_por_tipo}"
    )
    r = chamar_claude(sistema, f"Confiança da leitura (OCR/PDF): {confianca_leitura}\n\nTexto do documento:\n{texto}", SCHEMA)
    campos: dict[str, dict] = {}
    for c in r["campos"]:
        valor: object = c["valor"]
        if c["campo"] in CAMPOS_VALOR:
            try:
                valor = float(str(valor).replace("R$", "").strip()) if "," not in str(valor) else valor_brl(str(valor).replace("R$", "").strip())
            except ValueError:
                continue
        campos[c["campo"]] = {"valor": valor, "confianca": round(min(c["confianca"], 1.0) * confianca_leitura, 3)}
    if r["itens"]:
        campos["itens"] = {"valor": r["itens"], "confianca": round(confianca_leitura, 3)}
    return {"tipo": r["tipo"], "confianca_tipo": round(min(r["confianca_tipo"], 0.99), 3), "modo": "claude",
            "campos": campos, "rag": trechos[:3], "justificativa": r["justificativa"]}
