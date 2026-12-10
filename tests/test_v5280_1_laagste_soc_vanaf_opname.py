"""v5.280.1: de laagste accustand in de plantoetsing telt vanaf de opname.

Dagcontrole 10-12: de plantoetsing van 09-12 meldde "accu zakte naar 22%
terwijl 97% was voorspeld". De 22% was de stand om 00:00, voor de
nachtlading; het plan van 08:00 ging over de rest van de dag en de
laagste stand daarna was 67%. Appels en peren, zoals eerder bij de
dagtellers van zon en import (v1.37.2).
"""
from datetime import datetime, timedelta, timezone

NACHT = datetime(2026, 12, 9, 0, 30, tzinfo=timezone.utc)
OPNAME = datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc)


def _coordinator(make_coordinator):
    c = make_coordinator({})
    c.get_quarter_plan_summary = lambda *a, **k: {
        "beschikbaar": True,
        "verwachte_opbrengst_eur": 0.5,
        "zon_kwh": 0.8,
        "verbruik_kwh": 9.0,
        "import_kwh": 8.0,
        "export_kwh": 0.0,
        "laagste_soc_procent": 97,
        "tekort_kwartieren": 0,
        "verkoopkwartieren": 0,
    }
    return c


def _tick(c, moment, soc):
    c.accustand_procent = lambda: soc
    c.last_soc_percent = soc
    c._update_plan_review(moment)


def test_de_nacht_voor_de_opname_telt_niet(make_coordinator, hass):
    c = _coordinator(make_coordinator)
    c._update_plan_review(NACHT - timedelta(days=1))   # dagsleutel van gisteren
    _tick(c, NACHT, 22)                                 # voor de nachtlading
    _tick(c, OPNAME, 97)
    _tick(c, OPNAME + timedelta(hours=9), 97)
    c.battery_export_today_kwh = 0.0
    c._update_plan_review(OPNAME + timedelta(days=1))
    regel = c.plan_review_history[-1]
    assert regel["laagste_soc"]["werkelijk_procent"] == 97
    assert "accu zakte" not in regel["oordeel"]


def test_een_echte_daling_na_de_opname_telt_wel(make_coordinator, hass):
    c = _coordinator(make_coordinator)
    _tick(c, NACHT, 22)
    _tick(c, OPNAME, 97)
    _tick(c, OPNAME + timedelta(hours=10), 40)
    _tick(c, OPNAME + timedelta(hours=12), 67)
    c._update_plan_review(OPNAME + timedelta(days=1))
    regel = c.plan_review_history[-1]
    assert regel["laagste_soc"]["werkelijk_procent"] == 40
    assert "accu zakte naar 40%" in regel["oordeel"]


def test_zonder_opname_wordt_niets_bijgehouden(make_coordinator, hass):
    c = _coordinator(make_coordinator)
    _tick(c, NACHT, 22)
    assert c.laagste_soc_vandaag_procent is None
