# 🌱 Sistema de Inteligencia de Mercados Agrícolas — Norte del Tolima

[![Actualizar Precios](https://github.com/jonhiersr/inteligencia-mercados-tolima/actions/workflows/actualizar_precios.yml/badge.svg)](https://github.com/jonhiersr/inteligencia-mercados-tolima/actions/workflows/actualizar_precios.yml)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://python.org)
[![Streamlit App](https://img.shields.io/badge/Streamlit-app-FF4B4B.svg)](https://inteligencia-mercados-tolima-norte.streamlit.app/)
[![UNAD](https://img.shields.io/badge/UNAD-Proyecto%20de%20grado-green.svg)](https://www.unad.edu.co)

Herramienta de analítica de datos e inteligencia comercial diseñada para reducir las asimetrías de información de precios en el sector agropecuario de **San Sebastián de Mariquita y el Norte del Tolima (Colombia)**.

El sistema recolecta, estandariza y analiza las cotizaciones mayoristas de **Corabastos S.A. (Bogotá)** y **DANE - SIPSA (Plaza La 21 de Ibagué)**, transformando los precios por kilogramo a las **unidades de comercialización locales** (canastilla, bulto, racimo, caja, arroba) y calculando una **paridad en finca de referencia**.

---

## 🎯 Objetivos del Proyecto

* **Automatizar la captura de datos (ETL):** Extraer los boletines oficiales de precios mayoristas sin intervención manual.
* **Estandarizar unidades locales:** Convertir cotizaciones mayoristas (`$/kg`) al empaque usado por los productores del Norte del Tolima.
* **Calcular indicadores económicos:** Estimar el **Precio de referencia neto** (precio mayorista menos merma/comisión y flete) y la **Prima por Calidad Extra** (donde la fuente publica precios por calidad).
* **Democratizar el acceso a la información:** Tablero interactivo para móvil y escritorio, con simulación de ventas y exportación a **PDF** y **CSV**.

---

## 🏗️ Arquitectura del Sistema

```text
inteligencia-mercados-tolima/
├── .github/workflows/actualizar_precios.yml   # Pruebas + ETL diario (GitHub Actions)
├── data/
│   ├── database/precios_mariquita.db          # Base relacional SQLite
│   ├── processed/                             # CSV de series e indicadores
│   └── raw/                                   # Boletines descargados (no se versionan)
├── logs/scraper_errors.log                    # Bitácora de ejecución
├── src/
│   ├── utils.py                               # Logging, lectura de números/fechas, HTTP
│   ├── catalogo.py                            # Catálogo de productos y clasificación
│   ├── app/
│   │   ├── dashboard.py                       # Tablero Streamlit
│   │   ├── formatos.py                        # Formato de pesos y porcentajes (N/D)
│   │   └── informe_pdf.py                     # Informe ejecutivo en PDF
│   ├── database/db_setup.py                   # Esquema, migración y dimensiones
│   ├── extractors/
│   │   ├── corabastos_pdf.py                  # Boletines PDF de Corabastos
│   │   └── sipsa_scraper.py                   # Anexos Excel DANE - SIPSA
│   └── transform/
│       ├── analisis_economico.py              # Precio de referencia neto y prima por calidad
│       └── etl_mariquita.py                   # Pipeline: extraer, limpiar, cargar, exportar
├── tests/                                     # Pruebas que no usan la red
├── requirements.txt / requirements-dev.txt
└── README.md
```

---

## 🌾 Canasta Agropecuaria Monitoreada

El modelo contempla **12 productos** de la economía campesina de Mariquita y su área de influencia. Un producto aparece en el tablero solo cuando alguna fuente lo publica ese día.

| Categoría Económica | Productos | Unidad Local (kg) |
| :--- | :--- | :--- |
| **Frutas Exóticas** | Mangostino | Canastilla (18) |
| **Frutas Tropicales** | Aguacate Papelillo/Lorena, Aguacate Hass, Guanábana, Papaya Maradol/Melona | Canastilla (20–24) |
| **Cítricos** | Limón Tahití/Común, Naranja Valencia/Tangelo | Bulto (45–50) |
| **Permanentes** | Plátano Hartón Verde | Racimo (25) |
| **Transitorios** | Yuca Armenia/Llanera | Bolsa (30) |
| **Hortalizas** | Tomate Chonto/Larga Vida | Canastilla (22) |
| **Agroindustria** | Panela Redonda/Cuadrada, Cacao Seco | Caja (24) / Arroba (12,5) |

---

## 🚀 Instalación y Ejecución Local

```bash
git clone https://github.com/jonhiersr/inteligencia-mercados-tolima.git
cd inteligencia-mercados-tolima

python -m venv venv
# Windows (PowerShell):  .\venv\Scripts\Activate.ps1
# Linux/Mac:             source venv/bin/activate
pip install -r requirements-dev.txt

python -m pytest -q                       # pruebas (sin red)
python -m src.database.db_setup           # crea/migra la base
python -m src.transform.etl_mariquita     # descarga, limpia y carga
streamlit run src/app/dashboard.py        # tablero
```

El ETL termina con código de salida 1 si **ninguna** fuente respondió, para que GitHub Actions marque la ejecución como fallida.

---

## 🧮 Metodología y Limitaciones

* **Corabastos:** el boletín trae precio Extra y Primera por empaque. El rango por kg se obtiene dividiendo cada precio entre la cantidad del empaque, y el **precio medio** es el punto medio entre ambas calidades. El extractor contrasta el resultado con el precio por unidad que publica el boletín y descarta los valores fuera de rango.
* **DANE - SIPSA:** se toma el precio que el anexo publica para Ibagué. Si el anexo trae mínimo y máximo (se detectan por encabezado) se cargan; **si no los trae quedan vacíos (N/D). No se inventan rangos.** La fecha del anexo se lee del archivo; si no aparece, se usa la fecha de descarga y queda registrado en la bitácora.
* **Precio de referencia neto** = precio medio × (1 − merma y comisión %) − flete (COP/kg), calculada con el **último precio de cada plaza**, no con el promedio histórico. Es una **referencia de ingreso neto**, no un precio garantizado. El flete por plaza se toma del SICE-TAC (Ministerio de Transporte, periodo 2026-12-01) y se reparte entre la carga del camión (`src/transform/fletes.py`, actualizar cada mes). La merma/comisión y la carga son supuestos editables que deben calibrarse con productores y transportadores en la plaza de Mariquita.
* **Prima por calidad** = (máx − mín) / mín, solo donde la fuente publica precios por calidad.
* **Cobertura:** el tablero advierte cuando el histórico tiene menos de 7 fechas; las tendencias solo son confiables cuando se acumulan boletines diarios.

---

## ⚙️ Automatización (CI/CD)

`.github/workflows/actualizar_precios.yml` corre de **lunes a sábado (8:30 a. m. hora Colombia)**: instala dependencias, ejecuta las pruebas, corre el ETL y sube la base SQLite y los CSV al repositorio, lo que actualiza el tablero en **Streamlit Community Cloud**. Si falla, conserva la bitácora como artefacto.

---

## 📊 Fuentes de Información Oficial

* **Corporación de Abastos de Bogotá S.A. (Corabastos):** Boletines diarios de precios mayoristas.
* **DANE — SIPSA, Componente Precios Mayoristas.**

---

## 🎓 Créditos Académicos

* **Autor:** Jonhier Saavedra Rodríguez *(Programa de Economía — Universidad Nacional Abierta y a Distancia - UNAD)*
* **Ubicación de estudio:** San Sebastián de Mariquita, Tolima, Colombia.
* **Licencia:** Uso académico y de extensión rural.
