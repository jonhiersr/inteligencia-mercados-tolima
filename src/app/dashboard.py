import sqlite3
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

# Configuración de página (Optimizada para móviles y escritorio)
st.set_page_config(
    page_title="Inteligencia de Mercados - Mariquita",
    page_icon="🌱",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Rutas del proyecto (sube 2 niveles hasta la raíz)
BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.database.db_setup import inicializar_base_datos
from src.transform.etl_mariquita import PipelineETLMariquita
from src.transform.analisis_economico import obtener_indicadores_economicos

    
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
    return f"${valor:,.0f}".replace(",", ".")


def main() -> None:
    # Encabezado institucional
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
            
        #st.warning(
        #    "⚠️ Aún no hay datos cargados en la base de datos. "
        #    "Ejecuta primero el pipeline ETL (`python -m src.transform.etl_mariquita`)."
        #)
        #st.stop()
    
        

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

    # Obtener la fecha más reciente disponible para este producto
    fecha_reciente = df_prod["fecha_captura"].max()
    df_ultimo_dia = df_prod[df_prod["fecha_captura"] == fecha_reciente]

    unidad_local = df_ultimo_dia["unidad_local"].iloc[0]
    factor_kg = df_ultimo_dia["factor_conversion_kg"].iloc[0]

    st.info(
        f"📅 **Último reporte registrado:** {fecha_reciente.strftime('%Y-%m-%d')} | "
        f"**Empaque estándar en Mariquita:** {unidad_local}"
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
        df_grafico = df_ultimo_dia.rename(
            columns={
                "precio_min_kg": "Calidad Primera (Mín)",
                "precio_medio_kg": "Precio Medio",
                "precio_max_kg": "Calidad Extra (Máx)",
            }
        )

        fig_barras = px.bar(
            df_grafico,
            x="mercado",
            y=["Calidad Primera (Mín)", "Precio Medio", "Calidad Extra (Máx)"],
            barmode="group",
            text_auto=",.0f",
            title=f"Cotización por Calidad y Plaza - {prod_seleccionado} ($/kg)",
            labels={
                "value": "Precio por Kg (COP)",
                "mercado": "Plaza Mayorista",
                "variable": "Referencia de Calidad",
            },
            color_discrete_sequence=["#95a5a6", "#2ecc71", "#27ae60"],
        )

        fig_barras.update_layout(
            legend=dict(
                bgcolor="rgba(0,0,0,0)",
                font=dict(color="white", size=12),
                orientation="h",
                yanchor="bottom",
                y=1.02,
                xanchor="right",
                x=1,
            ),
            yaxis_tickformat="$,.0f",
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
                title=f"Evolución Temporal del Precio Medio - {prod_seleccionado} ($/kg)",
                labels={
                    "fecha_captura": "Fecha del Boletín",
                    "precio_medio_kg": "Precio Medio (COP/kg)",
                    "mercado": "Mercado",
                },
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

        with st.expander("📊 Ver matriz económica consolidada de todos los productos"):
            df_vista_eco = df_eco[
                [
                    "nombre_comercial",
                    "unidad_local",
                    "precio_medio_prom",
                    "precio_neto_paridad_finca_kg",
                    "paridad_empaque_finca_cop",
                    "prima_calidad_pct",
                ]
            ].rename(
                columns={
                    "nombre_comercial": "Producto",
                    "unidad_local": "Empaque Local",
                    "precio_medio_prom": "Mayorista ($/kg)",
                    "precio_neto_paridad_finca_kg": "Paridad Finca ($/kg)",
                    "paridad_empaque_finca_cop": "Paridad Empaque ($)",
                    "prima_calidad_pct": "Prima Calidad (%)",
                }
            )
            st.dataframe(df_vista_eco, use_container_width=True, hide_index=True)


    # --- SECCIÓN 6: TABLA DETALLADA DE AUDITORÍA ---
    with st.expander("📋 Ver tabla detallada de registros y fuentes"):
        columnas_vista = [
            "fecha_captura",
            "mercado",
            "producto_origen",
            "presentacion_origen",
            "precio_min_kg",
            "precio_medio_kg",
            "precio_max_kg",
            "precio_equivalente_local",
            "fuente_origen",
        ]
        st.dataframe(df_prod[columnas_vista], use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
