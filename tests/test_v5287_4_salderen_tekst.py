"""v5.287.4: de informatieve regel na het einde van de saldering noemt geen
verouderde 'nog niet geherkalibreerd' meer (dagcontrole 01-01-2027)."""
from tests.test_salderen_end_financial_model import _make, NA_SALDEREN, MARKT_EUR


def test_informatief_na_salderen_zegt_dat_het_waardeplan_meerekent(make_coordinator, hass):
    coordinator = _make(make_coordinator, hass, NA_SALDEREN)
    coordinator.salderen_active = False
    coordinator.current_feedin_value_eur_per_kwh = MARKT_EUR

    regels = [p for p in coordinator.get_diagnostic_summary()["informatief"] if "Salderen is vervallen" in p]

    assert len(regels) == 1
    assert "geherkalibreerd" not in regels[0]
    assert "waardeplan" in regels[0]
