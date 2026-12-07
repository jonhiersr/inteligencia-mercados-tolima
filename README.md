# 🌱 Sistema de Inteligencia de Mercados Agrícolas — Norte del Tolima

[![Actualizar Precios](https://shields.io)](.github/workflows/actualizar_precios.yml)
[![Python 3.11+](https://shields.io)](https://python.org)
[![Streamlit App](https://shields.io)](https://inteligencia-mercados-tolima-norte.streamlit.app/)
[![UNAD](https://shields.io)

Herramienta de analítica de datos e inteligencia comercial diseñada para reducir las asimetrías de información de precios en el sector agropecuario de **San Sebastián de Mariquita y el Norte del Tolima (Colombia)**.

El sistema recolecta, estandariza y analiza diariamente las cotizaciones mayoristas de **Corabastos S.A. (Bogotá)** y **DANE - SIPSA (Plaza La 21 de Ibagué)**, transformando los precios por kilogramo a las **unidades de comercialización locales** (canastilla, bulto, carga, arroba) y calculando precios piso justos de paridad en finca.

---

## 🎯 Objetivos del Proyecto

* **Automatizar la captura de datos (ETL):** Extraer diariamente los boletines oficiales de precios mayoristas sin intervención manual.
* **Estandarizar unidades locales:** Convertir cotizaciones mayoristas (`$/kg`) al empaque real utilizado por los productores del Norte del Tolima.
* **Calcular indicadores económicos:** Estimar el **Precio de Paridad en Finca** (descontando fletes interdepartamentales) y la **Prima por Calidad Extra** (incentivo económico por clasificación poscosecha).
* **Democratizar el acceso a la información:** Proveer un tablero interactivo accesible desde dispositivos móviles y escritorio, con simulación de ventas y exportación de informes ejecutivos en **PDF** y **CSV**.

---

## 🏗️ Arquitectura del Sistema

```text
inteligencia-mercados-tolima/
├── .github/
│   └── workflows/
│       └── actualizar_precios.yml   # Orquestación diaria automática (GitHub Actions)
├── data/
│   ├── database/
│   │   └── precios_mariquita.db     # Base de datos relacional SQLite
│   ├── processed/
│   │   ├── series_precios_mariquita.csv
│   │   └── indicadores_economicos_mariquita.csv
│   └── raw/                         # Boletines PDF y Excel descargados
├── logs/
│   └── scraper_errors.log           # Bitácora de auditoría y ejecución
├── src/
│   ├── app/
│   │   └── dashboard.py             # Aplicación web interactiva en Streamlit
│   ├── database/
│   │   └── db_setup.py              # Esquema dimensional (productos, mercados, histórico)
│   ├── extractors/
│   │   ├── corabastos_pdf.py        # Extractor de boletines PDF de Corabastos S.A.
│   │   └── sipsa_scraper.py         # Extractor de anexos Excel diarios DANE - SIPSA
│   └── transform/
│       ├── analisis_economico.py    # Cálculo de paridad en finca y prima por calidad
│       └── etl_mariquita.py         # Pipeline principal de limpieza, carga y exportación
├── requirements.txt
└── README.md
```

---

## 🌾 Canasta Agropecuaria Monitoreada

El modelo cubre **12 productos estratégicos** de la economía campesina de Mariquita y su área de influencia:

| Categoría Económica | Productos Monitoreados | Unidad Local Estándar |
| :--- | :--- | :--- |
| **Frutales** | Mangostino, Aguacate Papelillo/Lorena, Aguacate Hass, Guanábana, Papaya Maradol, Limón Tahití, Naranja Valencia | Canastilla (20–25 kg) / Bulto (50 kg) |
| **Tubérculos y Plátanos** | Plátano Hartón Verde, Yuca Armenia/Llanera | Bolsa (30 kg) / Bulto (50 kg) |
| **Hortalizas** | Tomate Chonto | Canastilla (22 kg) |
| **Agroindustria** | Panela Redonda/Cuadrada, Cacao Seco | Caja/Bulto (24–50 kg) |

---

## 🚀 Instalación y Ejecución Local

### 1. Clonar el repositorio
```bash
git clone https://github.com<tu-usuario>/inteligencia-mercados-tolima.git
cd inteligencia-mercados-tolima
```

### 2. Crear entorno virtual e instalar dependencias
```bash
python -m venv venv
# En Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# En Linux/Mac:
source venv/bin/activate

pip install -r requirements.txt
```

### 3. Inicializar base de datos y ejecutar el pipeline ETL
```bash
python -m src.database.db_setup
python -m src.transform.etl_mariquita
```

### 4. Iniciar el tablero interactivo
```bash
streamlit run src/app/dashboard.py
```

---

## ⚙️ Automatización (CI/CD)

El proyecto cuenta con un flujo programado en **GitHub Actions** (`.github/workflows/actualizar_precios.yml`) que se ejecuta automáticamente de **lunes a sábado** después de la publicación de los boletines mayoristas, actualizando la base de datos SQLite y los datasets procesados en el repositorio para su visualización en tiempo real en **Streamlit Community Cloud**.

---

## 📊 Fuentes de Información Oficial

* **Corporación de Abastos de Bogotá S.A. (Corabastos):** Boletines diarios de precios mayoristas.
* **Departamento Administrativo Nacional de Estadística (DANE):** Sistema de Información de Precios y Abastecimiento del Sector Agropecuario (**SIPSA** — Componente Precios Mayoristas).

---

## 🎓 Créditos Académicos

* **Autor:** Jonhhier Saavedra Rodriguez *(Programa de Economía — Universidad Nacional Abierta y a Distancia - UNAD)*
* **Ubicación de estudio:** San Sebastián de Mariquita, Tolima, Colombia.
* **Licencia:** Uso académico y de extensión rural.
