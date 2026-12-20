"""v5.287.1: inhoud van de thuisaccu na een herstart (19-12 12:20 en 16:26).

De Zendure-manager meldde een minuut lang 2,88 en 2,40 kWh als totaal
(alleen een deel van de units), terwijl de beschikbare energie al compleet
was (7,33 kWh). De kruistoets rekende 264,7 % en 315,6 % en meldde Ruud
'fout in de integratie'.
"""
from custom_components.energy_management_system import zendure_inventaris as ZI

from tests.test_v5285_zendure_herkenning import CONFIG, IDS, MANAGER, NIEUW, OUD, _Nep, _staten

MGR = "sensor.zendure_manager_total_kwh"


def test_inhoud_nooit_minder_dan_de_som_van_de_units():
    inv = ZI.inventaris([MANAGER, OUD, NIEUW], _staten())
    staten = {MGR: "2.4", OUD["entiteiten"]["total_kwh"]: "5.76", NIEUW["entiteiten"]["total_kwh"]: "2.4"}
    assert ZI.inhoud_totaal(inv, staten) == 8.16
    staten[MGR] = "8.16"
    assert ZI.inhoud_totaal(inv, staten) == 8.16
    # unit-sensoren nog onbekend: dan de manager
    assert ZI.inhoud_totaal(inv, {MGR: "8.16"}) == 8.16
    assert ZI.inhoud_totaal(inv, {}) is None


def test_live_waarde_van_het_managertotaal_na_een_herstart():
    staten = _staten(**{MGR: "2.4", OUD["entiteiten"]["total_kwh"]: "5.76", NIEUW["entiteiten"]["total_kwh"]: "2.4"})
    nep = _Nep([MANAGER, OUD, NIEUW], staten, CONFIG)
    nep.zendure_herken()
    nep._zendure_eigen_ids()
    assert nep.config["battery_total_capacity_sensor_entity"] == MGR
    assert abs(nep._zendure_live_waarde(MGR) - 8.16) < 1e-9
    # andere sensoren blijven de gewone weg gaan
    assert nep._zendure_live_waarde("sensor.zendure_manager_available_kwh") is None


def test_een_unit_laat_het_managertotaal_met_rust():
    staten = _staten(**{MGR: "5.76", OUD["entiteiten"]["total_kwh"]: "5.76"})
    nep = _Nep([MANAGER, OUD], staten, CONFIG)
    nep.zendure_herken()
    nep._zendure_eigen_ids()
    assert nep._zendure_live_waarde(MGR) is None


def test_kruistoets_slaat_een_onmogelijke_inhoud_over():
    import inspect

    from custom_components.energy_management_system import coordinator

    bron = inspect.getsource(coordinator.EnergyManagementSystemCoordinator.get_spiegelcontrole)
    assert "capaciteit < beschikbaar" in bron
