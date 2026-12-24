import logging
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import pandas as pd
from bs4 import BeautifulSoup

from src.catalogo import clasificar_producto
from src.utils import RAW_DIR, configurar_logging, detectar_fecha, normalizar_texto, parsear_numero, solicitar

configurar_logging()
logger = logging.getLogger(__name__)

PRECIO_MIN_VALIDO = 200.0
PRECIO_MAX_VALIDO = 80000.0
HORAS_CACHE_EXCEL = 6

CIUDADES_SIPSA = (
    "ARMENIA", "BARRANQUILLA", "BOGOTA", "BUCARAMANGA", "CALI", "CARTAGENA", "CUCUTA",
    "MANIZALES", "MEDELLIN", "MONTERIA", "NEIVA", "PASTO", "PEREIRA", "POPAYAN",
    "SANTA MARTA", "SINCELEJO", "TUNJA", "VALLEDUPAR", "VILLAVICENCIO",
)

COLUMNAS_SALIDA = [
    "fecha_extraccion", "id_producto", "producto_origen",
    "precio_min_kg", "precio_max_kg", "precio_medio_kg",
]


def _es_numero(valor: object) -> bool:
    return isinstance(valor, (int, float)) and not isinstance(valor, bool) and pd.notna(valor)


def _valor_precio(valor: object) -> float | None:
    """Número válido de precio por kg (o None si está fuera de rango o no es número)."""
    num = valor if _es_numero(valor) else parsear_numero(valor)
    if num is None:
        return None
    return float(num) if PRECIO_MIN_VALIDO <= num <= PRECIO_MAX_VALIDO else None


def leer_matriz_ibague(df_raw: pd.DataFrame, fecha: str) -> list[dict] | None:
    """Lee el anexo diario del DANE: matriz de productos (filas) por ciudades (columnas).

    Cada ciudad ocupa dos columnas ("Precio" y "Var %") y la posición de Ibagué cambia según qué
    ciudades reportaron ese día, por lo que se ubica por su encabezado y nunca por posición.
    Devuelve None si la hoja no tiene este formato, y [] si lo tiene pero Ibagué no reportó.
    """
    for i in range(min(15, len(df_raw) - 1)):
        subtitulos = [normalizar_texto(v) for v in df_raw.iloc[i + 1]]
        if "PRECIO" not in subtitulos or not any(s.startswith("VAR") for s in subtitulos):
            continue

        columna = next(
            (
                j for j, ciudad in enumerate(df_raw.iloc[i])
                if "IBAGUE" in normalizar_texto(ciudad) and subtitulos[j] == "PRECIO"
            ),
            None,
        )
        if columna is None:
            return []

        registros: list[dict] = []
        for _, fila in df_raw.iloc[i + 2:].iterrows():
            clasificacion = clasificar_producto(fila.iloc[0])
            precio = _valor_precio(fila.iloc[columna])  # "n.d." -> None
            if clasificacion is None or precio is None:
                continue
            registros.append(
                {
                    "fecha_extraccion": fecha,
                    "id_producto": clasificacion[0],
                    "producto_origen": normalizar_texto(fila.iloc[0]),
                    "precio_min_kg": None,
                    "precio_max_kg": None,
                    "precio_medio_kg": precio,
                }
            )
        return registros
    return None


class SipsaExtractor:
    def __init__(self) -> None:
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        self.url_portal = (
            "https://www.dane.gov.co/index.php/estadisticas-por-tema/"
            "agropecuario/sistema-de-informacion-de-precios-sipsa/"
            "componente-precios-mayoristas"
        )

    # ------------------------------------------------------------------ descarga
    def descargar_datos_sipsa(self) -> pd.DataFrame:
        """Descarga los primeros anexos Excel del DANE-SIPSA y devuelve los precios de Ibagué."""
        fecha_defecto = datetime.now().strftime("%Y-%m-%d")
        try:
            resp = solicitar(self.url_portal, timeout=25)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")

            enlaces: list[str] = []
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                if ".xlsx" in href.lower() or ".xls" in href.lower():
                    url_abs = urljoin(self.url_portal, href)
                    if url_abs not in enlaces:
                        enlaces.append(url_abs)

            if not enlaces:
                logger.warning("No se encontraron enlaces Excel en el portal DANE-SIPSA.")
                return pd.DataFrame(columns=COLUMNAS_SALIDA)

            for url_xl in enlaces[:3]:
                nombre = url_xl.split("/")[-1].split("?")[0]
                ruta_xl = RAW_DIR / f"SIPSA_{nombre}"

                if not self._cache_vigente(ruta_xl):
                    r_xl = solicitar(url_xl, timeout=30)
                    r_xl.raise_for_status()
                    ruta_xl.write_bytes(r_xl.content)
                    logger.info("Descarga SIPSA exitosa: %s", nombre)

                df = self._parsear_excel_sipsa(ruta_xl, fecha_defecto)
                if not df.empty:
                    return df

            return pd.DataFrame(columns=COLUMNAS_SALIDA)
        except Exception:
            logger.exception("Error extrayendo datos DANE-SIPSA")
            return pd.DataFrame(columns=COLUMNAS_SALIDA)

    @staticmethod
    def _cache_vigente(ruta: Path) -> bool:
        """El DANE puede reemplazar un anexo conservando el nombre: no confiamos en caches viejos."""
        if not ruta.exists():
            return False
        return (time.time() - ruta.stat().st_mtime) < HORAS_CACHE_EXCEL * 3600

    # ------------------------------------------------------------------- parseo
    def _parsear_excel_sipsa(self, ruta_xl: Path, fecha_defecto: str) -> pd.DataFrame:
        registros: list[dict] = []
        fecha_archivo = detectar_fecha(ruta_xl.name)
        hojas = pd.read_excel(ruta_xl, sheet_name=None, header=None, engine="openpyxl")

        for hoja, df_raw in hojas.items():
            if df_raw.empty or len(df_raw) < 5:
                continue

            fecha_hoja = fecha_archivo or detectar_fecha(
                " ".join(str(v) for v in df_raw.head(12).to_numpy().ravel() if pd.notna(v))
            )
            if fecha_hoja is None:
                logger.warning(
                    "SIPSA %s/%s: no se encontró la fecha del anexo; se usa la de descarga (%s).",
                    ruta_xl.name, hoja, fecha_defecto,
                )
            fecha = fecha_hoja or fecha_defecto

            matriz = leer_matriz_ibague(df_raw, fecha)
            if matriz is None:
                registros.extend(self._parsear_hoja(df_raw, fecha))
            else:
                if not matriz:
                    logger.info("SIPSA %s: el anexo no trae precios de Ibagué para el catálogo.", ruta_xl.name)
                registros.extend(matriz)

        if not registros:
            return pd.DataFrame(columns=COLUMNAS_SALIDA)

        df_res = pd.DataFrame(registros, columns=COLUMNAS_SALIDA).drop_duplicates(
            subset=["fecha_extraccion", "id_producto", "producto_origen"]
        )
        logger.info("Anexo DANE-SIPSA procesado (%s): %d registros.", ruta_xl.name, len(df_res))
        return df_res.reset_index(drop=True)

    def _parsear_hoja(self, df_raw: pd.DataFrame, fecha: str) -> list[dict]:
        col_mercado = self._detectar_columna_mercado(df_raw)
        roles = self._detectar_roles_precio(df_raw)
        en_seccion_ibague = False
        registros: list[dict] = []

        for _, fila in df_raw.iterrows():
            valores = [v for v in fila if pd.notna(v) and str(v).strip() != ""]
            if not valores:
                continue
            fila_norm = normalizar_texto(" ".join(str(v) for v in valores))

            if col_mercado is not None:
                # Con columna explícita solo se aceptan filas de Ibagué (Bogotá se cubre con Corabastos).
                if col_mercado >= len(fila) or "IBAGUE" not in normalizar_texto(fila.iloc[col_mercado]):
                    continue
            else:
                if "IBAGUE" in fila_norm or "LA 21" in fila_norm:
                    en_seccion_ibague = True
                    continue
                if len(valores) <= 3 and any(c in fila_norm for c in CIUDADES_SIPSA):
                    en_seccion_ibague = False
                    continue
                if not en_seccion_ibague:
                    continue

            clasificacion = clasificar_producto(fila_norm)
            if clasificacion is None:
                continue
            id_producto, _ = clasificacion

            precios = self._extraer_precios(fila, roles)
            if precios["precio_medio_kg"] is None:
                continue

            nombre = next(
                (normalizar_texto(v) for v in valores if isinstance(v, str) and clasificar_producto(v)),
                fila_norm,
            )
            registros.append(
                {
                    "fecha_extraccion": fecha,
                    "id_producto": id_producto,
                    "producto_origen": nombre,
                    **precios,
                }
            )
        return registros

    @staticmethod
    def _detectar_columna_mercado(df_raw: pd.DataFrame) -> int | None:
        for _, fila in df_raw.head(15).iterrows():
            for idx, val in enumerate(fila):
                if normalizar_texto(val) in ("MERCADO", "CIUDAD", "FUENTE", "PLAZA"):
                    return idx
        return None

    @staticmethod
    def _detectar_roles_precio(df_raw: pd.DataFrame) -> dict[str, int]:
        """Busca en el encabezado qué columna es mínimo, máximo y medio/promedio."""
        for _, fila in df_raw.head(40).iterrows():
            roles: dict[str, int] = {}
            for idx, val in enumerate(fila):
                if not isinstance(val, str):
                    continue
                v = normalizar_texto(val)
                if "MINIM" in v:
                    roles.setdefault("min", idx)
                elif "MAXIM" in v:
                    roles.setdefault("max", idx)
                elif "MEDIO" in v or "PROMEDIO" in v:
                    roles.setdefault("medio", idx)
            if roles:
                return roles
        return {}

    @staticmethod
    def _extraer_precios(fila: pd.Series, roles: dict[str, int]) -> dict[str, float | None]:
        """Lee mín/máx/medio por encabezado; si no hay encabezado, solo se confía en el último número.

        Nunca se inventan mínimos ni máximos: si el anexo no los trae, quedan en None.
        """
        def leer(rol: str) -> float | None:
            idx = roles.get(rol)
            if idx is None or idx >= len(fila):
                return None
            return _valor_precio(fila.iloc[idx])

        p_min, p_max, p_medio = leer("min"), leer("max"), leer("medio")
        if p_medio is None and p_min is not None and p_max is not None:
            p_medio = round((p_min + p_max) / 2, 2)

        if p_medio is None and not roles:
            numeros = [n for n in (_valor_precio(v) for v in fila) if n is not None]
            if numeros:
                p_medio = numeros[-1]  # heurística: el precio promedio suele ser el último valor

        return {"precio_min_kg": p_min, "precio_max_kg": p_max, "precio_medio_kg": p_medio}
