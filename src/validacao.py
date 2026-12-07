"""
4. Validações e confiança por campo; 5. decisão (arquivar automático × revisão humana).

Validações determinísticas: dígito verificador de CNPJ e CPF, datas válidas e não futuras,
vigência depois da assinatura, soma dos itens igual ao total, valores positivos e campos
obrigatórios do tipo. Campo reprovado tem a confiança multiplicada por 0,3.

Confiança do documento = confiança do tipo × menor confiança entre os campos obrigatórios.
Arquiva automaticamente só com confiança >= limiar, validações ok e nenhuma regra da empresa
(recuperada da base de conhecimento) exigindo revisão.
"""

from __future__ import annotations

import re
from datetime import date, datetime

PENALIDADE = 0.3


def so_digitos(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _dv(digitos: list[int], pesos: list[int]) -> int:
    resto = sum(d * p for d, p in zip(digitos, pesos)) % 11
    return 0 if resto < 2 else 11 - resto


def cnpj_valido(cnpj: str) -> bool:
    d = [int(c) for c in so_digitos(cnpj)]
    if len(d) != 14 or len(set(d)) == 1:
        return False
    return (_dv(d[:12], [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]) == d[12]
            and _dv(d[:13], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]) == d[13])


def cpf_valido(cpf: str) -> bool:
    d = [int(c) for c in so_digitos(cpf)]
    if len(d) != 11 or len(set(d)) == 1:
        return False
    return _dv(d[:9], list(range(10, 1, -1))) == d[9] and _dv(d[:10], list(range(11, 1, -1))) == d[10]


def parse_data(s: str) -> date | None:
    try:
        return datetime.strptime(s, "%d/%m/%Y").date()
    except (TypeError, ValueError):
        return None


def brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def mascarar_cpf(cpf: str) -> str:
    d = so_digitos(cpf)
    return f"***.{d[3:6]}.***-**" if len(d) == 11 else "***"


def validar(tipo: str, campos: dict, obrigatorios: list[str], hoje: date) -> list[dict]:
    v: list[dict] = []

    def add(campo: str, regra: str, ok: bool, msg: str) -> None:
        v.append({"campo": campo, "regra": regra, "ok": ok, "mensagem": msg})

    val = {k: c["valor"] for k, c in campos.items()}
    for campo in obrigatorios:
        add(campo, "obrigatorio", campo in val, "presente" if campo in val else "campo obrigatório não encontrado")
    for campo, valor in val.items():
        if campo.startswith("cnpj"):
            ok = cnpj_valido(valor)
            add(campo, "cnpj_dv", ok, "dígitos verificadores ok" if ok else f"CNPJ inválido: {valor}")
        elif campo == "cpf":
            ok = cpf_valido(valor)
            add(campo, "cpf_dv", ok, "dígitos verificadores ok" if ok else "CPF inválido")
        elif campo.startswith("data") or campo == "vigencia_fim":
            d = parse_data(valor)
            if d is None:
                add(campo, "data_valida", False, f"data inválida: {valor}")
            elif campo != "vigencia_fim" and d > hoje:
                add(campo, "data_nao_futura", False, f"data no futuro: {valor}")
            else:
                add(campo, "data_valida", True, "data válida")
        elif campo in ("valor_total", "valor_pago"):
            add(campo, "valor_positivo", valor > 0, "valor positivo" if valor > 0 else "valor deve ser maior que zero")
    if tipo == "nota_fiscal" and "itens" in val and "valor_total" in val:
        soma = round(sum(i["valor"] for i in val["itens"]), 2)
        ok = abs(soma - val["valor_total"]) <= 0.01
        add("valor_total", "soma_itens", ok, f"soma dos itens {brl(soma)} {'=' if ok else '≠'} total {brl(val['valor_total'])}")
    if tipo == "contrato":
        ini, fim = parse_data(val.get("data_assinatura")), parse_data(val.get("vigencia_fim"))
        if fim is None:
            add("vigencia_fim", "vigencia", False, "contrato sem vigência")
        elif ini is not None:
            add("vigencia_fim", "vigencia", fim > ini, "vigência após a assinatura" if fim > ini else "vigência termina antes da assinatura")
    return v


def aplicar_confianca(campos: dict, validacoes: list[dict]) -> dict:
    reprovados = {x["campo"] for x in validacoes if not x["ok"]}
    return {k: {**c, "confianca": round(c["confianca"] * (PENALIDADE if k in reprovados else 1), 3), "ok": k not in reprovados}
            for k, c in campos.items()}


def confianca_documento(confianca_tipo: float, campos: dict, obrigatorios: list[str]) -> float:
    if not obrigatorios:
        return round(confianca_tipo, 3)
    menor = min(campos.get(c, {}).get("confianca", 0.0) for c in obrigatorios)
    return round(confianca_tipo * menor, 3)


LEITURA_MINIMA = 0.6


def decidir(tipo: str, confianca: float, validacoes: list[dict], campos: dict, regras: list[dict],
            limiar: float, limite_alcada: float, confianca_leitura: float = 1.0) -> tuple[str, list[str], bool]:
    """Retorna (decisao, motivos, restrito)."""
    motivos: list[str] = []
    restrito = False
    if confianca_leitura < LEITURA_MINIMA:
        motivos.append(f"Leitura com baixa confiança ({confianca_leitura:.0%}): documento ilegível ou mal escaneado")
    if tipo == "desconhecido":
        motivos.append("RG-02 · tipo não encontrado na base de documentos")
    for x in validacoes:
        if not x["ok"]:
            motivos.append(f"Validação · {x['campo']}: {x['mensagem']}")
    if confianca < limiar:
        motivos.append(f"RG-01 · confiança {confianca:.0%} abaixo do limiar {limiar:.0%}")
    for r in regras:
        if r.get("acao") == "restrito":
            restrito = True
        if r.get("campo") and r["campo"] in campos:
            valor, ref = campos[r["campo"]]["valor"], limite_alcada if r["valor"] == "LIMITE_ALCADA_NF" else float(r["valor"])
            if r["operador"] == ">" and valor > ref:
                motivos.append(f"{r['id']} · {r['titulo'].lower()}: {brl(valor)} acima de {brl(ref)}")
    return ("revisao" if motivos else "auto"), motivos, restrito
