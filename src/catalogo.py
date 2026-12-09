"""Catálogo de productos monitoreados y clasificación por nombre de boletín."""
from __future__ import annotations

import re

from src.utils import normalizar_texto

# Sinónimos tal como aparecen en los boletines (sin tildes, en mayúsculas).
# El orden NO importa: clasificar_producto() prioriza siempre el sinónimo más largo
# (más específico). Se evitan a propósito los sinónimos genéricos ("NARANJA", "PAPAYA",
# "PLATANO", "TOMATE", "YUCA", "LIMON", "AGUACATE") porque arrastran variedades que NO son el
# producto monitoreado (naranja Armenia, papaya tainung, plátano colicero, tomate milano...).
CATALOGO_MARIQUITA: dict[str, list[str]] = {
    "FRU_MAN_01": ["MANGOSTINO", "MANGOSTIN"],
    "FRU_AGU_01": ["AGUACATE PAPELILLO", "AGUACATE LORENA", "AGUACATE PIELES VERDES"],
    "FRU_AGU_02": ["AGUACATE HASS", "AGUACATE HAAS"],
    "FRU_GUA_01": ["GUANABANA"],
    "FRU_PAP_01": ["PAPAYA MARADOL", "PAPAYA MELONA"],
    "FRU_LIM_01": ["LIMON TAHITI", "LIMON COMUN"],
    "FRU_NAR_01": ["NARANJA VALENCIA", "TANGELO"],
    "TUB_PLA_01": ["PLATANO HARTON VERDE", "PLATANO HARTON"],
    "TUB_YUC_01": ["YUCA ARMENIA", "YUCA LLANERA"],
    "HOR_TOM_01": ["TOMATE CHONTO", "TOMATE LARGA VIDA"],
    "AGR_PAN_01": ["PANELA REDONDA", "PANELA CUADRADA", "PANELA"],
    "AGR_CAC_01": ["CACAO SECO", "CACAO"],
}

# Productos que contienen un sinónimo pero NO son el producto monitoreado.
EXCLUSIONES: tuple[str, ...] = (
    "TOMATE DE ARBOL",
    "PLATANO MADURO",
    "PLATANO GUINEO",
    "PLATANO COLICERO",
    "GUINEO",
    "LIMON MANDARINO",
    "NARANJA AGRIA",
)

# Palabras raíz para avisar cuando aparece una variedad cercana que el catálogo NO incluye.
RAICES_EN_RADAR: tuple[str, ...] = (
    "AGUACATE", "PAPAYA", "NARANJA", "LIMON", "PLATANO", "YUCA", "TOMATE",
    "MANGOSTIN", "PANELA", "CACAO", "GUANABANA",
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


def es_variedad_en_radar(texto: object) -> bool:
    """True si el texto menciona un producto de interés pero NO está en el catálogo (para avisar en el log)."""
    t = normalizar_texto(texto)
    return clasificar_producto(t) is None and any(r in t for r in RAICES_EN_RADAR)
