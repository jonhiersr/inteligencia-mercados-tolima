import logging
import re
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
        """Extrae el enlace 'Anexo' (.xlsx) más reciente del portal DANE-SIPSA y filtra Tolima/Bogotá."""
        fecha_actual = datetime.now().strftime("%Y-%m-%d")
        try:
            resp = requests.get(
                self.url_portal, headers=self.headers, timeout=25, verify=False
            )
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")

            enlaces_anexos: list[str] = []
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                texto = a.get_text(strip=True).lower()
                if href.lower().endswith((".xlsx", ".xls")) and (
                    "anexo" in texto or "anexo" in href.lower() or "sipsa" in href.lower()
                ):
                    url_abs = urljoin(self.url_portal, href)
                    if url_abs not in enlaces_anexos:
                        enlaces_anexos.append(url_abs)

            if not enlaces_anexos:
                logging.warning("No se encontraron enlaces Excel de Anexo en DANE-SIPSA.")
                return pd.DataFrame()

            # Descargar el Anexo más reciente (primer enlace de la tabla)
            url_reciente = enlaces_anexos[0]
            nombre_archivo = url_reciente.split("/")[-1].split("?")[0]
            ruta_xl = RAW_DIR / f"SIPSA_{nombre_archivo}"

            if not ruta_xl.exists():
                r_xl = requests.get(
                    url_reciente, headers=self.headers, timeout=30, verify=False
                )
                r_xl.raise_for_status()
                ruta_xl.write_bytes(r_xl.content)
                logging.info(f"Descarga SIPSA exitosa: {nombre_archivo}")

            return self._parsear_anexo_excel(ruta_xl, fecha_actual)

        except Exception as e:
            logging.error(f"Error extrayendo Anexo DANE-SIPSA: {e}")
            return pd.DataFrame()

    def _parsear_anexo_excel(self, ruta_xl: Path, fecha_defecto: str) -> pd.DataFrame:
        registros = []
        # Extraer fecha del nombre del archivo si existe (ej. 04dic2026 o 20261204)
        fecha_archivo = fecha_defecto
        match_iso = re.search(r"(202\d)[-_]?(\d{2})[-_]?(\d{2})", ruta_xl.name)
        if match_iso:
            fecha_archivo = f"{match_iso.group(1)}-{match_iso.group(2)}-{match_iso.group(3)}"

        xl = pd.ExcelFile(ruta_xl, engine="openpyxl")
        for hoja in xl.sheet_names:
            df_raw = xl.parse(hoja, header=None)
            if df_raw.empty or len(df_raw) < 5:
                continue

            # Buscar la fila de encabezados donde aparezca "Producto" o "Mercado"
            fila_header = None
            for idx, row in df_raw.head(15).iterrows():
                fila_txt = " ".join(row.dropna().astype(str)).upper()
                if "PRODUCTO" in fila_txt and ("MERCADO" in fila_txt or "PRECIO" in fila_txt):
                    fila_header = idx
                    break

            if fila_header is None:
                continue

            df = xl.parse(hoja, header=fila_header)
            df.columns = [str(c).upper().strip() for c in df.columns]

            col_prod = next((c for c in df.columns if "PRODUCTO" in c), None)
            col_merc = next((c for c in df.columns if "MERCADO" in c or "CIUDAD" in c), None)
            col_precio = next(
                (c for c in df.columns if "PRECIO" in c or "MEDIO" in c or "PROMEDIO" in c),
                None,
            )

            if not (col_prod and col_precio):
                continue

            # Filtrar prioritariamente Ibagué (Plaza La 21)
            if col_merc:
                df_iba = df[
                    df[col_merc].astype(str).str.upper().str.contains("IBAGUE|IBAGUÉ", regex=True, na=False)
                ].copy()
                if not df_iba.empty:
                    df = df_iba

            df["prod_upper"] = df[col_prod].astype(str).str.upper().str.strip()
            df["precio_num"] = pd.to_numeric(
                df[col_precio].astype(str).str.replace(r"[^\d.]", "", regex=True),
                errors="coerce",
            )

            for id_prod, sinonimos in CATALOGO_MARIQUITA.items():
                patron = "|".join(sinonimos)
                coinc = df[df["prod_upper"].str.contains(patron, regex=True, na=False)].copy()
                coinc = coinc.dropna(subset=["precio_num"])
                coinc = coinc[(coinc["precio_num"] >= 200) & (coinc["precio_num"] <= 80000)]

                if not coinc.empty:
                    fila_top = coinc.iloc[0]
                    registros.append(
                        {
                            "fecha_extraccion": fecha_archivo,
                            "id_producto": id_prod,
                            "producto_origen": fila_top["prod_upper"],
                            "precio_medio_kg": float(fila_top["precio_num"]),
                        }
                    )

        if registros:
            df_res = pd.DataFrame(registros).drop_duplicates(subset=["id_producto"])
            logging.info(f"Anexo DANE-SIPSA procesado ({ruta_xl.name}): {len(df_res)} productos.")
            return df_res
        return pd.DataFrame()