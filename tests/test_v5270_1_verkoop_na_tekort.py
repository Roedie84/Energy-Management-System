"""v5.270.1: verkoop NA het eerste tekortkwartier in de nachtindeling.

Nacht naar 30-11: accu leeg tot 02:30, 's nachts geladen tot 58 %,
06:45-08:15 vastgehouden (import 38-45 ct) en 08:30-09:00 verkocht op
46-47 ct. De live telling zag 0,9 kWh verkoop en gaf "planning"; de
herleiding uit het dagverloop kijkt alleen naar een verkoop vóór het eerste
tekortkwartier en vond er geen, dus bleef het "planning" zonder prijzen en
stond er een aandachtspunt. De verkoop bracht meer op dan het tekort kostte:
"verkocht met winst". Bracht hij minder op, dan blijft het planning, nu met
beide prijzen.
"""
from datetime import datetime, timezone


def _rij(tijd, soc, net_w, accu_w, prijs):
    return {
        "tijd": tijd, "soc": soc, "net_w": net_w, "accu_w": accu_w,
        "prijs_ct": prijs, "reserve_kwh": 0.5, "beschikbaar_kwh": max(0.0, (soc - 15) * 0.0576),
    }


def _venster(verkoopprijs):
    dag1, dag2 = [], []
    for i in range(36, 96):  # 29-11 09:00-23:45: leeg, import
        dag1.append(_rij(f"{i // 4:02d}:{i % 4 * 15:02d}", 10, 400, 0, 38.0))
    for i in range(0, 36):
        tijd = f"{i // 4:02d}:{i % 4 * 15:02d}"
        if i < 10:  # 00:00-02:15 leeg, import
            dag2.append(_rij(tijd, 10, 350, 0, 36.0))
        elif i < 19:  # 02:30-04:30 laden
            dag2.append(_rij(tijd, 10 + (i - 9) * 5, 2700, -2400, 35.0))
        elif i < 34:  # 04:45-08:15 vasthouden, import
            dag2.append(_rij(tijd, 58, 600, 0, 42.0))
        else:  # 08:30-08:45 verkopen
            dag2.append(_rij(tijd, 50, -2100, 2300, verkoopprijs))
    return {"2026-11-29": dag1, "2026-11-30": dag2}


def _c(make_coordinator, verkoopprijs):
    c = make_coordinator({})
    c.get_wear_cost_overview = lambda: {"slijtage_ct_per_kwh": 4.2}
    c._reserve_omrekening = lambda: {"capaciteit_kwh": 5.76, "min_soc": 15.0}
    c.dagverloop = _venster(verkoopprijs)
    c._tekort_soort = lambda *a, **k: "planning"
    c._live_tekortvolging_onvolledig = lambda begin: None
    c._tekort_venster_begin = lambda now: datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)
    c._verkocht_na_vol_kwh = 0.9
    c._vol_voor_nacht = False
    c._deel_afgelopen_nacht_in(datetime(2026, 11, 30, 9, 1, tzinfo=timezone.utc))
    return c


def test_verkoop_na_het_tekort_met_winst(make_coordinator):
    c = _c(make_coordinator, 47.0)
    assert c._tekort_soort_vandaag == "verkocht_met_winst"
    assert "met winst" in c._tekort_reden_vandaag
    assert "47" in c._tekort_reden_vandaag


def test_verkoop_na_het_tekort_zonder_winst_blijft_planning_met_prijzen(make_coordinator):
    c = _c(make_coordinator, 30.0)
    assert c._tekort_soort_vandaag == "planning"
    assert "verkocht terwijl de accu niet vol was (gem. 30" in c._tekort_reden_vandaag
    assert "tekort tegen" in c._tekort_reden_vandaag


def test_vol_geweest_gaat_niet_door_de_nieuwe_toets(make_coordinator):
    c = make_coordinator({})
    c.get_wear_cost_overview = lambda: {"slijtage_ct_per_kwh": 4.2}
    c._reserve_omrekening = lambda: {"capaciteit_kwh": 5.76, "min_soc": 15.0}
    c.dagverloop = _venster(47.0)
    c._tekort_soort = lambda *a, **k: "planning"
    c._live_tekortvolging_onvolledig = lambda begin: None
    c._tekort_venster_begin = lambda now: datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)
    c._verkocht_na_vol_kwh = 0.9
    c._vol_voor_nacht = True
    geroepen = []
    c._verkoop_na_tekort_uit_verloop = lambda dag: geroepen.append(dag)
    c._deel_afgelopen_nacht_in(datetime(2026, 11, 30, 9, 1, tzinfo=timezone.utc))
    assert geroepen == []
