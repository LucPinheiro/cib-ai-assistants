"""Tests de CIB AI Assistants. Trazabilidad requisito ↔ test en SPEC §6.

No necesitan red ni Ollama: el modo `ollama` se prueba con un transporte HTTPX simulado.
"""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import covenants, engine
from app.main import MAX_CARACTERES, app
from app.prompt_loader import (
    AVISO_ESTANDAR,
    CATALOGO,
    CLAVES_OBLIGATORIAS,
    DIR_PROMPTS,
    SECCIONES_OBLIGATORIAS,
    cargar_asistentes,
    cargar_ejemplos,
    parsear_cabecera,
)

IDS = list(CATALOGO)

# Encabezado que debe aparecer en la respuesta mock de cada asistente (su «Formato de salida»).
ENCABEZADO_SALIDA = {
    "term-sheet-analyst": "## Ficha del Term Sheet",
    "credit-committee-summarizer": "## Ficha Ejecutiva para Comité de Crédito",
    "cib-rfp-responder": "## Propuesta de respuesta al RFP",
    "financial-covenant-analyst": "## Seguimiento de Covenants",
}


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("APP_MODE", "mock")
    with TestClient(app) as c:
        yield c


def _ejecutar(client: TestClient, assistant_id: str, texto: str) -> httpx.Response:
    return client.post("/api/v1/ejecutar", json={"assistant_id": assistant_id, "user_input": texto})


# ---------------------------------------------------------------------------
# P · Prompts versionados (SPEC §3)
# ---------------------------------------------------------------------------


def test_p1_existen_los_cuatro_prompts():
    assert len(CATALOGO) == 4
    for archivo in CATALOGO.values():
        assert (DIR_PROMPTS / archivo).is_file(), f"Falta prompts/{archivo}"


@pytest.mark.parametrize("assistant_id", IDS)
def test_p2_secciones_obligatorias(assistant_id: str):
    asistente = cargar_asistentes()[assistant_id]
    for seccion in ("Rol", "Guardrails", "Formato de salida"):
        assert f"### {seccion}" in asistente.system_prompt, f"{assistant_id}: falta '### {seccion}'"
    for seccion in SECCIONES_OBLIGATORIAS:
        assert seccion in asistente.secciones
    # Orden de SPEC §3.2: Rol → Contexto → Instrucciones → Guardrails → Formato → Ejemplo.
    posiciones = [asistente.secciones.index(s) for s in SECCIONES_OBLIGATORIAS]
    assert posiciones == sorted(posiciones)


@pytest.mark.parametrize("assistant_id", IDS)
def test_p3_metadatos_obligatorios(assistant_id: str):
    texto = (DIR_PROMPTS / CATALOGO[assistant_id]).read_text(encoding="utf-8").replace("\r\n", "\n")
    cabecera = parsear_cabecera(texto)
    for clave in CLAVES_OBLIGATORIAS:
        assert cabecera.get(clave), f"{assistant_id}: falta '{clave}' en la cabecera"
    assert cabecera["id"] == assistant_id
    assert isinstance(cabecera["conversation_starters"], list) and len(cabecera["conversation_starters"]) >= 3
    assert "## Configuración para Gemini Gem / Custom GPT" in texto
    assert "## Ejemplo de entrada / salida" in texto


@pytest.mark.parametrize("assistant_id", IDS)
def test_p4_guardrails_comunes(assistant_id: str):
    prompt = cargar_asistentes()[assistant_id].system_prompt
    guardrails = prompt.split("### Guardrails", 1)[1].split("### Formato de salida", 1)[0]
    for codigo in ("G1", "G2", "G3", "G4", "G5", "G6"):
        assert f"- {codigo} ·" in guardrails, f"{assistant_id}: falta el guardrail {codigo}"
    assert "No especificado en el documento" in guardrails
    assert "[REDACTADO]" in guardrails
    assert AVISO_ESTANDAR in prompt


# ---------------------------------------------------------------------------
# D · Ejemplos
# ---------------------------------------------------------------------------


def test_d1_un_ejemplo_por_asistente():
    ejemplos = cargar_ejemplos()
    assert set(ejemplos) == set(IDS)
    for ejemplo in ejemplos.values():
        assert len(ejemplo.contenido) > 400
        assert ejemplo.titulo


# ---------------------------------------------------------------------------
# R · Redacción de PII (SPEC §4.3)
# ---------------------------------------------------------------------------


def test_r1_redaccion_pii():
    texto = (
        "Contacto: ana.garcia@empresa.example, tel. +34 612 345 678. "
        "IBAN ES91 2100 0418 4502 0005 1332. DNI 12345678Z y NIE X1234567L."
    )
    redactado, recuento = engine.redactar_pii(texto)
    for valor in ("ana.garcia@empresa.example", "612 345 678", "ES91 2100", "12345678Z", "X1234567L"):
        assert valor not in redactado
    assert recuento == {"email": 1, "iban": 1, "dni_nie": 2, "telefono": 1}
    assert redactado.count(engine.REDACTADO) == 5


def test_r2_texto_sin_pii_intacto():
    texto = "Term Loan de 120.000.000 EUR a 5 años. Margen: 225 pb. DFN/EBITDA ≤ 3,75x. Fecha: 18/11/2026."
    assert engine.redactar_pii(texto) == (texto, {})


# ---------------------------------------------------------------------------
# A · API
# ---------------------------------------------------------------------------


def test_a1_health(client: TestClient):
    r = client.get("/health")
    assert r.status_code == 200
    datos = r.json()
    assert datos["status"] == "ok"
    assert datos["servicio"] == "cib-ai-assistants"
    assert datos["asistentes"] == 4
    assert datos["modo"] == "mock"


def test_a2_lista_asistentes(client: TestClient):
    r = client.get("/api/v1/asistentes")
    assert r.status_code == 200
    datos = r.json()
    assert datos["total"] == 4
    assert [a["id"] for a in datos["asistentes"]] == IDS
    for a in datos["asistentes"]:
        assert a["descripcion"] and a["categoria"] and a["nombre"]
        assert a["system_prompt"].startswith("### Rol")
        assert "### Guardrails" in a["system_prompt"]


def test_a3_lista_ejemplos(client: TestClient):
    r = client.get("/api/v1/ejemplos")
    assert r.status_code == 200
    assert {e["assistant_id"] for e in r.json()["ejemplos"]} == set(IDS)


@pytest.mark.parametrize("assistant_id", IDS)
def test_a4_ejecutar_mock_cada_asistente(client: TestClient, assistant_id: str):
    r = _ejecutar(client, assistant_id, cargar_ejemplos()[assistant_id].contenido)
    assert r.status_code == 200
    datos = r.json()
    assert datos["assistant_id"] == assistant_id
    assert datos["modo"] == "mock" and datos["modelo"] == engine.MODELO_MOCK
    assert datos["fallback"] is False
    md = datos["respuesta_markdown"]
    assert md.startswith(ENCABEZADO_SALIDA[assistant_id])
    assert md.rstrip().endswith(AVISO_ESTANDAR)


def test_a4b_contenido_mock_relevante(client: TestClient):
    """El mock extrae datos reales del documento (no es un texto fijo)."""
    ejemplos = cargar_ejemplos()
    ts = _ejecutar(client, "term-sheet-analyst", ejemplos["term-sheet-analyst"].contenido).json()["respuesta_markdown"]
    assert "≤ 3,75x" in ts and "Equity cure" in ts and "120.000.000 EUR" in ts
    comite = _ejecutar(client, "credit-committee-summarizer", ejemplos["credit-committee-summarizer"].contenido).json()
    assert "3,23x" in comite["respuesta_markdown"]  # incoherencia 310 / 96 frente a 2,9x declarado
    rfp = _ejecutar(client, "cib-rfp-responder", ejemplos["cib-rfp-responder"].contenido).json()["respuesta_markdown"]
    assert "greenwashing" in rfp and "ISO 20022" in rfp


def test_a5_mock_determinista(client: TestClient):
    texto = cargar_ejemplos()["cib-rfp-responder"].contenido
    r1 = _ejecutar(client, "cib-rfp-responder", texto).json()
    r2 = _ejecutar(client, "cib-rfp-responder", texto).json()
    assert r1["respuesta_markdown"] == r2["respuesta_markdown"]


def test_a6_asistente_inexistente_404(client: TestClient):
    r = _ejecutar(client, "asistente-que-no-existe", "Texto cualquiera")
    assert r.status_code == 404
    assert "no encontrado" in r.json()["detail"]


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"assistant_id": "term-sheet-analyst", "user_input": ""},
        {"assistant_id": "term-sheet-analyst", "user_input": "   \n  "},
        {"assistant_id": "term-sheet-analyst", "user_input": "x" * (MAX_CARACTERES + 1)},
        {"assistant_id": "term-sheet-analyst"},
        {"user_input": "Term sheet"},
        {"assistant_id": "term-sheet-analyst", "user_input": "Term sheet", "temperatura": 2},
    ],
    ids=["vacio", "solo-espacios", "demasiado-largo", "sin-user_input", "sin-assistant_id", "campo-extra"],
)
def test_a7_validacion_422(client: TestClient, cuerpo: dict):
    r = client.post("/api/v1/ejecutar", json=cuerpo)
    assert r.status_code == 422


def test_a8_pii_redactada_en_api(client: TestClient):
    texto = cargar_ejemplos()["cib-rfp-responder"].contenido
    datos = _ejecutar(client, "cib-rfp-responder", texto).json()
    assert datos["pii_redactada"] == {"email": 1, "telefono": 1}
    assert "velez-retail.example" not in datos["respuesta_markdown"]
    assert "612 345 678" not in datos["respuesta_markdown"]


def test_a9_fallback_si_ollama_no_responde(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_MODE", "ollama")

    def caido(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sin conexión", request=request)

    monkeypatch.setattr(engine, "_transporte_ollama", httpx.MockTransport(caido))
    r = _ejecutar(client, "term-sheet-analyst", cargar_ejemplos()["term-sheet-analyst"].contenido)
    assert r.status_code == 200
    datos = r.json()
    assert datos["modo"] == "mock" and datos["modo_configurado"] == "ollama"
    assert datos["fallback"] is True
    assert "ConnectError" in datos["aviso"]
    assert datos["respuesta_markdown"].startswith("## Ficha del Term Sheet")


def test_a10_modo_ollama_con_transporte_simulado(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_MODE", "ollama")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama-test:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2:3b")
    recibido: dict = {}

    def ollama(request: httpx.Request) -> httpx.Response:
        recibido["url"] = str(request.url)
        recibido["cuerpo"] = json.loads(request.content)
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "## Ficha Ejecutiva para Comité de Crédito\nOK"}})

    monkeypatch.setattr(engine, "_transporte_ollama", httpx.MockTransport(ollama))
    r = _ejecutar(client, "credit-committee-summarizer", "Memoria: préstamo de 10 M€. Contacto: gestor@banco.example")
    assert r.status_code == 200
    datos = r.json()
    assert datos["modo"] == "ollama" and datos["modelo"] == "llama3.2:3b" and datos["fallback"] is False
    assert recibido["url"] == "http://ollama-test:11434/api/chat"
    mensajes = recibido["cuerpo"]["messages"]
    assert mensajes[0]["role"] == "system"
    assert mensajes[0]["content"] == cargar_asistentes()["credit-committee-summarizer"].system_prompt
    # La PII se redacta antes de salir hacia el modelo.
    assert "gestor@banco.example" not in mensajes[1]["content"] and "[REDACTADO]" in mensajes[1]["content"]
    # El aviso estándar se añade si el modelo lo omite (G3).
    assert datos["respuesta_markdown"].rstrip().endswith(AVISO_ESTANDAR)


def test_a11_consola_web(client: TestClient):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    for texto in ("Ver / Copiar System Prompt", "Cargar Ejemplo Real CIB", "/api/v1/ejecutar", "Historial (", "Limpiar historial", "localStorage",
                  "Buscar en el historial...", "No hay consultas que coincidan con el filtro"):
        assert texto in r.text


def test_a15_logomarca_y_favicon(client: TestClient):
    ico = client.get("/favicon.ico")
    assert ico.status_code == 200 and ico.headers["content-type"] == "image/x-icon"
    assert ico.content[:4] == bytes([0, 0, 1, 0])
    logo = client.get("/static/logo.svg")
    assert logo.status_code == 200 and "image/svg+xml" in logo.headers["content-type"]
    assert client.get("/static/apple-touch-icon.png").status_code == 200
    assert "/static/favicon.svg" in client.get("/docs").text
    assert client.get("/openapi.json").json()["info"]["x-logo"]["url"] == "/static/logo.svg"
    consola = client.get("/").text
    assert 'rel="icon"' in consola and "/static/logo.svg" in consola


def test_a12_entrada_redactada_para_historial(client: TestClient):
    texto = "  Memoria de crédito de 10 M€. Contacto: ana@empresa.example · IBAN ES91 2100 0418 4502 0005 1332  "
    datos = _ejecutar(client, "credit-committee-summarizer", texto).json()
    entrada = datos["entrada_redactada"]
    assert entrada.startswith("Memoria de crédito de 10 M€.") and entrada == entrada.strip()
    assert "ana@empresa.example" not in entrada and "ES91" not in entrada
    assert entrada.count("[REDACTADO]") == 2
    assert datos["pii_redactada"] == {"email": 1, "iban": 1}


def test_a13_copiloto_retirado_404(client: TestClient):
    r = _ejecutar(client, "spec-first-tech-copilot", "def f(): pass")
    assert r.status_code == 404


def test_a14_ollama_recibe_calculos_verificados(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_MODE", "ollama")
    recibido: dict = {}

    def ollama(request: httpx.Request) -> httpx.Response:
        recibido["cuerpo"] = json.loads(request.content)
        # El modelo se equivoca a propósito: el anexo debe dejar visibles las cifras correctas.
        contenido = "## Seguimiento de Covenants\nApalancamiento 3,10x: CUMPLE.\n\n> " + AVISO_ESTANDAR
        return httpx.Response(200, json={"message": {"role": "assistant", "content": contenido}})

    monkeypatch.setattr(engine, "_transporte_ollama", httpx.MockTransport(ollama))
    datos = _ejecutar(client, ID_COV, cargar_ejemplos()[ID_COV].contenido).json()
    assert datos["modo"] == "ollama"
    usuario = recibido["cuerpo"]["messages"][1]["content"]
    assert "CÁLCULOS VERIFICADOS POR EL SISTEMA" in usuario and "| 3,84x |" in usuario
    md = datos["respuesta_markdown"]
    assert "### Anexo · Cálculos verificados por el sistema" in md
    assert "🔴 INCUMPLIMIENTO" in md and "| 1,59x |" in md
    assert md.count("No constituye asesoramiento") == 1 and md.rstrip().endswith(AVISO_ESTANDAR)


# ---------------------------------------------------------------------------
# C · Cálculo determinista de covenants (SPEC §4.4)
# ---------------------------------------------------------------------------

ID_COV = "financial-covenant-analyst"


def _doc(magnitudes: str, covenants_txt: str) -> str:
    return f"Acreditado: Prueba, S.A.\n{magnitudes}\nCOVENANTS\n{covenants_txt}"


def test_c1_extraccion_magnitudes_y_covenants():
    texto = cargar_ejemplos()[ID_COV].contenido
    mags = covenants.extraer_magnitudes(texto)
    assert mags["ebitda"].valor == pytest.approx(78.5) and mags["ebitda"].anterior == pytest.approx(84.1)
    assert mags["dfn"].valor == pytest.approx(301.2)
    assert mags["ventas"].valor == pytest.approx(1248.6)
    assert mags["gastos_financieros"].valor == pytest.approx(21.8)
    covs = covenants.extraer_covenants(texto)
    assert [(c.numerador, c.denominador, c.op, c.limite) for c in covs] == [
        ("dfn", "ebitda", "max", 4.0),
        ("ebitda", "gastos_financieros", "min", 3.5),
        ("dfn", "fondos_propios", "max", 1.5),
        ("caja", None, "min", 25.0),
    ]
    # Importes en euros se convierten a M€.
    m = covenants.extraer_magnitudes("EBITDA: 78.500.000 €")
    assert m["ebitda"].valor == pytest.approx(78.5)


def test_c2_ratios_y_estados_del_ejemplo():
    _, evs = covenants.evaluar(cargar_ejemplos()[ID_COV].contenido)
    apal, cob, solv, liq = evs
    assert apal.valor == pytest.approx(301.2 / 78.5) and apal.headroom == pytest.approx((4 - 301.2 / 78.5) / 4)
    assert apal.estado == covenants.ALERTA and apal.anterior == pytest.approx(288.0 / 84.1)
    assert cob.valor == pytest.approx(78.5 / 21.8) and cob.estado == covenants.ALERTA
    assert solv.valor == pytest.approx(301.2 / 190.0) and solv.estado == covenants.INCUMPLIMIENTO
    assert liq.valor == pytest.approx(46.3) and liq.estado == covenants.CUMPLE


@pytest.mark.parametrize(
    "dfn, estado",
    [
        ("340,0", covenants.CUMPLE),  # 340/100 = 3,40x → headroom 15,0 % exacto
        ("340,1", covenants.ALERTA),  # headroom 14,975 %
        ("400,0", covenants.ALERTA),  # valor = límite: no incumple, headroom 0 %
    ],
    ids=["headroom-15-exacto", "justo-por-debajo", "igual-al-limite"],
)
def test_c3_umbral_headroom_15(dfn: str, estado: str):
    _, (ev,) = covenants.evaluar(_doc(f"EBITDA: 100,0 M€\nDeuda Financiera Neta: {dfn} M€", "DFN / EBITDA ≤ 4,00x"))
    assert ev.estado == estado


def test_c4_incumplimientos():
    texto = _doc(
        "EBITDA: 50,0 M€\nDeuda Financiera Neta: 210,0 M€\nGastos Financieros Netos: 20,0 M€\nCaja: 9,0 M€",
        "DFN / EBITDA ≤ 4,00x\nEBITDA / Gastos Financieros Netos ≥ 3,00x\nCaja mínima ≥ 10,0 M€",
    )
    _, evs = covenants.evaluar(texto)
    assert [ev.estado for ev in evs] == [covenants.INCUMPLIMIENTO] * 3
    assert evs[0].headroom == pytest.approx(-0.05) and evs[1].headroom == pytest.approx(-1 / 6)


def test_c5_casos_borde():
    _, (ev,) = covenants.evaluar(_doc("EBITDA: -5,0 M€\nDeuda Financiera Neta: 100,0 M€", "DFN / EBITDA ≤ 4,00x"))
    assert ev.estado == covenants.INCUMPLIMIENTO and "EBITDA ≤ 0" in ev.motivo
    _, (ev,) = covenants.evaluar(_doc("EBITDA: 50,0 M€\nGastos Financieros Netos: 0 M€", "EBITDA / Gastos Financieros Netos ≥ 3,00x"))
    assert ev.estado == covenants.CUMPLE
    _, (ev,) = covenants.evaluar(_doc("EBITDA: 50,0 M€", "DFN / EBITDA ≤ 4,00x"))
    assert ev.estado == covenants.NO_CALCULABLE and "Deuda Financiera Neta" in ev.motivo


def test_c6_holgura():
    _, (apal, cob) = covenants.evaluar(
        _doc("EBITDA: 40,0 M€\nDeuda Financiera Neta: 110,0 M€\nGastos Financieros Netos: 8,0 M€",
             "DFN / EBITDA ≤ 3,00x\nEBITDA / Gastos Financieros Netos ≥ 4,00x")
    )
    assert "caer 3,3 M€ (8,3 %) hasta 36,7 M€" in apal.holgura[0] and "subir 10,0 M€" in apal.holgura[0]
    assert "caer 8,0 M€ (20,0 %) hasta 32,0 M€" in cob.holgura[0]


def test_c7_mock_covenants_contenido(client: TestClient):
    datos = _ejecutar(client, ID_COV, cargar_ejemplos()[ID_COV].contenido).json()
    md = datos["respuesta_markdown"]
    assert "| Apalancamiento | 301,2 / 78,5 | ≤ 4,00x | 3,84x | 3,42x | 4,1 % | 🟠 ALERTA |" in md
    assert "🔴 INCUMPLIMIENTO" in md and "1 incumplimiento(s) · 2 alerta(s) · 1 cumple(n)" in md
    assert "la afirmación no se sostiene" in md
    assert datos["pii_redactada"] == {"email": 1, "telefono": 1}
    assert "vega-distribucion.example" not in md
