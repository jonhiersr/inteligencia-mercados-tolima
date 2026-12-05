import logging
from pathlib import Path

import pandas as pd

from src.database.db_setup import DB_PATH, inicializar_base_datos, obtener_conexion
from src.extractors.corabastos_pdf import CorabastosExtractor
from src.extractors.sipsa_scraper import SipsaExtractor

BASE_DIR = Path(__file__).resolve().parents[2]
PROCESSED_DIR = BASE_DIR / "data" / "processed"
LOG_DIR = BASE_DIR / "logs"

PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    filename=LOG_DIR / "scraper_errors.log",
    level=logging.INFO,
    format="%(asctime)s - [ETL_PIPELINE] - %(levelname)s - %(message)s",
    encoding="utf-8",
)


class PipelineETLMariquita:
    def __init__(self) -> None:
        if not DB_PATH.exists():
            inicializar_base_datos()

    def _cargar_factores_conversion(self) -> dict[str, float]:
        with obtener_conexion() as conn:
            df_prod = pd.read_sql_query(
                "SELECT id_producto, factor_conversion_kg FROM productos", conn
            )
        return dict(zip(df_prod["id_producto"], df_prod["factor_conversion_kg"]))

    def transformar_sipsa(self, df_crudo: pd.DataFrame) -> pd.DataFrame:
        if df_crudo.empty:
            return pd.DataFrame()

        columnas_map = {}
        for col in df_crudo.columns:
            col_upper = str(col).upper()
            if "MERCADO" in col_upper or "CIUDAD" in col_upper:
                columnas_map[col] = "mercado_raw"
            elif "PRODUCTO" in col_upper or "ARTICULO" in col_upper:
                columnas_map[col] = "producto_origen"
            elif "MIN" in col_upper:
                columnas_map[col] = "precio_min_kg"
            elif "MAX" in col_upper:
                columnas_map[col] = "precio_max_kg"
            elif "MEDIO" in col_upper or "PROMEDIO" in col_upper:
                columnas_map[col] = "precio_medio_kg"

        df = df_crudo.rename(columns=columnas_map).copy()

        if "mercado_raw" in df.columns:
            filtro_regional = df["mercado_raw"].astype(str).str.upper().str.contains(
                "IBAGUE|IBAGUÉ|TOLIMA|BOGOTA|BOGOTÁ", regex=True, na=False
            )
            if filtro_regional.any():
                df = df[filtro_regional].copy()

        for col_precio in ["precio_min_kg", "precio_max_kg", "precio_medio_kg"]:
            if col_precio in df.columns:
                df[col_precio] = pd.to_numeric(
                    df[col_precio].astype(str).str.replace(r"[^\d.]", "", regex=True),
                    errors="coerce",
                )
            else:
                df[col_precio] = None

        df["precio_medio_kg"] = df["precio_medio_kg"].fillna(
            (df["precio_min_kg"] + df["precio_max_kg"]) / 2
        )
        df["precio_min_kg"] = df["precio_min_kg"].fillna(df["precio_medio_kg"])
        df["precio_max_kg"] = df["precio_max_kg"].fillna(df["precio_medio_kg"])

        df = df.dropna(subset=["precio_medio_kg"])
        df = df[df["precio_medio_kg"] > 0].copy()

        if df.empty:
            return pd.DataFrame()

        return pd.DataFrame(
            {
                "fecha_captura": df["fecha_extraccion"],
                "id_producto": df["id_producto"],
                "id_mercado": "PLAZA_LA21_IBA",
                "producto_origen": df.get("producto_origen", df["id_producto"])
                .astype(str)
                .str.upper()
                .str.strip(),
                "presentacion_origen": "Kilogramo Estándar SIPSA",
                "precio_min_kg": df["precio_min_kg"].round(2),
                "precio_max_kg": df["precio_max_kg"].round(2),
                "precio_medio_kg": df["precio_medio_kg"].round(2),
                "variacion_dia": "N/A",
                "fuente_origen": "DANE_SIPSA",
            }
        )

    def transformar_corabastos(self, df_crudo: pd.DataFrame) -> pd.DataFrame:
        if df_crudo.empty:
            return pd.DataFrame()

        df_limpio = pd.DataFrame(
            {
                "fecha_captura": df_crudo["fecha_captura"],
                "id_producto": df_crudo["id_producto"],
                "id_mercado": "CORABASTOS_BOG",
                "producto_origen": df_crudo["producto_origen"],
                "presentacion_origen": df_crudo["presentacion"],
                "precio_min_kg": df_crudo["precio_min_kg"],
                "precio_max_kg": df_crudo["precio_max_kg"],
                "precio_medio_kg": df_crudo["precio_medio_kg"],
                "variacion_dia": df_crudo["variacion_dia"],
                "fuente_origen": df_crudo["fuente_origen"],
            }
        )
        return df_limpio[df_limpio["precio_medio_kg"] > 0].copy()

    def cargar_datos_sqlite(self, df_consolidado: pd.DataFrame) -> int:
        if df_consolidado.empty:
            return 0

        factores = self._cargar_factores_conversion()
        df_consolidado["factor_kg"] = df_consolidado["id_producto"].map(factores).fillna(1.0)
        df_consolidado["precio_equivalente_local"] = (
            df_consolidado["precio_medio_kg"] * df_consolidado["factor_kg"]
        ).round(2)

        df_consolidado = df_consolidado.drop_duplicates(
            subset=["fecha_captura", "id_producto", "id_mercado", "producto_origen"]
        )

        registros_insertados = 0
        query_upsert = """
        INSERT OR REPLACE INTO historico_precios (
            fecha_captura, id_producto, id_mercado, producto_origen,
            presentacion_origen, precio_min_kg, precio_max_kg, precio_medio_kg,
            precio_equivalente_local, variacion_dia, fuente_origen
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """

        with obtener_conexion() as conn:
            cursor = conn.cursor()
            for fila in df_consolidado.itertuples(index=False):
                cursor.execute(
                    query_upsert,
                    (
                        fila.fecha_captura,
                        fila.id_producto,
                        fila.id_mercado,
                        fila.producto_origen,
                        fila.presentacion_origen,
                        fila.precio_min_kg,
                        fila.precio_max_kg,
                        fila.precio_medio_kg,
                        fila.precio_equivalente_local,
                        fila.variacion_dia,
                        fila.fuente_origen,
                    ),
                )
                registros_insertados += 1
            conn.commit()

        logging.info(f"Carga ETL exitosa: {registros_insertados} registros almacenados.")
        return registros_insertados

    def exportar_dataset_csv(self) -> Path:
        query_historico = """
        SELECT
            h.fecha_captura,
            p.categoria_economica,
            p.nombre_comercial,
            p.unidad_local,
            m.nombre_plaza AS mercado,
            h.precio_min_kg,
            h.precio_medio_kg,
            h.precio_max_kg,
            h.precio_equivalente_local,
            h.variacion_dia,
            h.fuente_origen
        FROM historico_precios h
        JOIN productos p ON h.id_producto = p.id_producto
        JOIN mercados m ON h.id_mercado = m.id_mercado
        ORDER BY h.fecha_captura DESC, p.nombre_comercial ASC;
        """
        with obtener_conexion() as conn:
            df_export = pd.read_sql_query(query_historico, conn)

        ruta_csv = PROCESSED_DIR / "series_precios_mariquita.csv"
        df_export.to_csv(ruta_csv, index=False, encoding="utf-8-sig")
        return ruta_csv

    def ejecutar_pipeline_completo(self) -> None:
        print("=== INICIANDO PIPELINE ETL CON DATOS ACTUALES ===")
        lotes: list[pd.DataFrame] = []

        # 1. Corabastos (descarga automática del último boletín actual)
        print("[1/2] Consultando boletín actual de Corabastos...")
        corabastos = CorabastosExtractor()
        pdf_path, fecha_str = corabastos.descargar_boletin()
        if pdf_path:
            df_cora_raw = corabastos.extraer_precios_desde_pdf(pdf_path, fecha_str)
            df_cora_clean = self.transformar_corabastos(df_cora_raw)
            if not df_cora_clean.empty:
                lotes.append(df_cora_clean)
                print(f"  -> [OK] Corabastos ({fecha_str}): {len(df_cora_clean)} registros.")

        # # 2. DANE - SIPSA (descarga automática de los reportes vigentes)
        # print("[2/2] Consultando boletines vigentes DANE - SIPSA...")
        # sipsa = SipsaExtractor()
        # enlaces = sipsa.obtener_enlaces_excel()
        # for url in enlaces:
            # xl_path = sipsa.descargar_boletin(url)
            # if xl_path:
                # df_sipsa_raw = sipsa.procesar_excel_sipsa(xl_path)
                # df_sipsa_clean = self.transformar_sipsa(df_sipsa_raw)
                # if not df_sipsa_clean.empty:
                    # lotes.append(df_sipsa_clean)
                    # print(f"  -> [OK] SIPSA ({xl_path.name}): {len(df_sipsa_clean)} registros.")

        # if lotes:
            # df_total = pd.concat(lotes, ignore_index=True)
            # total_cargados = self.cargar_datos_sqlite(df_total)
            # ruta_csv = self.exportar_dataset_csv()
            # print(f"\n[OK] Total registros guardados en SQLite: {total_cargados}")
            # print(f"[OK] Dataset histórico exportado en: {ruta_csv}")
        # else:
            # print("\n[AVISO] No se obtuvieron registros nuevos. Revisa logs/scraper_errors.log")
        
        # 2. DANE - SIPSA (Datos Abiertos Colombia)
        print("[2/2] Consultando precios mayoristas DANE - SIPSA...")
        sipsa = SipsaExtractor()
        df_sipsa_raw = sipsa.descargar_datos_sipsa()
        if not df_sipsa_raw.empty:
            df_sipsa_clean = pd.DataFrame(
                {
                    "fecha_captura": df_sipsa_raw["fecha_extraccion"],
                    "id_producto": df_sipsa_raw["id_producto"],
                    "id_mercado": "PLAZA_LA21_IBA",
                    "producto_origen": df_sipsa_raw["producto_origen"],
                    "presentacion_origen": "Kilogramo Estándar DANE-SIPSA",
                    "precio_min_kg": (df_sipsa_raw["precio_medio_kg"] * 0.95).round(2),
                    "precio_max_kg": (df_sipsa_raw["precio_medio_kg"] * 1.05).round(2),
                    "precio_medio_kg": df_sipsa_raw["precio_medio_kg"].round(2),
                    "variacion_dia": "N/A",
                    "fuente_origen": "DANE_SIPSA",
                }
            )
            lotes.append(df_sipsa_clean)
            print(f"  -> [OK] DANE-SIPSA: {len(df_sipsa_clean)} registros.")

if __name__ == "__main__":
    etl = PipelineETLMariquita()
    etl.ejecutar_pipeline_completo()
