# import glob, pdfplumber
# # from src.catalogo import clasificar_producto

# # ruta = sorted(glob.glob("data/raw/Boletin_diario_*.pdf"))[-1]
# # claves = ("AGUACATE", "MANGOS", "PANELA", "CACAO")
# # with pdfplumber.open(ruta) as pdf:
    # # for pagina in pdf.pages:
        # # for tabla in pagina.extract_tables():
            # # for fila in tabla:
                # # if fila and fila[0]:
                    # # nombre = " ".join(str(fila[0]).split()).upper()
                    # # if any(k in nombre for k in claves):
                        # # print(nombre, "->", clasificar_producto(nombre))
                        

# ruta = sorted(glob.glob("data/raw/Boletin_diario_*.pdf"))[-1]
# with pdfplumber.open(ruta) as pdf:
    # for pagina in pdf.pages:
        # for tabla in pagina.extract_tables():
            # for fila in tabla:
                # if fila and fila[0] and "AGUACATE" in str(fila[0]).upper():
                    # print(fila)


import glob, pdfplumber, pandas as pd
claves = ("MANGOSTIN", "HASS", "PANELA", "CACAO")

for ruta in sorted(glob.glob("data/raw/*.pdf")):
    with pdfplumber.open(ruta) as pdf:
        for i, pag in enumerate(pdf.pages):
            for linea in (pag.extract_text() or "").upper().split("\n"):
                if any(k in linea for k in claves):
                    print(ruta[-12:], "pág", i + 1, "|", linea[:110])

archivos = sorted(glob.glob("data/raw/SIPSA_*.xls*"))
print("Archivos SIPSA encontrados:", len(archivos))
for ruta in archivos:
    for hoja, df in pd.read_excel(ruta, sheet_name=None, header=None).items():
        print("--", ruta[-25:], "| hoja:", hoja, "| filas:", len(df))
        for i, fila in df.iterrows():
            txt = " ".join(str(v) for v in fila if pd.notna(v)).upper()
            if any(k in txt for k in claves):
                print("  fila", i, "|", txt[:120])