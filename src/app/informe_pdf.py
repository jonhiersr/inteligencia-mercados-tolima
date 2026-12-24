from datetime import datetime

import pandas as pd
from fpdf import FPDF

from src.app.formatos import formato_cop, formato_pct

VERDE = (22, 101, 52)
OSCURO = (30, 41, 59)
CLARO = (241, 245, 249)
GRIS = (100, 116, 139)


def _t(texto: object) -> str:
    """La fuente Helvetica del PDF solo admite latin-1."""
    return str(texto).encode("latin-1", "replace").decode("latin-1")


def _linea(pdf: FPDF, texto: str, alto: float = 6, ancho: float = 0) -> None:
    pdf.cell(ancho, alto, _t(texto), new_x="LMARGIN", new_y="NEXT")


def _par(pdf: FPDF, izquierda: str, derecha: str = "") -> None:
    pdf.cell(95, 6, _t(izquierda))
    pdf.cell(95, 6, _t(derecha), new_x="LMARGIN", new_y="NEXT")


def _seccion(pdf: FPDF, titulo: str) -> None:
    pdf.set_fill_color(*CLARO)
    pdf.set_text_color(*OSCURO)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, _t(f"  {titulo}"), fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 10)


def _encabezado_tabla(pdf: FPDF, columnas: list[tuple[str, float, str]], tam: float = 9) -> None:
    pdf.set_fill_color(*OSCURO)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", tam)
    for nombre, ancho, alineacion in columnas:
        pdf.cell(ancho, 7, _t(nombre), border=1, fill=True, align=alineacion)
    pdf.ln()
    pdf.set_text_color(*OSCURO)
    pdf.set_font("Helvetica", "", tam)


def generar_pdf_informe(
    *,
    producto: str,
    categoria: str,
    fecha_reciente: pd.Timestamp,
    unidad_local: str,
    factor_kg: float,
    precio_medio_kg: float,
    precio_empaque_local: float,
    precio_max_kg: float,
    precio_min_kg: float,
    cantidad_empaques: int,
    ingreso_bruto: float,
    costo_flete: float,
    otros_costos_pct: float,
    plaza_paridad: str,
    df_ultimo_dia: pd.DataFrame,
    df_eco: pd.DataFrame,
) -> bytes:
    """Informe ejecutivo en PDF. Los datos que la fuente no publica se muestran como N/D."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Encabezado institucional
    pdf.set_fill_color(*VERDE)
    pdf.rect(0, 0, 210, 32, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 14)
    pdf.set_xy(10, 8)
    _linea(pdf, "SISTEMA DE INTELIGENCIA DE MERCADOS AGRÍCOLAS", alto=7)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_x(10)
    _linea(pdf, "San Sebastián de Mariquita y Norte del Tolima | Proyecto de Grado UNAD")

    # Metadatos
    pdf.set_text_color(*OSCURO)
    pdf.set_y(38)
    pdf.set_font("Helvetica", "B", 10)
    _par(pdf, f"Producto: {producto}", f"Fecha último boletín: {fecha_reciente:%Y-%m-%d}")
    pdf.set_font("Helvetica", "", 10)
    _par(pdf, f"Categoría: {categoria}", f"Empaque local: {unidad_local} ({factor_kg:,.1f} kg)")
    _linea(pdf, f"Generado el: {datetime.now():%Y-%m-%d %H:%M}")
    pdf.ln(4)

    # 1. Precios de referencia
    _seccion(pdf, "1. PRECIOS DE REFERENCIA MAYORISTA")
    _par(pdf, f"Precio medio (kg): {formato_cop(precio_medio_kg)} COP",
         f"Valor {unidad_local}: {formato_cop(precio_empaque_local)} COP")
    _par(pdf, f"Calidad Extra (máx/kg): {formato_cop(precio_max_kg)} COP",
         f"Calidad Primera (mín/kg): {formato_cop(precio_min_kg)} COP")
    pdf.ln(4)

    # 2. Comparativa por plaza
    _seccion(pdf, "2. COMPARATIVA POR PLAZA MAYORISTA")
    cols = [("Plaza mayorista", 65, ""), ("Mínimo/kg", 30, "R"), ("Medio/kg", 30, "R"),
            ("Máximo/kg", 30, "R"), ("Empaque local", 35, "R")]
    _encabezado_tabla(pdf, cols)
    for _, f in df_ultimo_dia.iterrows():
        valores = [str(f["mercado"])[:32], formato_cop(f["precio_min_kg"]), formato_cop(f["precio_medio_kg"]),
                   formato_cop(f["precio_max_kg"]), formato_cop(f["precio_equivalente_local"])]
        for (_, ancho, al), v in zip(cols, valores):
            pdf.cell(ancho, 6, _t(v), border=1, align=al)
        pdf.ln()
    pdf.ln(4)

    # 3. Simulación y precio de referencia neto
    _seccion(pdf, "3. SIMULACIÓN DE VENTA Y PRECIO DE REFERENCIA NETO")
    _par(pdf, f"Carga simulada: {cantidad_empaques} und ({cantidad_empaques * factor_kg:,.1f} kg)",
         f"Valor bruto en central: {formato_cop(ingreso_bruto)} COP")
    _par(pdf, f"Flete estimado: {formato_cop(costo_flete)} COP/kg",
         f"Merma y comisión: {otros_costos_pct:.1f}% | Plaza: {plaza_paridad}"[:60])
    if not df_eco.empty:
        fila = df_eco[df_eco["nombre_comercial"] == producto]
        if not fila.empty:
            r = fila.iloc[0]
            _par(pdf, f"Precio de referencia neto: {formato_cop(r['precio_neto_paridad_finca_kg'])} COP/kg",
                 f"Precio neto por empaque: {formato_cop(r['paridad_empaque_finca_cop'])} COP")
            _par(pdf, f"Prima calidad extra: {formato_pct(r['prima_calidad_pct'], 2)}")
    pdf.ln(4)

    # 4. Matriz consolidada
    if not df_eco.empty:
        _seccion(pdf, "4. MATRIZ ECONÓMICA CONSOLIDADA (CANASTA MARIQUITA)")
        cols = [("Producto", 52, ""), ("Empaque local", 35, ""), ("Mayorista/kg", 26, "R"),
                ("Neto/kg", 26, "R"), ("Neto/empaque", 28, "R"), ("Prima extra", 23, "R")]
        _encabezado_tabla(pdf, cols, tam=8.5)
        for _, r in df_eco.iterrows():
            valores = [str(r["nombre_comercial"])[:27], str(r["unidad_local"])[:18],
                       formato_cop(r["precio_medio_prom"]), formato_cop(r["precio_neto_paridad_finca_kg"]),
                       formato_cop(r["paridad_empaque_finca_cop"]), formato_pct(r["prima_calidad_pct"], 2)]
            for (_, ancho, al), v in zip(cols, valores):
                pdf.cell(ancho, 6, _t(v), border=1, align=al)
            pdf.ln()

    pdf.ln(5)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(*GRIS)
    pdf.multi_cell(
        0, 4.5,
        _t(
            "Fuentes: DANE - SIPSA y Corporación de Abastos (Corabastos S.A.). N/D = la fuente no publica el dato. "
            "El precio de referencia neto es una estimación de ingreso neto (precio mayorista menos flete y costos "
            "estimados), no un precio garantizado. La prima por calidad solo se calcula donde la fuente "
            "publica precios por calidad."
        ),
        new_x="LMARGIN", new_y="NEXT",
    )
    return bytes(pdf.output())
