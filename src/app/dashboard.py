import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(
    page_title="Inteligencia de Mercados - Mariquita",
    page_icon="🌱",
    layout="wide",
    initial_sidebar_state="collapsed",
)

BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.database.db_setup import inicializar_base_datos
from src.transform.analisis_economico import obtener_indicadores_economicos
from src.transform.etl_mariquita import PipelineETLMariquita
from fpdf import FPDF

DB_PATH = BASE_DIR / "data" / "database" / "precios_mariquita.db"


@st.cache_data(ttl=600)
def cargar_datos_mercado() -> pd.DataFrame:
    """Consulta la base de datos SQLite uniendo hechos con tablas dimensionales."""
    if not DB_PATH.exists():
        return pd.DataFrame()

    query = """
    SELECT
        h.fecha_captura,
        p.id_producto,
        p.nombre_comercial,
        p.categoria_economica,
        p.unidad_local,
        p.factor_conversion_kg,
        m.nombre_plaza AS mercado,
        m.distancia_mariquita_km,
        h.producto_origen,
        h.presentacion_origen,
        h.precio_min_kg,
        h.precio_medio_kg,
        h.precio_max_kg,
        h.precio_equivalente_local,
        h.variacion_dia,
        h.fuente_origen
    FROM historico_precios h
    JOIN productos p ON h.id_producto = p.id_producto
    JOIN mercados m ON h.id_mercado = m.id_mercado
    ORDER BY h.fecha_captura DESC;
    """
    with sqlite3.connect(DB_PATH) as conn:
        df = pd.read_sql_query(query, conn)

    if not df.empty:
        df["fecha_captura"] = pd.to_datetime(df["fecha_captura"])
    return df


def formato_cop(valor: float) -> str:
    """Formatea valores numéricos a pesos colombianos sin decimales."""
    if pd.isna(valor):
        return "$0"
    return f"${valor:,.0f}".replace(",", ".")


def generar_texto_informe(
    prod_seleccionado: str,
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
    costo_flete: int,
    df_ultimo_dia: pd.DataFrame,
    df_eco: pd.DataFrame,
) -> str:
    """Construye un informe ejecutivo descargable con toda la información presentada."""
    fecha_generacion = datetime.now().strftime("%Y-%m-%d %H:%M")
    lineas = [
        "=========================================================================",
        "SISTEMA DE INTELIGENCIA DE MERCADOS AGRÍCOLAS - NORTE DEL TOLIMA",
        "INFORME EJECUTIVO DE PRECIOS MAYORISTAS Y PARIDAD EN FINCA",
        "San Sebastián de Mariquita, Tolima | Proyecto de Grado UNAD",
        "=========================================================================",
        f"Fecha y hora de generación : {fecha_generacion}",
        f"Fecha último boletín       : {fecha_reciente.strftime('%Y-%m-%d')}",
        f"Categoría Económica        : {categoria}",
        f"Producto Consultado        : {prod_seleccionado}",
        f"Empaque Estándar Local     : {unidad_local} ({factor_kg:,.1f} kg)",
        "",
        "-------------------------------------------------------------------------",
        "1. RESUMEN DE PRECIOS DE REFERENCIA MAYORISTA",
        "-------------------------------------------------------------------------",
        f"* Precio Medio Mayorista (Kg)     : {formato_cop(precio_medio_kg)} COP",
        f"* Valor Equivalente Empaque Local : {formato_cop(precio_empaque_local)} COP ({unidad_local})",
        f"* Calidad Extra (Máximo/Kg)       : {formato_cop(precio_max_kg)} COP",
        f"* Calidad Primera (Mínimo/Kg)     : {formato_cop(precio_min_kg)} COP",
        "",
        "-------------------------------------------------------------------------",
        "2. COMPARATIVA POR PLAZA MAYORISTA",
        "-------------------------------------------------------------------------",
    ]

    for _, row in df_ultimo_dia.iterrows():
        lineas.append(
            f"* {row['mercado']} ({row['fuente_origen']}): "
            f"Mín {formato_cop(row['precio_min_kg'])} | "
            f"Medio {formato_cop(row['precio_medio_kg'])} | "
            f"Máx {formato_cop(row['precio_max_kg'])} /kg "
            f"-> Empaque: {formato_cop(row['precio_equivalente_local'])}"
        )

    lineas.extend(
        [
            "",
            "-------------------------------------------------------------------------",
            "3. SIMULACIÓN DE VENTA Y PARIDAD EN FINCA (MARIQUITA)",
            "-------------------------------------------------------------------------",
            f"* Carga simulada                  : {cantidad_empaques} unidades ({cantidad_empaques * factor_kg:,.1f} kg)",
            f"* Valor bruto en central          : {formato_cop(ingreso_bruto)} COP",
            f"* Costo estimado de flete         : {formato_cop(costo_flete)} COP/kg",
        ]
    )

    if not df_eco.empty:
        fila_prod = df_eco[df_eco["nombre_comercial"] == prod_seleccionado]
        if not fila_prod.empty:
            p_finca_kg = fila_prod["precio_neto_paridad_finca_kg"].iloc[0]
            p_finca_emp = fila_prod["paridad_empaque_finca_cop"].iloc[0]
            prima = fila_prod["prima_calidad_pct"].iloc[0]
            lineas.extend(
                [
                    f"* Precio Piso Justo en Finca (Kg) : {formato_cop(p_finca_kg)} COP",
                    f"* Paridad Empaque en Finca        : {formato_cop(p_finca_emp)} COP ({unidad_local})",
                    f"* Prima por Calidad Extra         : +{prima:.2f}%",
                ]
            )

        lineas.extend(
            [
                "",
                "-------------------------------------------------------------------------",
                "4. MATRIZ ECONÓMICA CONSOLIDADA (TODOS LOS PRODUCTOS)",
                "-------------------------------------------------------------------------",
            ]
        )
        for _, r in df_eco.iterrows():
            lineas.append(
                f"- {r['nombre_comercial']} [{r['unidad_local']}]: "
                f"Mayorista {formato_cop(r['precio_medio_prom'])}/kg | "
                f"Paridad Finca {formato_cop(r['precio_neto_paridad_finca_kg'])}/kg "
                f"({formato_cop(r['paridad_empaque_finca_cop'])}/empaque) | "
                f"Prima Calidad +{r['prima_calidad_pct']:.2f}%"
            )

    lineas.extend(
        [
            "",
            "=========================================================================",
            "Fuentes oficiales: DANE - SIPSA y Corporación de Abastos (Corabastos S.A.)",
            "=========================================================================",
        ]
    )
    return "\n".join(lineas)

def generar_pdf_informe(
    prod_seleccionado: str,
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
    costo_flete: int,
    df_ultimo_dia: pd.DataFrame,
    df_eco: pd.DataFrame,
) -> bytes:
    """Construye un informe ejecutivo en PDF institucional listo para descargar."""

    def limpiar_latin1(texto: str) -> str:
        return str(texto).encode("latin-1", "replace").decode("latin-1")

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Encabezado institucional
    pdf.set_fill_color(22, 101, 52)  # Verde institucional oscuro
    pdf.rect(0, 0, 210, 32, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 14)
    pdf.set_xy(10, 8)
    pdf.cell(0, 7, limpiar_latin1("SISTEMA DE INTELIGENCIA DE MERCADOS AGRÍCOLAS"), ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_x(10)
    pdf.cell(
        0,
        6,
        limpiar_latin1(
            "San Sebastián de Mariquita y Norte del Tolima | Proyecto de Grado UNAD"
        ),
        ln=True,
    )

    # Metadatos del reporte
    pdf.set_text_color(30, 41, 59)
    pdf.set_y(38)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(95, 6, limpiar_latin1(f"Producto Consultado: {prod_seleccionado}"))
    pdf.cell(
        95,
        6,
        limpiar_latin1(f"Fecha Último Boletín: {fecha_reciente.strftime('%Y-%m-%d')}"),
        ln=True,
    )
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(95, 6, limpiar_latin1(f"Categoría: {categoria}"))
    pdf.cell(
        95,
        6,
        limpiar_latin1(f"Empaque Local: {unidad_local} ({factor_kg:,.1f} kg)"),
        ln=True,
    )
    pdf.cell(
        0,
        6,
        limpiar_latin1(f"Generado el: {datetime.now().strftime('%Y-%m-%d %H:%M')}"),
        ln=True,
    )
    pdf.ln(4)

    # Sección 1: Precios de Referencia
    pdf.set_fill_color(241, 245, 249)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, limpiar_latin1("  1. PRECIOS DE REFERENCIA MAYORISTA"), fill=True, ln=True)
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(95, 6, limpiar_latin1(f"Precio Medio (Kg): {formato_cop(precio_medio_kg)} COP"))
    pdf.cell(
        95,
        6,
        limpiar_latin1(f"Valor {unidad_local}: {formato_cop(precio_empaque_local)} COP"),
        ln=True,
    )
    pdf.cell(95, 6, limpiar_latin1(f"Calidad Extra (Máx/Kg): {formato_cop(precio_max_kg)} COP"))
    pdf.cell(
        95,
        6,
        limpiar_latin1(f"Calidad Primera (Mín/Kg): {formato_cop(precio_min_kg)} COP"),
        ln=True,
    )
    pdf.ln(4)

    # Sección 2: Comparativa por Plaza Mayorista
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 8, limpiar_latin1("  2. COMPARATIVA POR PLAZA MAYORISTA"), fill=True, ln=True)
    pdf.ln(2)

    # Cabecera tabla plazas
    pdf.set_fill_color(30, 41, 59)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(65, 7, limpiar_latin1("Plaza Mayorista"), border=1, fill=True)
    pdf.cell(30, 7, limpiar_latin1("Mínimo/Kg"), border=1, fill=True, align="R")
    pdf.cell(30, 7, limpiar_latin1("Medio/Kg"), border=1, fill=True, align="R")
    pdf.cell(30, 7, limpiar_latin1("Máximo/Kg"), border=1, fill=True, align="R")
    pdf.cell(35, 7, limpiar_latin1("Empaque Local"), border=1, fill=True, align="R")
    pdf.ln()

    pdf.set_text_color(30, 41, 59)
    pdf.set_font("Helvetica", "", 9)
    for _, row in df_ultimo_dia.iterrows():
        pdf.cell(65, 6, limpiar_latin1(str(row["mercado"])[:32]), border=1)
        pdf.cell(30, 6, formato_cop(row["precio_min_kg"]), border=1, align="R")
        pdf.cell(30, 6, formato_cop(row["precio_medio_kg"]), border=1, align="R")
        pdf.cell(30, 6, formato_cop(row["precio_max_kg"]), border=1, align="R")
        pdf.cell(35, 6, formato_cop(row["precio_equivalente_local"]), border=1, align="R")
        pdf.ln()
    pdf.ln(4)

    # Sección 3: Simulación de Venta y Paridad en Finca
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(
        0,
        8,
        limpiar_latin1("  3. SIMULACIÓN DE VENTA Y PARIDAD EN FINCA (MARIQUITA)"),
        fill=True,
        ln=True,
    )
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(
        95,
        6,
        limpiar_latin1(
            f"Carga simulada: {cantidad_empaques} und ({cantidad_empaques * factor_kg:,.1f} kg)"
        ),
    )
    pdf.cell(
        95,
        6,
        limpiar_latin1(f"Ingreso bruto en central: {formato_cop(ingreso_bruto)} COP"),
        ln=True,
    )
    pdf.cell(95, 6, limpiar_latin1(f"Flete estimado: {formato_cop(costo_flete)} COP/kg"))

    if not df_eco.empty:
        fila_prod = df_eco[df_eco["nombre_comercial"] == prod_seleccionado]
        if not fila_prod.empty:
            p_finca_kg = fila_prod["precio_neto_paridad_finca_kg"].iloc[0]
            p_finca_emp = fila_prod["paridad_empaque_finca_cop"].iloc[0]
            prima = fila_prod["prima_calidad_pct"].iloc[0]
            pdf.cell(
                95,
                6,
                limpiar_latin1(f"Precio Piso Finca: {formato_cop(p_finca_kg)} COP/kg"),
                ln=True,
            )
            pdf.cell(
                95,
                6,
                limpiar_latin1(f"Paridad Empaque Finca: {formato_cop(p_finca_emp)} COP"),
            )
            pdf.cell(95, 6, limpiar_latin1(f"Prima Calidad Extra: +{prima:.2f}%"), ln=True)
        else:
            pdf.ln()

        pdf.ln(4)
        # Sección 4: Matriz Económica Consolidada
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(
            0,
            8,
            limpiar_latin1("  4. MATRIZ ECONÓMICA CONSOLIDADA (CANASTA MARIQUITA)"),
            fill=True,
            ln=True,
        )
        pdf.ln(2)

        pdf.set_fill_color(30, 41, 59)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.cell(52, 7, limpiar_latin1("Producto"), border=1, fill=True)
        pdf.cell(35, 7, limpiar_latin1("Empaque Local"), border=1, fill=True)
        pdf.cell(26, 7, limpiar_latin1("Mayorista/Kg"), border=1, fill=True, align="R")
        pdf.cell(26, 7, limpiar_latin1("Finca/Kg"), border=1, fill=True, align="R")
        pdf.cell(28, 7, limpiar_latin1("Finca/Empaque"), border=1, fill=True, align="R")
        pdf.cell(23, 7, limpiar_latin1("Prima Extra"), border=1, fill=True, align="R")
        pdf.ln()

        pdf.set_text_color(30, 41, 59)
        pdf.set_font("Helvetica", "", 8.5)
        for _, r in df_eco.iterrows():
            pdf.cell(52, 6, limpiar_latin1(str(r["nombre_comercial"])[:27]), border=1)
            pdf.cell(35, 6, limpiar_latin1(str(r["unidad_local"])[:18]), border=1)
            pdf.cell(26, 6, formato_cop(r["precio_medio_prom"]), border=1, align="R")
            pdf.cell(26, 6, formato_cop(r["precio_neto_paridad_finca_kg"]), border=1, align="R")
            pdf.cell(28, 6, formato_cop(r["paridad_empaque_finca_cop"]), border=1, align="R")
            pdf.cell(23, 6, f"+{r['prima_calidad_pct']:.2f}%", border=1, align="R")
            pdf.ln()

    pdf.ln(5)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(
        0,
        5,
        limpiar_latin1(
            "Fuentes oficiales: DANE - SIPSA y Corporación de Abastos (Corabastos S.A.). "
            "Herramienta de apoyo comercial para productores rurales."
        ),
        ln=True,
    )

    return bytes(pdf.output())


def main() -> None:
    st.title("🌱 Inteligencia de Mercados Agrícolas")
    st.caption(
        "Monitoreo de precios mayoristas y equivalencias comerciales para "
        "**San Sebastián de Mariquita y el Norte del Tolima** | Proyecto de Grado UNAD"
    )

    df = cargar_datos_mercado()

    if df.empty:
        with st.spinner("Inicializando base de datos y descargando precios actuales..."):
            inicializar_base_datos()
            etl = PipelineETLMariquita()
            etl.ejecutar_pipeline_completo()
            st.cache_data.clear()
            df = cargar_datos_mercado()

    # --- SECCIÓN 1: FILTROS INTERACTIVOS ---
    st.markdown("### 1. Selección de Producto Agropecuario")
    col_f1, col_f2 = st.columns(2)

    with col_f1:
        categorias = ["Todas"] + sorted(df["categoria_economica"].unique().tolist())
        cat_seleccionada = st.selectbox("Categoría Económica:", categorias)

    df_filtrado = (
        df if cat_seleccionada == "Todas" else df[df["categoria_economica"] == cat_seleccionada]
    )

    with col_f2:
        productos = sorted(df_filtrado["nombre_comercial"].unique().tolist())
        prod_seleccionado = st.selectbox("Producto Agrícola:", productos)

    df_prod = df_filtrado[df_filtrado["nombre_comercial"] == prod_seleccionado].copy()

    # Obtener el último registro disponible POR CADA MERCADO
    idx_ultimos = df_prod.groupby("mercado")["fecha_captura"].idxmax()
    df_ultimo_dia = df_prod.loc[idx_ultimos].sort_values("mercado").copy()
    fecha_reciente = df_ultimo_dia["fecha_captura"].max()

    unidad_local = df_ultimo_dia["unidad_local"].iloc[0]
    factor_kg = df_ultimo_dia["factor_conversion_kg"].iloc[0]
    plazas_activas = " vs. ".join(df_ultimo_dia["mercado"].unique())

    st.info(
        f"📅 **Último reporte:** {fecha_reciente.strftime('%Y-%m-%d')} | "
        f"🏪 **Plazas comparadas:** {plazas_activas} | "
        f"📦 **Empaque Mariquita:** {unidad_local}"
    )

    # --- SECCIÓN 2: INDICADORES CLAVE (KPIs) ---
    st.markdown("### 2. Precios de Referencia Mayorista")
    precio_medio_kg = df_ultimo_dia["precio_medio_kg"].mean()
    precio_max_kg = df_ultimo_dia["precio_max_kg"].max()
    precio_min_kg = df_ultimo_dia["precio_min_kg"].min()
    precio_empaque_local = df_ultimo_dia["precio_equivalente_local"].mean()

    kpi1, kpi2, kpi3, kpi4 = st.columns(4)
    kpi1.metric(
        label="Precio Medio (Kg)",
        value=formato_cop(precio_medio_kg),
        help="Promedio transado por kilogramo en centrales mayoristas",
    )
    kpi2.metric(
        label=f"Valor {unidad_local}",
        value=formato_cop(precio_empaque_local),
        delta="Referencia Mariquita",
        delta_color="normal",
        help=f"Equivalente calculado a {factor_kg} kg por empaque local",
    )
    kpi3.metric(
        label="Calidad Extra (Máx/Kg)",
        value=formato_cop(precio_max_kg),
    )
    kpi4.metric(
        label="Calidad Primera (Mín/Kg)",
        value=formato_cop(precio_min_kg),
    )

    st.divider()

        # --- SECCIÓN 3: SIMULADOR DE NEGOCIACIÓN PARA EL AGRICULTOR ---
    st.markdown("### 3. Calculadora de Venta para el Productor")
    col_sim1, col_sim2 = st.columns([1, 2])

    with col_sim1:
        cantidad_empaques = st.number_input(
            f"Cantidad de unidades ({unidad_local}):",
            min_value=1,
            max_value=500,
            value=10,
            step=1,
        )

    with col_sim2:
        peso_total_kg = cantidad_empaques * factor_kg
        ingreso_bruto_central = peso_total_kg * precio_medio_kg
        st.success(
            f"📦 **Carga total:** {peso_total_kg:,.1f} kg  \n"
            f"💰 **Valor bruto estimado en Central Mayorista:** **{formato_cop(ingreso_bruto_central)} COP**  \n"
            f"*(Utiliza este valor como techo de referencia al negociar en finca o en la Plaza de Mariquita)*"
        )

    st.divider()

    # --- SECCIÓN 4: ANÁLISIS VISUAL Y COMPARATIVO ---
    st.markdown("### 4. Comportamiento por Plaza y Tendencia")
    tab1, tab2 = st.tabs(["📊 Comparativa por Mercado", "📈 Serie Histórica"])

    with tab1:
        if len(df_ultimo_dia) > 1:
            cols_plazas = st.columns(len(df_ultimo_dia))
            precio_ref_max = df_ultimo_dia["precio_medio_kg"].max()
            for idx_col, (_, fila_m) in enumerate(df_ultimo_dia.iterrows()):
                brecha = fila_m["precio_medio_kg"] - precio_ref_max
                etiqueta_delta = (
                    "Mejor cotización"
                    if brecha == 0
                    else f"{formato_cop(brecha)} vs. mejor plaza"
                )
                cols_plazas[idx_col].metric(
                    label=f"🏪 {fila_m['mercado']} ({fila_m['fecha_captura'].strftime('%m-%d')})",
                    value=f"{formato_cop(fila_m['precio_medio_kg'])} /kg",
                    delta=etiqueta_delta,
                    delta_color="normal" if brecha == 0 else "inverse",
                )

        df_grafico = (
            df_ultimo_dia.groupby("mercado", as_index=False)
            .agg(
                {
                    "precio_min_kg": "min",
                    "precio_medio_kg": "mean",
                    "precio_max_kg": "max",
                }
            )
            .rename(
                columns={
                    "precio_min_kg": "Calidad Primera (Mín)",
                    "precio_medio_kg": "Precio Medio",
                    "precio_max_kg": "Calidad Extra (Máx)",
                }
            )
        )

        # Gráfico con fondo y tipografía blindados (independiente del tema claro/oscuro del sistema)
        fig_barras = px.bar(
            df_grafico,
            x="mercado",
            y=["Calidad Primera (Mín)", "Precio Medio", "Calidad Extra (Máx)"],
            barmode="group",
            text_auto="$,.0f",
            title=f"Comparativa de Precios por Calidad y Plaza — {prod_seleccionado}",
            labels={
                "value": "Precio por Kg (COP)",
                "mercado": "",
                "variable": "Calidad:",
            },
            color_discrete_map={
                "Calidad Primera (Mín)": "#94a3b8",  # Gris plata claro de alto contraste
                "Precio Medio": "#38bdf8",           # Azul celeste vibrante
                "Calidad Extra (Máx)": "#34d399",    # Verde esmeralda luminoso
            },
        )

        techo_y = (
            df_grafico[["Calidad Primera (Mín)", "Precio Medio", "Calidad Extra (Máx)"]]
            .max()
            .max()
            * 1.22
        )

        fig_barras.update_traces(
            textposition="outside",
            textfont=dict(size=13, color="#ffffff", family="sans-serif"),
            marker_line_color="#0f172a",
            marker_line_width=1.5,
            cliponaxis=False,
        )

        fig_barras.update_layout(
            template="plotly_dark",
            bargap=0.35,
            bargroupgap=0.12,
            height=450,
            plot_bgcolor="#0f172a",
            paper_bgcolor="#0f172a",
            font=dict(color="#ffffff"),
            title=dict(font=dict(size=17, color="#ffffff"), x=0.02, y=0.95),
            legend=dict(
                bgcolor="#1e293b",
                bordercolor="#475569",
                borderwidth=1,
                font=dict(color="#ffffff", size=12),
                orientation="h",
                yanchor="bottom",
                y=1.03,
                xanchor="right",
                x=1,
            ),
            xaxis=dict(
                tickfont=dict(size=14, color="#ffffff"),
                showgrid=False,
                linecolor="#475569",
            ),
            yaxis=dict(
                tickformat="$,.0f",
                range=[0, techo_y],
                gridcolor="#1e293b",
                title_font=dict(color="#e2e8f0"),
                tickfont=dict(size=12, color="#e2e8f0"),
            ),
            margin=dict(t=95, b=45, l=65, r=30),
        )
        st.plotly_chart(fig_barras, use_container_width=True)

    with tab2:
        if df_prod["fecha_captura"].nunique() > 1:
            fig_linea = px.line(
                df_prod.sort_values("fecha_captura"),
                x="fecha_captura",
                y="precio_medio_kg",
                color="mercado",
                markers=True,
                title=f"Evolución Temporal del Precio Medio — {prod_seleccionado} ($/kg)",
                labels={
                    "fecha_captura": "Fecha del Boletín",
                    "precio_medio_kg": "Precio Medio (COP/kg)",
                    "mercado": "Mercado",
                },
            )
            fig_linea.update_layout(
                template="plotly_dark",
                plot_bgcolor="#0f172a",
                paper_bgcolor="#0f172a",
                font=dict(color="#ffffff"),
                yaxis_tickformat="$,.0f",
            )
            st.plotly_chart(fig_linea, use_container_width=True)
        else:
            st.info(
                "ℹ️ Actualmente hay datos registrados de **1 sola jornada**. "
                "A medida que el scraper recolecte boletines diarios, aquí se graficará la curva de tendencia."
            )

    st.divider()

    # --- SECCIÓN 5: ANÁLISIS ECONÓMICO Y PARIDAD EN FINCA ---
    st.markdown("### 5. Indicadores Económicos: Paridad en Finca y Prima de Calidad")
    st.caption(
        "Estimación del precio piso justo en San Sebastián de Mariquita descontando el flete interdepartamental "
        "y medición del incentivo económico por clasificación poscosecha."
    )

    costo_flete = st.slider(
        "Costo estimado de flete desde Mariquita hacia Central Mayorista (COP/kg):",
        min_value=100,
        max_value=600,
        value=280,
        step=20,
    )

    df_eco = obtener_indicadores_economicos(costo_flete_kg=float(costo_flete))

    if not df_eco.empty:
        fila_prod_eco = df_eco[df_eco["nombre_comercial"] == prod_seleccionado]
        if not fila_prod_eco.empty:
            paridad_kg = fila_prod_eco["precio_neto_paridad_finca_kg"].iloc[0]
            paridad_empaque = fila_prod_eco["paridad_empaque_finca_cop"].iloc[0]
            prima_pct = fila_prod_eco["prima_calidad_pct"].iloc[0]

            e1, e2, e3 = st.columns(3)
            e1.metric(
                label="Precio Piso Finca (Kg)",
                value=formato_cop(paridad_kg),
                delta=f"-{formato_cop(costo_flete)} flete",
                delta_color="inverse",
            )
            e2.metric(
                label=f"Paridad {unidad_local} en Finca",
                value=formato_cop(paridad_empaque),
                help="Valor mínimo justo que debería recibir el productor en Mariquita",
            )
            e3.metric(
                label="Prima por Calidad Extra",
                value=f"+{prima_pct:.1f}%",
                help="Ganancia adicional porcentual frente a Calidad Primera",
            )

        with st.expander("📊 Ver matriz económica consolidada de todos los productos", expanded=True):
            df_vista_eco = df_eco[
                [
                    "nombre_comercial",
                    "unidad_local",
                    "precio_medio_prom",
                    "precio_neto_paridad_finca_kg",
                    "paridad_empaque_finca_cop",
                    "prima_calidad_pct",
                ]
            ].copy()

            # Formatear columnas monetarias y porcentuales
            df_vista_eco["Mayorista ($/kg)"] = df_vista_eco["precio_medio_prom"].apply(formato_cop)
            df_vista_eco["Paridad Finca ($/kg)"] = df_vista_eco["precio_neto_paridad_finca_kg"].apply(formato_cop)
            df_vista_eco["Paridad Empaque ($)"] = df_vista_eco["paridad_empaque_finca_cop"].apply(formato_cop)
            df_vista_eco["Prima Calidad (%)"] = df_vista_eco["prima_calidad_pct"].apply(lambda x: f"{x:.2f}%")

            df_vista_eco = df_vista_eco[
                [
                    "nombre_comercial",
                    "unidad_local",
                    "Mayorista ($/kg)",
                    "Paridad Finca ($/kg)",
                    "Paridad Empaque ($)",
                    "Prima Calidad (%)",
                ]
            ].rename(
                columns={
                    "nombre_comercial": "Producto",
                    "unidad_local": "Empaque Local",
                }
            )
            st.dataframe(df_vista_eco, use_container_width=True, hide_index=True)

        # --- SECCIÓN 6: TABLA DETALLADA DE AUDITORÍA ---
    with st.expander("📋 Ver tabla detallada de registros y fuentes"):
        df_auditoria = df_prod.copy()
        df_auditoria["Fecha"] = df_auditoria["fecha_captura"].dt.strftime("%Y-%m-%d")
        df_auditoria["Mínimo ($/kg)"] = df_auditoria["precio_min_kg"].apply(formato_cop)
        df_auditoria["Medio ($/kg)"] = df_auditoria["precio_medio_kg"].apply(formato_cop)
        df_auditoria["Máximo ($/kg)"] = df_auditoria["precio_max_kg"].apply(formato_cop)
        df_auditoria["Equivalente Local ($)"] = df_auditoria["precio_equivalente_local"].apply(formato_cop)

        columnas_vista = [
            "Fecha",
            "mercado",
            "producto_origen",
            "presentacion_origen",
            "Mínimo ($/kg)",
            "Medio ($/kg)",
            "Máximo ($/kg)",
            "Equivalente Local ($)",
            "fuente_origen",
        ]
        st.dataframe(
            df_auditoria[columnas_vista].rename(
                columns={
                    "mercado": "Plaza Mayorista",
                    "producto_origen": "Producto en Boletín",
                    "presentacion_origen": "Presentación",
                    "fuente_origen": "Fuente Oficial",
                }
            ),
            use_container_width=True,
            hide_index=True,
        )

    st.divider()

    # --- SECCIÓN 7: DESCARGA DE INFORME CONSOLIDADO ---
    st.markdown("### 6. Descarga de Informe Ejecutivo")
    st.caption(
        "Descarga un reporte completo con los precios mayoristas, la comparativa entre plazas, "
        "tu simulación de venta y la matriz de paridad en finca para Mariquita."
    )

    informe_txt = generar_texto_informe(
        prod_seleccionado=prod_seleccionado,
        categoria=cat_seleccionada,
        fecha_reciente=fecha_reciente,
        unidad_local=unidad_local,
        factor_kg=factor_kg,
        precio_medio_kg=precio_medio_kg,
        precio_empaque_local=precio_empaque_local,
        precio_max_kg=precio_max_kg,
        precio_min_kg=precio_min_kg,
        cantidad_empaques=cantidad_empaques,
        ingreso_bruto=ingreso_bruto_central,
        costo_flete=costo_flete,
        df_ultimo_dia=df_ultimo_dia,
        df_eco=df_eco,
    )

        col_desc1, col_desc2 = st.columns(2)
    with col_desc1:
        st.download_button(
            label="📕 Descargar Informe Ejecutivo (.PDF)",
            data=informe_pdf,
            file_name=f"Informe_Mercados_Mariquita_{datetime.now().strftime('%Y%m%d')}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )

    with col_desc2:
        if not df_eco.empty:
            csv_economico = df_eco.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                label="📊 Descargar Matriz Económica Completa (.CSV)",
                data=csv_economico,
                file_name=f"Matriz_Economica_Mariquita_{datetime.now().strftime('%Y%m%d')}.csv",
                mime="text/csv",
                use_container_width=True,
            )

if __name__ == "__main__":
    main()



