import pytest

from src.transform.fletes import fletes_por_kg

BOG, IBA = "Corabastos S.A.", "Plaza de Mercado La 21 (SIPSA)"


def test_flete_con_camion_lleno_coincide_con_sicetac():
    f = fletes_por_kg()
    assert f[BOG] == pytest.approx(123.65, abs=0.01)  # 123.654,67 COP/t
    assert f[IBA] == pytest.approx(74.51, abs=0.01)   # 74.507,22 COP/t


def test_media_carga_duplica_el_flete_y_carga_invalida_falla():
    assert fletes_por_kg(4.5)[BOG] == pytest.approx(247.31, abs=0.01)
    for carga in (0, -1, 9.5):
        with pytest.raises(ValueError):
            fletes_por_kg(carga)
