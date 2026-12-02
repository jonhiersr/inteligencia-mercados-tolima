import logging
import sqlite3
from pathlib import Path

# Configuración de rutas multiplataforma (Windows compatible)
BASE_DIR = Path(__file__).resolve().parents[2]
DB_DIR = BASE_DIR / "data" / "database"
LOG_DIR = BASE_DIR / "logs"

DB_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DB_DIR / "precios_mariquita.db"

logging.basicConfig(
    filename=LOG_DIR / "scraper_errors.log",
    level=logging.INFO,
    format="%(asctime)s - [DB_SETUP] - %(levelname)s - %(message)s",
    encoding="utf-8",
)


def obtener_conexion() -> sqlite3.Connection:
    """Establece conexión con SQLite habilitando llaves foráneas."""
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def inicializar_base_datos() -> None:
    """Crea el esquema relacional y precarga las tablas dimensionales."""
    ddl_script = """
    -- 1. Tabla Dimensional de Productos Regionales
    CREATE TABLE IF NOT EXISTS productos (
        id_producto TEXT PRIMARY KEY,
        nombre_comercial TEXT NOT NULL,
        categoria_economica TEXT NOT NULL,
        unidad_local TEXT NOT NULL,
        factor_conversion_kg REAL NOT NULL CHECK (factor_conversion_kg > 0)
    );

    -- 2. Tabla Dimensional de Mercados Espaciales
    CREATE TABLE IF NOT EXISTS mercados (
        id_mercado TEXT PRIMARY KEY,
        nombre_plaza TEXT NOT NULL,
        municipio TEXT NOT NULL,
        distancia_mariquita_km REAL NOT NULL
    );

    -- 3. Tabla de Hechos: Series de Tiempo de Precios Agrícolas
    CREATE TABLE IF NOT EXISTS historico_precios (
        id_registro INTEGER PRIMARY KEY AUTOINCREMENT,
        fecha_captura DATE NOT NULL,
        id_producto TEXT NOT NULL,
        id_mercado TEXT NOT NULL,
        producto_origen TEXT NOT NULL,
        presentacion_origen TEXT,
        precio_min_kg REAL NOT NULL CHECK (precio_min_kg >= 0),
        precio_max_kg REAL NOT NULL CHECK (precio_max_kg >= 0),
        precio_medio_kg REAL NOT NULL CHECK (precio_medio_kg >= 0),
        precio_equivalente_local REAL,
        variacion_dia TEXT,
        fuente_origen TEXT NOT NULL,
        fecha_insercion TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (id_producto) REFERENCES productos(id_producto),
        FOREIGN KEY (id_mercado) REFERENCES mercados(id_mercado),
        UNIQUE(fecha_captura, id_producto, id_mercado, producto_origen)
    );

    -- Índices para acelerar consultas del Dashboard por fecha y producto
    CREATE INDEX IF NOT EXISTS idx_precios_fecha ON historico_precios(fecha_captura);
    CREATE INDEX IF NOT EXISTS idx_precios_prod ON historico_precios(id_producto);
    """

    productos_iniciales = [
        ("FRU_MAN_01", "Mangostino", "Frutas Exoticas", "Canastilla (18 kg)", 18.0),
        ("FRU_AGU_01", "Aguacate Papelillo / Lorena", "Frutas Tropicales", "Canastilla (22 kg)", 22.0),
        ("FRU_AGU_02", "Aguacate Hass", "Frutas Tropicales", "Canastilla (20 kg)", 20.0),
        ("FRU_GUA_01", "Guanábana", "Frutas Tropicales", "Canastilla (20 kg)", 20.0),
        ("FRU_PAP_01", "Papaya Maradol / Melona", "Frutas Tropicales", "Canastilla (24 kg)", 24.0),
        ("FRU_LIM_01", "Limón Tahití / Común", "Citricos", "Bulto (45 kg)", 45.0),
        ("FRU_NAR_01", "Naranja Valencia / Tangelo", "Citricos", "Bulto (50 kg)", 50.0),
        ("TUB_PLA_01", "Plátano Hartón Verde", "Transitorios", "Racimo (25 kg)", 25.0),
        ("TUB_YUC_01", "Yuca Armenia / Llanera", "Transitorios", "Bolsa (30 kg)", 30.0),
        ("HOR_TOM_01", "Tomate Chonto / Larga Vida", "Hortalizas", "Canastilla (22 kg)", 22.0),
        ("AGR_PAN_01", "Panela Redonda / Cuadrada", "Agroindustria", "Caja (24 kg)", 24.0),
        ("AGR_CAC_01", "Cacao Seco en Grano", "Agroindustria", "Arroba (12.5 kg)", 12.5),
    ]

    mercados_iniciales = [
        ("CORABASTOS_BOG", "Corabastos S.A.", "Bogotá D.C.", 185.0),
        ("PLAZA_LA21_IBA", "Plaza de Mercado La 21 (SIPSA)", "Ibagué, Tolima", 115.0),
        ("PLAZA_MARIQUITA", "Plaza de Mercado Mayor", "San Sebastián de Mariquita", 0.0),
    ]

    try:
        with obtener_conexion() as conn:
            cursor = conn.cursor()
            cursor.executescript(ddl_script)

            cursor.executemany(
                """
                INSERT OR IGNORE INTO productos
                (id_producto, nombre_comercial, categoria_economica, unidad_local, factor_conversion_kg)
                VALUES (?, ?, ?, ?, ?);
                """,
                productos_iniciales,
            )

            cursor.executemany(
                """
                INSERT OR IGNORE INTO mercados
                (id_mercado, nombre_plaza, municipio, distancia_mariquita_km)
                VALUES (?, ?, ?, ?);
                """,
                mercados_iniciales,
            )

            conn.commit()
            logging.info(f"Base de datos inicializada correctamente en {DB_PATH}")
            print(f"OK -> Base de datos creada y poblada en: {DB_PATH}")
    except sqlite3.Error as e:
        logging.error(f"Error SQLite durante la inicialización: {e}")
        print(f"ERROR -> {e}")


if __name__ == "__main__":
    inicializar_base_datos()
