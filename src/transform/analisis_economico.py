import logging

import numpy as np
import pandas as pd

from src.database import db_setup
from src.transform.fletes import fletes_por_kg
from src.utils import BASE_DIR, configurar_logging

configurar_logging()
logger = logging.getLogger(__name__)

PROCESSED_DIR = BASE_DIR / "data" / "processed"

QUERY_HISTORICO = """
SELECT
    h.fecha_captura,
    p.id_producto,
    p.categoria_economica,
    p.nombre_comercial,
    p.unidad_local,
    p.factor_conversion_kg,
    m.nombre_plaza AS mercado,
    h.precio_min_kg,
    h.precio_medio_kg,
    h.precio_max_kg
FROM historico_precios h
JOIN productos p ON h.id_producto = p.id_producto
JOIN mercados m ON h.id_mercado = m.id_mercado;
"""


def ultimo_precio_por_mercado(df: pd.DataFrame) -> pd.DataFrame:
    """Toma, para cada (producto, mercado), TODAS las filas de su fecha más reciente y las consolida.

    Evita promediar todo el histórico y evita elegir una fila arbitraria cuando el boletín trae
    varias presentaciones del mismo producto. Los mínimos/máximos ausentes quedan como NaN.
    """
    if df.empty:
        return df.copy()

    llaves = [c for c in ("id_producto", "mercado") if c in df.columns]
    fecha_max = df.groupby(llaves)["fecha_captura"].transform("max")
    ultimo = df[df["fecha_captura"] == fecha_max]

    agregaciones = {
        "fecha_captura": ("fecha_captura", "max"),
        "precio_min_kg": ("precio_min_kg", "min"),
        "precio_medio_kg": ("precio_medio_kg", "mean"),
        "precio_max_kg": ("precio_max_kg", "max"),
    }
    for extra in ("precio_equivalente_local", "fuente_origen", "unidad_local",
                  "factor_conversion_kg", "nombre_comercial", "categoria_economica"):
        if extra in ultimo.columns:
            agregaciones[extra] = (extra, "mean" if extra == "precio_equivalente_local" else "first")

    return ultimo.groupby(llaves, as_index=False).agg(**agregaciones)


def obtener_indicadores_economicos(
    costo_flete_kg: float | dict[str, float] | None = None,
    otros_costos_pct: float = 0.0,
    plaza: str | None = None,
) -> pd.DataFrame:
    """Paridad en finca y prima de calidad a partir del ÚLTIMO precio de cada mercado.

    - precio_neto_paridad_finca_kg = precio_medio * (1 - otros_costos_pct/100) - flete
      (referencia de ingreso neto; NO es un precio garantizado ni un "precio justo").
    - costo_flete_kg: valor único, diccionario {plaza: COP/kg} o None (SICE-TAC con vehículo lleno).
    - prima_calidad_pct = (máx - mín) / mín, solo donde la fuente publica ambos precios reales.
    - plaza: nombre de la plaza de referencia; None promedia las plazas disponibles.
    """
    if not db_setup.DB_PATH.exists():
        return pd.DataFrame()

    with db_setup.obtener_conexion() as conn:
        df = pd.read_sql_query(QUERY_HISTORICO, conn)
    if df.empty:
        return pd.DataFrame()

    ultimo = ultimo_precio_por_mercado(df)
    if plaza:
        ultimo = ultimo[ultimo["mercado"] == plaza]
    if ultimo.empty:
        return pd.DataFrame()

    if costo_flete_kg is None:
        costo_flete_kg = fletes_por_kg()
    if isinstance(costo_flete_kg, dict):
        flete = ultimo["mercado"].map(costo_flete_kg)
        if flete.isna().any():
            raise ValueError(f"Sin flete para: {sorted(ultimo.loc[flete.isna(), 'mercado'].unique())}")
    else:
        flete = float(costo_flete_kg)
    ultimo = ultimo.assign(flete=flete)

    # Prima por fila (mercado) y solo con rango real.
    valido = ultimo["precio_min_kg"].notna() & ultimo["precio_max_kg"].notna() & (ultimo["precio_min_kg"] > 0)
    ultimo = ultimo.assign(
        prima=np.where(
            valido,
            (ultimo["precio_max_kg"] - ultimo["precio_min_kg"]) / ultimo["precio_min_kg"] * 100,
            np.nan,
        )
    )

    resumen = (
        ultimo.groupby(
            ["categoria_economica", "nombre_comercial", "unidad_local", "factor_conversion_kg"],
            as_index=False,
        )
        .agg(
            fecha_referencia=("fecha_captura", "max"),
            n_plazas=("mercado", "nunique"),
            precio_min_prom=("precio_min_kg", "mean"),
            precio_medio_prom=("precio_medio_kg", "mean"),
            precio_max_prom=("precio_max_kg", "mean"),
            prima_calidad_pct=("prima", "mean"),
            flete_prom_kg=("flete", "mean"),
        )
    )

    resumen["valor_empaque_local"] = (resumen["precio_medio_prom"] * resumen["factor_conversion_kg"]).round(0)
    resumen["prima_calidad_pct"] = resumen["prima_calidad_pct"].round(2)
    resumen["precio_neto_paridad_finca_kg"] = (
        resumen["precio_medio_prom"] * (1 - otros_costos_pct / 100.0) - resumen["flete_prom_kg"]
    ).round(2)
    resumen["paridad_empaque_finca_cop"] = (
        resumen["precio_neto_paridad_finca_kg"] * resumen["factor_conversion_kg"]
    ).round(0)
    return resumen.sort_values(["categoria_economica", "nombre_comercial"]).reset_index(drop=True)


def generar_reporte_economico() -> None:
    resumen = obtener_indicadores_economicos()
    if resumen.empty:
        logger.warning("No hay datos suficientes para generar el reporte económico.")
        return

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    ruta_salida = PROCESSED_DIR / "indicadores_economicos_mariquita.csv"
    resumen.to_csv(ruta_salida, index=False, encoding="utf-8-sig")
    logger.info("Reporte económico exportado en: %s", ruta_salida)


if __name__ == "__main__":
    generar_reporte_economico()
