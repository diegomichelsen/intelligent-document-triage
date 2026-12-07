"""
6. Arquivamento: renomeia no padrão data_tipo_parte_numero, move para a pasta do tipo e atualiza o índice.

    financeiro/notas-fiscais/2026/03/2026-03-05_nota_fiscal_nimbus-cloud-hosting_000123.pdf

Documentos pessoais vão para a pasta restrita (LGPD). Na demo o "arquivo" é a pasta
output/arquivo; em produção a mesma função move o arquivo no Google Drive/SharePoint.
"""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
from pathlib import Path

from src.validacao import mascarar_cpf, parse_data

SUFIXOS = re.compile(r"\b(ltda|s\.?a\.?|me|eireli|epp)\b\.?", re.IGNORECASE)


def slug(texto: str, limite: int = 32) -> str:
    texto = SUFIXOS.sub("", texto or "")
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    texto = re.sub(r"[^a-z0-9]+", "-", texto).strip("-")
    return texto[:limite].strip("-") or "sem-parte"


def nome_arquivo(tipo_info: dict, campos: dict, extensao: str) -> str:
    valor = lambda chave: str(campos.get(chave, {}).get("valor", "") or "")  # noqa: E731
    data = parse_data(valor(tipo_info["data"]))
    data_txt = data.isoformat() if data else "sem-data"
    numero = re.sub(r"[^A-Za-z0-9\-]", "", valor(tipo_info["numero"])) or "sn"
    if tipo_info["tipo"] == "documento_pessoal":
        numero = "rg"
    return f"{data_txt}_{tipo_info['tipo']}_{slug(valor(tipo_info['parte']))}_{numero}{extensao}"


def destino(tipo_info: dict, campos: dict, extensao: str) -> str:
    """Caminho relativo dentro do arquivo: <pasta do tipo>/<AAAA>/<MM>/<nome>."""
    nome = nome_arquivo(tipo_info, campos, extensao)
    ano, mes = (nome[:4], nome[5:7]) if nome[:4].isdigit() else ("sem-data", "00")
    return f"{tipo_info['pasta']}/{ano}/{mes}/{nome}"


def arquivar(origem: Path, relativo: str, pasta_arquivo: Path) -> Path:
    final = pasta_arquivo / relativo
    final.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(origem, final)
    return final


def entrada_indice(doc: dict) -> dict:
    campos = {k: v["valor"] for k, v in (doc.get("campos") or {}).items() if k != "itens"}
    if "cpf" in campos:
        campos["cpf"] = mascarar_cpf(campos["cpf"])
    return {"id": doc["id"], "arquivo": doc["destino"], "tipo": doc["tipo"], "canal": doc["canal"],
            "nome_original": doc["nome_original"], "hash": doc["hash"], "confianca": doc["confianca"],
            "decisao": doc["decisao"], "revisor": doc.get("revisor"), "campos": campos}


def gravar_indice(docs: list[dict], pasta_arquivo: Path) -> Path:
    pasta_arquivo.mkdir(parents=True, exist_ok=True)
    caminho = pasta_arquivo / "indice.json"
    itens = [entrada_indice(d) for d in docs if d["status"] == "arquivado"]
    caminho.write_text(json.dumps(itens, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return caminho
