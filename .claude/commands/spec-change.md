---
description: Aplica un cambio (de prompt, API o UI) siguiendo la metodología Spec-First (SPEC → prompt/código → tests en Docker → README)
argument-hint: <descripción del cambio>
---

Aplica este cambio siguiendo la metodología Spec-First del proyecto: $ARGUMENTS

Sigue estos pasos en orden y no pases al siguiente sin terminar el anterior:

1. **Análisis.** Lee las secciones de `SPEC.md` afectadas y los archivos relacionados
   (`prompts/*.md`, `app/prompt_loader.py`, `app/engine.py`, `app/main.py`,
   `app/static/index.html`). Indica qué invariante de `CLAUDE.md` toca el cambio. Si el cambio
   **debilitaría un guardrail** (quitar G1–G6 o el aviso estándar, dejar de redactar un tipo de PII,
   enviar la entrada sin delimitar, devolver valores de PII, registrar la entrada en logs), detente
   y pregunta antes de seguir.

2. **SPEC.** Actualiza `SPEC.md`:
   - la sección correspondiente, con el comportamiento nuevo y sus casos borde y de error;
   - una fila nueva en el **historial de cambios** y la **versión de la spec**;
   - las filas de la tabla de trazabilidad de §6 para los tests que vas a escribir.

3. **Implementación.**
   - **Prompt:** respeta la estructura de SPEC §3 (cabecera, un único bloque ````text, secciones
     en orden, G1–G6, aviso estándar) y **sube su `version`**. Si cambia el «Formato de salida»,
     ajusta también el generador mock del asistente en `app/engine.py`.
   - **API:** Pydantic v2 (`model_config`, `extra="forbid"`); sube `__version__` en
     `app/__init__.py` y los ejemplos de respuesta en SPEC y README.
   - **UI:** sin reglas de negocio; Markdown siempre saneado con DOMPurify.

4. **Tests.** Escribe los tests de la trazabilidad (convenciones en `CLAUDE.md`). Incluye al menos
   un caso que falle sin el cambio. Sin red: Ollama se simula con `httpx.MockTransport`.

5. **Verificación en Docker.** Ejecuta:
   - `docker compose up -d --build`
   - `docker compose exec assistants-ui pytest -v`
   - `curl http://localhost:8002/health`

   Si algo falla, corrige el código, el prompt o el dato de prueba; nunca relajes un guardrail.

6. **Documentación.** Actualiza `README.md` si cambia el uso. Si cambia la interfaz de forma
   visible, regenera las capturas con `scripts/capturar_pantallas.py`.

Termina con un resumen: qué cambió en la SPEC (versión), qué prompts cambiaron de versión, qué
archivos tocaste, cuántos tests pasan y cualquier riesgo o decisión que deba revisar una persona.
