"""v5.287.0 (akkoord Ruud 19-12, beide punten).

1. De fout van de laatst gepubliceerde dag telt voor de helft mee in de dag
   erna (een kwart in de dag daarna).
2. Bewaren voor na de horizon rekent met de marge van de prijsverwachting.
"""
from datetime import date, datetime, timedelta, timezone

from custom_components.energy_management_system import prijsverwachting as P
from custom_components.energy_management_system import waardeplan as W


def _sleutels(dag: date) -> list[str]:
    return P.uren_van_dag(dag)


def _model(dag: date, prijs: float) -> dict:
    return P.samenvatting(dag, [{"uur": P._lokaal(s).strftime("%H:%M"), "sleutel": s, "prijs_eur": prijs}
                                for s in _sleutels(dag)])


def test_dagfout_van_de_laatste_gepubliceerde_dag():
    vandaag = date(2026, 12, 19)
    zondag = date(2026, 12, 20)
    archief = {zondag.isoformat(): {"d1": {"model": P.compact(_model(zondag, 0.376))}}}
    prijzen = {s: 0.337 for s in _sleutels(zondag)}
    f = P.dagfout(archief, prijzen, vandaag)
    assert f["datum"] == "2026-12-20" and abs(f["fout_ct"] + 3.9) < 0.01


def test_dagfout_begrensd_en_zonder_prijzen_niets():
    vandaag = date(2026, 12, 19)
    zondag = date(2026, 12, 20)
    archief = {zondag.isoformat(): {"d1": {"model": P.compact(_model(zondag, 0.60))}}}
    prijzen = {s: 0.30 for s in _sleutels(zondag)}
    assert P.dagfout(archief, prijzen, vandaag)["fout_eur"] == -P.DAGFOUT_MAX_EUR
    assert P.dagfout(archief, {}, vandaag)["fout_eur"] == 0.0


def test_stel_bij_verschuift_de_dagen_erna():
    vandaag = date(2026, 12, 19)
    zondag, maandag, dinsdag, woensdag = (date(2026, 12, 20 + i) for i in range(4))
    archief = {zondag.isoformat(): {"d1": {"model": P.compact(_model(zondag, 0.376))}}}
    prijzen = {s: 0.336 for s in _sleutels(zondag)}
    dagen = {d.isoformat(): {"model": _model(d, 0.45), "vooruit": (d - vandaag).days, "k": (d - zondag).days}
             for d in (maandag, dinsdag, woensdag)}
    uit = P.stel_bij(dagen, archief, prijzen, vandaag)
    assert uit["dagfout"]["fout_ct"] == -4.0
    gem = {d: dagen[d]["model"]["gemiddeld_eur"] for d in dagen}
    assert abs(gem["2026-12-21"] - 0.43) < 0.001
    assert abs(gem["2026-12-22"] - 0.44) < 0.001
    assert abs(gem["2026-12-23"] - 0.45) < 0.001
    assert dagen["2026-12-21"]["ruw"]["gemiddeld_eur"] == 0.45


NU = datetime(2026, 12, 20, 16, 0, tzinfo=timezone.utc)


def _kw(prijzen, verbruik=0.25):
    t, uit = NU, []
    for p in prijzen:
        uit.append(W.Kwartier(t, verbruik, 0.0, p, p))
        t += timedelta(minutes=15)
    return uit


def _accu(**k):
    return W.Accu(inhoud_kwh=7.3, bruikbaar_kwh=7.3, rendement=0.82, slijtage_eur=0.017, **k)


def _ontladen(res):
    return round(sum(-r["accu_kwh"] for r in res.kwartieren if (r.get("accu_kwh") or 0) < 0), 2)


def test_bewaren_voor_een_onzekere_verwachting_rekent_met_de_marge():
    """Live 19-12: zondagavond 28 ct (marginaal), verwachting maandag 34 ct.
    Zonder marge bleef de accu vol; met 6 ct marge gaat de lading de avond in."""
    kw = _kw([0.28] * 16)
    zonder = W.plan(kw, _accu(eindprijs_eur=0.34))
    met = W.plan(kw, _accu(eindprijs_eur=0.34, eindprijs_marge_eur=0.06))
    assert _ontladen(zonder) == 0.0
    assert _ontladen(met) > 2.0
