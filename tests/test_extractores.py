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


def test_corabastos_texto_real_panela_pagina_4():
    """Línea real del boletín del 4-dic-2026 que la extracción por tablas no capturaba."""
    ext = CorabastosExtractor()
    r = ext._procesar_linea_texto("PANELA CAJA 20 CAJA $90,000 $90,000 $4,500 ESTABLE", "2026-12-04")
    assert r["id_producto"] == "AGR_PAN_01"
    assert (r["precio_min_kg"], r["precio_max_kg"], r["precio_medio_kg"]) == (4500.0, 4500.0, 4500.0)
    assert r["producto_origen"] == "PANELA" and r["variacion_dia"] == "Estable"


def test_corabastos_texto_real_aguacate_hass_pagina_7():
    ext = CorabastosExtractor()
    linea = "AGUACATE HASS X TONELADA TONELADA 1000 TONELADA $7,000,000 $6,500,000 $7,000 ESTABLE"
    r = ext._procesar_linea_texto(linea, "2026-12-04")
    assert r["id_producto"] == "FRU_AGU_02"
    assert (r["precio_min_kg"], r["precio_max_kg"], r["precio_medio_kg"]) == (6500.0, 7000.0, 6750.0)


def test_corabastos_texto_nombre_partido_en_dos_lineas():
    ext = CorabastosExtractor()
    texto = "AGUACATE PIELES VERDES X\nTONELADA TONELADA 1000 TONELADA $7,000,000 $6,500,000 $7,000 ESTABLE"
    registros = ext._procesar_texto_pagina(texto, "2026-12-04")
    assert len(registros) == 1 and registros[0]["id_producto"] == "FRU_AGU_01"


def test_corabastos_texto_ignora_lineas_sin_interes():
    ext = CorabastosExtractor()
    texto = "BOLETIN DIARIO DE PRECIOS\nCEBOLLA CABEZONA BULTO 50 BULTO $100,000 $95,000 $2,000 ESTABLE\nNARANJA ARMENIA BULTO 50 BULTO $90,000 $85,000 $1,800 ESTABLE"
    assert ext._procesar_texto_pagina(texto, "2026-12-04") == []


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


def _excel_sipsa_matriz(ruta: Path, con_ibague: bool) -> None:
    """Formato real del anexo diario (valores del 4-dic-2026): ciudades en columnas."""
    filas = [
        [None] * 7,
        ["Viernes 4 de diciembre de 2026"] + [None] * 6,
        ["Precio $/Kg", "Cúcuta, Cenabastos", None, "Ibagué, \nLa 21", None, "Villavicencio, CAV", None],
        [None, "Precio", "Var %", "Precio", "Var %", "Precio", "Var %"],
        ["Frutas frescas"] + [None] * 6,
        ["Limón común", 5417, -0.06, 2143, 0.1, 3950, 0.03],
        ["Papaya Maradol", 2792, 0.16, "n.d.", "n.d.", 2025, -0.05],
        ["Plátano hartón verde", 3875, -0.01, 2350, -0.01, 3280, 0.04],
    ]
    if not con_ibague:
        filas = [f[:3] + f[5:] for f in filas]
    pd.DataFrame(filas).to_excel(ruta, header=False, index=False)


def test_sipsa_matriz_lee_la_columna_de_ibague_y_no_la_ultima():
    with tempfile.TemporaryDirectory() as d:
        ruta = Path(d) / "Anexo.xlsx"
        _excel_sipsa_matriz(ruta, con_ibague=True)
        df = SipsaExtractor()._parsear_excel_sipsa(ruta, "2000-01-01")
    # La papaya es "n.d." en Ibagué: no se toma el precio de otra ciudad.
    assert dict(zip(df["producto_origen"], df["precio_medio_kg"])) == {
        "LIMON COMUN": 2143, "PLATANO HARTON VERDE": 2350,
    }
    assert (df["fecha_extraccion"] == "2026-12-04").all()


def test_sipsa_matriz_sin_ibague_no_carga_otra_ciudad():
    with tempfile.TemporaryDirectory() as d:
        ruta = Path(d) / "Anexo.xlsx"
        _excel_sipsa_matriz(ruta, con_ibague=False)
        df = SipsaExtractor()._parsear_excel_sipsa(ruta, "2000-01-01")
    assert df.empty


def test_corabastos_fila_real_aguacate_pieles_verdes_por_tonelada():
    """Fila real del boletín: cantidad 1000 (kg) y precios con coma como separador de miles."""
    ext = CorabastosExtractor()
    fila = ['AGUACATE PIELES VERDES X\nTONELADA', None, None, 'TONELADA', None, None, '1000', None, None,
            'TONELADA', None, None, '$7,000,000', None, None, '$6,500,000', None, None, '$7,000', None, None,
            'Estable', None, None]
    nombre = " ".join(str(fila[0]).split()).upper()
    r = ext._procesar_fila_tabla(fila, nombre, "2026-12-05")
    assert r["id_producto"] == "FRU_AGU_01"
    assert (r["precio_min_kg"], r["precio_max_kg"], r["precio_medio_kg"]) == (6500.0, 7000.0, 6750.0)
    assert r["variacion_dia"] == "Estable"
