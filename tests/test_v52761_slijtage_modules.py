"""v5.276.1: slijtage telt alleen de modules die in het systeem zitten.

Dagcontrole 06-12: module 01029 is sinds 27-11 uit het systeem, stond nog
in de instellingen en telde mee in de aanschafwaarde (3 x 729 EUR) terwijl
de capaciteit live 5,76 kWh (2 modules) was. Slijtage 6,33 in plaats van
4,22 ct/kWh, en daarmee hield het waardeplan lading vast die bij 4,22 ct
het huis had gedekt.
"""

from datetime import date, datetime
from types import SimpleNamespace

import pytest

from custom_components.energy_management_system.coordinator import (
    EnergyManagementSystemCoordinator as C,
)


class _Accu:
    energy_daily_history = [{"accu_ontladen_kwh": 4.794} for _ in range(18)]
    battery_cumulative_discharged_kwh = 725.2
    first_seen_date = date(2026, 8, 1)
    learned_battery_efficiency_percent = 82.3

    def __init__(self, socs, capaciteit):
        self._socs = socs
        self._cap = capaciteit
        self.config = {
            "battery_module_temperature_sensor_entities": ["t1", "t2", "t3"],
            "battery_module_soc_sensor_entities": list(socs),
            "battery_module_price_eur": 729.0,
            "battery_cycle_life": 6000,
            "battery_total_capacity_sensor_entity": "sensor.capaciteit",
        }

    def instelling(self, sleutel, standaard):
        waarde = (self.config or {}).get(sleutel)
        return standaard if waarde is None else waarde

    def _staat(self, entity_id):
        if entity_id not in self._socs:
            return None
        return SimpleNamespace(state=self._socs[entity_id], attributes={})

    def _read_sensor_float(self, entity_id):
        return self._cap

    def effective_min_soc_percent(self):
        return 10.0

    _gemeten_jaardoorzet_kwh = C._gemeten_jaardoorzet_kwh
    _modules_in_systeem = C._modules_in_systeem
    get_wear_cost_overview = C.get_wear_cost_overview


@pytest.fixture(autouse=True)
def _klok(monkeypatch):
    from custom_components.energy_management_system import coordinator as mod

    class _K:
        @staticmethod
        def now():
            return datetime(2026, 12, 6, 6, 45)

    monkeypatch.setattr(mod, "dt_util", _K)


def test_het_geval_van_06_12_twee_modules_in_het_systeem():
    accu = _Accu({"s1": "unavailable", "s2": "72", "s3": "73"}, 5.76)
    o = accu.get_wear_cost_overview()
    assert o["modules"] == 2
    assert o["modules_ingesteld"] == 3
    assert o["aanschafwaarde_eur"] == pytest.approx(1458.0)
    # zelfde slijtage per kWh als met drie modules op 8,64 kWh
    assert o["slijtage_ct_per_kwh"] == pytest.approx(4.22, abs=0.01)


def test_alle_drie_in_het_systeem_ongewijzigd():
    accu = _Accu({"s1": "80", "s2": "80", "s3": "81"}, 8.64)
    o = accu.get_wear_cost_overview()
    assert o["modules"] == 3
    assert o["slijtage_ct_per_kwh"] == pytest.approx(4.22, abs=0.01)


def test_zendure_even_weg_dan_het_ingestelde_aantal():
    """Geen enkele module geeft een getal: niet naar 0 modules (of 1)."""
    accu = _Accu({"s1": "unavailable", "s2": "unknown", "s3": "unavailable"}, 8.64)
    o = accu.get_wear_cost_overview()
    assert o["modules"] == 3
    assert o["slijtage_ct_per_kwh"] == pytest.approx(4.22, abs=0.01)


def test_zonder_soc_sensoren_per_module_het_ingestelde_aantal():
    accu = _Accu({}, 8.64)
    accu.config["battery_module_soc_sensor_entities"] = []
    assert accu.get_wear_cost_overview()["modules"] == 3
