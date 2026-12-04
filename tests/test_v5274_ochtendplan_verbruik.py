"""v5.274.0: het ochtendplan bewaart ook het verwachte huisverbruik per kwartier.

Dagcontrole 04-12: op 03-12 hield de accu 14:30-16:00 vast (106-112 ct) en dekte
hij 's avonds nog kwartieren van 66-104 ct. Of dat pech was (minder verbruik dan
verwacht) of een fout, was niet na te gaan: de verbruiksverwachting van het plan
wordt nergens bewaard. Nu staat ze als `h` (W per kwartier) in het ochtendplan.
"""
from datetime import datetime, timedelta


def _plan(start, n=6):
    return [{"start": (start + timedelta(minutes=15 * i)).isoformat(), "soc_procent": 80 - i,
             "modus": "smart_charging (sparen)"} for i in range(n)]


def _coord(make_coordinator, plan):
    c = make_coordinator({})
    c.get_quarter_plan = lambda now=None: plan
    c._plan_startvoorraad_kwh = lambda: 6.0
    return c


def test_huisverbruik_per_kwartier_in_het_ochtendplan(make_coordinator, monkeypatch):
    from custom_components.energy_management_system import coordinator as cm
    monkeypatch.setattr(cm.planvolging, "vermogens_per_kwartier",
                        lambda plan, voorraad: [{"accu_w": 0, "huis_w": 400.6 + i} for i in range(len(plan))])
    zes = datetime(2026, 12, 4, 6, 0)
    c = _coord(make_coordinator, _plan(zes))
    c._werk_ochtendplan_bij(zes)
    o = c.ochtendplan
    assert o["h"] == [401, 402, 403, 404, 405, 406]
    assert len(o["h"]) == len(o["soc"])


def test_zonder_verbruik_none_en_de_rest_blijft(make_coordinator, monkeypatch):
    from custom_components.energy_management_system import coordinator as cm
    monkeypatch.setattr(cm.planvolging, "vermogens_per_kwartier",
                        lambda plan, voorraad: [{"accu_w": 100} for _ in plan])
    zes = datetime(2026, 12, 4, 6, 0)
    c = _coord(make_coordinator, _plan(zes, 3))
    c._werk_ochtendplan_bij(zes)
    assert c.ochtendplan["h"] == [None, None, None]
    assert c.ochtendplan["a"] == [100, 100, 100]


def test_echte_vermogens_geven_het_planverbruik(make_coordinator):
    """Zonder nep: planvolging rekent huis_w uit plan_verbruik_kwh (W = kWh x 4)."""
    zes = datetime(2026, 12, 4, 6, 0)
    plan = _plan(zes, 2)
    plan[0].update({"soc_kwh": 5.0, "plan_verbruik_kwh": 0.15, "net_kwh": 0.15})
    plan[1].update({"soc_kwh": 5.0, "verbruik_kwh": 0.2, "net_kwh": 0.2})
    c = _coord(make_coordinator, plan)
    c._werk_ochtendplan_bij(zes)
    assert c.ochtendplan["h"] == [600, 800]
