"""v5.284.0 (L-EMS-095): het terugleverbedrag zoals Zonneplan het boekt.

Nagemeten 19-11 t/m 12-12 (144 kwartieren, 48,8 kWh): buiten de bonuskwartieren
precies de kwartierprijs, erin plus 10 % van de prijs zonder energiebelasting,
ook voor stroom uit de accu. Geen extra 2 ct.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from custom_components.energy_management_system import overschotwaarde as OW
from custom_components.energy_management_system.const import CONF_PRICE_SENSOR, PRICE_SCALE_FACTOR

TZ = ZoneInfo("Europe/Amsterdam")
EIBERGEN = (52.0964, 6.641)


def _item(begin, incl, excl, bonus=None, minuten=15):
    uit = {"start_date": begin.isoformat(), "end_date": (begin + timedelta(minutes=minuten)).isoformat(),
           "price_tax_included": {"amount": incl * PRICE_SCALE_FACTOR},
           "price_tax_excluded": {"amount": excl * PRICE_SCALE_FACTOR}}
    if bonus is not None:
        uit["bonus_active"] = bonus
    return uit


def _maak(make_coordinator, hass, items, salderen=True):
    c = make_coordinator({CONF_PRICE_SENSOR: "sensor.prijs"})
    hass.states.set("sensor.prijs", "0.3", {"forecast": items})
    c._is_salderen_active = lambda t: salderen
    return c


@pytest.mark.parametrize("prijs, bonus, betaald", [
    (0.433, False, 0.4326), (0.428, True, 0.4601), (1.107, True, 1.2070), (0.530, False, 0.5298),
])
def test_echte_kwartieren_van_zonneplan(make_coordinator, hass, prijs, bonus, betaald):
    t = datetime(2026, 12, 14, 9, 0, tzinfo=TZ)
    c = _maak(make_coordinator, hass, [_item(t, prijs, prijs - 0.1108, bonus)])
    waarde = c._get_feedin_value_per_kwh(c._get_forecast_entries(), t + timedelta(minutes=3))
    assert waarde == pytest.approx(betaald, abs=0.0006)


def test_2027_kale_prijs_met_bonus_zonder_premie(make_coordinator, hass):
    t = datetime(2027, 1, 4, 11, 45, tzinfo=TZ)
    items = [_item(t, 0.33, 0.22, True), _item(t + timedelta(minutes=15), 0.33, 0.22, False)]
    c = _maak(make_coordinator, hass, items, salderen=False)
    entries = c._get_forecast_entries()
    assert c._get_feedin_value_per_kwh(entries, t) == pytest.approx(0.242)
    assert c._get_feedin_value_per_kwh(entries, t + timedelta(minutes=15)) == pytest.approx(0.22)


@pytest.mark.parametrize("salderen", [True, False])
def test_het_plan_rekent_per_kwartier_met_de_bonus(make_coordinator, hass, salderen):
    t = datetime(2026, 12, 14, 8, 30, tzinfo=TZ)
    items = [_item(t + timedelta(minutes=15 * i), 0.42, 0.31, i >= 1) for i in range(4)]
    c = _maak(make_coordinator, hass, items, salderen=salderen)
    c._salderingskorting_eur = lambda moment: 0.11
    c._segmenten_verbruik_zon = lambda a, b, veilig=True: [(0.1, 0.0)]
    c._estimate_pv_kwh_for_period = lambda a, b, veilig=False: 0.0
    kw = c._waardeplan_kwartieren(t, c._get_forecast_entries())
    assert [k.teruglever_eur for k in kw] == pytest.approx([0.31, 0.341, 0.341, 0.341])
    assert all(k.teruglever_accu_eur is None for k in kw)


def test_uurreeks_geeft_de_vlag_aan_elk_kwartier(make_coordinator, hass):
    t = datetime(2026, 12, 14, 9, 0, tzinfo=TZ)
    c = _maak(make_coordinator, hass, [_item(t, 0.4, 0.3, True, minuten=60)])
    c._get_forecast_entries()
    assert all(c._bonus_actief(t + timedelta(minutes=m)) for m in (0, 20, 59))


def test_zonder_vlag_telt_of_de_zon_op_is(make_coordinator, hass):
    """De reserveprijs (EnergyZero) kent de vlag niet."""
    t = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
    c = _maak(make_coordinator, hass, [_item(t, 0.4, 0.3)])
    c.hass.config = SimpleNamespace(latitude=EIBERGEN[0], longitude=EIBERGEN[1])
    c._get_forecast_entries()
    assert c._bonus_actief(t) is True
    assert c._bonus_actief(t.replace(hour=20)) is False
    c.hass.config = SimpleNamespace()
    assert c._bonus_actief(t) is False


def test_de_vlag_van_de_bron_gaat_voor_de_zon(make_coordinator, hass):
    t = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
    c = _maak(make_coordinator, hass, [_item(t, 0.4, 0.3, False)])
    c.hass.config = SimpleNamespace(latitude=EIBERGEN[0], longitude=EIBERGEN[1])
    c._get_forecast_entries()
    assert c._bonus_actief(t) is False


def test_zon_op_past_op_de_bonuskwartieren_van_14_december():
    """Zonneplan 14-12-2026: bonus van 08:45 t/m het kwartier van 16:15."""
    dag = datetime(2026, 12, 14, tzinfo=TZ)
    op = [(dag + timedelta(minutes=15 * i)).strftime("%H:%M") for i in range(96)
          if OW.zon_op(dag + timedelta(minutes=15 * i + 7, seconds=30), *EIBERGEN)]
    assert abs(int(op[0][:2]) * 60 + int(op[0][3:]) - 525) <= 15
    assert abs(int(op[-1][:2]) * 60 + int(op[-1][3:]) - 975) <= 15
    zomer = datetime(2026, 6, 21, 3, 0, tzinfo=timezone.utc)
    assert not OW.zon_op(zomer, *EIBERGEN) and OW.zon_op(zomer + timedelta(hours=1), *EIBERGEN)


def test_bonus_in_het_dagverloop():
    assert OW.bonus_uit_rij_eur({"bonus_ct": 3.17, "prijs_ct": 42.8}) == pytest.approx(0.0317)
    assert OW.bonus_uit_rij_eur({"bonus_ct": 0.0, "prijs_ct": 42.8, "korting_ct": 11.08, "pv_w": 50}) == 0.0
    # rijen van voor v5.284.0
    assert OW.bonus_uit_rij_eur({"prijs_ct": 42.8, "korting_ct": 11.08, "pv_w": 50}) == pytest.approx(0.03172)
    assert OW.bonus_uit_rij_eur({"prijs_ct": 42.8, "korting_ct": 11.08, "pv_w": 0}) == 0.0
    assert OW.bonus_uit_rij_eur({"prijs_ct": 42.8, "pv_w": 50}) == 0.0


def test_de_bevindingen_van_de_belaste_reeks_blijven_staan(make_coordinator, hass):
    t = datetime(2026, 12, 14, 9, 0, tzinfo=TZ)
    c = _maak(make_coordinator, hass, [_item(t, 0.4, 0.3, True)])
    c._get_forecast_entries()
    voor = c.prijsreeks_bevindingen
    assert c._terugleverbonus_eur(t) == pytest.approx(0.03)
    assert c.prijsreeks_bevindingen is voor
