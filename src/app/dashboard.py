import sqlite3
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import pandas as pd
import plotly.express as px
import streamlit as st

from src.app.formatos import formato_cop, formato_pct
from src.app.informe_pdf import generar_pdf_informe
from src.database import db_setup
from src.transform.analisis_economico import obtener_indicadores_economicos, ultimo_precio_por_mercado
from src.transform.fletes import CAPACIDAD_T, PERIODO_SICETAC, fletes_por_kg

# --- Estilo común de los gráficos (fondo igual al de la app, texto claro y de buen tamaño) ---
FONDO_GRAFICO = "#0e1117"
TEXTO = "#f1f5f9"
TEXTO_SUAVE = "#cbd5e1"
REJILLA = "#273043"
COLORES_PLAZA = {  # contrastan entre sí y con el fondo; no dependen solo del rojo/verde
    "Corabastos S.A.": "#38bdf8",
    "Plaza de Mercado La 21 (SIPSA)": "#fbbf24",
}
COLORES_CALIDAD = {
    "Calidad Primera (Mín)": "#a78bfa",
    "Precio Medio": "#38bdf8",
    "Calidad Extra (Máx)": "#34d399",
}


def aplicar_estilo(fig, titulo: str, alto: int = 460):
    """Leyenda horizontal bajo el título, sin recuadro, con letra grande y clara."""
    fig.update_layout(
        template="plotly_dark",
        height=alto,
        separators=",.",  # formato colombiano: $2.750
        paper_bgcolor=FONDO_GRAFICO,
        plot_bgcolor=FONDO_GRAFICO,
        font=dict(family="Inter, Segoe UI, sans-serif", size=14, color=TEXTO),
        title=dict(text=f"<b>{titulo}</b>", font=dict(size=17, color=TEXTO), x=0, xanchor="left", y=0.97),
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
            bgcolor="rgba(0,0,0,0)", borderwidth=0, title_text="",
            font=dict(size=14, color=TEXTO), itemsizing="constant",
        ),
        # Recuadro del cursor: fondo claro y letra oscura. Streamlit puede forzar un fondo claro;
        # con letra oscura se lee bien en cualquier caso.
        hoverlabel=dict(bgcolor="#f8fafc", bordercolor="#94a3b8", align="left",
                        font=dict(size=14, color="#0f172a")),
        margin=dict(t=105, b=50, l=70, r=30),
        xaxis=dict(showgrid=False, linecolor="#475569", tickfont=dict(size=13, color=TEXTO_SUAVE),
                   title_font=dict(size=14, color=TEXTO_SUAVE)),
        yaxis=dict(gridcolor=REJILLA, zeroline=False, tickformat="$,.0f",
                   tickfont=dict(size=13, color=TEXTO_SUAVE), title_font=dict(size=14, color=TEXTO_SUAVE)),
    )
    return fig


st.set_page_config(
    page_title="Inteligencia de Mercados - Mariquita",
    page_icon="🌱",
    layout="wide",
    initial_sidebar_state="collapsed",
)

COL_PRECIOS = {
    "precio_min_kg": "Calidad Primera (Mín)",
    "precio_medio_kg": "Precio Medio",
    "precio_max_kg": "Calidad Extra (Máx)",
}


@st.cache_data(ttl=600)
def cargar_datos_mercado() -> pd.DataFrame:
    """Consulta la base SQLite uniendo hechos con tablas dimensionales (solo lectura)."""
    if not db_setup.DB_PATH.exists():
        return pd.DataFrame()

    query = """
    SELECT
        h.fecha_captura, p.id_producto, p.nombre_comercial, p.categoria_economica,
        p.unidad_local, p.factor_conversion_kg, m.nombre_plaza AS mercado,
        m.distancia_mariquita_km, h.producto_origen, h.presentacion_origen,
        h.precio_min_kg, h.precio_medio_kg, h.precio_max_kg,
        h.precio_equivalente_local, h.variacion_dia, h.fuente_origen
    FROM historico_precios h
    JOIN productos p ON h.id_producto = p.id_producto
    JOIN mercados m ON h.id_mercado = m.id_mercado
    ORDER BY h.fecha_captura DESC;
    """
    with sqlite3.connect(db_setup.DB_PATH) as conn:
        df = pd.read_sql_query(query, conn)
    if not df.empty:
        df["fecha_captura"] = pd.to_datetime(df["fecha_captura"])
    return df


@st.cache_data(ttl=600)
def calcular_indicadores(flete: dict[str, float], otros_costos_pct: float, plaza: str | None) -> pd.DataFrame:
    return obtener_indicadores_economicos(flete, otros_costos_pct, plaza)


def main() -> None:
    st.title("🌱 Inteligencia de Mercados Agrícolas")
    st.caption(
        "Monitoreo de precios mayoristas y equivalencias comerciales para "
        "**San Sebastián de Mariquita y el Norte del Tolima** | Proyecto de Grado UNAD"
    )

    df = cargar_datos_mercado()
    if df.empty:
        st.error(
            "Aún no hay datos en la base. Ejecuta el flujo **Actualizacion Diaria de Precios Agricolas** "
            "(pestaña Actions de GitHub) o `python -m src.transform.etl_mariquita` y recarga la página."
        )
        st.stop()

    dias_historico = df["fecha_captura"].nunique()
    if dias_historico < 7:
        st.warning(
            f"Histórico corto: solo hay **{dias_historico}** fecha(s) de boletín. "
            "Las tendencias y comparaciones serán más confiables a medida que se acumulen datos diarios."
        )

    # --- 1. FILTROS ---
    st.markdown("### 1. Selección de Producto Agropecuario")
    col_f1, col_f2 = st.columns(2)
    with col_f1:
        categorias = ["Todas"] + sorted(df["categoria_economica"].unique().tolist())
        cat_seleccionada = st.selectbox("Categoría Económica:", categorias)

    df_filtrado = df if cat_seleccionada == "Todas" else df[df["categoria_economica"] == cat_seleccionada]
    productos = sorted(df_filtrado["nombre_comercial"].unique().tolist())
    if not productos:
        st.warning("No hay productos con datos en esta categoría.")
        st.stop()
    with col_f2:
        prod_seleccionado = st.selectbox("Producto Agrícola:", productos)

    df_prod = df_filtrado[df_filtrado["nombre_comercial"] == prod_seleccionado].copy()
    ultimo = ultimo_precio_por_mercado(df_prod).sort_values("mercado").reset_index(drop=True)

    fecha_reciente = ultimo["fecha_captura"].max()
    unidad_local = df_prod["unidad_local"].iloc[0]
    factor_kg = float(df_prod["factor_conversion_kg"].iloc[0])
    plazas_activas = " vs. ".join(ultimo["mercado"].tolist())

    st.info(
        f"📅 **Último reporte:** {fecha_reciente:%Y-%m-%d} | 🏪 **Plazas:** {plazas_activas} | "
        f"📦 **Empaque Mariquita:** {unidad_local}"
    )
    if len(ultimo) < 2:
        st.caption("ℹ️ Este producto solo tiene una plaza con datos: aún no hay comparación entre plazas.")

    # --- 2. KPIs (2x2 para que se lean bien en el celular) ---
    st.markdown("### 2. Precios de Referencia Mayorista")
    precio_medio_kg = ultimo["precio_medio_kg"].mean()
    precio_max_kg = ultimo["precio_max_kg"].max()
    precio_min_kg = ultimo["precio_min_kg"].min()
    precio_empaque_local = precio_medio_kg * factor_kg

    k1, k2 = st.columns(2)
    k1.metric(
        "Precio Medio (kg)", formato_cop(precio_medio_kg),
        help="Promedio de las plazas con dato, cada una en su fecha más reciente.",
    )
    k2.metric(
        f"Valor {unidad_local}", formato_cop(precio_empaque_local),
        help=f"Equivalente calculado a {factor_kg:g} kg por empaque local.",
    )
    k3, k4 = st.columns(2)
    k3.metric(
        "Calidad Extra (Máx/kg)", formato_cop(precio_max_kg),
        help="N/D cuando la fuente no publica precios por calidad (p. ej. DANE-SIPSA).",
    )
    k4.metric(
        "Calidad Primera (Mín/kg)", formato_cop(precio_min_kg),
        help="N/D cuando la fuente no publica precios por calidad (p. ej. DANE-SIPSA).",
    )

    st.divider()

    # --- 3. SIMULADOR ---
    st.markdown("### 3. Calculadora de Venta para el Productor")
    col_sim1, col_sim2 = st.columns([1, 2])
    with col_sim1:
        cantidad_empaques = st.number_input(
            f"Cantidad de unidades ({unidad_local}):", min_value=1, max_value=500, value=10, step=1
        )
    peso_total_kg = cantidad_empaques * factor_kg
    ingreso_bruto_central = peso_total_kg * precio_medio_kg
    with col_sim2:
        st.success(
            f"📦 **Carga total:** {peso_total_kg:,.1f} kg  \n"
            f"💰 **Valor bruto estimado en central mayorista:** **{formato_cop(ingreso_bruto_central)} COP**  \n"
            "*(Es un valor de referencia antes de fletes y costos; no es el precio que recibirá en finca.)*"
        )

    st.divider()

    # --- 4. ANÁLISIS VISUAL ---
    st.markdown("### 4. Comportamiento por Plaza y Tendencia")
    tab1, tab2 = st.tabs(["📊 Comparativa por Mercado", "📈 Serie Histórica"])

    with tab1:
        if len(ultimo) > 1:
            precio_ref_max = ultimo["precio_medio_kg"].max()
            cols_plazas = st.columns(len(ultimo))
            for col, (_, fila) in zip(cols_plazas, ultimo.iterrows()):
                brecha = fila["precio_medio_kg"] - precio_ref_max
                col.metric(
                    label=f"🏪 {fila['mercado']} ({fila['fecha_captura']:%m-%d})",
                    value=f"{formato_cop(fila['precio_medio_kg'])} /kg",
                    delta="Mejor cotización" if brecha == 0 else f"{formato_cop(brecha)} vs. mejor plaza",
                    delta_color="normal" if brecha == 0 else "inverse",
                )

        df_grafico = ultimo[["mercado", *COL_PRECIOS]].rename(columns=COL_PRECIOS)
        cols_series = list(COL_PRECIOS.values())
        maximo = df_grafico[cols_series].max().max()
        techo_y = None if pd.isna(maximo) else maximo * 1.22

        fig_barras = px.bar(
            df_grafico,
            x="mercado",
            y=cols_series,
            barmode="group",
            text_auto="$,.0f",
            labels={"value": "Precio por kg (COP)", "mercado": "", "variable": ""},
            color_discrete_map=COLORES_CALIDAD,
        )
        fig_barras.update_traces(
            textposition="outside",
            textfont=dict(size=14, color=TEXTO),
            marker_line_width=0,
            cliponaxis=False,
            hovertemplate="%{x}<br>%{fullData.name}: <b>%{y:$,.0f}</b> /kg<extra></extra>",
        )
        aplicar_estilo(fig_barras, f"Precios por calidad y plaza — {prod_seleccionado}")
        fig_barras.update_layout(bargap=0.3, bargroupgap=0.08, yaxis_range=[0, techo_y] if techo_y else None)
        fig_barras.update_xaxes(tickfont=dict(size=15, color=TEXTO))
        # Recuadro del cursor del mismo color de la barra, con letra oscura (contraste alto)
        for traza in fig_barras.data:
            traza.hoverlabel = dict(bgcolor=traza.marker.color, bordercolor="#ffffff",
                                    font=dict(size=15, color="#0f172a"))
        st.plotly_chart(fig_barras, theme=None, config={"displaylogo": False})
        if df_grafico[["Calidad Primera (Mín)", "Calidad Extra (Máx)"]].isna().all(axis=1).any():
            st.caption("Las plazas sin barras de calidad no publican precios por calidad (solo precio medio).")

    with tab2:
        serie = df_prod.groupby(["fecha_captura", "mercado"], as_index=False)["precio_medio_kg"].mean()
        if serie["fecha_captura"].nunique() > 1:
            serie = serie.sort_values("fecha_captura")
            fig_linea = px.line(
                serie,
                x="fecha_captura",
                y="precio_medio_kg",
                color="mercado",
                markers=True,
                labels={"fecha_captura": "Fecha del boletín", "precio_medio_kg": "Precio medio (COP/kg)",
                        "mercado": ""},
                color_discrete_map=COLORES_PLAZA,
            )
            fig_linea.update_traces(
                line=dict(width=3.5),
                marker=dict(size=9, line=dict(width=2, color=FONDO_GRAFICO)),
                hovertemplate="%{fullData.name}: <b>%{y:$,.0f}</b> /kg<extra></extra>",
            )
            # Último precio de cada plaza escrito al final de su línea
            for mercado, grupo in serie.groupby("mercado"):
                fila = grupo.iloc[-1]
                fig_linea.add_annotation(
                    x=fila["fecha_captura"], y=fila["precio_medio_kg"], text=f"<b>{formato_cop(fila['precio_medio_kg'])}</b>",
                    showarrow=False, xanchor="left", xshift=10,
                    font=dict(size=14, color=COLORES_PLAZA.get(mercado, TEXTO)),
                )
            aplicar_estilo(fig_linea, f"Evolución del precio medio — {prod_seleccionado}")
            fig_linea.update_layout(hovermode="x unified", margin=dict(r=90))
            fig_linea.update_xaxes(tickformat="%d/%m", dtick=86_400_000 * 2, showspikes=True,
                                   spikecolor="#64748b", spikethickness=1)
            st.plotly_chart(fig_linea, theme=None, config={"displaylogo": False})
        else:
            st.info(
                "ℹ️ Solo hay datos de **una jornada** para este producto. "
                "Cuando el flujo diario acumule más boletines se graficará la tendencia."
            )

    st.divider()

    # --- 5. INDICADORES ECONÓMICOS ---
    st.markdown("### 5. Indicadores Económicos: Precio de Referencia Neto y Prima de Calidad")
    st.caption(
        "Referencia de ingreso neto en San Sebastián de Mariquita: precio mayorista menos merma/comisión y flete. "
        "No es un precio garantizado; los supuestos deben validarse con productores y transportadores."
    )

    c_flete, c_costos, c_plaza = st.columns(3)
    with c_flete:
        carga_t = st.number_input(
            "Carga total del camión (toneladas):", min_value=0.5, max_value=CAPACIDAD_T, value=CAPACIDAD_T, step=0.5,
            help="Sume la carga de todos los que comparten el viaje. Con menos carga, el flete por kilo sube.",
        )
        fletes = fletes_por_kg(float(carga_t))
    with c_costos:
        otros_costos_pct = st.number_input(
            "Merma y comisión de venta (% del precio):", min_value=0.0, max_value=50.0, value=0.0, step=1.0,
            help="Supuesto editable. Por defecto 0 % hasta calibrarlo con productores en la plaza.",
        )
    with c_plaza:
        opciones_plaza = ["Promedio de plazas"] + sorted(df["mercado"].unique().tolist())
        plaza_sel = st.selectbox("Precio de referencia:", opciones_plaza)
    plaza_param = None if plaza_sel == "Promedio de plazas" else plaza_sel

    st.caption(
        "Flete por kg (SICE-TAC, " + PERIODO_SICETAC + "): "
        + " | ".join(f"{plaza}: {formato_cop(valor)}" for plaza, valor in fletes.items())
    )

    df_eco = calcular_indicadores(fletes, float(otros_costos_pct), plaza_param)
    fila_eco = df_eco[df_eco["nombre_comercial"] == prod_seleccionado] if not df_eco.empty else pd.DataFrame()

    costo_flete = float(pd.Series(fletes).mean()) if plaza_param is None else fletes[plaza_param]
    if fila_eco.empty:
        st.info("Este producto no tiene precio en la plaza de referencia elegida.")
    else:
        r = fila_eco.iloc[0]
        costo_flete = float(r["flete_prom_kg"])
        e1, e2, e3 = st.columns(3)
        e1.metric(
            "Precio de referencia neto (kg)", formato_cop(r["precio_neto_paridad_finca_kg"]),
            delta=f"-{formato_cop(costo_flete)} flete", delta_color="inverse",
        )
        e2.metric(
            f"Precio neto {unidad_local}", formato_cop(r["paridad_empaque_finca_cop"]),
            help="Ingreso neto de referencia por empaque, después de flete y costos.",
        )
        e3.metric(
            "Prima por Calidad Extra", formato_pct(r["prima_calidad_pct"]),
            help="(Máx − Mín) / Mín. Solo se calcula donde la fuente publica precios por calidad; N/D en el resto.",
        )
        if r["precio_neto_paridad_finca_kg"] <= 0:
            st.warning("El flete y los costos igualan o superan el precio de referencia: no queda ingreso neto.")

    with st.expander("📊 Ver matriz económica consolidada de todos los productos"):
        if df_eco.empty:
            st.info("Sin datos para la plaza de referencia elegida.")
        else:
            vista = pd.DataFrame(
                {
                    "Producto": df_eco["nombre_comercial"],
                    "Empaque Local": df_eco["unidad_local"],
                    "Mayorista ($/kg)": df_eco["precio_medio_prom"].apply(formato_cop),
                    "Precio Neto ($/kg)": df_eco["precio_neto_paridad_finca_kg"].apply(formato_cop),
                    "Precio Neto Empaque ($)": df_eco["paridad_empaque_finca_cop"].apply(formato_cop),
                    "Prima Calidad": df_eco["prima_calidad_pct"].apply(lambda x: formato_pct(x, 2)),
                    "Plazas": df_eco["n_plazas"],
                }
            )
            st.dataframe(vista, hide_index=True)

    # --- 6. AUDITORÍA ---
    with st.expander("📋 Ver tabla detallada de registros y fuentes"):
        aud = df_prod.sort_values("fecha_captura", ascending=False).copy()
        aud["Fecha"] = aud["fecha_captura"].dt.strftime("%Y-%m-%d")
        aud["Mínimo ($/kg)"] = aud["precio_min_kg"].apply(formato_cop)
        aud["Medio ($/kg)"] = aud["precio_medio_kg"].apply(formato_cop)
        aud["Máximo ($/kg)"] = aud["precio_max_kg"].apply(formato_cop)
        aud["Equivalente Local ($)"] = aud["precio_equivalente_local"].apply(formato_cop)
        st.dataframe(
            aud[["Fecha", "mercado", "producto_origen", "presentacion_origen", "Mínimo ($/kg)",
                 "Medio ($/kg)", "Máximo ($/kg)", "Equivalente Local ($)", "fuente_origen"]].rename(
                columns={
                    "mercado": "Plaza Mayorista", "producto_origen": "Producto en Boletín",
                    "presentacion_origen": "Presentación", "fuente_origen": "Fuente Oficial",
                }
            ),
            hide_index=True,
        )

    st.divider()

    # --- 7. DESCARGAS ---
    st.markdown("### 6. Descarga de Informe Ejecutivo")
    st.caption(
        "Reporte en PDF con precios mayoristas, comparativa entre plazas, tu simulación de venta y la matriz de "
        "precio de referencia neto. Pulsa «Generar» y luego descarga."
    )

    clave_informe = (
        prod_seleccionado, int(cantidad_empaques), float(carga_t),
        float(otros_costos_pct), plaza_sel, str(fecha_reciente.date()),
    )
    col_d1, col_d2, col_d3 = st.columns(3, vertical_alignment="center")
    with col_d1:
        generar = st.button("⚙️ Generar informe PDF", use_container_width=True)
    if generar:
        with st.spinner("Generando PDF..."):
            st.session_state["informe_pdf"] = {
                "clave": clave_informe,
                "bytes": generar_pdf_informe(
                    producto=prod_seleccionado,
                    categoria=df_prod["categoria_economica"].iloc[0],
                    fecha_reciente=fecha_reciente,
                    unidad_local=unidad_local,
                    factor_kg=factor_kg,
                    precio_medio_kg=precio_medio_kg,
                    precio_empaque_local=precio_empaque_local,
                    precio_max_kg=precio_max_kg,
                    precio_min_kg=precio_min_kg,
                    cantidad_empaques=int(cantidad_empaques),
                    ingreso_bruto=ingreso_bruto_central,
                    costo_flete=float(costo_flete),
                    otros_costos_pct=float(otros_costos_pct),
                    plaza_paridad=plaza_sel,
                    df_ultimo_dia=ultimo,
                    df_eco=df_eco,
                ),
            }

    informe = st.session_state.get("informe_pdf")
    with col_d2:
        if informe and informe["clave"] == clave_informe:
            st.download_button(
                "📕 Descargar Informe Ejecutivo (.PDF)",
                data=informe["bytes"],
                file_name=f"Informe_Mercados_Mariquita_{datetime.now():%Y%m%d}.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
        elif informe:
            st.caption("Cambiaste los parámetros: vuelve a generar el informe.")
    with col_d3:
        if not df_eco.empty:
            st.download_button(
                "📊 Descargar Matriz Económica (.CSV)",
                data=df_eco.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"Matriz_Economica_Mariquita_{datetime.now():%Y%m%d}.csv",
                mime="text/csv",
                use_container_width=True,
            )

if __name__ == "__main__":
    main()
