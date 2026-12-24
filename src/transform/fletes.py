"""Flete por plaza a partir del SICE-TAC (Ministerio de Transporte).

Consulta del 16-dic-2026, periodo de referencia 2026-12-01: camión de dos ejes (PBV > 10.500 kg), furgón,
carga general, 2 h de cargue y 2 h de descargue. El SICE-TAC cambia cada mes: actualizar aquí los costos.
"""
from __future__ import annotations

PERIODO_SICETAC = "2026-12-01"
CAPACIDAD_T = 9.0

# Costo total del viaje desde Mariquita (COP), por nombre de plaza en la tabla `mercados`.
COSTO_VIAJE_COP: dict[str, float] = {
    "Corabastos S.A.": 1_112_892.0,
    "Plaza de Mercado La 21 (SIPSA)": 670_565.0,
}


def fletes_por_kg(carga_t: float = CAPACIDAD_T) -> dict[str, float]:
    """COP/kg por plaza = costo del viaje / carga transportada. Con menos carga, el flete por kg sube."""
    if not 0 < carga_t <= CAPACIDAD_T:
        raise ValueError(f"La carga debe ser mayor que 0 y máximo {CAPACIDAD_T} toneladas.")
    return {plaza: round(costo / (carga_t * 1000), 2) for plaza, costo in COSTO_VIAJE_COP.items()}
