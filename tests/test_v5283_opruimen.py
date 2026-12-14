"""v5.283.0: opruimen na akkoord Ruud 14-12 (L-EMS-090, L-EMS-092)."""
from __future__ import annotations

import importlib

import pytest

from custom_components.energy_management_system import airco_ritme


def test_ontdooitelling_module_bestaat_niet_meer():
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("custom_components.energy_management_system.airco_ontdooi")


def test_ritme_heeft_geen_ontdooi_meer():
    assert "ontdooi" not in airco_ritme.leeg()


def test_oude_opslag_met_ontdooi_blijft_bruikbaar():
    oud = airco_ritme.leeg()
    oud["ontdooi"] = {"beurten": [{"begin": "2026-11-26T20:22:00+01:00"}], "stops": []}
    nieuw = airco_ritme.geldig(oud)
    assert "ontdooi" not in nieuw
    assert nieuw["frequentie"] == airco_ritme.leeg()["frequentie"]
    assert "ijking" in nieuw
