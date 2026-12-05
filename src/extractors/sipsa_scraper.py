import logging
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd
import requests
import urllib3
from bs4 import BeautifulSoup

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BASE_DIR = Path(__file__).resolve().parents[2]
RAW_DIR = BASE_DIR / "data" / "raw"
LOG_DIR = BASE_DIR / "logs"

RAW_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    filename=LOG_DIR / "scraper_errors.log",
    level=logging.INFO,
    format="%(asctime)s - [SIPSA_SCRAPER] - %(levelname)s - %(message)s",
    encoding="utf-8",
)

CATALOGO_MARIQUITA: dict[str, list[str]] = {
    "FRU_MAN_01": ["MANGOSTINO", "MANGOSTIN"],
    "FRU_AGU_01": ["AGUACATE PAPELILLO", "AGUACATE LORENA", "AGUACATE COMUN", "AGUACATE PIELES VERDES", "AGUACATE"],
    "FRU_AGU_02": ["AGUACATE HASS"],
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


def normalizar_texto(texto: str) -> str:
    """Elimina tildes y pasa a mayúsculas."""
    s = unicodedata.normalize("NFD", str(texto))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).upper().strip()


class SipsaExtractor:
    def __init__(self) -> None:
        self.url_portal = (
            "https://www.dane.gov.co/index.php/estadisticas-por-tema/"
            "agropecuario/sistema-de-informacion-de-precios-sipsa/"
            "componente-precios-mayoristas"
        )
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/130.0.0.0 Safari/537.36"
            )
        }

    def descargar_datos_sipsa(self) -> pd.DataFrame:
        """Descarga los primeros archivos Excel (Anexo / Informes por ciudades) del DANE-SIPSA."""
        fecha_actual = datetime.now().strftime("%Y-%m-%d")
        try:
            resp = requests.get(
                self.url_portal, headers=self.headers, timeout=25, verify=False
            )
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")

            enlaces_excel: list[str] = []
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                if ".xlsx" in href.lower() or ".xls" in href.lower():
                    url_abs = urljoin(self.url_portal, href)
                    if url_abs not in enlaces_excel:
                        enlaces_excel.append(url_abs)

            if not enlaces_excel:
                logging.warning("No se encontraron enlaces Excel en el portal DANE-SIPSA.")
                return pd.DataFrame()

            # Revisar los 3 primeros archivos Excel recientes (Anexo e Informes por ciudades)
            for url_xl in enlaces_excel[:3]:
                nombre_archivo = url_xl.split("/")[-1].split("?")[0]
                ruta_xl = RAW_DIR / f"SIPSA_{nombre_archivo}"

                if not ruta_xl.exists():
                    r_xl = requests.get(
                        url_xl, headers=self.headers, timeout=30, verify=False
                    )
                    r_xl.raise_for_status()
                    ruta_xl.write_bytes(r_xl.content)
                    logging.info(f"Descarga SIPSA exitosa: {nombre_archivo}")

                df_extraido = self._parsear_excel_sipsa(ruta_xl, fecha_actual)
                if not df_extraido.empty:
                    return df_extraido

            return pd.DataFrame()

        except Exception as e:
            logging.error(f"Error extrayendo datos DANE-SIPSA: {e}")
            return pd.DataFrame()

    def _parsear_excel_sipsa(self, ruta_xl: Path, fecha_defecto: str) -> pd.DataFrame:
        registros = []
        xl = pd.ExcelFile(ruta_xl, engine="openpyxl")

        for hoja in xl.sheet_names:
            df_raw = xl.parse(hoja, header=None)
            if df_raw.empty or len(df_raw) < 5:
                continue

            en_seccion_ibague = False
            tiene_columna_mercado = False
            col_mercado_idx = None

            # Detectar si la hoja tiene una columna explícita de Mercado/Ciudad
            for _, row in df_raw.head(15).iterrows():
                for idx_c, val in enumerate(row):
                    val_norm = normalizar_texto(val)
                    if val_norm in ("MERCADO", "CIUDAD", "FUENTE", "PLAZA"):
                        tiene_columna_mercado = True
                        col_mercado_idx = idx_c
                        break

            for _, row in df_raw.iterrows():
                celdas = [str(v).strip() for v in row if pd.notna(v) and str(v).strip() != ""]
                if not celdas:
                    continue

                fila_norm = normalizar_texto(" ".join(celdas))

                # Control de sección cuando el Excel agrupa por títulos de ciudad (ej. "Ibagué, Plaza La 21")
                if not tiene_columna_mercado:
                    if "IBAGUE" in fila_norm or "LA 21" in fila_norm:
                        en_seccion_ibague = True
                        continue
                    elif any(
                        ciudad in fila_norm
                        for ciudad in [
                            "ARMENIA", "BARRANQUILLA", "BOGOTA", "BUCARAMANGA",
                            "CALI", "CARTAGENA", "CUCUTA", "MANIZALES",
                            "MEDELLIN", "MONTERIA", "NEIVA", "PASTO",
                            "PEREIRA", "POPAYAN", "SANTA MARTA", "SINCELEJO",
                            "TUNJA", "VALLEDUPAR", "VILLAVICENCIO",
                        ]
                    ) and len(celdas) <= 3:
                        en_seccion_ibague = False
                        continue

                # Si hay columna explícita de mercado, filtrar solo Ibagué o Bogotá
                if tiene_columna_mercado and col_mercado_idx is not None and col_mercado_idx < len(row):
                    merc_val = normalizar_texto(row.iloc[col_mercado_idx])
                    if not ("IBAGUE" in merc_val or "BOGOTA" in merc_val):
                        continue
                elif not en_seccion_ibague:
                    continue

                # Buscar coincidencia con algún producto del catálogo de Mariquita
                for id_prod, sinonimos in CATALOGO_MARIQUITA.items():
                    if any(sin in fila_norm for sin in sinonimos):
                        # Extraer los números válidos de la fila (precios por kg)
                        numeros = []
                        for c in celdas:
                            limpio = re.sub(r"[^\d.,]", "", c)
                            if not limpio:
                                continue
                            # Quitar separadores de miles
                            if "." in limpio and "," not in limpio:
                                partes = limpio.split(".")
                                if len(partes[-1]) == 3:
                                    limpio = limpio.replace(".", "")
                            elif "," in limpio and "." not in limpio:
                                partes = limpio.split(",")
                                if len(partes[-1]) == 3:
                                    limpio = limpio.replace(",", "")
                                else:
                                    limpio = limpio.replace(",", ".")
                            try:
                                num = float(limpio)
                                if 200 <= num <= 80000:
                                    numeros.append(num)
                            except ValueError:
                                pass

                        if numeros:
                            # En SIPSA el precio medio o promedio suele ser el último o penúltimo valor numérico
                            precio_medio = numeros[-1]
                            nombre_prod = next(
                                (normalizar_texto(c) for c in celdas if any(s in normalizar_texto(c) for s in sinonimos)),
                                sinonimos[0],
                            )
                            registros.append(
                                {
                                    "fecha_extraccion": fecha_defecto,
                                    "id_producto": id_prod,
                                    "producto_origen": nombre_prod,
                                    "precio_medio_kg": precio_medio,
                                }
                            )
                            break

        if registros:
            df_res = pd.DataFrame(registros).drop_duplicates(subset=["id_producto"])
            logging.info(f"Anexo DANE-SIPSA procesado ({ruta_xl.name}): {len(df_res)} productos.")
            return df_res

        return pd.DataFrame()
