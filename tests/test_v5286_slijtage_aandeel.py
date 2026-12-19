"""v5.286.0: slijtage alleen over het deel dat door laden en ontladen slijt.

Ruud 19-12 03:40: "Slijtage is mijn inziens veel te hoog" - akkoord op
cycli 6000 -> 8000 en een aandeel van 50 %.
"""
from datetime import datetime

from tests.test_doorlichting_19_augustus import _Slijtage


def _overzicht(monkeypatch, **config):
    from custom_components.energy_management_system import coordinator as mod

    class _Klok:
        @staticmethod
        def now():
            return datetime(2026, 12, 19, 3, 45)

    monkeypatch.setattr(mod, "dt_util", _Klok)
    obj = _Slijtage()
    obj.config = {**obj.config, **config}
    return obj.get_wear_cost_overview()


def test_zonder_aandeel_blijft_het_zoals_het_was(monkeypatch):
    o = _overzicht(monkeypatch)
    assert o["slijtage_aandeel_procent"] == 100
    assert o["slijtage_ct_per_kwh"] == round(3 * 729 / (8.64 * 6000) * 100, 2)


def test_8000_cycli_en_de_helft_toegerekend(monkeypatch):
    o = _overzicht(monkeypatch, battery_cycle_life=8000, battery_wear_share_percent=50)
    assert o["slijtage_ct_per_kwh"] == round(3 * 729 / (8.64 * 8000) * 0.5 * 100, 2)
    assert o["slijtage_ct_per_kwh"] < 1.7


def test_onzinnig_aandeel_wordt_begrensd(monkeypatch):
    assert _overzicht(monkeypatch, battery_wear_share_percent=0)["slijtage_aandeel_procent"] == 10
    assert _overzicht(monkeypatch, battery_wear_share_percent="x")["slijtage_aandeel_procent"] == 100
