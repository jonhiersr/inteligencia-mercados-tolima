from pathlib import Path
from src.extractors.sipsa_scraper import SipsaExtractor
from src.extractors.corabastos_pdf import CorabastosExtractor

def ejecutar_pruebas():
    print("=== INICIANDO AUDITORÍA DE EXTRACTORES ===")
    
    # 1. Prueba DANE - SIPSA
    print("\n[1/2] Probando conexión y extracción DANE - SIPSA...")
    sipsa = SipsaExtractor()
    enlaces = sipsa.obtener_enlaces_excel()
    assert len(enlaces) > 0, "Fallo: No se encontraron enlaces Excel en el DANE."
    print(f"OK -> Enlaces detectados: {len(enlaces)}")
    
    archivo_xl = sipsa.descargar_boletin(enlaces[0])
    assert archivo_xl is not None and archivo_xl.exists(), "Fallo: No se descargó el Excel."
    df_sipsa = sipsa.procesar_excel_sipsa(archivo_xl)
    print(f"OK -> Filas filtradas para Mariquita: {len(df_sipsa)}")

    # 2. Prueba Corabastos PDF
    print("\n[2/2] Probando conexión y lectura PDF Corabastos...")
    corabastos = CorabastosExtractor()
    archivo_pdf = corabastos.descargar_ultimo_pdf()
    if archivo_pdf and archivo_pdf.exists():
        df_cora = corabastos.extraer_precios_desde_pdf(archivo_pdf)
        print(f"OK -> Registros extraídos del PDF: {len(df_cora)}")
        if not df_cora.empty:
            print(df_cora[["id_producto", "producto_origen", "precio_medio_kg"]].head(3))
    else:
        print("AVISO -> Hoy no hay boletín PDF publicado o cambió la URL (revisar logs).")

    print("\n=== AUDITORÍA FINALIZADA ===")

if __name__ == "__main__":
    ejecutar_pruebas()
