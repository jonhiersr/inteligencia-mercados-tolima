from src.catalogo import clasificar_producto
from src.utils import detectar_fecha, parsear_numero


def test_aguacate_hass_no_cae_en_aguacate_generico():
    assert clasificar_producto("AGUACATE HASS")[0] == "FRU_AGU_02"
    assert clasificar_producto("Aguacate Hass kg")[0] == "FRU_AGU_02"


def test_aguacate_papelillo_y_pieles_verdes():
    assert clasificar_producto("AGUACATE PAPELILLO")[0] == "FRU_AGU_01"
    assert clasificar_producto("AGUACATE PIELES VERDES X TONELADA")[0] == "FRU_AGU_01"


def test_variedades_cercanas_no_se_cuelan():
    # Sin sinónimos genéricos: estas variedades NO son el producto monitoreado.
    assert clasificar_producto("AGUACATE CHOQUETTE") is None
    assert clasificar_producto("NARANJA ARMENIA") is None
    assert clasificar_producto("PAPAYA TAINUNG") is None
    assert clasificar_producto("PLATANO COLICERO") is None
    assert clasificar_producto("TOMATE MILANO") is None
    assert clasificar_producto("NARANJA VALENCIA")[0] == "FRU_NAR_01"
    assert clasificar_producto("PLATANO HARTON")[0] == "TUB_PLA_01"


def test_variedad_en_radar_para_el_log():
    from src.catalogo import es_variedad_en_radar
    assert es_variedad_en_radar("NARANJA ARMENIA") is True
    assert es_variedad_en_radar("AGUACATE HASS") is False  # ya está en el catálogo
    assert es_variedad_en_radar("CEBOLLA CABEZONA") is False


def test_tildes_y_plurales():
    assert clasificar_producto("GUANÁBANA")[0] == "FRU_GUA_01"
    assert clasificar_producto("Limón Tahití")[0] == "FRU_LIM_01"
    assert clasificar_producto("GUANÁBANAS")[0] == "FRU_GUA_01"


def test_exclusiones():
    assert clasificar_producto("TOMATE DE ARBOL") is None
    assert clasificar_producto("PLATANO GUINEO") is None


def test_producto_no_monitoreado():
    assert clasificar_producto("CEBOLLA CABEZONA") is None


def test_parsear_numero_formato_colombiano():
    assert parsear_numero("$2.143") == 2143.0
    assert parsear_numero("$ 15.000") == 15000.0
    assert parsear_numero("12,5") == 12.5
    assert parsear_numero("1.234,56") == 1234.56
    assert parsear_numero(13000.0) == 13000.0
    assert parsear_numero("sin dato") is None
    assert parsear_numero(None) is None


def test_detectar_fecha():
    assert detectar_fecha("Anexo_2026-12-05.xlsx") == "2026-12-05"
    assert detectar_fecha("Boletín del 05/12/2026") == "2026-12-05"
    assert detectar_fecha("Precios al 5 de diciembre de 2026") == "2026-12-05"
    assert detectar_fecha("informe 30-nov-2026") == "2026-11-30"
    assert detectar_fecha("sin fecha") is None
    assert detectar_fecha("31/02/2026") is None
