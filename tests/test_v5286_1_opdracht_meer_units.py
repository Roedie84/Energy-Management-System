"""v5.286.1: opdrachtcontrole tegen de eigen lezing met meer Zendure-units.

19-12 05:49-06:31 (dagcontrole): opgedragen -3000 W laden (manager, beide
units), de eigen lezing van zendure_lokaal ziet alleen de 2400 AC (-2142 W);
de 2400 AC+ laadde 860-880 W. Alle 14 opdrachten telden als 'niet_gevolgd'.
"""
from pathlib import Path

from custom_components.energy_management_system import opdracht_accu
from custom_components.energy_management_system import zendure_inventaris as ZI

from tests.test_v5285_zendure_herkenning import NIEUW, OUD

MAP = Path(__file__).resolve().parents[1] / "custom_components" / "energy_management_system"


def _inv(online_nieuw=True):
    return {"manager": None, "units": [dict(OUD, online=True), dict(NIEUW, online=online_nieuw)], "modules": []}


STATEN = {
    "sensor.solarflow_2400_ac_grid_input_power": 2142, "sensor.solarflow_2400_ac_output_home_power": 0,
    "sensor.solarflow_2400_ac_grid_input_power_2": 860, "sensor.solarflow_2400_ac_output_home_power_2": 0,
}


def test_overige_units_laden_negatief():
    assert ZI.vermogen_overige_units(_inv(), STATEN, "HOA1") == -860.0


def test_overige_units_ontladen_positief():
    staten = {**STATEN, "sensor.solarflow_2400_ac_grid_input_power_2": 0,
              "sensor.solarflow_2400_ac_output_home_power_2": 800}
    assert ZI.vermogen_overige_units(_inv(), staten, "hoa1 ") == 800.0


def test_een_unit_of_offline_telt_niet():
    assert ZI.vermogen_overige_units(_inv(online_nieuw=False), STATEN, "HOA1") == 0.0
    assert ZI.vermogen_overige_units({"units": [dict(OUD, online=True)]}, STATEN, "HOA1") == 0.0


def test_andere_unit_zonder_vermogen_geeft_none():
    staten = {k: v for k, v in STATEN.items() if not k.endswith("_2")}
    assert ZI.vermogen_overige_units(_inv(), staten, "HOA1") is None


def test_situatie_19_12_telt_als_gevolgd():
    eigen = -2142.0
    som = eigen + ZI.vermogen_overige_units(_inv(), STATEN, "HOA1")
    assert opdracht_accu.beoordeel(-3000, eigen, 2.0, 57.6, 10, 100) == "niet_gevolgd"
    assert opdracht_accu.beoordeel(-3000, som, 2.0, 57.6, 10, 100) == "gevolgd"


def test_coordinator_telt_de_andere_units_mee():
    coord = (MAP / "coordinator.py").read_text()
    stuk = coord.split("    def _accu_volgde_opdracht(")[1].split("\n    def ")[0]
    assert 'self.zendure_overige_units_w(laatste.get("sn"))' in stuk
    herk = (MAP / "zendure_herkenning.py").read_text()
    assert "def zendure_overige_units_w(self, sn" in herk
