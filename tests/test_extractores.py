import tempfile
from pathlib import Path

import pandas as pd

from src.extractors.corabastos_pdf import CorabastosExtractor
from src.extractors.sipsa_scraper import SipsaExtractor


def test_corabastos_fila_calcula_rango_y_medio():
    ext = CorabastosExtractor()
    fila = ["PAPAYA MARADOL", "CANASTILLA", "18", "KG", "$ 38.000", "$ 36.000", "$ 2.111", "ESTABLE"]
    r = ext._procesar_fila_tabla(fila, "PAPAYA MARADOL", "2026-12-04")
    assert r["id_producto"] == "FRU_PAP_01"
    assert r["precio_max_kg"] == round(38000 / 18, 2)
    assert r["precio_min_kg"] == 2000.0
    assert r["precio_min_kg"] < r["precio_medio_kg"] < r["precio_max_kg"]  # el medio ya no copia al máximo


def test_corabastos_cantidad_decimal_no_se_infla():
    ext = CorabastosExtractor()
    fila = ["MANGOSTINO", "CAJA", "2,5", "KG", "$ 25.000", "$ 20.000", "$ 10.000", "ESTABLE"]
    r = ext._procesar_fila_tabla(fila, "MANGOSTINO", "2026-12-04")
    assert r["precio_max_kg"] == 10000.0  # 25.000 / 2,5 (antes dividía entre 25)


def test_corabastos_linea_texto_no_inventa_rango():
    ext = CorabastosExtractor()
    r = ext._procesar_linea_texto("YUCA ARMENIA $ 70.000 $ 65.000 $ 2.333 ESTABLE", "2026-12-04")
    assert r["precio_medio_kg"] == 2333.0
    assert r["precio_min_kg"] is None and r["precio_max_kg"] is None


def _excel_sipsa(ruta: Path, con_encabezado: bool) -> None:
    filas = [
        ["Anexo SIPSA - precios mayoristas", None, None, None, None],
        ["Fecha: 5 de diciembre de 2026", None, None, None, None],
        [None] * 5,
        ["Producto", "Precio mínimo", "Precio máximo", "Precio medio", None],
        ["Bogotá, Corabastos", None, None, None, None],
        ["Aguacate Hass", 9000, 11000, 10000, None],
        ["Ibagué, Plaza La 21", None, None, None, None],
        ["Aguacate Hass", 8000, 10000, 9000, None],
        ["Aguacate papelillo", 4000, 5000, 4500, None],
        ["Cebolla cabezona", 2000, 2500, 2250, None],
        ["Limón Tahití", 3000, 3500, 3250, None],
        ["Medellín, Plaza Minorista", None, None, None, None],
        ["Yuca", 1500, 1800, 1650, None],
    ]
    if not con_encabezado:
        filas[3] = ["Producto", None, None, None, None]
        for f in filas[5:]:
            if isinstance(f[1], (int, float)):
                f[1], f[2], f[3] = None, None, f[3]
                f[4] = f[3]
    pd.DataFrame(filas).to_excel(ruta, header=False, index=False)


def test_sipsa_con_encabezado_lee_min_max_reales_y_solo_ibague():
    with tempfile.TemporaryDirectory() as d:
        ruta = Path(d) / "Anexo.xlsx"
        _excel_sipsa(ruta, con_encabezado=True)
        df = SipsaExtractor()._parsear_excel_sipsa(ruta, "2000-01-01")
    assert set(df["id_producto"]) == {"FRU_AGU_02", "FRU_AGU_01", "FRU_LIM_01"}  # sin Bogotá ni Medellín
    assert (df["fecha_extraccion"] == "2026-12-05").all()  # fecha real del anexo, no la de hoy
    hass = df[df["id_producto"] == "FRU_AGU_02"].iloc[0]
    assert (hass["precio_min_kg"], hass["precio_medio_kg"], hass["precio_max_kg"]) == (8000, 9000, 10000)


def test_sipsa_sin_encabezado_no_inventa_min_max():
    with tempfile.TemporaryDirectory() as d:
        ruta = Path(d) / "Anexo.xlsx"
        _excel_sipsa(ruta, con_encabezado=False)
        df = SipsaExtractor()._parsear_excel_sipsa(ruta, "2000-01-01")
    assert not df.empty
    assert df["precio_min_kg"].isna().all() and df["precio_max_kg"].isna().all()
