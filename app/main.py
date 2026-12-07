"""API FastAPI y consola web de los asistentes CIB (SPEC §4 y §5). Puerto 8002."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app import __version__, engine
from app.prompt_loader import cargar_asistentes, cargar_ejemplos

DIR_STATIC = Path(__file__).resolve().parent / "static"
MAX_CARACTERES = 20_000


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Falla rápido: un prompt mal formado impide arrancar (SPEC §4).
    cargar_asistentes()
    cargar_ejemplos()
    yield


app = FastAPI(
    title="CIB AI Assistants",
    version=__version__,
    description=(
        "Asistentes de IA especializados para Corporate & Investment Banking: prompts versionados, "
        "guardrails bancarios y ejecución local con Ollama o en modo mock determinista. "
        "Proyecto personal con documentos ficticios."
    ),
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)
app.mount("/static", StaticFiles(directory=DIR_STATIC), name="static")

URL_LOGO = "/static/logo.svg"
URL_FAVICON = "/static/favicon.svg"


# ---------------------------------------------------------------------------
# Modelos (Pydantic v2)
# ---------------------------------------------------------------------------

TextoEntrada = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CARACTERES)]


class PeticionEjecutar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assistant_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    user_input: TextoEntrada


class RespuestaEjecutar(BaseModel):
    assistant_id: str
    nombre: str
    modo: str = Field(description="Motor que generó esta respuesta: ollama | mock")
    modo_configurado: str = Field(description="Valor de APP_MODE")
    modelo: str
    fallback: bool = Field(description="True si se configuró ollama pero no respondió y se usó mock")
    aviso: str | None = None
    pii_redactada: dict[str, int] = Field(description="Recuento de PII redactada por tipo (nunca los valores)")
    entrada_redactada: str = Field(description="Entrada con la PII sustituida por [REDACTADO]; la consola la guarda en su historial")
    respuesta_markdown: str
    duracion_ms: int


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/", include_in_schema=False)
def consola() -> FileResponse:
    return FileResponse(DIR_STATIC / "index.html", media_type="text/html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(DIR_STATIC / "favicon.ico", media_type="image/x-icon")


@app.get("/docs", include_in_schema=False)
def documentacion_swagger() -> HTMLResponse:
    return get_swagger_ui_html(openapi_url=app.openapi_url, title=f"{app.title} · API", swagger_favicon_url=URL_FAVICON)


@app.get("/redoc", include_in_schema=False)
def documentacion_redoc() -> HTMLResponse:
    return get_redoc_html(openapi_url=app.openapi_url, title=f"{app.title} · ReDoc", redoc_favicon_url=URL_FAVICON)


def _openapi_con_logo() -> dict:
    if app.openapi_schema is None:
        from fastapi.openapi.utils import get_openapi

        esquema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
        esquema["info"]["x-logo"] = {"url": URL_LOGO, "altText": "CIB AI Assistants"}
        app.openapi_schema = esquema
    return app.openapi_schema


app.openapi = _openapi_con_logo


@app.get("/health")
def health() -> dict:
    modo = engine.modo_configurado()
    return {
        "status": "ok",
        "servicio": "cib-ai-assistants",
        "version": __version__,
        "modo": modo,
        "modelo": engine.ollama_modelo() if modo == "ollama" else engine.MODELO_MOCK,
        "asistentes": len(cargar_asistentes()),
    }


@app.get("/api/v1/asistentes")
def listar_asistentes() -> dict:
    asistentes = [a.a_dict() for a in cargar_asistentes().values()]
    return {"total": len(asistentes), "asistentes": asistentes}


@app.get("/api/v1/ejemplos")
def listar_ejemplos() -> dict:
    ejemplos = [e.a_dict() for e in cargar_ejemplos().values()]
    return {"total": len(ejemplos), "ejemplos": ejemplos}


@app.post("/api/v1/ejecutar", response_model=RespuestaEjecutar)
def ejecutar(peticion: PeticionEjecutar) -> RespuestaEjecutar:
    asistente = cargar_asistentes().get(peticion.assistant_id)
    if asistente is None:
        raise HTTPException(status_code=404, detail=f"Asistente no encontrado: {peticion.assistant_id!r}")
    # Endpoint síncrono: FastAPI lo ejecuta en un hilo, la llamada a Ollama no bloquea el bucle.
    resultado = engine.ejecutar(asistente, peticion.user_input)
    return RespuestaEjecutar(
        assistant_id=asistente.id,
        nombre=asistente.nombre,
        modo=resultado.modo,
        modo_configurado=resultado.modo_configurado,
        modelo=resultado.modelo,
        fallback=resultado.fallback,
        aviso=resultado.aviso,
        pii_redactada=resultado.pii_redactada,
        entrada_redactada=resultado.entrada_redactada,
        respuesta_markdown=resultado.respuesta_markdown,
        duracion_ms=resultado.duracion_ms,
    )
