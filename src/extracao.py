"""
2. Extração de texto: camada de texto do PDF (pypdf) ou OCR (Tesseract) para imagens e PDFs escaneados.

Retorna o texto e a confiança da leitura: 0,99 para texto nativo do PDF; para OCR, a média
da confiança por palavra informada pelo Tesseract. Sem Tesseract instalado, a extração de
imagem falha de forma controlada e o documento segue para revisão humana.
"""

from __future__ import annotations

import io
import shutil

MIN_CARACTERES_PDF = 40


class OCRIndisponivel(RuntimeError):
    pass


def ocr_disponivel() -> bool:
    return shutil.which("tesseract") is not None


def extrair(conteudo: bytes, mime: str) -> dict:
    if mime == "application/pdf":
        texto = _texto_pdf(conteudo)
        if len(texto.strip()) >= MIN_CARACTERES_PDF:
            return {"metodo": "pdf-texto", "texto": texto, "confianca_leitura": 0.99, "caracteres": len(texto)}
        return _ocr_imagens(_rasterizar_pdf(conteudo), metodo="pdf-ocr")
    if mime.startswith("image/"):
        from PIL import Image

        return _ocr_imagens([Image.open(io.BytesIO(conteudo))], metodo="ocr")
    raise ValueError(f"Formato não suportado para extração: {mime}")


def _texto_pdf(conteudo: bytes) -> str:
    from pypdf import PdfReader

    leitor = PdfReader(io.BytesIO(conteudo))
    return "\n".join((p.extract_text() or "") for p in leitor.pages)


def _rasterizar_pdf(conteudo: bytes) -> list:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(conteudo)
    return [pagina.render(scale=2).to_pil() for pagina in pdf]


def _ocr_imagens(imagens: list, metodo: str) -> dict:
    if not ocr_disponivel():
        raise OCRIndisponivel("Tesseract não está instalado: documento escaneado vai para revisão humana")
    import pytesseract

    textos, confs = [], []
    for img in imagens:
        img = img.convert("L")
        dados = pytesseract.image_to_data(img, lang=_idioma(), output_type=pytesseract.Output.DICT)
        linhas: dict[tuple, list[str]] = {}
        for i, palavra in enumerate(dados["text"]):
            conf = float(dados["conf"][i])
            if palavra.strip() and conf >= 0:
                chave = (dados["block_num"][i], dados["par_num"][i], dados["line_num"][i])
                linhas.setdefault(chave, []).append(palavra)
                confs.append(conf)
        textos.append("\n".join(" ".join(p) for p in linhas.values()))
    texto = "\n".join(textos)
    media = (sum(confs) / len(confs) / 100) if confs else 0.0
    return {"metodo": metodo, "texto": texto, "confianca_leitura": round(media, 3), "caracteres": len(texto)}


def _idioma() -> str:
    import pytesseract

    try:
        return "por" if "por" in pytesseract.get_languages(config="") else "eng"
    except Exception:  # noqa: BLE001
        return "eng"
