"""Carga un rango de fechas de Corabastos (PDF) y DANE-SIPSA (Excel) en la base local.

Uso:
    python cargar_historico.py --desde 2026-12-01 --hasta 2026-12-20 --limpiar-rango

Los archivos quedan en data/raw/ y no se vuelven a descargar si ya están allí.
--limpiar-rango borra lo que haya en la base entre esas fechas antes de cargar
(siempre se guarda antes un respaldo en data/database/).
"""
from __future__ import annotations

import argparse
import logging
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from src.database import db_setup
from src.extractors.corabastos_pdf import CorabastosExtractor
from src.extractors.sipsa_scraper import COLUMNAS_SALIDA, leer_matriz_ibague
from src.transform.analisis_economico import generar_reporte_economico
from src.transform.etl_mariquita import PipelineETLMariquita
from src.utils import RAW_DIR, configurar_logging, detectar_fecha, solicitar

configurar_logging()
logger = logging.getLogger("cargar_historico")

URL_SIPSA = "https://www.dane.gov.co/files/operaciones/SIPSA"
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def _descargar(url: str, ruta: Path, firma: bytes) -> str:
    """Devuelve 'ok', 'no publicado' (404) o 'error: ...'."""
    if ruta.exists():
        return "ok"
    try:
        resp = solicitar(url, timeout=60)
    except Exception as exc:
        return f"error: {type(exc).__name__}"
    if resp.status_code == 404:
        return "no publicado"
    if resp.status_code != 200 or not resp.content.startswith(firma):
        return f"error: respuesta inesperada (HTTP {resp.status_code})"
    ruta.write_bytes(resp.content)
    return "ok"


def descargar_dia(dia: date) -> dict:
    momento = datetime(dia.year, dia.month, dia.day)
    pdf = RAW_DIR / f"Boletin_diario_{dia:%Y%m%d}.pdf"
    anexo = f"anex-SIPSADiario-{dia:%d}{MESES[dia.month - 1]}{dia.year}.xlsx"
    xlsx = RAW_DIR / f"SIPSA_{anexo}"
    return {
        "fecha": dia.isoformat(),
        "pdf": pdf,
        "xlsx": xlsx,
        "corabastos": _descargar(CorabastosExtractor().construir_url_fecha(momento), pdf, b"%PDF"),
        "sipsa": _descargar(f"{URL_SIPSA}/{anexo}", xlsx, b"PK"),
    }


def leer_corabastos(ruta: Path, fecha: str) -> pd.DataFrame:
    return CorabastosExtractor().extraer_precios_desde_pdf(ruta, fecha)


def leer_sipsa_ibague(ruta: Path, fecha: str) -> pd.DataFrame | None:
    """Precios de Ibagué del anexo, o None si ese día no trae ninguno."""
    df = pd.read_excel(ruta, header=None, engine="openpyxl")
    fecha_doc = detectar_fecha(" ".join(str(v) for v in df.head(3).to_numpy().ravel() if pd.notna(v)))
    if fecha_doc != fecha:
        raise ValueError(f"{ruta.name}: la fecha interna es {fecha_doc}, se esperaba {fecha}")

    registros = leer_matriz_ibague(df, fecha)
    if registros is None:
        raise ValueError(f"{ruta.name}: el anexo no tiene el formato esperado")
    return pd.DataFrame(registros, columns=COLUMNAS_SALIDA) if registros else None


def limpiar_rango(desde: str, hasta: str) -> int:
    with db_setup.obtener_conexion() as conn:
        return conn.execute(
            "DELETE FROM historico_precios WHERE fecha_captura BETWEEN ? AND ?", (desde, hasta)
        ).rowcount


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--desde", required=True, type=date.fromisoformat, help="AAAA-MM-DD")
    ap.add_argument("--hasta", required=True, type=date.fromisoformat, help="AAAA-MM-DD (incluida)")
    ap.add_argument("--limpiar-rango", action="store_true", help="borra ese rango en la base antes de cargar")
    args = ap.parse_args()
    if args.desde > args.hasta:
        ap.error("--desde no puede ser posterior a --hasta")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    dias = [args.desde + timedelta(days=n) for n in range((args.hasta - args.desde).days + 1)]
    with ThreadPoolExecutor(4) as hilos:
        resultados = list(hilos.map(descargar_dia, dias))

    con_pdf = [r for r in resultados if r["corabastos"] == "ok"]
    with ProcessPoolExecutor(4) as procesos:  # leer cada PDF toma varios segundos
        tablas = procesos.map(leer_corabastos, [r["pdf"] for r in con_pdf], [r["fecha"] for r in con_pdf])
        for r, df in zip(con_pdf, tablas):
            r["df_corabastos"] = df
            r["corabastos"] = f"{len(df)} registros" if len(df) else "error: PDF sin registros"

    for r in resultados:
        if r["sipsa"] != "ok":
            continue
        try:
            df = leer_sipsa_ibague(r["xlsx"], r["fecha"])
        except Exception as exc:
            r["sipsa"] = f"error: {exc}"
            continue
        r["sipsa"] = "sin Ibagué ese día" if df is None else f"{len(df)} registros"
        if df is not None:
            r["df_sipsa"] = df

    print(f"\n{'Fecha':<12}{'Corabastos':<28}SIPSA Ibagué")
    for r in resultados:
        print(f"{r['fecha']:<12}{r['corabastos']:<28}{r['sipsa']}")

    if any(str(r[f]).startswith("error") for r in resultados for f in ("corabastos", "sipsa")):
        print("\nHubo errores: no se modificó la base. Corrija o vuelva a intentar.")
        return 1

    lotes = [PipelineETLMariquita.transformar_corabastos(r["df_corabastos"]) for r in con_pdf]
    lotes += [PipelineETLMariquita.transformar_sipsa(r["df_sipsa"]) for r in resultados if "df_sipsa" in r]
    lotes = [lote for lote in lotes if not lote.empty]
    if not lotes:
        print("\nNo hay datos publicados en ese rango: no se modificó la base.")
        return 1

    respaldo = None
    if db_setup.DB_PATH.exists():
        respaldo = db_setup.DB_PATH.with_name(f"precios_mariquita_respaldo_{datetime.now():%Y%m%d_%H%M%S}.db")
        shutil.copy2(db_setup.DB_PATH, respaldo)
        print(f"\nRespaldo: {respaldo}")
    try:
        pipeline = PipelineETLMariquita()
        if args.limpiar_rango:
            print(f"Registros anteriores borrados en el rango: {limpiar_rango(args.desde.isoformat(), args.hasta.isoformat())}")
        total = pipeline.cargar_datos_sqlite(pd.concat(lotes, ignore_index=True))
    except Exception:
        if respaldo:
            shutil.copy2(respaldo, db_setup.DB_PATH)
            print("Falló la carga: se restauró el respaldo.")
        raise
    pipeline.exportar_dataset_csv()
    generar_reporte_economico()
    print(f"Registros cargados: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
