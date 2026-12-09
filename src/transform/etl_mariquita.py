import logging
import sys
from pathlib import Path

import pandas as pd

from src.database import db_setup
from src.extractors.corabastos_pdf import CorabastosExtractor
from src.extractors.sipsa_scraper import SipsaExtractor
from src.transform.analisis_economico import generar_reporte_economico
from src.utils import BASE_DIR, configurar_logging

configurar_logging()
logger = logging.getLogger(__name__)

PROCESSED_DIR = BASE_DIR / "data" / "processed"

COLUMNAS_HECHOS = [
    "fecha_captura", "id_producto", "id_mercado", "producto_origen", "presentacion_origen",
    "precio_min_kg", "precio_max_kg", "precio_medio_kg", "precio_equivalente_local",
    "variacion_dia", "fuente_origen",
]


class PipelineETLMariquita:
    def __init__(self) -> None:
        # Idempotente: crea, migra y sincroniza dimensiones.
        db_setup.inicializar_base_datos()

    # ---------------------------------------------------------------- transformar
    @staticmethod
    def transformar_corabastos(df_crudo: pd.DataFrame) -> pd.DataFrame:
        if df_crudo.empty:
            return pd.DataFrame()
        df = pd.DataFrame(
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
        return df[df["precio_medio_kg"] > 0].copy()

    @staticmethod
    def transformar_sipsa(df_crudo: pd.DataFrame) -> pd.DataFrame:
        """SIPSA: se cargan solo los precios que el anexo realmente trae (mín/máx pueden ser nulos)."""
        if df_crudo.empty:
            return pd.DataFrame()
        df = pd.DataFrame(
            {
                "fecha_captura": df_crudo["fecha_extraccion"],
                "id_producto": df_crudo["id_producto"],
                "id_mercado": "PLAZA_LA21_IBA",
                "producto_origen": df_crudo["producto_origen"],
                "presentacion_origen": "Kilogramo DANE-SIPSA",
                "precio_min_kg": df_crudo["precio_min_kg"],
                "precio_max_kg": df_crudo["precio_max_kg"],
                "precio_medio_kg": df_crudo["precio_medio_kg"],
                "variacion_dia": "N/A",
                "fuente_origen": "DANE_SIPSA",
            }
        )
        return df[df["precio_medio_kg"] > 0].copy()

    # ------------------------------------------------------------------- cargar
    @staticmethod
    def _cargar_factores_conversion() -> dict[str, float]:
        with db_setup.obtener_conexion() as conn:
            df_prod = pd.read_sql_query("SELECT id_producto, factor_conversion_kg FROM productos", conn)
        return dict(zip(df_prod["id_producto"], df_prod["factor_conversion_kg"]))

    def cargar_datos_sqlite(self, df_consolidado: pd.DataFrame) -> int:
        if df_consolidado.empty:
            return 0

        df = df_consolidado.copy()
        factores = self._cargar_factores_conversion()
        df["presentacion_origen"] = df["presentacion_origen"].fillna("").astype(str)
        df["precio_equivalente_local"] = (
            df["precio_medio_kg"] * df["id_producto"].map(factores).fillna(1.0)
        ).round(2)

        df = df.drop_duplicates(
            subset=["fecha_captura", "id_producto", "id_mercado", "producto_origen", "presentacion_origen"],
            keep="last",
        )
        df = df[COLUMNAS_HECHOS].astype(object)
        df = df.where(df.notna(), None)  # NaN -> NULL (los mín/máx ausentes NO se rellenan)
        registros = list(df.itertuples(index=False, name=None))

        consulta = f"""
        INSERT OR REPLACE INTO historico_precios ({", ".join(COLUMNAS_HECHOS)})
        VALUES ({", ".join("?" for _ in COLUMNAS_HECHOS)});
        """
        with db_setup.obtener_conexion() as conn:
            conn.executemany(consulta, registros)
            conn.commit()

        logger.info("Carga ETL exitosa: %d registros almacenados.", len(registros))
        return len(registros)

    def exportar_dataset_csv(self) -> Path:
        consulta = """
        SELECT
            h.fecha_captura, p.categoria_economica, p.nombre_comercial, p.unidad_local,
            m.nombre_plaza AS mercado, h.producto_origen, h.presentacion_origen,
            h.precio_min_kg, h.precio_medio_kg, h.precio_max_kg, h.precio_equivalente_local,
            h.variacion_dia, h.fuente_origen
        FROM historico_precios h
        JOIN productos p ON h.id_producto = p.id_producto
        JOIN mercados m ON h.id_mercado = m.id_mercado
        ORDER BY h.fecha_captura DESC, p.nombre_comercial ASC, m.nombre_plaza ASC;
        """
        with db_setup.obtener_conexion() as conn:
            df_export = pd.read_sql_query(consulta, conn)

        PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
        ruta_csv = PROCESSED_DIR / "series_precios_mariquita.csv"
        df_export.to_csv(ruta_csv, index=False, encoding="utf-8-sig")
        return ruta_csv

    # ----------------------------------------------------------------- pipeline
    def ejecutar_pipeline_completo(self) -> int:
        """Devuelve el total de registros cargados (0 si ninguna fuente respondió)."""
        logger.info("=== INICIANDO PIPELINE ETL ===")
        lotes: list[pd.DataFrame] = []

        try:
            corabastos = CorabastosExtractor()
            pdf_path, fecha_str = corabastos.descargar_boletin()
            if pdf_path:
                limpio = self.transformar_corabastos(corabastos.extraer_precios_desde_pdf(pdf_path, fecha_str))
                if not limpio.empty:
                    lotes.append(limpio)
                    logger.info("Corabastos (%s): %d registros.", fecha_str, len(limpio))
        except Exception:
            logger.exception("Falló la fuente Corabastos; se continúa con las demás.")

        try:
            limpio = self.transformar_sipsa(SipsaExtractor().descargar_datos_sipsa())
            if not limpio.empty:
                lotes.append(limpio)
                logger.info("DANE-SIPSA: %d registros.", len(limpio))
        except Exception:
            logger.exception("Falló la fuente DANE-SIPSA; se continúa con las demás.")

        if not lotes:
            logger.warning("No se obtuvieron registros en esta ejecución.")
            return 0

        total = self.cargar_datos_sqlite(pd.concat(lotes, ignore_index=True))
        ruta_csv = self.exportar_dataset_csv()
        generar_reporte_economico()
        logger.info("Total guardado/actualizado: %d | CSV: %s", total, ruta_csv)
        return total


if __name__ == "__main__":
    total_cargado = PipelineETLMariquita().ejecutar_pipeline_completo()
    # Código de salida 1 si ninguna fuente respondió: GitHub Actions lo marca como fallido.
    sys.exit(0 if total_cargado > 0 else 1)
