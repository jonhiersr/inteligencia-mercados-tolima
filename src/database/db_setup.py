import logging
import sqlite3
from pathlib import Path

from src.utils import BASE_DIR, configurar_logging

configurar_logging()
logger = logging.getLogger(__name__)

DB_DIR = BASE_DIR / "data" / "database"
DB_PATH = DB_DIR / "precios_mariquita.db"

DDL_HISTORICO = """
CREATE TABLE IF NOT EXISTS historico_precios (
    id_registro INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha_captura DATE NOT NULL,
    id_producto TEXT NOT NULL,
    id_mercado TEXT NOT NULL,
    producto_origen TEXT NOT NULL,
    presentacion_origen TEXT NOT NULL DEFAULT '',
    precio_min_kg REAL CHECK (precio_min_kg IS NULL OR precio_min_kg >= 0),
    precio_max_kg REAL CHECK (precio_max_kg IS NULL OR precio_max_kg >= 0),
    precio_medio_kg REAL NOT NULL CHECK (precio_medio_kg >= 0),
    precio_equivalente_local REAL,
    variacion_dia TEXT,
    fuente_origen TEXT NOT NULL,
    fecha_insercion TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_producto) REFERENCES productos(id_producto),
    FOREIGN KEY (id_mercado) REFERENCES mercados(id_mercado),
    UNIQUE(fecha_captura, id_producto, id_mercado, producto_origen, presentacion_origen)
);

CREATE INDEX IF NOT EXISTS idx_precios_fecha ON historico_precios(fecha_captura);
CREATE INDEX IF NOT EXISTS idx_precios_prod ON historico_precios(id_producto);
"""

DDL_DIMENSIONES = """
CREATE TABLE IF NOT EXISTS productos (
    id_producto TEXT PRIMARY KEY,
    nombre_comercial TEXT NOT NULL,
    categoria_economica TEXT NOT NULL,
    unidad_local TEXT NOT NULL,
    factor_conversion_kg REAL NOT NULL CHECK (factor_conversion_kg > 0)
);

CREATE TABLE IF NOT EXISTS mercados (
    id_mercado TEXT PRIMARY KEY,
    nombre_plaza TEXT NOT NULL,
    municipio TEXT NOT NULL,
    distancia_mariquita_km REAL NOT NULL
);
"""

PRODUCTOS_INICIALES = [
    ("FRU_MAN_01", "Mangostino", "Frutas Exóticas", "Canastilla (18 kg)", 18.0),
    ("FRU_AGU_01", "Aguacate Papelillo / Lorena", "Frutas Tropicales", "Canastilla (22 kg)", 22.0),
    ("FRU_AGU_02", "Aguacate Hass", "Frutas Tropicales", "Canastilla (20 kg)", 20.0),
    ("FRU_GUA_01", "Guanábana", "Frutas Tropicales", "Canastilla (20 kg)", 20.0),
    ("FRU_PAP_01", "Papaya Maradol / Melona", "Frutas Tropicales", "Canastilla (24 kg)", 24.0),
    ("FRU_LIM_01", "Limón Tahití / Común", "Cítricos", "Bulto (45 kg)", 45.0),
    ("FRU_NAR_01", "Naranja Valencia / Tangelo", "Cítricos", "Bulto (50 kg)", 50.0),
    ("TUB_PLA_01", "Plátano Hartón Verde", "Permanentes", "Racimo (25 kg)", 25.0),
    ("TUB_YUC_01", "Yuca Armenia / Llanera", "Transitorios", "Bolsa (30 kg)", 30.0),
    ("HOR_TOM_01", "Tomate Chonto / Larga Vida", "Hortalizas", "Canastilla (22 kg)", 22.0),
    ("AGR_PAN_01", "Panela Redonda / Cuadrada", "Agroindustria", "Caja (24 kg)", 24.0),
    ("AGR_CAC_01", "Cacao Seco en Grano", "Agroindustria", "Arroba (12.5 kg)", 12.5),
]

MERCADOS_INICIALES = [
    ("CORABASTOS_BOG", "Corabastos S.A.", "Bogotá D.C.", 178.57),
    ("PLAZA_LA21_IBA", "Plaza de Mercado La 21 (SIPSA)", "Ibagué, Tolima", 111.68),
    ("PLAZA_MARIQUITA", "Plaza de Mercado Mayor", "San Sebastián de Mariquita", 0.0),
]


def obtener_conexion() -> sqlite3.Connection:
    """Establece conexión con SQLite habilitando llaves foráneas."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _migrar_historico_si_aplica(conn: sqlite3.Connection) -> bool:
    """Migra bases creadas con el esquema anterior (mínimos/máximos NOT NULL).

    - Permite NULL en precio_min_kg / precio_max_kg.
    - Anula los mínimos y máximos de DANE_SIPSA (eran medio ±5 %, un valor artificial).
    - Incluye presentacion_origen en la llave única.
    """
    columnas = {fila[1]: fila for fila in conn.execute("PRAGMA table_info(historico_precios)")}
    if not columnas or columnas["precio_min_kg"][3] == 0:
        return False  # tabla inexistente o ya migrada

    logger.info("Migrando historico_precios al esquema nuevo (mín/máx nulos permitidos).")
    conn.executescript(
        """
        DROP INDEX IF EXISTS idx_precios_fecha;
        DROP INDEX IF EXISTS idx_precios_prod;
        ALTER TABLE historico_precios RENAME TO historico_precios_old;
        """
    )
    conn.executescript(DDL_HISTORICO)
    conn.executescript(
        """
        INSERT OR REPLACE INTO historico_precios (
            fecha_captura, id_producto, id_mercado, producto_origen, presentacion_origen,
            precio_min_kg, precio_max_kg, precio_medio_kg, precio_equivalente_local,
            variacion_dia, fuente_origen, fecha_insercion
        )
        SELECT
            fecha_captura, id_producto, id_mercado, producto_origen,
            COALESCE(presentacion_origen, ''),
            CASE WHEN fuente_origen = 'DANE_SIPSA' THEN NULL ELSE precio_min_kg END,
            CASE WHEN fuente_origen = 'DANE_SIPSA' THEN NULL ELSE precio_max_kg END,
            precio_medio_kg, precio_equivalente_local, variacion_dia, fuente_origen,
            fecha_insercion
        FROM historico_precios_old;
        DROP TABLE historico_precios_old;
        """
    )
    return True


def inicializar_base_datos() -> None:
    """Crea/actualiza el esquema y sincroniza las tablas dimensionales (idempotente)."""
    try:
        with obtener_conexion() as conn:
            conn.executescript(DDL_DIMENSIONES)
            _migrar_historico_si_aplica(conn)
            conn.executescript(DDL_HISTORICO)

            # UPSERT: si cambias unidad, categoría o factor aquí, la base se actualiza sola.
            conn.executemany(
                """
                INSERT INTO productos
                    (id_producto, nombre_comercial, categoria_economica, unidad_local, factor_conversion_kg)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id_producto) DO UPDATE SET
                    nombre_comercial = excluded.nombre_comercial,
                    categoria_economica = excluded.categoria_economica,
                    unidad_local = excluded.unidad_local,
                    factor_conversion_kg = excluded.factor_conversion_kg;
                """,
                PRODUCTOS_INICIALES,
            )
            conn.executemany(
                """
                INSERT INTO mercados
                    (id_mercado, nombre_plaza, municipio, distancia_mariquita_km)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id_mercado) DO UPDATE SET
                    nombre_plaza = excluded.nombre_plaza,
                    municipio = excluded.municipio,
                    distancia_mariquita_km = excluded.distancia_mariquita_km;
                """,
                MERCADOS_INICIALES,
            )
            conn.commit()
        logger.info("Base de datos lista en %s", DB_PATH)
    except sqlite3.Error:
        logger.exception("Error SQLite durante la inicialización")
        raise


if __name__ == "__main__":
    inicializar_base_datos()
    print(f"OK -> Base de datos lista en: {DB_PATH}")
