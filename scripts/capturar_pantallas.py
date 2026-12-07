"""Genera las capturas del README con Playwright (herramienta de desarrollo, no de producción).

Requiere la consola levantada y Playwright instalado en un entorno aparte, no en `requirements.txt`:

    pip install playwright
    python -m playwright install chromium
    python scripts/capturar_pantallas.py            # o: --url http://localhost:8002

Las capturas del README se generan con el servicio en modo ollama (el modo por defecto de
`docker compose up -d`) con `llama3.2:3b`: el historial muestra consultas de los 4 asistentes
bancarios y el resultado visible es el del Analista de Ratios y Covenants.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

DIR_SALIDA = Path(__file__).resolve().parent.parent / "docs" / "img"
VIEWPORT = {"width": 1440, "height": 900}
TIMEOUT_EJECUCION_MS = 240_000  # en modo ollama un modelo local puede tardar


def capturar(url: str) -> None:
    DIR_SALIDA.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        pagina = navegador.new_page(viewport=VIEWPORT, device_scale_factor=1, locale="es-ES")

        # 1) Consola: los 4 asistentes ejecutados (historial) y el seguimiento de covenants visible.
        pagina.goto(url, wait_until="load", timeout=90_000)
        pagina.wait_for_selector("#lista-asistentes button[data-id]")
        pagina.evaluate("localStorage.removeItem('cib-ai-assistants:historial:v1')")
        for assistant_id in ("cib-rfp-responder", "credit-committee-summarizer", "term-sheet-analyst", "financial-covenant-analyst"):
            pagina.click(f'#lista-asistentes button[data-id="{assistant_id}"]')
            pagina.click("#btn-ejemplo")
            pagina.click("#btn-ejecutar")
            pagina.wait_for_function(
                "!document.querySelector('#btn-ejecutar').disabled"
                " && !document.querySelector('#panel-resultado').classList.contains('hidden')",
                timeout=TIMEOUT_EJECUCION_MS,
            )
        pagina.evaluate("window.scrollTo(0, 0)")
        pagina.wait_for_timeout(400)
        pagina.screenshot(path=DIR_SALIDA / "consola-asistentes.png", full_page=True)

        # 2) Modal con el System Prompt listo para copiar en Gemini Gems / Custom GPTs.
        pagina.evaluate("window.scrollTo(0, 0)")
        pagina.click("#btn-prompt")
        pagina.wait_for_selector("#modal:not(.hidden)")
        pagina.wait_for_timeout(300)
        pagina.screenshot(path=DIR_SALIDA / "system-prompt-modal.png")
        navegador.close()
    print(f"Capturas guardadas en {DIR_SALIDA}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8002")
    capturar(parser.parse_args().url.rstrip("/"))
