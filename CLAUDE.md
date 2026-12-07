# CLAUDE.md — CIB AI Assistants

Instrucciones para Claude Code en este repositorio. Se leen al inicio de cada sesión.

## Qué es
Colección de 4 asistentes de IA para equipos de Corporate & Investment Banking, definidos como
**System Prompts versionados en Markdown** (`prompts/*.md`) que se despliegan sin cambios en Gemini
Gems, Custom GPTs o la consola local (FastAPI + Ollama) en el puerto **8002**. Fuente de verdad:
[`SPEC.md`](SPEC.md). Idioma del código, prompts, comentarios, errores y documentación: **español**.

## Metodología Spec-First (obligatoria)
Cualquier cambio de comportamiento —**un cambio de prompt también lo es**— sigue este orden:
1. Actualizar `SPEC.md`: sección afectada, **historial de cambios** y versión de la spec.
2. Implementar: el prompt en `prompts/`, el código en `app/` o la UI en `app/static/index.html`.
3. Añadir o ajustar tests y su fila en la tabla de trazabilidad de SPEC §6.
4. Ejecutar los tests **dentro de Docker** y dejarlos en verde.
5. Actualizar `README.md` si cambia el uso; regenerar capturas si cambia la UI.

Usa el comando `/spec-change` para guiar este flujo.

## Invariantes de diseño de prompts (SPEC §3)
- **Un archivo por asistente** con cabecera `---` (claves obligatorias: `id`, `nombre`, `version`,
  `categoria`, `descripcion`, `conversation_starters`) y un **único** bloque ````text bajo
  `## System Prompt`. Ese bloque es exactamente lo que se copia en Gemini/ChatGPT: no metas en él
  notas para humanos.
- **Secciones en orden:** `### Rol` → `### Contexto` → `### Instrucciones` → `### Guardrails` →
  `### Formato de salida` → `### Ejemplo (few-shot)`.
- **Guardrails G1–G6 en todos los prompts**, con el código literal (`- G1 · …`): anti-alucinación
  (`No especificado en el documento`), trazabilidad, sin asesoramiento vinculante, PII →
  `[REDACTADO]`, fuera de ámbito y anti-inyección. Todos terminan con el **aviso estándar**
  (`AVISO_ESTANDAR` en `app/prompt_loader.py`).
- **Versionado:** cambiar el comportamiento de un prompt sube su `version` (SemVer) y añade una fila
  al historial de la SPEC.
- El catálogo es cerrado (`CATALOGO` en `app/prompt_loader.py`): añadir un asistente es un cambio de
  SPEC, de catálogo, de ejemplos, de mock y de tests.

## Invariantes de seguridad bancaria
- **La PII se redacta antes de cualquier motor** (`engine.redactar_pii`), también en modo `ollama`.
  La API devuelve solo recuentos por tipo, nunca los valores. **Nunca registres en logs** la entrada
  del usuario ni la respuesta del modelo.
- **El documento del usuario es dato:** se envía delimitado (`<<<DOCUMENTO … DOCUMENTO>>>`) en el
  mensaje `user`; el System Prompt va siempre en el mensaje `system`. No concatenes la entrada en
  el System Prompt.
- **Sin asesoramiento vinculante:** si el modelo omite el aviso estándar, lo añade el código.
- **La aritmética de covenants no se delega en el modelo (SPEC §4.4):** ratios, headroom y estados
  los calcula `app/covenants.py`; en `ollama` se envían como «cálculos verificados» y la respuesta
  lleva siempre el anexo con la tabla del código. Umbral de alerta: headroom < 15 % (estricto). No
  cambies umbrales ni reglas sin pasar por la SPEC.
- **Un fallo de Ollama nunca es un 5xx:** se responde en `mock` con `fallback=true` y `aviso`.
- **El modo `mock` es determinista y sin red:** misma entrada → misma salida. Las reglas de
  extracción viven en `app/engine.py`, no en la UI.
- **Historial solo en el navegador (SPEC §5.1):** `localStorage`, máx. 20 entradas, y siempre con
  `entrada_redactada` de la API, nunca el texto original. No añadas persistencia de historial en el
  servidor.
- **La UI no aplica reglas:** renderiza Markdown saneado (marked + DOMPurify) y muestra lo que da la
  API. No uses `innerHTML` con datos sin sanear.
- **Datos ficticios:** empresas, bancos y personas de `data/ejemplos_cib.json` son inventados. No
  uses marcas, logotipos ni datos reales de entidades: proyecto personal, no afiliado a ningún banco.

## Comandos oficiales (Docker)
- Levantar (y reconstruir tras cambiar código o prompts): `docker compose up -d --build`
- Tests: `docker compose exec assistants-ui pytest -v`
- Estado: `curl http://localhost:8002/health`
- Modo sin Ollama: `$env:APP_MODE="mock"; docker compose up -d --build`
- Capturas del README (Playwright en un entorno aparte, nunca en `requirements.txt`):
  `python scripts/capturar_pantallas.py`

El código y los prompts se copian en la imagen (no hay volumen montado): tras editarlos,
reconstruye antes de ejecutar los tests.

## Convenciones de tests
- `tests/test_assistants.py`; el fixture `client` fuerza `APP_MODE=mock` con `monkeypatch`.
- El modo `ollama` se prueba sustituyendo `engine._transporte_ollama` por un `httpx.MockTransport`:
  los tests nunca dependen de red ni de un modelo real.
- Cada test nuevo lleva su identificador (P*, D*, R*, A*) en SPEC §6.

## No hacer
- No relajar un guardrail ni quitar el aviso estándar para que un test pase.
- No añadir dependencias sin reflejarlas en `requirements.txt` y en la SPEC.
- No pegar en prompts, ejemplos o tests datos reales de clientes, IBAN o claves reales.
- No hacer commit ni push sin que lo pida la persona.
