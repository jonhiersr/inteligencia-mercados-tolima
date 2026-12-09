import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pdfplumber

from src.catalogo import clasificar_producto
from src.utils import RAW_DIR, configurar_logging, normalizar_texto, parsear_numero, solicitar

configurar_logging()
logger = logging.getLogger(__name__)

PRECIO_KG_MIN = 200.0
PRECIO_KG_MAX = 80000.0


class CorabastosExtractor:
    def __init__(self) -> None:
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        self.base_uploads_url = "https://corabastos.com.co/wp-content/uploads"

    def construir_url_fecha(self, fecha: datetime) -> str:
        anio = fecha.strftime("%Y")
        mes = fecha.strftime("%m")
        fecha_str = fecha.strftime("%Y%m%d")
        return f"{self.base_uploads_url}/{anio}/{mes}/Boletin_diario_{fecha_str}.pdf"

    def descargar_boletin(
        self, fecha_objetivo: datetime | None = None, max_dias_atras: int = 7
    ) -> tuple[Path | None, str]:
        """Busca el boletín desde hoy hacia atrás hasta encontrar el último publicado."""
        fecha_actual = fecha_objetivo or datetime.now()

        for intento in range(max_dias_atras):
            fecha_consulta = fecha_actual - timedelta(days=intento)
            url_pdf = self.construir_url_fecha(fecha_consulta)
            fecha_iso = fecha_consulta.strftime("%Y-%m-%d")
            ruta_pdf = RAW_DIR / f"Boletin_diario_{fecha_consulta.strftime('%Y%m%d')}.pdf"

            if ruta_pdf.exists():
                logger.info("Boletín encontrado en caché local: %s", ruta_pdf.name)
                return ruta_pdf, fecha_iso

            try:
                resp = solicitar(url_pdf, timeout=20)
                if resp.status_code == 200 and b"%PDF" in resp.content[:10]:
                    ruta_pdf.write_bytes(resp.content)
                    logger.info("Descarga Corabastos exitosa: %s", url_pdf)
                    return ruta_pdf, fecha_iso
            except Exception as exc:  # red caída, timeout, etc.
                logger.warning("Intento fallido en %s: %s", url_pdf, exc)

        logger.error("No se encontró boletín PDF publicado en los últimos %d días.", max_dias_atras)
        return None, ""

    def extraer_precios_desde_pdf(self, ruta_pdf: Path, fecha_boletin: str) -> pd.DataFrame:
        columnas = [
            "fecha_captura", "id_producto", "producto_origen", "presentacion",
            "mercado_destino", "precio_min_kg", "precio_max_kg", "precio_medio_kg",
            "variacion_dia", "fuente_origen",
        ]
        datos: list[dict] = []

        try:
            with pdfplumber.open(ruta_pdf) as pdf:
                paginas = pdf.pages[1:-1] if len(pdf.pages) > 2 else pdf.pages
                for pagina in paginas:
                    tablas = pagina.extract_tables()
                    for tabla in tablas:
                        for fila in tabla:
                            if not fila or len(fila) < 7 or not fila[0]:
                                continue
                            nombre = re.sub(r"\s+", " ", str(fila[0])).upper().strip()
                            if nombre == "NOMBRE":
                                continue
                            registro = self._procesar_fila_tabla(fila, nombre, fecha_boletin)
                            if registro:
                                datos.append(registro)

                    # Respaldo por texto plano si pdfplumber no detecta los bordes de la tabla
                    if not tablas:
                        for linea in (pagina.extract_text() or "").split("\n"):
                            registro = self._procesar_linea_texto(linea, fecha_boletin)
                            if registro:
                                datos.append(registro)

            df = pd.DataFrame(datos, columns=columnas)
            logger.info("Extracción PDF (%s): %d registros.", ruta_pdf.name, len(df))
            return df
        except Exception:
            logger.exception("Error procesando PDF %s", ruta_pdf.name)
            return pd.DataFrame(columns=columnas)

    def _procesar_fila_tabla(self, fila: list, nombre_crudo: str, fecha_boletin: str) -> dict | None:
        """Interpreta una fila de la tabla del boletín.

        SUPUESTO A VERIFICAR contra un PDF real: las tres celdas con "$" son
        [precio Extra del empaque, precio Primera del empaque, precio por kg].
        En los datos de dic-2026 el precio por kg coincidía siempre con Extra/cantidad, por lo que
        se interpreta como el precio por kg de la calidad Extra. El rango por kg sale de dividir
        Primera y Extra entre la cantidad del empaque, y el precio medio es el punto medio entre
        ambas calidades.
        """
        clasificacion = clasificar_producto(nombre_crudo)
        if clasificacion is None:
            return None
        id_prod, _ = clasificacion

        celdas = [re.sub(r"\s+", " ", str(c)).strip() for c in fila if c and str(c).strip()]
        if len(celdas) < 5:
            return None

        presentacion = f"{celdas[1]} ({celdas[2]} {celdas[3]})" if len(celdas) > 3 else celdas[1]
        cantidad = parsear_numero(celdas[2]) if len(celdas) > 2 else None
        if not cantidad or cantidad <= 0:
            cantidad = 1.0

        precios_celdas = [c for c in celdas if "$" in c]
        if len(precios_celdas) < 3:
            return None
        precio_extra = parsear_numero(precios_celdas[0])
        precio_primera = parsear_numero(precios_celdas[1])
        precio_unidad = parsear_numero(precios_celdas[2])

        if not precio_unidad or not (PRECIO_KG_MIN <= precio_unidad <= PRECIO_KG_MAX):
            return None

        p_max = round(precio_extra / cantidad, 2) if precio_extra else None
        p_min = round(precio_primera / cantidad, 2) if precio_primera else None
        if p_min is not None and p_max is not None:
            if p_min > p_max:
                p_min, p_max = p_max, p_min
            p_medio = round((p_min + p_max) / 2, 2)
        else:
            p_medio = precio_unidad

        variacion = celdas[-1] if "$" not in celdas[-1] else "Estable"

        return {
            "fecha_captura": fecha_boletin,
            "id_producto": id_prod,
            "producto_origen": normalizar_texto(nombre_crudo),
            "presentacion": presentacion,
            "mercado_destino": "Corabastos_Bogota",
            "precio_min_kg": p_min,
            "precio_max_kg": p_max,
            "precio_medio_kg": p_medio,
            "variacion_dia": variacion,
            "fuente_origen": "CORABASTOS_PDF",
        }

    def _procesar_linea_texto(self, linea: str, fecha_boletin: str) -> dict | None:
        """Respaldo: solo se conoce el precio por kg; NO se inventa un rango min/max."""
        linea_upper = linea.upper().strip()
        nombre = linea_upper.split("$")[0].strip()
        clasificacion = clasificar_producto(nombre)
        if clasificacion is None:
            return None
        id_prod, _ = clasificacion

        precios = re.findall(r"\$\s?[\d.,]+", linea_upper)
        if len(precios) < 3:
            return None
        p_unidad = parsear_numero(precios[2])
        if not p_unidad or not (PRECIO_KG_MIN <= p_unidad <= PRECIO_KG_MAX):
            return None

        return {
            "fecha_captura": fecha_boletin,
            "id_producto": id_prod,
            "producto_origen": normalizar_texto(nombre),
            "presentacion": "ESTANDAR BOLETIN",
            "mercado_destino": "Corabastos_Bogota",
            "precio_min_kg": None,
            "precio_max_kg": None,
            "precio_medio_kg": p_unidad,
            "variacion_dia": linea_upper.split()[-1],
            "fuente_origen": "CORABASTOS_PDF",
        }
