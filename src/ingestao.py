"""
1. Ingestão: normaliza os eventos dos 3 canais e garante idempotência.

Cada canal chega por webhook com um formato próprio:
    drive  {"evento": "arquivo.criado",   "arquivo":   {id, nome, mimeType, url, pasta, ...}}
    email  {"evento": "email.recebido",   "mensagem":  {id, de, assunto, anexos: [{nome, mimeType, url|conteudo_base64}]}}
    erp    {"evento": "documento.criado", "documento": {id, tipo_erp, nome, arquivo_url, ...}}

A normalização vira um registro único por arquivo (canal, nome, mime, origem). O SHA-256 do
conteúdo é a chave de idempotência: o mesmo arquivo reenviado (por outro canal ou por replay
do webhook) é registrado como duplicado e não é processado de novo.
"""

from __future__ import annotations

import base64
import hashlib
import mimetypes
from pathlib import Path

CANAIS = ("drive", "email", "erp")


class EventoInvalido(ValueError):
    """Payload de webhook que não segue o contrato do canal."""


def normalizar(canal: str, payload: dict) -> list[dict]:
    """Converte o evento de um canal em uma lista de arquivos no formato comum."""
    if canal not in CANAIS:
        raise EventoInvalido(f"Canal desconhecido: {canal!r} (esperado: {', '.join(CANAIS)})")
    if not isinstance(payload, dict):
        raise EventoInvalido("Payload precisa ser um objeto JSON")

    if canal == "drive":
        arq = payload.get("arquivo") or {}
        _exigir(arq, ("id", "nome", "url"), "arquivo")
        return [{"nome": arq["nome"], "mime": arq.get("mimeType"), "url": arq["url"],
                 "origem": {"canal": "drive", "evento": payload.get("evento"), "id_externo": arq["id"],
                            "pasta": arq.get("pasta"), "autor": arq.get("criado_por"), "criado_em": arq.get("criado_em")}}]

    if canal == "email":
        msg = payload.get("mensagem") or {}
        _exigir(msg, ("id", "de", "anexos"), "mensagem")
        if not msg["anexos"]:
            raise EventoInvalido("E-mail sem anexos")
        itens = []
        for i, anexo in enumerate(msg["anexos"], 1):
            _exigir(anexo, ("nome",), "anexo")
            if not (anexo.get("url") or anexo.get("conteudo_base64")):
                raise EventoInvalido(f"Anexo {anexo['nome']} sem url nem conteudo_base64")
            itens.append({"nome": anexo["nome"], "mime": anexo.get("mimeType"), "url": anexo.get("url"),
                          "conteudo_base64": anexo.get("conteudo_base64"),
                          "origem": {"canal": "email", "evento": payload.get("evento"), "id_externo": f"{msg['id']}#{i}",
                                     "remetente": msg["de"], "assunto": msg.get("assunto"), "criado_em": msg.get("recebido_em")}})
        return itens

    doc = payload.get("documento") or {}
    _exigir(doc, ("id", "arquivo_url"), "documento")
    nome = doc.get("nome") or Path(doc["arquivo_url"]).name
    return [{"nome": nome, "mime": doc.get("mimeType"), "url": doc["arquivo_url"],
             "origem": {"canal": "erp", "evento": payload.get("evento"), "id_externo": doc["id"],
                        "tipo_erp": doc.get("tipo_erp"), "criado_em": doc.get("criado_em")}}]


def _exigir(obj: dict, chaves: tuple[str, ...], nome: str) -> None:
    faltando = [c for c in chaves if not obj.get(c)]
    if faltando:
        raise EventoInvalido(f"Campo(s) obrigatório(s) ausente(s) em {nome}: {', '.join(faltando)}")


def baixar(item: dict, pasta_arquivos: Path) -> bytes:
    """Obtém o conteúdo: base64 do anexo, arquivo da demo (/arquivos/...) ou URL http(s)."""
    if item.get("conteudo_base64"):
        return base64.b64decode(item["conteudo_base64"])
    url = item["url"]
    if url.startswith("/arquivos/"):
        caminho = (pasta_arquivos / Path(url).name).resolve()
        if caminho.parent != pasta_arquivos.resolve() or not caminho.exists():
            raise EventoInvalido(f"Arquivo não encontrado: {url}")
        return caminho.read_bytes()
    if url.startswith(("http://", "https://")):
        import httpx

        resp = httpx.get(url, timeout=30, follow_redirects=True)
        resp.raise_for_status()
        return resp.content
    raise EventoInvalido(f"URL não suportada: {url}")


def hash_conteudo(conteudo: bytes) -> str:
    return hashlib.sha256(conteudo).hexdigest()


def mime_de(item: dict) -> str:
    return item.get("mime") or mimetypes.guess_type(item["nome"])[0] or "application/octet-stream"
