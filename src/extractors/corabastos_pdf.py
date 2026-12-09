import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pdfplumber

from src.catalogo import clasificar_producto, es_variedad_en_radar
from src.utils import RAW_DIR, configurar_logging, normalizar_texto, parsear_numero, solicitar

configurar_logging()
logger = logging.getLogger(__name__)

PRECIO_KG_MIN = 200.0
PRECIO_KG_MAX = 80000.0

COLUMNAS = [
    "fecha_captura", "id_producto", "producto_origen", "presentacion",
    "mercado_destino", "precio_min_kg", "precio_max_kg", "precio_medio_kg",
    "variacion_dia", "fuente_origen",
]

RE_PRECIO = re.compile(r"\$\s?[\d.,]+")
RE_NUMERO = re.compile(r"\d+(?:[.,]\d+)?")
RE_PRESENTACION_FINAL = re.compile(
    r"(?:\s(?:KILO|BULTO|CAJA|DE|MADERA|CANASTILLA|BOLSA|TONELADA|DOCENA|ATADO|PAQUETE|ROLLO|ARROBA))+$"
)


class CorabastosExtractor:
    def __init__(self) -> None:
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        self.base_uploads_url = "https://corabastos.com.co/wp-content/uploads"
        self._avisados: set[str] = set()

    def construir_url_fecha(self, fecha: datetime) -> str:
        anio = fecha.strftime("%Y")
        mes = fecha.strftime("%m")
        fecha_str = fecha.strftime("%Y%m%d")
        return f"{self.base_uploads_url}/{anio}/{mes}/Boletin_diario_{fecha_str}.pdf"

    def descargar_boletin(
        self, fecha_objetivo: datetime | None = None, max_dias_atras: int = 7
    ) -> tuple[Path | None, str]:
        """Busca el boletín desde hoy hacia atrás hasta encontrar el último publicado."""
        fecha_actual = fecha_objetivo or datetime.now()

        for intento in range(max_dias_atras):
            fecha_consulta = fecha_actual - timedelta(days=intento)
            url_pdf = self.construir_url_fecha(fecha_consulta)
            fecha_iso = fecha_consulta.strftime("%Y-%m-%d")
            ruta_pdf = RAW_DIR / f"Boletin_diario_{fecha_consulta.strftime('%Y%m%d')}.pdf"

            if ruta_pdf.exists():
                logger.info("Boletín encontrado en caché local: %s", ruta_pdf.name)
                return ruta_pdf, fecha_iso

            try:
                resp = solicitar(url_pdf, timeout=20)
                if resp.status_code == 200 and b"%PDF" in resp.content[:10]:
                    ruta_pdf.write_bytes(resp.content)
                    logger.info("Descarga Corabastos exitosa: %s", url_pdf)
                    return ruta_pdf, fecha_iso
            except Exception as exc:  # red caída, timeout, etc.
                logger.warning("Intento fallido en %s: %s", url_pdf, exc)

        logger.error("No se encontró boletín PDF publicado en los últimos %d días.", max_dias_atras)
        return None, ""

    # ------------------------------------------------------------------ extracción
    def extraer_precios_desde_pdf(self, ruta_pdf: Path, fecha_boletin: str) -> pd.DataFrame:
        """Lee TODAS las páginas por tablas y por texto, y combina ambos resultados.

        pdfplumber no siempre detecta todas las filas como tabla (p. ej. la panela en la pág. 4 o el
        aguacate Hass en la pág. 7 del boletín del 4-dic-2026), así que el texto plano actúa como red
        de seguridad y no se descarta ninguna página.
        """
        datos: list[dict] = []
        try:
            with pdfplumber.open(ruta_pdf) as pdf:
                for pagina in pdf.pages:
                    for tabla in pagina.extract_tables():
                        for fila in tabla:
                            if not fila or len(fila) < 7 or not fila[0]:
                                continue
                            nombre = re.sub(r"\s+", " ", str(fila[0])).upper().strip()
                            if nombre == "NOMBRE":
                                continue
                            registro = self._procesar_fila_tabla(fila, nombre, fecha_boletin)
                            if registro:
                                datos.append(registro)

                    datos.extend(self._procesar_texto_pagina(pagina.extract_text() or "", fecha_boletin))

            df = pd.DataFrame(datos, columns=COLUMNAS)
            # Una misma fila puede salir por tabla y por texto: se conserva la de tabla (nombres más limpios).
            df = df.drop_duplicates(
                subset=["id_producto", "precio_min_kg", "precio_max_kg", "precio_medio_kg"], keep="first"
            ).reset_index(drop=True)
            logger.info("Extracción PDF (%s): %d registros.", ruta_pdf.name, len(df))
            return df
        except Exception:
            logger.exception("Error procesando PDF %s", ruta_pdf.name)
            return pd.DataFrame(columns=COLUMNAS)

    def _avisar_no_clasificado(self, texto: str) -> None:
        if es_variedad_en_radar(texto):
            clave = normalizar_texto(texto)[:60]
            if clave not in self._avisados:
                self._avisados.add(clave)
                logger.info("Corabastos: variedad fuera del catálogo (se omite): %s", clave)

    def _construir_registro(
        self, id_prod: str, nombre: str, presentacion: str, cantidad: float | None,
        extra: float | None, primera: float | None, unidad: float | None,
        variacion: str, fecha_boletin: str,
    ) -> dict | None:
        """Convierte los tres precios del boletín en mín/máx/medio por kg.

        Columnas del boletín (verificadas con boletines reales): [precio Extra del empaque,
        precio Primera del empaque, precio por unidad]. El precio por unidad es Extra / cantidad.
        """
        if not cantidad or cantidad <= 0:
            cantidad = 1.0
        if not unidad or not (PRECIO_KG_MIN <= unidad <= PRECIO_KG_MAX):
            return None

        p_max = round(extra / cantidad, 2) if extra else None
        p_min = round(primera / cantidad, 2) if primera else None
        if p_min is not None and p_max is not None:
            if p_min > p_max:
                p_min, p_max = p_max, p_min
            p_medio = round((p_min + p_max) / 2, 2)
        else:
            p_medio = unidad

        return {
            "fecha_captura": fecha_boletin,
            "id_producto": id_prod,
            "producto_origen": normalizar_texto(nombre),
            "presentacion": presentacion,
            "mercado_destino": "Corabastos_Bogota",
            "precio_min_kg": p_min,
            "precio_max_kg": p_max,
            "precio_medio_kg": p_medio,
            "variacion_dia": variacion,
            "fuente_origen": "CORABASTOS_PDF",
        }

    def _procesar_fila_tabla(self, fila: list, nombre_crudo: str, fecha_boletin: str) -> dict | None:
        clasificacion = clasificar_producto(nombre_crudo)
        if clasificacion is None:
            self._avisar_no_clasificado(nombre_crudo)
            return None
        id_prod, _ = clasificacion

        celdas = [re.sub(r"\s+", " ", str(c)).strip() for c in fila if c and str(c).strip()]
        if len(celdas) < 5:
            return None

        presentacion = f"{celdas[1]} ({celdas[2]} {celdas[3]})" if len(celdas) > 3 else celdas[1]
        cantidad = parsear_numero(celdas[2]) if len(celdas) > 2 else None

        precios_celdas = [c for c in celdas if "$" in c]
        if len(precios_celdas) < 3:
            return None

        variacion = celdas[-1] if "$" not in celdas[-1] else "Estable"
        return self._construir_registro(
            id_prod, nombre_crudo, presentacion, cantidad,
            parsear_numero(precios_celdas[0]), parsear_numero(precios_celdas[1]),
            parsear_numero(precios_celdas[2]), variacion, fecha_boletin,
        )

    def _procesar_texto_pagina(self, texto: str, fecha_boletin: str) -> list[dict]:
        """Procesa el texto plano de una página (une el nombre cuando se parte en dos líneas)."""
        registros: list[dict] = []
        previa = ""
        for linea in texto.split("\n"):
            registro = self._procesar_linea_texto(linea, fecha_boletin)
            if registro is None and len(RE_PRECIO.findall(linea)) >= 3 and previa:
                registro = self._procesar_linea_texto(f"{previa} {linea}", fecha_boletin)
            if registro:
                registros.append(registro)
            previa = linea if "$" not in linea else ""
        return registros

    def _procesar_linea_texto(self, linea: str, fecha_boletin: str) -> dict | None:
        """Formato: NOMBRE PRESENTACION CANTIDAD UNIDAD $extra $primera $por_unidad VARIACION.

        Ej.: "PANELA CAJA 20 CAJA $90,000 $90,000 $4,500 ESTABLE".
        """
        linea_u = " ".join(linea.upper().split())
        precios = RE_PRECIO.findall(linea_u)
        if len(precios) < 3:
            return None

        prefijo = linea_u.split("$")[0].strip()
        clasificacion = clasificar_producto(prefijo)
        if clasificacion is None:
            self._avisar_no_clasificado(prefijo)
            return None
        id_prod, _ = clasificacion

        numeros = list(RE_NUMERO.finditer(prefijo))
        cantidad = parsear_numero(numeros[-1].group()) if numeros else None
        antes = prefijo[: numeros[-1].start()].strip() if numeros else prefijo
        despues = prefijo[numeros[-1].end():].strip() if numeros else ""

        nombre = RE_PRESENTACION_FINAL.sub("", antes).strip()
        nombre = re.sub(r"\sX$", "", nombre) or antes
        palabra_pres = antes.split()[-1] if antes else ""
        presentacion = f"{palabra_pres} ({numeros[-1].group()} {despues})".strip() if numeros else palabra_pres

        ultimo_precio = list(RE_PRECIO.finditer(linea_u))[2]
        variacion = linea_u[ultimo_precio.end():].strip().capitalize() or "Estable"

        return self._construir_registro(
            id_prod, nombre, presentacion, cantidad,
            parsear_numero(precios[0]), parsear_numero(precios[1]), parsear_numero(precios[2]),
            variacion, fecha_boletin,
        )
