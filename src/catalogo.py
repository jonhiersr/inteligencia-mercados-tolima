"""Catálogo de productos monitoreados y clasificación por nombre de boletín."""
from __future__ import annotations

import re

from src.utils import normalizar_texto

# Sinónimos tal como aparecen en los boletines (sin tildes, en mayúsculas).
# El orden NO importa: clasificar_producto() prioriza siempre el sinónimo más largo
# (más específico), de modo que "AGUACATE HASS" gana sobre "AGUACATE".
CATALOGO_MARIQUITA: dict[str, list[str]] = {
    "FRU_MAN_01": ["MANGOSTINO", "MANGOSTIN"],
    "FRU_AGU_01": ["AGUACATE PAPELILLO", "AGUACATE LORENA", "AGUACATE COMUN", "AGUACATE PIELES VERDES", "AGUACATE"],
    "FRU_AGU_02": ["AGUACATE HASS", "AGUACATE HAAS"],
    "FRU_GUA_01": ["GUANABANA"],
    "FRU_PAP_01": ["PAPAYA MARADOL", "PAPAYA MELONA", "PAPAYA HAWAIANA", "PAPAYA"],
    "FRU_LIM_01": ["LIMON TAHITI", "LIMON COMUN", "LIMON"],
    "FRU_NAR_01": ["NARANJA VALENCIA", "NARANJA", "TANGELO"],
    "TUB_PLA_01": ["PLATANO HARTON VERDE", "PLATANO HARTON", "PLATANO"],
    "TUB_YUC_01": ["YUCA ARMENIA", "YUCA LLANERA", "YUCA"],
    "HOR_TOM_01": ["TOMATE CHONTO", "TOMATE LARGA VIDA", "TOMATE"],
    "AGR_PAN_01": ["PANELA REDONDA", "PANELA CUADRADA", "PANELA"],
    "AGR_CAC_01": ["CACAO SECO", "CACAO"],
}

# Productos que contienen un sinónimo pero NO son el producto monitoreado.
EXCLUSIONES: tuple[str, ...] = (
    "TOMATE DE ARBOL",
    "PLATANO MADURO",
    "PLATANO GUINEO",
    "GUINEO",
    "LIMON MANDARINO",
    "NARANJA AGRIA",
)

_PATRONES: list[tuple[re.Pattern[str], str, str]] = sorted(
    (
        (re.compile(rf"\b{re.escape(sin)}(?:ES|S)?\b"), sin, id_prod)
        for id_prod, sinonimos in CATALOGO_MARIQUITA.items()
        for sin in sinonimos
    ),
    key=lambda x: -len(x[1]),
)


def clasificar_producto(texto: object) -> tuple[str, str] | None:
    """Devuelve (id_producto, sinonimo_detectado) o None si el texto no es un producto del catálogo."""
    t = normalizar_texto(texto)
    if any(ex in t for ex in EXCLUSIONES):
        return None
    for patron, sinonimo, id_prod in _PATRONES:
        if patron.search(t):
            return id_prod, sinonimo
    return None
