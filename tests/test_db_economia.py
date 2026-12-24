import sqlite3
import tempfile
from pathlib import Path

import pandas as pd

from src.database import db_setup
from src.transform import analisis_economico as eco
from src.transform.etl_mariquita import PipelineETLMariquita


def _con_bd_temporal(fn):
    """Ejecuta fn(ruta_db) con la base apuntando a un archivo temporal."""
    original = db_setup.DB_PATH
    with tempfile.TemporaryDirectory() as d:
        db_setup.DB_PATH = Path(d) / "test.db"
        try:
            fn(db_setup.DB_PATH)
        finally:
            db_setup.DB_PATH = original


def test_migracion_esquema_antiguo_anula_minmax_artificiales_de_sipsa():
    def caso(ruta):
        conn = sqlite3.connect(ruta)
        conn.executescript(
            """
            CREATE TABLE productos (id_producto TEXT PRIMARY KEY, nombre_comercial TEXT NOT NULL,
                categoria_economica TEXT NOT NULL, unidad_local TEXT NOT NULL,
                factor_conversion_kg REAL NOT NULL CHECK (factor_conversion_kg > 0));
            CREATE TABLE mercados (id_mercado TEXT PRIMARY KEY, nombre_plaza TEXT NOT NULL,
                municipio TEXT NOT NULL, distancia_mariquita_km REAL NOT NULL);
            CREATE TABLE historico_precios (
                id_registro INTEGER PRIMARY KEY AUTOINCREMENT, fecha_captura DATE NOT NULL,
                id_producto TEXT NOT NULL, id_mercado TEXT NOT NULL, producto_origen TEXT NOT NULL,
                presentacion_origen TEXT, precio_min_kg REAL NOT NULL, precio_max_kg REAL NOT NULL,
                precio_medio_kg REAL NOT NULL, precio_equivalente_local REAL, variacion_dia TEXT,
                fuente_origen TEXT NOT NULL, fecha_insercion TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(fecha_captura, id_producto, id_mercado, producto_origen));
            CREATE INDEX idx_precios_fecha ON historico_precios(fecha_captura);
            INSERT INTO productos VALUES ('FRU_LIM_01','Limón','Cítricos','Bulto (45 kg)',45);
            INSERT INTO mercados VALUES ('PLAZA_LA21_IBA','La 21','Ibagué',115);
            INSERT INTO mercados VALUES ('CORABASTOS_BOG','Corabastos','Bogotá',185);
            INSERT INTO historico_precios (fecha_captura,id_producto,id_mercado,producto_origen,
                presentacion_origen,precio_min_kg,precio_max_kg,precio_medio_kg,fuente_origen)
                VALUES ('2026-12-05','FRU_LIM_01','PLAZA_LA21_IBA','LIMON',NULL,3752.5,4147.5,3950,'DANE_SIPSA');
            INSERT INTO historico_precios (fecha_captura,id_producto,id_mercado,producto_origen,
                presentacion_origen,precio_min_kg,precio_max_kg,precio_medio_kg,fuente_origen)
                VALUES ('2026-12-04','FRU_LIM_01','CORABASTOS_BOG','LIMON','X',2071,2143,2107,'CORABASTOS_PDF');
            """
        )
        conn.commit(); conn.close()

        db_setup.inicializar_base_datos()
        db_setup.inicializar_base_datos()  # idempotente

        with sqlite3.connect(ruta) as c:
            filas = {r[0]: r[1:] for r in c.execute(
                "SELECT fuente_origen, precio_min_kg, precio_max_kg, precio_medio_kg FROM historico_precios")}
            assert filas["DANE_SIPSA"] == (None, None, 3950.0)       # mín/máx artificiales anulados
            assert filas["CORABASTOS_PDF"] == (2071.0, 2143.0, 2107.0)  # datos reales intactos
            assert c.execute("SELECT COUNT(*) FROM productos").fetchone()[0] == 12  # dimensiones sincronizadas
            notnull_min = c.execute(
                "SELECT \"notnull\" FROM pragma_table_info('historico_precios') WHERE name='precio_min_kg'"
            ).fetchone()[0]
            assert notnull_min == 0  # el esquema nuevo admite mínimos nulos
    _con_bd_temporal(caso)


def test_carga_conserva_nulos_y_presentaciones_distintas():
    def caso(_):
        etl = PipelineETLMariquita()
        df = pd.DataFrame(
            {
                "fecha_captura": ["2026-12-04"] * 3 + ["2026-12-05"],
                "id_producto": ["FRU_NAR_01"] * 3 + ["FRU_LIM_01"],
                "id_mercado": ["CORABASTOS_BOG"] * 3 + ["PLAZA_LA21_IBA"],
                "producto_origen": ["NARANJA VALENCIA", "NARANJA VALENCIA", "NARANJA VALENCIA", "LIMON TAHITI"],
                "presentacion_origen": ["BULTO 50", "BULTO 40", "BULTO 40", "Kilogramo DANE-SIPSA"],
                "precio_min_kg": [2900.0, 2200.0, 2200.0, None],
                "precio_max_kg": [3000.0, 2300.0, 2300.0, None],
                "precio_medio_kg": [2950.0, 2250.0, 2250.0, 3950.0],
                "variacion_dia": ["Estable"] * 3 + ["N/A"],
                "fuente_origen": ["CORABASTOS_PDF"] * 3 + ["DANE_SIPSA"],
            }
        )
        assert etl.cargar_datos_sqlite(df) == 3 + 1 - 1  # una fila duplicada exacta se descarta
        with db_setup.obtener_conexion() as c:
            n = c.execute("SELECT COUNT(*) FROM historico_precios").fetchone()[0]
            sipsa = c.execute("SELECT precio_min_kg, precio_max_kg FROM historico_precios "
                              "WHERE fuente_origen='DANE_SIPSA'").fetchone()
        assert n == 3
        assert sipsa == (None, None)  # no se rellenó con el medio
    _con_bd_temporal(caso)


def test_indicadores_usan_ultimo_precio_y_prima_solo_con_rango_real():
    def caso(_):
        etl = PipelineETLMariquita()
        filas = []
        # Corabastos con rango real y dos fechas (el 12-03 es viejo y no debe promediarse)
        for fecha, mn, mx in [("2026-12-03", 1000.0, 1100.0), ("2026-12-04", 2000.0, 2200.0)]:
            filas.append(("CORABASTOS_BOG", fecha, mn, mx, (mn + mx) / 2, "CORABASTOS_PDF"))
        filas.append(("PLAZA_LA21_IBA", "2026-12-05", None, None, 3000.0, "DANE_SIPSA"))
        df = pd.DataFrame(
            [
                {
                    "fecha_captura": f, "id_producto": "FRU_NAR_01", "id_mercado": m,
                    "producto_origen": "NARANJA", "presentacion_origen": "", "precio_min_kg": mn,
                    "precio_max_kg": mx, "precio_medio_kg": md, "variacion_dia": "N/A", "fuente_origen": src,
                }
                for m, f, mn, mx, md, src in filas
            ]
        )
        etl.cargar_datos_sqlite(df)

        # Promedio de plazas: (2100 Corabastos + 3000 SIPSA) / 2 = 2550 ; flete 300 -> 2250
        r = eco.obtener_indicadores_economicos(costo_flete_kg=300.0).iloc[0]
        assert r["precio_medio_prom"] == 2550.0
        assert r["precio_neto_paridad_finca_kg"] == 2250.0
        assert r["n_plazas"] == 2
        assert round(r["prima_calidad_pct"], 2) == 10.0  # solo Corabastos tiene rango: (2200-2000)/2000

        # Flete distinto por plaza: cada precio descuenta el suyo y luego se promedia
        d = eco.obtener_indicadores_economicos(
            {"Corabastos S.A.": 100.0, "Plaza de Mercado La 21 (SIPSA)": 50.0}).iloc[0]
        assert d["precio_neto_paridad_finca_kg"] == 2475.0  # (2000 + 2950) / 2

        # Solo SIPSA: sin prima (NaN), no la constante artificial de 10,5 %
        s = eco.obtener_indicadores_economicos(plaza="Plaza de Mercado La 21 (SIPSA)").iloc[0]
        assert pd.isna(s["prima_calidad_pct"])

        # Costos adicionales: 10 % de merma/comisión sobre 3000 = 2700 - 300 = 2400
        s2 = eco.obtener_indicadores_economicos(300.0, 10.0, "Plaza de Mercado La 21 (SIPSA)").iloc[0]
        assert s2["precio_neto_paridad_finca_kg"] == 2400.0
        assert s2["paridad_empaque_finca_cop"] == 2400.0 * 50
    _con_bd_temporal(caso)
