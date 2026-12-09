"""Utilidades compartidas: rutas, logging, lectura de números, fechas y HTTP."""
from __future__ import annotations

import logging
import math
import re
import unicodedata
from datetime import datetime
from pathlib import Path

import requests
import urllib3

BASE_DIR = Path(__file__).resolve().parents[1]
LOG_DIR = BASE_DIR / "logs"
RAW_DIR = BASE_DIR / "data" / "raw"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36"
    )
}

logger = logging.getLogger(__name__)

_MESES = {
    "ENERO": 1, "FEBRERO": 2, "MARZO": 3, "ABRIL": 4, "MAYO": 5, "JUNIO": 6,
    "JULIO": 7, "AGOSTO": 8, "SEPTIEMBRE": 9, "SETIEMBRE": 9, "OCTUBRE": 10,
    "NOVIEMBRE": 11, "DICIEMBRE": 12,
    "ENE": 1, "FEB": 2, "MAR": 3, "ABR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AGO": 8, "SEP": 9, "SET": 9, "OCT": 10, "NOV": 11, "DIC": 12,
}


def configurar_logging() -> None:
    """Configura UNA sola vez el log del proyecto (archivo + consola)."""
    root = logging.getLogger()
    if any(getattr(h, "_mercados_tolima", False) for h in root.handlers):
        return

    formato = logging.Formatter(
        "%(asctime)s - [%(name)s] - %(levelname)s - %(message)s"
    )
    root.setLevel(logging.INFO)

    consola = logging.StreamHandler()
    consola._mercados_tolima = True  # type: ignore[attr-defined]
    consola.setFormatter(formato)
    root.addHandler(consola)

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        archivo = logging.FileHandler(LOG_DIR / "scraper_errors.log", encoding="utf-8")
        archivo._mercados_tolima = True  # type: ignore[attr-defined]
        archivo.setFormatter(formato)
        root.addHandler(archivo)
    except OSError:  # sistema de archivos de solo lectura (p. ej. algunos despliegues)
        pass


def normalizar_texto(texto: object) -> str:
    """Quita tildes, pasa a mayúsculas y colapsa espacios."""
    s = unicodedata.normalize("NFD", str(texto))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).upper().strip()


def parsear_numero(valor: object) -> float | None:
    """Convierte texto o número a float respetando el formato colombiano.

    "$2.143" -> 2143.0 | "12,5" -> 12.5 | "1.234,56" -> 1234.56 | 13000.0 -> 13000.0
    """
    if valor is None:
        return None
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return None if math.isnan(valor) else float(valor)

    s = re.sub(r"[^\d.,]", "", str(valor))
    if not re.search(r"\d", s):
        return None

    tiene_punto, tiene_coma = "." in s, "," in s
    if tiene_punto and tiene_coma:
        # El último separador que aparece es el decimal.
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif tiene_punto or tiene_coma:
        sep = "," if tiene_coma else "."
        partes = s.split(sep)
        if len(partes) > 2 or len(partes[-1]) == 3:  # separador de miles
            s = s.replace(sep, "")
        elif sep == ",":
            s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def detectar_fecha(texto: object) -> str | None:
    """Busca una fecha (ISO, dd/mm/aaaa o '5 de dic de 2026') y la devuelve como AAAA-MM-DD."""
    t = normalizar_texto(texto)

    m = re.search(r"(?<!\d)(20\d{2})[-_/.](\d{1,2})[-_/.](\d{1,2})(?!\d)", t)
    if m:
        return _fecha_valida(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    m = re.search(r"(?<!\d)(\d{1,2})[-_/.](\d{1,2})[-_/.](20\d{2})(?!\d)", t)
    if m:
        return _fecha_valida(int(m.group(3)), int(m.group(2)), int(m.group(1)))

    m = re.search(r"(?<!\d)(\d{1,2})[\s_-]*(?:DE\s+)?([A-Z]{3,10})[\s_-]*(?:DE\s+)?(20\d{2})(?!\d)", t)
    if m and m.group(2) in _MESES:
        return _fecha_valida(int(m.group(3)), _MESES[m.group(2)], int(m.group(1)))
    return None


def _fecha_valida(anio: int, mes: int, dia: int) -> str | None:
    try:
        return datetime(anio, mes, dia).strftime("%Y-%m-%d")
    except ValueError:
        return None


def solicitar(url: str, timeout: int = 25, **kwargs) -> requests.Response:
    """GET con verificación SSL; solo si el certificado falla reintenta sin verificar (y lo registra)."""
    headers = kwargs.pop("headers", HEADERS)
    try:
        return requests.get(url, headers=headers, timeout=timeout, **kwargs)
    except requests.exceptions.SSLError as exc:
        logger.warning("Certificado SSL no verificable en %s (%s). Reintentando sin verificar.", url, exc)
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        return requests.get(url, headers=headers, timeout=timeout, verify=False, **kwargs)
