import sqlite3
from pathlib import Path
import pandas as pd

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "database" / "precios_mariquita.db"
PROCESSED_DIR = BASE_DIR / "data" / "processed"


def obtener_indicadores_economicos(costo_flete_kg: float = 280.0) -> pd.DataFrame:
    """Calcula prima de calidad y precio de paridad en finca desde SQLite."""
    if not DB_PATH.exists():
        return pd.DataFrame()

    query = """
    SELECT
        p.categoria_economica,
        p.nombre_comercial,
        p.unidad_local,
        p.factor_conversion_kg,
        h.precio_min_kg,
        h.precio_medio_kg,
        h.precio_max_kg,
        h.precio_equivalente_local
    FROM historico_precios h
    JOIN productos p ON h.id_producto = p.id_producto;
    """

    with sqlite3.connect(DB_PATH) as conn:
        df = pd.read_sql_query(query, conn)

    if df.empty:
        return pd.DataFrame()

    resumen = (
        df.groupby(["categoria_economica", "nombre_comercial", "unidad_local", "factor_conversion_kg"])
        .agg(
            precio_min_prom=("precio_min_kg", "mean"),
            precio_medio_prom=("precio_medio_kg", "mean"),
            precio_max_prom=("precio_max_kg", "mean"),
            valor_empaque_local=("precio_equivalente_local", "mean"),
        )
        .reset_index()
    )

    resumen["prima_calidad_pct"] = (
        ((resumen["precio_max_prom"] - resumen["precio_min_prom"]) / resumen["precio_min_prom"]) * 100
    ).round(2)

    resumen["precio_neto_paridad_finca_kg"] = (resumen["precio_medio_prom"] - costo_flete_kg).round(2)
    resumen["paridad_empaque_finca_cop"] = (
        resumen["precio_neto_paridad_finca_kg"] * resumen["factor_conversion_kg"]
    ).round(0)

    return resumen


def generar_reporte_economico() -> None:
    resumen = obtener_indicadores_economicos()
    if resumen.empty:
        print("Aviso: No hay datos suficientes para generar el reporte.")
        return

    ruta_salida = PROCESSED_DIR / "indicadores_economicos_mariquita.csv"
    resumen.to_csv(ruta_salida, index=False, encoding="utf-8-sig")
    print(f"[OK] Reporte económico exportado en: {ruta_salida}")


if __name__ == "__main__":
    generar_reporte_economico()
