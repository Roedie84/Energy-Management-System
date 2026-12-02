"""v5.272.0 (L-EMS-086, Ruud 02-12 "Akkoord"): ontlaadbanden alleen als ze aantoonbaar afwijken."""
import pytest

from custom_components.energy_management_system import accukosten as A


def _b(eta, rondes, onz, kwh=20.0):
    return {"rendement_procent": eta, "betrouwbaar": True, "kwartieren": 100,
            "kwh": kwh, "rondes": rondes, "onzekerheid_procentpunt": onz}


def _banden(*drie):
    return dict(zip(A.BAND_NAMEN, drie))


def test_stand_van_2_december_wordt_een_getal():
    """Live 02-12: 106,9 ±5,4 / 96,4 ±2,7 / 98,5 ±1,0 -> alle drie het totaal."""
    uit = A.band_voor_plan(_banden(_b(106.9, 11, 5.4, 6.0), _b(96.4, 30, 2.7, 40.0), _b(98.5, 25, 1.0, 60.0)))
    totaal = (1.069 * 6 + 0.964 * 40 + 0.985 * 60) / 106
    assert uit == pytest.approx([totaal] * 3)


def test_band_die_duidelijk_afwijkt_blijft():
    uit = A.band_voor_plan(_banden(_b(99.0, 20, 1.0), _b(90.0, 20, 1.0), _b(99.0, 20, 1.0)))
    totaal = (0.99 + 0.90 + 0.99) / 3
    assert uit[1] == pytest.approx(0.90)
    assert uit[0] == pytest.approx(0.99)  # 3 pt > 2 x 1,0: blijft
    assert totaal == pytest.approx(0.96)


def test_grens_precies_twee_keer_de_onzekerheid_is_niet_afwijkend():
    # totaal 100 %; band 1 op 104 ±2 -> precies 2x -> totaal
    uit = A.band_voor_plan(_banden(_b(96.0, 20, 2.0), _b(104.0, 20, 2.0), _b(100.0, 20, 5.0)))
    assert uit == pytest.approx([1.0, 1.0, 1.0])


def test_zonder_onzekerheid_zoals_voorheen():
    d = _banden(_b(100.9, 29, None), _b(106.2, 16, None), _b(106.9, 3, None))
    assert A.band_voor_plan(d) == pytest.approx([1.009, 1.062, 1.062])


def test_buurband_krijgt_het_totaal():
    """Een band op te weinig rondes neemt het (samengevoegde) cijfer van zijn buur."""
    uit = A.band_voor_plan(_banden(_b(98.0, 20, 2.0), _b(99.0, 20, 2.0), _b(110.0, 3, None)))
    assert uit == pytest.approx([0.985, 0.985, 0.985])
