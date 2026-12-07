"""Carga y valida los prompts versionados (`prompts/*.md`) y los ejemplos (`data/ejemplos_cib.json`).

Formato de cada prompt (SPEC §3.1):

1. Cabecera de metadatos entre `---` con líneas `clave: valor` y listas `- elemento`.
2. Sección `## System Prompt` con un único bloque delimitado por cuatro acentos graves (````text).
3. El System Prompt contiene las secciones `###` obligatorias de SPEC §3.2.

Un prompt mal formado lanza `PromptInvalidoError`: la API no arranca con un catálogo roto.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DIR_BASE = Path(__file__).resolve().parent.parent
DIR_PROMPTS = DIR_BASE / "prompts"
RUTA_EJEMPLOS = DIR_BASE / "data" / "ejemplos_cib.json"

# Catálogo cerrado (SPEC §2): id → archivo. El orden es el de la consola.
CATALOGO: dict[str, str] = {
    "term-sheet-analyst": "01_term_sheet_analyst.md",
    "credit-committee-summarizer": "02_credit_committee_summarizer.md",
    "cib-rfp-responder": "03_cib_rfp_responder.md",
    "financial-covenant-analyst": "04_financial_covenant_analyst.md",
}

CLAVES_OBLIGATORIAS = ("id", "nombre", "version", "categoria", "descripcion", "conversation_starters")
SECCIONES_OBLIGATORIAS = (
    "Rol",
    "Contexto",
    "Instrucciones",
    "Guardrails",
    "Formato de salida",
    "Ejemplo (few-shot)",
)
AVISO_ESTANDAR = (
    "Borrador generado por IA para apoyo interno. No constituye asesoramiento financiero, legal "
    "ni una decisión de crédito. Requiere revisión por un profesional."
)

_RE_SYSTEM_PROMPT = re.compile(r"^## System Prompt\s*\n+````text\n(.*?)\n````\s*$", re.DOTALL | re.MULTILINE)
_RE_SECCION = re.compile(r"^### (.+?)\s*$", re.MULTILINE)


class PromptInvalidoError(ValueError):
    """El archivo de prompt no cumple el formato de SPEC §3."""


@dataclass(frozen=True)
class Asistente:
    id: str
    nombre: str
    version: str
    categoria: str
    descripcion: str
    icono: str
    conversation_starters: tuple[str, ...]
    capacidades_gpt: str
    system_prompt: str
    secciones: tuple[str, ...]
    archivo: str

    def a_dict(self) -> dict:
        return {
            "id": self.id,
            "nombre": self.nombre,
            "version": self.version,
            "categoria": self.categoria,
            "descripcion": self.descripcion,
            "icono": self.icono,
            "conversation_starters": list(self.conversation_starters),
            "capacidades_gpt": self.capacidades_gpt,
            "archivo": f"prompts/{self.archivo}",
            "secciones": list(self.secciones),
            "system_prompt": self.system_prompt,
        }


@dataclass(frozen=True)
class Ejemplo:
    assistant_id: str
    titulo: str
    descripcion: str
    contenido: str = field(repr=False)

    def a_dict(self) -> dict:
        return {
            "assistant_id": self.assistant_id,
            "titulo": self.titulo,
            "descripcion": self.descripcion,
            "contenido": self.contenido,
        }


def _leer(ruta: Path) -> str:
    # Normaliza finales de línea: los archivos pueden editarse en Windows (CRLF).
    return ruta.read_text(encoding="utf-8").replace("\r\n", "\n")


def parsear_cabecera(texto: str, origen: str = "<texto>") -> dict[str, str | list[str]]:
    """Parsea la cabecera `---` (subconjunto mínimo de YAML: escalares y listas de cadenas)."""
    if not texto.startswith("---\n"):
        raise PromptInvalidoError(f"{origen}: falta la cabecera de metadatos '---'")
    fin = texto.find("\n---\n", 4)
    if fin == -1:
        raise PromptInvalidoError(f"{origen}: la cabecera de metadatos no está cerrada con '---'")

    datos: dict[str, str | list[str]] = {}
    clave_lista: str | None = None
    for numero, linea in enumerate(texto[4:fin].split("\n"), start=2):
        if not linea.strip():
            continue
        if linea.startswith("- "):
            if clave_lista is None:
                raise PromptInvalidoError(f"{origen}:{numero}: elemento de lista sin clave")
            lista = datos[clave_lista]
            assert isinstance(lista, list)
            lista.append(linea[2:].strip())
            continue
        clave, separador, valor = linea.partition(":")
        if not separador or not clave.strip():
            raise PromptInvalidoError(f"{origen}:{numero}: línea de cabecera no válida: {linea!r}")
        clave, valor = clave.strip(), valor.strip()
        if valor:
            datos[clave] = valor
            clave_lista = None
        else:
            datos[clave] = []
            clave_lista = clave
    return datos


def extraer_system_prompt(texto: str, origen: str = "<texto>") -> str:
    bloques = _RE_SYSTEM_PROMPT.findall(texto)
    if len(bloques) != 1:
        raise PromptInvalidoError(
            f"{origen}: debe haber exactamente un bloque ````text bajo '## System Prompt' (hay {len(bloques)})"
        )
    return bloques[0].strip()


def secciones_de(system_prompt: str) -> tuple[str, ...]:
    return tuple(m.group(1) for m in _RE_SECCION.finditer(system_prompt))


def cargar_asistente(ruta: Path, id_esperado: str | None = None) -> Asistente:
    texto = _leer(ruta)
    origen = ruta.name
    cabecera = parsear_cabecera(texto, origen)

    faltan = [c for c in CLAVES_OBLIGATORIAS if not cabecera.get(c)]
    if faltan:
        raise PromptInvalidoError(f"{origen}: faltan claves obligatorias en la cabecera: {', '.join(faltan)}")
    if id_esperado is not None and cabecera["id"] != id_esperado:
        raise PromptInvalidoError(f"{origen}: id {cabecera['id']!r} no coincide con el catálogo ({id_esperado!r})")
    starters = cabecera["conversation_starters"]
    if not isinstance(starters, list):
        raise PromptInvalidoError(f"{origen}: 'conversation_starters' debe ser una lista")

    system_prompt = extraer_system_prompt(texto, origen)
    secciones = secciones_de(system_prompt)
    ausentes = [s for s in SECCIONES_OBLIGATORIAS if s not in secciones]
    if ausentes:
        raise PromptInvalidoError(f"{origen}: faltan secciones obligatorias en el System Prompt: {', '.join(ausentes)}")

    return Asistente(
        id=str(cabecera["id"]),
        nombre=str(cabecera["nombre"]),
        version=str(cabecera["version"]),
        categoria=str(cabecera["categoria"]),
        descripcion=str(cabecera["descripcion"]),
        icono=str(cabecera.get("icono") or "🤖"),
        conversation_starters=tuple(starters),
        capacidades_gpt=str(cabecera.get("capacidades_gpt") or ""),
        system_prompt=system_prompt,
        secciones=secciones,
        archivo=ruta.name,
    )


@lru_cache(maxsize=1)
def cargar_asistentes(dir_prompts: Path = DIR_PROMPTS) -> dict[str, Asistente]:
    """Devuelve el catálogo completo en orden. Falla si falta o está mal formado algún prompt."""
    asistentes: dict[str, Asistente] = {}
    for id_asistente, archivo in CATALOGO.items():
        ruta = dir_prompts / archivo
        if not ruta.is_file():
            raise PromptInvalidoError(f"No existe el prompt del asistente {id_asistente!r}: {ruta}")
        asistentes[id_asistente] = cargar_asistente(ruta, id_esperado=id_asistente)
    return asistentes


@lru_cache(maxsize=1)
def cargar_ejemplos(ruta: Path = RUTA_EJEMPLOS) -> dict[str, Ejemplo]:
    """Ejemplos por `assistant_id`. `contenido` se guarda en el JSON como lista de líneas."""
    datos = json.loads(_leer(ruta))
    ejemplos: dict[str, Ejemplo] = {}
    for item in datos["ejemplos"]:
        contenido = item["contenido"]
        if isinstance(contenido, list):
            contenido = "\n".join(contenido)
        ejemplo = Ejemplo(
            assistant_id=item["assistant_id"],
            titulo=item["titulo"],
            descripcion=item.get("descripcion", ""),
            contenido=contenido,
        )
        if ejemplo.assistant_id not in CATALOGO:
            raise PromptInvalidoError(f"Ejemplo para un asistente desconocido: {ejemplo.assistant_id!r}")
        ejemplos[ejemplo.assistant_id] = ejemplo
    return ejemplos
