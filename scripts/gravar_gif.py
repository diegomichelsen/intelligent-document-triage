"""
Grava docs/demo.gif a partir da stack real rodando (docker compose up).

    pip install playwright && playwright install chromium
    python scripts/gravar_gif.py                   # ou: bash scripts/gravar_gif.sh (sobe a stack e grava)

Roteiro:
    1. Simulador (http://localhost:8000): ▶ Executar dispara os webhooks do n8n e o painel acompanha ao vivo
    2. n8n · aba Executions: uma execução por evento, todas verdes, com o caminho percorrido
    3. n8n · editor: "Executar lote de demonstração" roda o workflow inteiro ao vivo no canvas
    4. Painel com o resultado final

Login no n8n: N8N_EMAIL / N8N_SENHA. Se o n8n ainda não tem dono, o script cria um com esses dados
(padrão demo@triagem.exemplo / Triagem#2026, só para a sua máquina). Requer ffmpeg no PATH.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(__file__).resolve().parent.parent
API = os.getenv("API_URL", "http://localhost:8000")
N8N = os.getenv("N8N_URL", "http://localhost:5678")
EMAIL = os.getenv("N8N_EMAIL", "demo@triagem.exemplo")
SENHA = os.getenv("N8N_SENHA", "Triagem#2026")
CHROME = os.getenv("CHROME_PATH")  # opcional: outro Chromium
LARGURA, ALTURA, SAIDA_LARGURA = 1440, 900, 960
FONTE = next((f for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
                          "C:/Windows/Fonts/arialbd.ttf") if Path(f).exists()), None)


def preparar_n8n() -> None:
    if httpx.get(f"{N8N}/rest/settings", timeout=10).json()["data"]["userManagement"].get("showSetupOnFirstLoad"):
        httpx.post(f"{N8N}/rest/owner/setup", json={"email": EMAIL, "firstName": "Demo", "lastName": "Triagem", "password": SENHA},
                   timeout=10).raise_for_status()
        print(f"n8n: dono criado ({EMAIL})")


async def fechar_avisos(page) -> None:
    """Fecha o painel "Production Checklist" e outros avisos do n8n, se aparecerem."""
    for _ in range(2):
        await page.keyboard.press("Escape")
    ignorar = page.get_by_text("Ignore for all workflows")
    if await ignorar.count() and await ignorar.first.is_visible():
        await ignorar.first.click()
        await page.wait_for_timeout(400)


class Gravador:
    def __init__(self, pasta: Path):
        self.pasta, self.n, self.legenda = pasta, 0, ""
        self.duracoes: list[float] = []
        self.fonte = ImageFont.truetype(FONTE, 22) if FONTE else ImageFont.load_default()

    async def quadro(self, page, segundos: float = 0.35) -> None:
        caminho = self.pasta / f"{self.n:04d}.png"
        await page.screenshot(path=str(caminho))
        img = Image.open(caminho).convert("RGB")
        if self.legenda:
            d = ImageDraw.Draw(img, "RGBA")
            w = d.textlength(self.legenda, font=self.fonte) + 40
            d.rounded_rectangle([(LARGURA - w) / 2, ALTURA - 70, (LARGURA + w) / 2, ALTURA - 26], 12, fill=(17, 20, 38, 225))
            d.text((LARGURA / 2, ALTURA - 48), self.legenda, font=self.fonte, fill="white", anchor="mm")
        img.resize((SAIDA_LARGURA, round(ALTURA * SAIDA_LARGURA / LARGURA)), Image.LANCZOS).save(caminho)
        self.duracoes.append(segundos)
        self.n += 1

    async def durante(self, page, segundos: float, intervalo: float = 0.45, ate=None) -> None:
        fim = time.time() + segundos
        while time.time() < fim:
            t0 = time.time()
            await self.quadro(page, intervalo)
            if ate and await ate():
                break
            await asyncio.sleep(max(0, intervalo - (time.time() - t0)))

    def montar(self, destino: Path) -> None:
        lista = self.pasta / "quadros.txt"
        linhas = [f"file '{self.pasta / f'{i:04d}.png'}'\nduration {d:.2f}" for i, d in enumerate(self.duracoes)]
        lista.write_text("\n".join(linhas) + f"\nfile '{self.pasta / f'{self.n - 1:04d}.png'}'\n")
        paleta = self.pasta / "paleta.png"
        base = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lista)]
        subprocess.run(base + ["-vf", "palettegen=max_colors=160:stats_mode=diff", str(paleta)], check=True)
        subprocess.run(base + ["-i", str(paleta), "-lavfi", "paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
                               "-loop", "0", str(destino)], check=True)


async def gravar(destino: Path) -> None:
    from playwright.async_api import async_playwright

    httpx.get(f"{API}/health", timeout=5).raise_for_status()
    preparar_n8n()
    pasta = Path(tempfile.mkdtemp(prefix="gif_"))
    g = Gravador(pasta)
    async with async_playwright() as p:
        nav = await p.chromium.launch(executable_path=CHROME) if CHROME else await p.chromium.launch()
        ctx = await nav.new_context(viewport={"width": LARGURA, "height": ALTURA}, timezone_id="America/Sao_Paulo",
                                    locale="pt-BR", color_scheme="light")
        (await ctx.request.post(f"{N8N}/rest/login", data={"emailOrLdapLoginId": EMAIL, "password": SENHA})).ok or sys.exit("Login no n8n falhou: defina N8N_EMAIL e N8N_SENHA")
        sim = await ctx.new_page()

        # 1. Simulador → webhooks reais do n8n
        await sim.goto(f"{API}/painel/")
        await sim.wait_for_selector("#modo.vivo")
        httpx.post(f"{API}/demo/reiniciar", timeout=10)
        await sim.reload()
        await sim.wait_for_timeout(800)
        g.legenda = "1 · Simulador: ▶ Executar envia 14 eventos aos webhooks do n8n (Drive, e-mail, ERP)"
        await g.durante(sim, 1.2)
        await sim.click("#executar")
        await g.durante(sim, 70, intervalo=0.6, ate=lambda: sim.is_enabled("#executar"))
        g.legenda = "Cada documento: extração/OCR → agente com RAG → validações → arquivo ou revisão humana"
        await sim.click('tbody tr[data-id="DOC-0003"]')
        await g.durante(sim, 2.2)
        await sim.click('tbody tr[data-id="DOC-0005"]')
        await g.durante(sim, 2.2)
        await sim.evaluate("window.scrollTo({top: 760, behavior: 'smooth'})")
        g.legenda = "Fila de revisão humana, arquivo renomeado por tipo e alertas de documento parado"
        await g.durante(sim, 2.6)

        # 2. n8n · execuções criadas pelos webhooks
        n8n = await ctx.new_page()
        await n8n.goto(f"{N8N}/workflow/docTriagem00001/executions")
        await n8n.wait_for_timeout(3500)
        await fechar_avisos(n8n)
        g.legenda = "2 · n8n: uma execução por evento, todas concluídas, com o caminho percorrido"
        await g.durante(n8n, 3.2)
        await fechar_avisos(n8n)
        await g.durante(n8n, 1.5)
        itens = n8n.get_by_text("Succeeded in")
        if await itens.count() > 5:
            await itens.nth(5).click()
            await n8n.wait_for_timeout(1500)
            g.legenda = "2 · n8n: execução de um e-mail com anexos, nó a nó (clique em um nó para ver a saída)"
            await g.durante(n8n, 2.4)

        # 3. n8n · editor executando o lote inteiro ao vivo no canvas
        httpx.post(f"{API}/demo/reiniciar", timeout=10)
        await n8n.goto(f"{N8N}/workflow/docTriagem00001")
        await n8n.wait_for_timeout(3500)
        await fechar_avisos(n8n)
        await n8n.keyboard.press("Shift+1")  # enquadrar o workflow
        await n8n.wait_for_timeout(600)
        g.legenda = "3 · n8n: “Executar lote de demonstração” roda o fluxo inteiro ao vivo no canvas"
        await g.durante(n8n, 1.5)
        botao = n8n.locator('[data-test-id="execute-workflow-button-Executar lote de demonstração"]')
        await botao.click(force=True)
        terminou = lambda: httpx.get(f"{API}/metricas", timeout=5).json()["em_processamento"] == 0 and httpx.get(f"{API}/metricas", timeout=5).json()["recebidos"] >= 16  # noqa: E731

        async def pronto():
            return await asyncio.to_thread(terminou)
        await g.durante(n8n, 60, intervalo=0.5, ate=pronto)
        await g.durante(n8n, 2.5)

        # 4. Resultado no painel
        await sim.bring_to_front()
        await sim.evaluate("window.scrollTo({top: 0})")
        await sim.reload()
        await sim.wait_for_timeout(1500)
        await sim.click('tbody tr[data-id="DOC-0011"]')
        await sim.evaluate("window.scrollTo({top: 0})")
        g.legenda = "4 · Resultado: 10 de 15 arquivados sozinhos, 1 duplicado barrado, trilha de auditoria completa"
        await g.durante(sim, 3.5)
        await nav.close()
    g.montar(destino)
    shutil.rmtree(pasta, ignore_errors=True)
    print(f"GIF gravado: {destino} ({destino.stat().st_size / 1e6:.1f} MB, {g.n} quadros)")


if __name__ == "__main__":
    asyncio.run(gravar(Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "docs" / "demo.gif"))
