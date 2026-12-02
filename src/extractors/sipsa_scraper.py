import logging
import time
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
    "FRU_AGU_01": ["AGUACATE PAPELILLO", "AGUACATE LORENA", "AGUACATE COMUN", "AGUACATE PIELES VERDES"],
    "FRU_AGU_02": ["AGUACATE HASS"],
    "FRU_GUA_01": ["GUANABANA"],
    "FRU_PAP_01": ["PAPAYA MARADOL", "PAPAYA MELONA", "PAPAYA HAWAIANA"],
    "FRU_LIM_01": ["LIMON TAHITI", "LIMON COMUN"],
    "FRU_NAR_01": ["NARANJA VALENCIA", "TANGELO"],
    "TUB_PLA_01": ["PLATANO HARTON VERDE", "PLATANO HARTON"],
    "TUB_YUC_01": ["YUCA ARMENIA", "YUCA LLANERA", "YUCA"],
    "HOR_TOM_01": ["TOMATE CHONTO", "TOMATE LARGA VIDA"],
    "AGR_PAN_01": ["PANELA REDONDA", "PANELA CUADRADA", "PANELA"],
    "AGR_CAC_01": ["CACAO SECO", "CACAO"],
}


class SipsaExtractor:
    def __init__(self) -> None:
        self.base_url = (
            "https://dane.gov.co"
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

    def obtener_enlaces_excel(self) -> list[str]:
        try:
            response = requests.get(
                self.base_url, headers=self.headers, timeout=20, verify=False
            )
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "lxml")

            enlaces_xlsx: list[str] = []
            for etiqueta_a in soup.find_all("a", href=True):
                href: str = etiqueta_a["href"]
                if href.lower().endswith((".xlsx", ".xls")):
                    url_completa = urljoin(self.base_url, href)
                    if url_completa not in enlaces_xlsx:
                        enlaces_xlsx.append(url_completa)

            logging.info(f"Enlaces Excel encontrados en SIPSA: {len(enlaces_xlsx)}")
            return enlaces_xlsx[:3]
        except Exception as e:
            logging.error(f"Error consultando portal DANE-SIPSA: {e}")
            return []

    def descargar_boletin(self, url: str) -> Path | None:
        try:
            time.sleep(1)
            nombre_archivo = url.split("/")[-1].split("?")[0]
            fecha_hoy = datetime.now().strftime("%Y%m%d")
            ruta_destino = RAW_DIR / f"SIPSA_{fecha_hoy}_{nombre_archivo}"

            if ruta_destino.exists():
                return ruta_destino

            resp = requests.get(url, headers=self.headers, timeout=30, verify=False)
            resp.raise_for_status()
            ruta_destino.write_bytes(resp.content)
            logging.info(f"Descarga SIPSA exitosa: {ruta_destino.name}")
            return ruta_destino
        except Exception as e:
            logging.error(f"Fallo descargando {url}: {e}")
            return None

    def procesar_excel_sipsa(self, ruta_excel: Path) -> pd.DataFrame:
        registros_filtrados = []
        fecha_actual = datetime.now().strftime("%Y-%m-%d")
        try:
            archivo_xl = pd.ExcelFile(ruta_excel, engine="openpyxl")
            for hoja in archivo_xl.sheet_names:
                df = archivo_xl.parse(hoja)
                if df.empty:
                    continue
                df_str = df.astype(str).apply(lambda col: col.str.upper())

                for id_prod, sinonimos in CATALOGO_MARIQUITA.items():
                    patron = "|".join(sinonimos)
                    coincidencias = df[
                        df_str.apply(
                            lambda fila: fila.str.contains(patron, regex=True).any(),
                            axis=1,
                        )
                    ].copy()

                    if not coincidencias.empty:
                        coincidencias["id_producto"] = id_prod
                        coincidencias["fuente_origen"] = "DANE_SIPSA"
                        coincidencias["fecha_extraccion"] = fecha_actual
                        registros_filtrados.append(coincidencias)

            if registros_filtrados:
                return pd.concat(registros_filtrados, ignore_index=True)
            return pd.DataFrame()
        except Exception as e:
            logging.error(f"Error procesando Excel {ruta_excel.name}: {e}")
            return pd.DataFrame()

if __name__ == "__main__":
    extractor = SipsaExtractor()
    enlaces = extractor.obtener_enlaces_excel()
    for link in enlaces:
        archivo = extractor.descargar_boletin(link)
        if archivo:
            datos = extractor.procesar_excel_sipsa(archivo)
            print(f"Registros extraídos de {archivo.name}: {len(datos)}")
