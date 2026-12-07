"""
Gera os documentos fictícios da demonstração (seed fixa) e os eventos dos 3 canais.

Uso:
    python -m src.gerar_dados

Gera:
    data/arquivos/*.pdf|*.jpg   documentos (PDF com texto e imagens "escaneadas" para OCR)
    data/eventos/drive.json     eventos "arquivo criado" do Google Drive
    data/eventos/email.json     e-mails com anexos
    data/eventos/erp.json       eventos "documento criado" do ERP
    data/gabarito.json          tipo e decisão esperados por documento (casos plantados)

Todos os nomes, CNPJs, CPFs e valores são inventados. CNPJs e CPFs têm dígito
verificador válido (exceto o caso plantado de CNPJ inválido) para exercitar as validações.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.config import RAIZ

SEED = 42
PASTA = RAIZ / "data"
FONTE = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
RODAPE = "Documento fictício gerado para demonstração"


# ---------------------------------------------------------------- identificadores
def _dv(digitos: list[int], pesos: list[int]) -> int:
    resto = sum(d * p for d, p in zip(digitos, pesos)) % 11
    return 0 if resto < 2 else 11 - resto


def gerar_cnpj(rng: random.Random) -> str:
    base = [rng.randint(0, 9) for _ in range(8)] + [0, 0, 0, 1]
    base.append(_dv(base, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]))
    base.append(_dv(base, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]))
    s = "".join(map(str, base))
    return f"{s[:2]}.{s[2:5]}.{s[5:8]}/{s[8:12]}-{s[12:]}"


def gerar_cpf(rng: random.Random) -> str:
    base = [rng.randint(0, 9) for _ in range(9)]
    base.append(_dv(base, list(range(10, 1, -1))))
    base.append(_dv(base, list(range(11, 1, -1))))
    s = "".join(map(str, base))
    return f"{s[:3]}.{s[3:6]}.{s[6:9]}-{s[9:]}"


def brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------- modelos de documento
def nota_fiscal(numero, data, emitente, cnpj_emit, tomador, cnpj_tom, itens, total=None):
    total = sum(v for _, v in itens) if total is None else total
    linhas = [
        "NOTA FISCAL DE SERVIÇOS ELETRÔNICA - NFS-e",
        f"Número da nota: {numero}",
        f"Data de emissão: {data}",
        f"Prestador: {emitente}",
        f"CNPJ do prestador: {cnpj_emit}",
        f"Tomador: {tomador}",
        f"CNPJ do tomador: {cnpj_tom}",
        "Discriminação dos serviços",
    ]
    linhas += [f"Item {i}: {desc} - {brl(v)}" for i, (desc, v) in enumerate(itens, 1)]
    linhas += [f"Valor total da nota: {brl(total)}", "Tributação municipal - ISS retido na fonte"]
    return linhas


def contrato(numero, contratante, cnpj_ct, contratada, cnpj_cd, objeto, valor, assinatura, vigencia):
    linhas = [
        f"CONTRATO DE PRESTAÇÃO DE SERVIÇOS Nº {numero}",
        f"CONTRATANTE: {contratante}",
        f"CNPJ da contratante: {cnpj_ct}",
        f"CONTRATADA: {contratada}",
        f"CNPJ da contratada: {cnpj_cd}",
        f"Cláusula 1 - Objeto: {objeto}",
        f"Cláusula 2 - Valor total do contrato: {brl(valor)}",
        f"Data de assinatura: {assinatura}",
    ]
    if vigencia:
        linhas.append(f"Vigência até: {vigencia}")
    linhas += ["Cláusula 9 - Foro da comarca de São Paulo/SP", "As partes assinam o presente instrumento."]
    return linhas


def comprovante(transacao, data, pagador, cnpj_pag, recebedor, cnpj_rec, valor):
    return [
        "COMPROVANTE DE PAGAMENTO - TRANSFERÊNCIA PIX",
        f"ID da transação: {transacao}",
        f"Data do pagamento: {data}",
        f"Pagador: {pagador}",
        f"CNPJ do pagador: {cnpj_pag}",
        f"Recebedor: {recebedor}",
        f"CNPJ do recebedor: {cnpj_rec}",
        f"Valor pago: {brl(valor)}",
        "Autenticação bancária: 9F3A-77C1-0B2E",
    ]


def documento_pessoal(nome, rg, cpf, nascimento, expedicao):
    return [
        "CARTEIRA DE IDENTIDADE",
        "Documento pessoal - modelo fictício",
        f"Nome: {nome}",
        f"Registro geral: {rg}",
        f"CPF: {cpf}",
        f"Data de nascimento: {nascimento}",
        f"Data de expedição: {expedicao}",
        "Naturalidade: Curitiba/PR",
    ]


def ata(numero, data):
    return [
        f"ATA DA REUNIÃO DO COMITÊ DE INOVAÇÃO Nº {numero}",
        f"Realizada em {data}, na sala 4 do escritório central.",
        "Participantes: diretoria de operações, produto e dados.",
        "Pauta: roadmap de automações do segundo trimestre.",
        "Encaminhamentos: priorizar a triagem de documentos.",
        "Nada mais havendo a tratar, encerrou-se a reunião.",
    ]


# ---------------------------------------------------------------- renderização
def salvar_pdf(linhas: list[str], destino: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    if "DejaVu" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("DejaVu", FONTE))
    c = canvas.Canvas(str(destino), pagesize=A4, invariant=1)  # invariant: bytes reprodutíveis
    c.setTitle(destino.stem)
    largura, altura = A4
    y = altura - 72
    for i, linha in enumerate(linhas):
        c.setFont("DejaVu", 13 if i == 0 else 11)
        c.drawString(56, y, linha)
        y -= 26 if i == 0 else 20
    c.setFont("DejaVu", 8)
    c.drawString(56, 40, RODAPE)
    c.save()


def salvar_scan(linhas: list[str], destino: Path, rng: random.Random, ilegivel: bool = False) -> None:
    """Imagem de documento escaneado: fundo levemente amarelado, rotação e ruído."""
    img = Image.new("L", (1240, 1000), 246)
    d = ImageDraw.Draw(img)
    titulo, corpo = ImageFont.truetype(FONTE, 34), ImageFont.truetype(FONTE, 30)
    y = 70
    for i, linha in enumerate(linhas):
        d.text((70, y), linha, fill=25, font=titulo if i == 0 else corpo)
        y += 62 if i == 0 else 50
    d.text((70, 940), RODAPE, fill=90, font=ImageFont.truetype(FONTE, 20))
    img = img.rotate(rng.uniform(-0.6, 0.6), fillcolor=246, resample=Image.BICUBIC)
    ruido = Image.frombytes("L", img.size, rng.randbytes(img.size[0] * img.size[1]))  # ruído reprodutível (seed)
    img = Image.blend(img, ruido, 0.55 if ilegivel else 0.06)
    if ilegivel:
        img = img.filter(ImageFilter.GaussianBlur(4.5)).point(lambda p: 120 + p // 4)
    img.save(destino, quality=72, optimize=True)


# ---------------------------------------------------------------- cenário
def gerar(pasta: Path = PASTA) -> dict:
    rng = random.Random(SEED)

    random.seed(SEED)

    arquivos = pasta / "arquivos"
    eventos_dir = pasta / "eventos"
    arquivos.mkdir(parents=True, exist_ok=True)
    eventos_dir.mkdir(parents=True, exist_ok=True)
    for antigo in arquivos.iterdir():
        antigo.unlink()

    atlas = "Atlas Comércio e Distribuição Ltda"
    emp = {
        "atlas": gerar_cnpj(rng),
        "nimbus": gerar_cnpj(rng),
        "ponte": gerar_cnpj(rng),
        "vale": gerar_cnpj(rng),
        "casa": gerar_cnpj(rng),
        "lumen": gerar_cnpj(rng),
        "aurora": gerar_cnpj(rng),
    }
    cnpj_invalido = emp["casa"][:-1] + str((int(emp["casa"][-1]) + 3) % 10)
    cpf = gerar_cpf(rng)

    # (nome do arquivo, formato, linhas, tipo esperado, decisão esperada, cenário)
    docs = {
        "contrato_ponte_alta.pdf": ("pdf", contrato(
            "CT-2026-014", atlas, emp["atlas"], "Ponte Alta Serviços Contábeis Ltda", emp["ponte"],
            "assessoria contábil e fiscal mensal", 36000.00, "10/02/2026", "09/02/2027"),
            "contrato", "auto", "Contrato digital completo"),
        "nfse_000123_nimbus.pdf": ("pdf", nota_fiscal(
            "000123", "05/03/2026", "Nimbus Cloud Hosting Ltda", emp["nimbus"], atlas, emp["atlas"],
            [("Hospedagem de servidores", 3200.00), ("Backup gerenciado", 850.00)]),
            "nota_fiscal", "auto", "NF digital, soma confere"),
        "scan_nf_000877_lumen.jpg": ("scan", nota_fiscal(
            "000877", "18/03/2026", "Lumen Marketing Digital Ltda", emp["lumen"], atlas, emp["atlas"],
            [("Gestão de mídia paga", 5400.00), ("Produção de conteúdo", 2100.00)]),
            "nota_fiscal", "auto", "NF escaneada (OCR)"),
        "contrato_casa_forte.pdf": ("pdf", contrato(
            "CT-2026-031", atlas, emp["atlas"], "Casa Forte Engenharia Ltda", cnpj_invalido,
            "reforma do centro de distribuição", 128500.00, "02/03/2026", "30/09/2026"),
            "contrato", "revisao", "CNPJ da contratada com dígito verificador inválido"),
        "nfse_004410_aurora.pdf": ("pdf", nota_fiscal(
            "004410", "20/03/2026", "Aurora Tecnologia Ltda", emp["aurora"], atlas, emp["atlas"],
            [("Licenças anuais ERP", 61000.00), ("Implantação", 14500.00)]),
            "nota_fiscal", "revisao", "NF acima da alçada (regra da empresa)"),
        "comprovante_pix_vale_verde.pdf": ("pdf", comprovante(
            "E2026031214Z9A7", "12/03/2026", atlas, emp["atlas"], "Vale Verde Logística S.A.", emp["vale"], 4890.00),
            "comprovante_pagamento", "auto", "Comprovante digital"),
        "nfse_000951_vale_verde.pdf": ("pdf", nota_fiscal(
            "000951", "11/03/2026", "Vale Verde Logística S.A.", emp["vale"], atlas, emp["atlas"],
            [("Frete rodoviário", 4200.00), ("Seguro de carga", 690.00)]),
            "nota_fiscal", "auto", "NF digital (anexo de e-mail)"),
        "scan_comprovante_nimbus.jpg": ("scan", comprovante(
            "E2026031509K2B4", "15/03/2026", atlas, emp["atlas"], "Nimbus Cloud Hosting Ltda", emp["nimbus"], 4050.00),
            "comprovante_pagamento", "auto", "Comprovante escaneado (OCR)"),
        "nfse_000302_lumen.pdf": ("pdf", nota_fiscal(
            "000302", "25/03/2026", "Lumen Marketing Digital Ltda", emp["lumen"], atlas, emp["atlas"],
            [("Campanha de lançamento", 7800.00), ("Relatório de performance", 1200.00)], total=9800.00),
            "nota_fiscal", "revisao", "Soma dos itens diferente do total"),
        "scan_rg_mariana.jpg": ("scan", documento_pessoal(
            "Mariana Costa Albuquerque", "12.345.678-9", cpf, "14/08/1991", "03/05/2019"),
            "documento_pessoal", "auto", "Documento pessoal (pasta restrita, CPF mascarado)"),
        "erp_comprovante_ponte_alta.pdf": ("pdf", comprovante(
            "E2026031011P3C8", "10/03/2026", atlas, emp["atlas"], "Ponte Alta Serviços Contábeis Ltda", emp["ponte"], 3000.00),
            "comprovante_pagamento", "auto", "Comprovante vindo do ERP"),
        "erp_nfse_001207_casa_forte.pdf": ("pdf", nota_fiscal(
            "001207", "27/03/2026", "Casa Forte Engenharia Ltda", emp["casa"], atlas, emp["atlas"],
            [("Medição 1 da reforma", 18000.00), ("Materiais", 6350.00)]),
            "nota_fiscal", "auto", "NF vinda do ERP"),
        "erp_scan_ilegivel.jpg": ("ilegivel", nota_fiscal(
            "000045", "29/03/2026", "Aurora Tecnologia Ltda", emp["aurora"], atlas, emp["atlas"],
            [("Suporte técnico", 980.00)]),
            "desconhecido", "revisao", "Scan ilegível: OCR com baixa confiança, tipo não identificável"),
        "erp_ata_comite.pdf": ("pdf", ata("07/2026", "30/03/2026"),
            "desconhecido", "revisao", "Tipo fora da base de documentos"),
        "erp_contrato_nimbus.pdf": ("pdf", contrato(
            "CT-2026-022", atlas, emp["atlas"], "Nimbus Cloud Hosting Ltda", emp["nimbus"],
            "hospedagem e sustentação em nuvem", 48600.00, "01/03/2026", "28/02/2027"),
            "contrato", "auto", "Contrato vindo do ERP"),
    }

    for nome, (formato, linhas, *_rest) in docs.items():
        if formato == "pdf":
            salvar_pdf(linhas, arquivos / nome)
        else:
            salvar_scan(linhas, arquivos / nome, rng, ilegivel=formato == "ilegivel")

    mime = lambda n: "application/pdf" if n.endswith(".pdf") else "image/jpeg"  # noqa: E731

    def drive(i, nome, pasta_drive):
        return {"evento": "arquivo.criado", "arquivo": {
            "id": f"drv_{i:04d}", "nome": nome, "mimeType": mime(nome), "pasta": pasta_drive,
            "url": f"/arquivos/{nome}", "criado_por": "financeiro@atlas.exemplo", "criado_em": f"2026-03-{20 + i:02d}T09:{10 + i:02d}:00-03:00"}}

    eventos = {
        "drive": [
            drive(1, "contrato_ponte_alta.pdf", "Entrada/Jurídico"),
            drive(2, "nfse_000123_nimbus.pdf", "Entrada/Financeiro"),
            drive(3, "scan_nf_000877_lumen.jpg", "Entrada/Financeiro"),
            drive(4, "contrato_casa_forte.pdf", "Entrada/Jurídico"),
            drive(5, "nfse_004410_aurora.pdf", "Entrada/Financeiro"),
        ],
        "email": [
            {"evento": "email.recebido", "mensagem": {
                "id": "msg_0001", "de": "cobranca@valeverde.exemplo", "para": "documentos@atlas.exemplo",
                "assunto": "NF 951 e comprovante de março", "recebido_em": "2026-03-26T10:02:00-03:00",
                "anexos": [{"nome": n, "mimeType": mime(n), "url": f"/arquivos/{n}"}
                           for n in ("nfse_000951_vale_verde.pdf", "comprovante_pix_vale_verde.pdf")]}},
            {"evento": "email.recebido", "mensagem": {
                "id": "msg_0002", "de": "financeiro@nimbus.exemplo", "para": "documentos@atlas.exemplo",
                "assunto": "Comprovante e segunda via da NF 123", "recebido_em": "2026-03-26T11:40:00-03:00",
                "anexos": [{"nome": n, "mimeType": mime(n), "url": f"/arquivos/{n}"}
                           for n in ("scan_comprovante_nimbus.jpg", "nfse_000123_nimbus.pdf")]}},
            {"evento": "email.recebido", "mensagem": {
                "id": "msg_0003", "de": "faturamento@lumen.exemplo", "para": "documentos@atlas.exemplo",
                "assunto": "NFS-e 302 campanha de lançamento", "recebido_em": "2026-03-27T08:15:00-03:00",
                "anexos": [{"nome": "nfse_000302_lumen.pdf", "mimeType": "application/pdf", "url": "/arquivos/nfse_000302_lumen.pdf"}]}},
            {"evento": "email.recebido", "mensagem": {
                "id": "msg_0004", "de": "rh@atlas.exemplo", "para": "documentos@atlas.exemplo",
                "assunto": "Documentos de admissão", "recebido_em": "2026-03-27T14:30:00-03:00",
                "anexos": [{"nome": "scan_rg_mariana.jpg", "mimeType": "image/jpeg", "url": "/arquivos/scan_rg_mariana.jpg"}]}},
        ],
        "erp": [
            {"evento": "documento.criado", "documento": {
                "id": f"ERP-2026-{400 + i:05d}", "tipo_erp": tipo_erp, "arquivo_url": f"/arquivos/{nome}",
                "nome": nome, "criado_em": f"2026-03-{27 + i // 3:02d}T1{i}:00:00-03:00"}}
            for i, (nome, tipo_erp) in enumerate([
                ("erp_comprovante_ponte_alta.pdf", "PAGAMENTO"),
                ("erp_nfse_001207_casa_forte.pdf", "NF_ENTRADA"),
                ("erp_scan_ilegivel.jpg", "NF_ENTRADA"),
                ("erp_ata_comite.pdf", "ANEXO_GERAL"),
                ("erp_contrato_nimbus.pdf", "CONTRATO"),
            ])
        ],
    }
    for canal, lista in eventos.items():
        (eventos_dir / f"{canal}.json").write_text(json.dumps(lista, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    gabarito = {nome: {"tipo": tipo, "decisao": decisao, "cenario": cenario}
                for nome, (_f, _l, tipo, decisao, cenario) in docs.items()}
    gabarito["_duplicados"] = ["nfse_000123_nimbus.pdf"]  # reenviado por e-mail depois do Drive
    (pasta / "gabarito.json").write_text(json.dumps(gabarito, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"documentos": len(docs), "eventos": {k: len(v) for k, v in eventos.items()}}


if __name__ == "__main__":
    print(json.dumps(gerar(), ensure_ascii=False))
