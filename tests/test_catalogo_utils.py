from src.catalogo import clasificar_producto
from src.utils import detectar_fecha, parsear_numero


def test_aguacate_hass_no_cae_en_aguacate_generico():
    assert clasificar_producto("AGUACATE HASS")[0] == "FRU_AGU_02"
    assert clasificar_producto("Aguacate Hass kg")[0] == "FRU_AGU_02"


def test_aguacate_papelillo_y_generico():
    assert clasificar_producto("AGUACATE PAPELILLO")[0] == "FRU_AGU_01"
    assert clasificar_producto("AGUACATE")[0] == "FRU_AGU_01"


def test_tildes_y_plurales():
    assert clasificar_producto("GUANÁBANA")[0] == "FRU_GUA_01"
    assert clasificar_producto("LIMONES TAHITI")[0] == "FRU_LIM_01"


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
