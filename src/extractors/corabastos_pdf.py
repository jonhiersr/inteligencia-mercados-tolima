import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pdfplumber
import requests
import urllib3

from src.extractors.sipsa_scraper import CATALOGO_MARIQUITA, LOG_DIR, RAW_DIR

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

logging.basicConfig(
    filename=LOG_DIR / "scraper_errors.log",
    level=logging.INFO,
    format="%(asctime)s - [CORABASTOS_PDF] - %(levelname)s - %(message)s",
    encoding="utf-8",
)


class CorabastosExtractor:
    def __init__(self) -> None:
        self.base_uploads_url = "https://corabastos.com.co/wp-content/uploads"
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/130.0.0.0 Safari/537.36"
            )
        }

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
                logging.info(f"Boletín encontrado en caché local: {ruta_pdf.name}")
                return ruta_pdf, fecha_iso

            try:
                resp = requests.get(
                    url_pdf, headers=self.headers, timeout=20, verify=False
                )
                if resp.status_code == 200 and b"%PDF" in resp.content[:10]:
                    ruta_pdf.write_bytes(resp.content)
                    logging.info(f"Descarga Corabastos exitosa: {url_pdf}")
                    return ruta_pdf, fecha_iso
            except requests.RequestException as e:
                logging.warning(f"Intento fallido en {url_pdf}: {e}")

        logging.error("No se encontró boletín PDF publicado en los últimos 7 días.")
        return None, ""

    def extraer_precios_desde_pdf(
        self, ruta_pdf: Path, fecha_boletin: str
    ) -> pd.DataFrame:
        datos_extraidos: list[dict] = []

        try:
            with pdfplumber.open(ruta_pdf) as pdf:
                for pagina in pdf.pages[1:-1]:
                    tablas = pagina.extract_tables()
                    for tabla in tablas:
                        for fila in tabla:
                            if not fila or len(fila) < 7 or not fila[0]:
                                continue

                            nombre_crudo = re.sub(r"\s+", " ", str(fila[0])).upper().strip()
                            if nombre_crudo == "NOMBRE":
                                continue

                            registro = self._procesar_fila_tabla(
                                fila, nombre_crudo, fecha_boletin
                            )
                            if registro:
                                datos_extraidos.append(registro)

                    # Respaldo por texto plano si pdfplumber no detecta bordes
                    if not tablas:
                        texto_pagina = pagina.extract_text() or ""
                        for linea in texto_pagina.split("\n"):
                            registro = self._procesar_linea_texto(linea, fecha_boletin)
                            if registro:
                                datos_extraidos.append(registro)

            df_resultado = pd.DataFrame(datos_extraidos)
            logging.info(
                f"Extracción PDF ({ruta_pdf.name}): {len(df_resultado)} registros."
            )
            return df_resultado
        except Exception as e:
            logging.error(f"Error procesando PDF {ruta_pdf.name}: {e}")
            return pd.DataFrame()

    def _procesar_fila_tabla(
        self, fila: list, nombre_crudo: str, fecha_boletin: str
    ) -> dict | None:
        for id_prod, sinonimos in CATALOGO_MARIQUITA.items():
            if any(sin in nombre_crudo for sin in sinonimos):                
                presentacion = f"{str(fila).strip()} ({str(fila).strip()} {str(fila).strip()})"
                cantidad = self._limpiar_numero(fila) or 1.0
                precio_extra = self._limpiar_numero(fila)
                precio_primera = self._limpiar_numero(fila)
                precio_unidad = self._limpiar_numero(fila)
                variacion = str(fila).strip() if len(fila) > 7 and fila else "Estable"

                if precio_unidad and cantidad > 0:
                    return {
                        "fecha_captura": fecha_boletin,
                        "id_producto": id_prod,
                        "producto_origen": nombre_crudo,
                        "presentacion": presentacion,
                        "mercado_destino": "Corabastos_Bogota",
                        "precio_min_kg": round(precio_primera / cantidad, 2) if precio_primera else precio_unidad,
                        "precio_max_kg": round(precio_extra / cantidad, 2) if precio_extra else precio_unidad,
                        "precio_medio_kg": precio_unidad,
                        "variacion_dia": variacion,
                        "fuente_origen": "CORABASTOS_PDF",
                    }
        return None

    def _procesar_linea_texto(self, linea: str, fecha_boletin: str) -> dict | None:
        linea_upper = linea.upper().strip()
        for id_prod, sinonimos in CATALOGO_MARIQUITA.items():
            for sin in sinonimos:
                if linea_upper.startswith(sin):
                    precios = re.findall(r"\$\s?[\d,\.]+", linea_upper)
                    if len(precios) >= 3:
                        p_unidad = self._limpiar_numero(precios[2])
                        if p_unidad:
                            return {
                                "fecha_captura": fecha_boletin,
                                "id_producto": id_prod,
                                "producto_origen": sin,
                                "presentacion": "ESTANDAR BOLETIN",
                                "mercado_destino": "Corabastos_Bogota",
                                "precio_min_kg": p_unidad,
                                "precio_max_kg": p_unidad,
                                "precio_medio_kg": p_unidad,
                                "variacion_dia": linea_upper.split()[-1],
                                "fuente_origen": "CORABASTOS_PDF",
                            }
        return None

    @staticmethod
    def _limpiar_numero(texto: str | None) -> float | None:
        if not texto:
            return None
        limpio = re.sub(r"[^\d]", "", str(texto))
        return float(limpio) if limpio else None
