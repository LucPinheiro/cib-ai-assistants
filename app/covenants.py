"""Cálculo determinista de ratios y covenants financieros (SPEC §4.4).

Un modelo de 3B no es fiable haciendo aritmética y un ratio mal calculado en seguimiento de riesgos
es un error grave: los números los calcula este módulo y el modelo solo los interpreta.

- ``extraer_magnitudes``: ventas, EBITDA, DFN, gastos financieros, caja y fondos propios (M€),
  con el periodo anterior si aparece entre paréntesis.
- ``extraer_covenants``: covenants de ratio (``A / B ≤ 4,00x``) y de importe (``Caja mínima ≥ 25 M€``).
- ``evaluar``: valor, headroom, estado y holgura de cada covenant.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

UMBRAL_ALERTA = 0.15  # headroom < 15 % → ALERTA (estricto)

INCUMPLIMIENTO = "INCUMPLIMIENTO"
ALERTA = "ALERTA"
CUMPLE = "CUMPLE"
NO_CALCULABLE = "NO CALCULABLE"
ICONOS = {INCUMPLIMIENTO: "🔴", ALERTA: "🟠", CUMPLE: "🟢", NO_CALCULABLE: "⚪"}

# Orden relevante: la primera etiqueta que coincide gana.
ETIQUETAS: dict[str, tuple[str, ...]] = {
    "gastos_financieros": ("gastos financieros netos", "gastos financieros", "intereses"),
    "dfn": ("deuda financiera neta", "dfn", "deuda neta"),
    "ebitda": ("ebitda",),
    "ventas": ("ventas", "cifra de negocio", "ingresos"),
    "caja": ("caja", "tesoreria"),
    "fondos_propios": ("fondos propios", "patrimonio neto"),
}
NOMBRES = {
    "ventas": "Ventas",
    "ebitda": "EBITDA",
    "dfn": "Deuda Financiera Neta",
    "gastos_financieros": "Gastos Financieros Netos",
    "caja": "Caja",
    "fondos_propios": "Fondos Propios",
}
ABREVIATURAS = {"dfn": "DFN", "ebitda": "EBITDA", "gastos_financieros": "GF", "fondos_propios": "FP", "caja": "Caja", "ventas": "Ventas"}

_NUM = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?"
_UNIDAD = r"M€|MM€|millones(?: de euros)?|€|EUR|euros"
_OP = r"≤|≥|<=|>="
_RE_IMPORTE = re.compile(rf"([-−–]?)\s*({_NUM})\s*({_UNIDAD})", re.IGNORECASE)
_RE_ANTERIOR = re.compile(rf"\([^()]*?(?:anterior|\d{{1,2}}/\d{{1,2}}/\d{{2,4}})[^():]*:?\s*([-−–]?)\s*({_NUM})\s*({_UNIDAD})", re.IGNORECASE)
_RE_RATIO = re.compile(rf"(?P<num>[^/:\n]+?)\s*/\s*(?P<den>[^/\n]+?)\s*(?P<op>{_OP})\s*(?P<lim>\d+(?:,\d+)?)\s*x\b", re.IGNORECASE)
_RE_COV_IMPORTE = re.compile(rf"(?P<mag>[^:\n≤≥<>]+?)\s*(?P<op>{_OP})\s*(?P<lim>{_NUM})\s*(?P<uni>{_UNIDAD})", re.IGNORECASE)


def _norm(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")


def _clave_de(texto: str) -> str | None:
    base = _norm(texto)
    for clave, etiquetas in ETIQUETAS.items():
        if any(re.search(rf"\b{re.escape(e)}\b", base) for e in etiquetas):
            return clave
    return None


def a_millones(numero: str, unidad: str) -> float:
    """'1.248,6' M€ → 1248.6 ; '78.500.000' € → 78.5."""
    valor = float(numero.replace(".", "").replace(",", "."))
    if not re.match(r"m|millones", unidad, re.IGNORECASE):
        valor /= 1_000_000
    return valor


def _con_signo(m: re.Match[str]) -> float:
    """Importe en M€ respetando el signo (un EBITDA negativo no puede leerse como positivo)."""
    valor = a_millones(m.group(2), m.group(3))
    return -valor if m.group(1) else valor


@dataclass
class Magnitud:
    clave: str
    valor: float
    anterior: float | None
    linea: str


@dataclass
class Covenant:
    nombre: str
    tipo: str  # "ratio" | "importe"
    op: str  # "max" | "min"
    limite: float
    numerador: str
    denominador: str | None = None
    linea: str = ""

    @property
    def formula(self) -> str:
        if self.tipo == "ratio":
            return f"{NOMBRES[self.numerador]} / {NOMBRES[self.denominador or '']}"
        return NOMBRES[self.numerador]

    @property
    def limite_txt(self) -> str:
        signo = "≤" if self.op == "max" else "≥"
        return f"{signo} {fmt_x(self.limite)}" if self.tipo == "ratio" else f"{signo} {fmt_m(self.limite)}"


@dataclass
class Evaluacion:
    covenant: Covenant
    estado: str
    valor: float | None = None
    anterior: float | None = None
    headroom: float | None = None
    motivo: str = ""
    holgura: list[str] = field(default_factory=list)

    @property
    def valor_txt(self) -> str:
        return _fmt_valor(self.covenant, self.valor)

    @property
    def anterior_txt(self) -> str:
        return _fmt_valor(self.covenant, self.anterior) if self.anterior is not None else "—"


def _fmt_num(valor: float, decimales: int) -> str:
    texto = f"{valor:,.{decimales}f}"
    return texto.replace(",", "§").replace(".", ",").replace("§", ".")


def fmt_x(valor: float) -> str:
    return f"{_fmt_num(valor, 2)}x"


def fmt_m(valor: float) -> str:
    return f"{_fmt_num(valor, 1)} M€"


def fmt_pct(valor: float) -> str:
    return f"{_fmt_num(valor * 100, 1)} %".replace("-", "−")


def _fmt_valor(cov: Covenant, valor: float | None) -> str:
    if valor is None:
        return "—"
    return fmt_x(valor) if cov.tipo == "ratio" else fmt_m(valor)


# ---------------------------------------------------------------------------
# Extracción
# ---------------------------------------------------------------------------


def _limpiar_prefijo(texto: str) -> str:
    texto = re.sub(r"^\s*(?:[-•*]|\d+[.)])\s*", "", texto)
    return texto.split(":")[-1].strip()


def extraer_covenants(texto: str) -> list[Covenant]:
    covenants: list[Covenant] = []
    for linea in texto.split("\n"):
        if not re.search(_OP, linea):
            continue
        m = _RE_RATIO.search(linea)
        if m:
            num, den = _clave_de(m.group("num")), _clave_de(m.group("den"))
            if num and den:
                etiqueta = linea.split(":")[0].strip() if ":" in linea[: m.start()] else ""
                covenants.append(
                    Covenant(
                        nombre=re.sub(r"^\s*(?:[-•*]|\d+[.)])\s*", "", etiqueta) or f"{ABREVIATURAS[num]} / {ABREVIATURAS[den]}",
                        tipo="ratio",
                        op="max" if m.group("op") in ("≤", "<=") else "min",
                        limite=float(m.group("lim").replace(",", ".")),
                        numerador=num,
                        denominador=den,
                        linea=linea.strip(),
                    )
                )
            continue
        m = _RE_COV_IMPORTE.search(linea)
        if m:
            clave = _clave_de(_limpiar_prefijo(m.group("mag")))
            if clave:
                etiqueta = linea.split(":")[0].strip() if ":" in linea[: m.start()] else NOMBRES[clave]
                covenants.append(
                    Covenant(
                        nombre=etiqueta,
                        tipo="importe",
                        op="max" if m.group("op") in ("≤", "<=") else "min",
                        limite=a_millones(m.group("lim"), m.group("uni")),
                        numerador=clave,
                        linea=linea.strip(),
                    )
                )
    return covenants


def extraer_magnitudes(texto: str) -> dict[str, Magnitud]:
    """Primera línea `Etiqueta: importe` de cada magnitud (las líneas de covenants se ignoran)."""
    magnitudes: dict[str, Magnitud] = {}
    for linea in texto.split("\n"):
        if re.search(_OP, linea) or ":" not in linea:
            continue
        etiqueta, _, resto = linea.partition(":")
        etiqueta = re.sub(r"^\s*(?:[-•*]|\d+[.)])\s*", "", etiqueta)
        if len(etiqueta) > 45 or "/" in etiqueta:
            continue
        clave = _clave_de(etiqueta)
        if not clave or clave in magnitudes:
            continue
        actual = _RE_IMPORTE.search(resto)
        if not actual:
            continue
        anterior = _RE_ANTERIOR.search(resto)
        magnitudes[clave] = Magnitud(
            clave=clave,
            valor=_con_signo(actual),
            anterior=_con_signo(anterior) if anterior else None,
            linea=linea.strip(),
        )
    return magnitudes


# ---------------------------------------------------------------------------
# Evaluación
# ---------------------------------------------------------------------------


def estado_por_headroom(headroom: float) -> str:
    if headroom < 0:
        return INCUMPLIMIENTO
    return ALERTA if headroom < UMBRAL_ALERTA else CUMPLE


def _headroom(op: str, valor: float, limite: float) -> float:
    return (limite - valor) / limite if op == "max" else (valor - limite) / limite


def _ratio(cov: Covenant, mags: dict[str, Magnitud], anterior: bool = False) -> float | None:
    num, den = mags[cov.numerador], mags[cov.denominador or ""]
    a = num.anterior if anterior else num.valor
    b = den.anterior if anterior else den.valor
    if a is None or b is None or b == 0:
        return None
    return a / b


def evaluar_covenant(cov: Covenant, mags: dict[str, Magnitud]) -> Evaluacion:
    faltan = [c for c in (cov.numerador, cov.denominador) if c and c not in mags]
    if faltan:
        return Evaluacion(cov, NO_CALCULABLE, motivo="falta " + ", ".join(NOMBRES[c] for c in faltan))

    if cov.tipo == "importe":
        valor = mags[cov.numerador].valor
        ev = Evaluacion(cov, CUMPLE, valor=valor, anterior=mags[cov.numerador].anterior)
        ev.headroom = _headroom(cov.op, valor, cov.limite)
        ev.estado = estado_por_headroom(ev.headroom) if not _incumple(cov.op, valor, cov.limite) else INCUMPLIMIENTO
        margen = valor - cov.limite if cov.op == "min" else cov.limite - valor
        if margen >= 0:
            ev.holgura.append(f"{cov.nombre}: margen de {fmt_m(margen)} sobre el límite de {fmt_m(cov.limite)}.")
        return ev

    den = mags[cov.denominador or ""].valor
    num = mags[cov.numerador].valor
    # Apalancamiento con EBITDA ≤ 0: sin sentido económico → incumplimiento (SPEC §4.4).
    if cov.denominador == "ebitda" and cov.op == "max" and den <= 0:
        return Evaluacion(cov, INCUMPLIMIENTO, motivo="no calculable: EBITDA ≤ 0")
    # Cobertura con gastos financieros 0: cobertura ilimitada.
    if den == 0:
        return Evaluacion(cov, CUMPLE, motivo="denominador 0: cobertura ilimitada")

    valor = num / den
    ev = Evaluacion(cov, CUMPLE, valor=valor, anterior=_ratio(cov, mags, anterior=True))
    ev.headroom = _headroom(cov.op, valor, cov.limite)
    ev.estado = INCUMPLIMIENTO if _incumple(cov.op, valor, cov.limite) else estado_por_headroom(ev.headroom)
    ev.holgura = _holgura(cov, num, den)
    return ev


def _incumple(op: str, valor: float, limite: float) -> bool:
    return valor > limite if op == "max" else valor < limite


def _holgura(cov: Covenant, num: float, den: float) -> list[str]:
    L = cov.limite
    if cov.op == "max" and cov.denominador == "ebitda":
        ebitda_min = num / L
        caida = den - ebitda_min
        deuda_extra = L * den - num
        if caida < 0:
            return [f"{cov.nombre}: el EBITDA tendría que subir {fmt_m(-caida)} (hasta {fmt_m(ebitda_min)}) o la deuda bajar {fmt_m(-deuda_extra)} para volver a cumplir {fmt_x(L)}."]
        return [f"{cov.nombre}: el EBITDA puede caer {fmt_m(caida)} ({fmt_pct(caida / den)}) hasta {fmt_m(ebitda_min)}, o la deuda subir {fmt_m(deuda_extra)}, antes de superar {fmt_x(L)}."]
    if cov.op == "min" and cov.numerador == "ebitda":
        ebitda_min = L * den
        caida = num - ebitda_min
        if caida < 0:
            return [f"{cov.nombre}: el EBITDA tendría que subir {fmt_m(-caida)} (hasta {fmt_m(ebitda_min)}) para volver a cumplir {fmt_x(L)}."]
        return [f"{cov.nombre}: el EBITDA puede caer {fmt_m(caida)} ({fmt_pct(caida / num)}) hasta {fmt_m(ebitda_min)} antes de bajar de {fmt_x(L)}."]
    if cov.op == "max":
        margen = L * den - num
        nombre_num, nombre_den = NOMBRES[cov.numerador], NOMBRES[cov.denominador or ""]
        if margen < 0:
            subida_den = num / L - den
            return [
                f"{cov.nombre}: para volver a cumplir {fmt_x(L)}, {nombre_num} tendría que reducirse "
                f"{fmt_m(-margen)} o {nombre_den} aumentar {fmt_m(subida_den)}."
            ]
        return [f"{cov.nombre}: {nombre_num} puede subir {fmt_m(margen)} antes de superar {fmt_x(L)}."]
    return []


def evaluar(texto: str) -> tuple[dict[str, Magnitud], list[Evaluacion]]:
    mags = extraer_magnitudes(texto)
    return mags, [evaluar_covenant(c, mags) for c in extraer_covenants(texto)]


# ---------------------------------------------------------------------------
# Presentación (tabla compartida por mock, prompt de ollama y anexo)
# ---------------------------------------------------------------------------


def tabla_covenants(evaluaciones: list[Evaluacion], mags: dict[str, Magnitud]) -> str:
    filas = [
        "| Covenant | Fórmula | Límite | Valor | Anterior | Headroom | Estado |",
        "|---|---|---|---|---|---|---|",
    ]
    for ev in evaluaciones:
        cov = ev.covenant
        if cov.tipo == "ratio" and cov.numerador in mags and (cov.denominador or "") in mags:
            formula = f"{_fmt_num(mags[cov.numerador].valor, 1)} / {_fmt_num(mags[cov.denominador or ''].valor, 1)}"
        else:
            formula = cov.formula
        headroom = fmt_pct(ev.headroom) if ev.headroom is not None else "—"
        estado = f"{ICONOS[ev.estado]} {ev.estado}" + (f" ({ev.motivo})" if ev.motivo else "")
        filas.append(f"| {cov.nombre} | {formula} | {cov.limite_txt} | {ev.valor_txt} | {ev.anterior_txt} | {headroom} | {estado} |")
    return "\n".join(filas)


def resumen_global(evaluaciones: list[Evaluacion]) -> str:
    n = {e: sum(1 for ev in evaluaciones if ev.estado == e) for e in (INCUMPLIMIENTO, ALERTA, CUMPLE, NO_CALCULABLE)}
    partes = [f"{n[INCUMPLIMIENTO]} incumplimiento(s)", f"{n[ALERTA]} alerta(s)", f"{n[CUMPLE]} cumple(n)"]
    if n[NO_CALCULABLE]:
        partes.append(f"{n[NO_CALCULABLE]} no calculable(s)")
    return " · ".join(partes)


def bloque_verificado(texto: str) -> str | None:
    """Bloque para el mensaje `user` en modo ollama. None si no hay covenants reconocibles."""
    mags, evaluaciones = evaluar(texto)
    if not evaluaciones:
        return None
    lineas = [
        "CÁLCULOS VERIFICADOS POR EL SISTEMA (calculados por código; úsalos tal cual, no los recalcules):",
        f"Resultado global: {resumen_global(evaluaciones)}",
        tabla_covenants(evaluaciones, mags),
    ]
    holguras = [h for ev in evaluaciones for h in ev.holgura]
    if holguras:
        lineas.append("Holgura antes de incumplir:")
        lineas += [f"- {h}" for h in holguras]
    return "\n".join(lineas)


def anexo_verificado(texto: str) -> str | None:
    """Anexo que se añade a la respuesta del modelo (SPEC §4.4)."""
    mags, evaluaciones = evaluar(texto)
    if not evaluaciones:
        return None
    return (
        "### Anexo · Cálculos verificados por el sistema\n"
        "_Ratios, headroom y estados calculados por código a partir del documento; prevalecen sobre "
        "cualquier cifra del texto anterior._\n\n"
        f"**Resultado global:** {resumen_global(evaluaciones)}\n\n" + tabla_covenants(evaluaciones, mags)
    )
