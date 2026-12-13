"""v5.282.1 - celbescherming 'houden' blokkeert laden van het waardeplan niet meer.

Live 12/13-12 (twee modules): om 18:15 zakten de cellen onder belasting
naar 2,89-2,90 V; de celbescherming laadde om 23:45 een buffer (31,2 ct) en
bleef daarna 'houden', omdat hij pas vrijkomt bij 2,0 kWh. Het waardeplan
wilde vanaf 06:45 op 26-29 ct van het net laden, maar kreeg geen kans: de
accu bleef op 18 % staan. Houden betekent: niet ontladen. Laden mag.
Ruud 13-12: "Was het niet voordeliger om vannacht uit het net te laden?"
"""
import asyncio
from datetime import datetime, timedelta, timezone

from custom_components.energy_management_system.const import (
    CELBESCHERMING_BUFFER_KWH,
    OPTION_SMART_CHARGING,
    PRICE_SCALE_FACTOR,
)

TZ = timezone(timedelta(hours=1))
NU = datetime(2026, 12, 12, 18, 15, tzinfo=TZ)
OCHTEND = datetime(2026, 12, 13, 6, 46, tzinfo=TZ)


def _c(make_coordinator, plan_actie, plan_doet=True):
    c = make_coordinator({})
    c.battery_module_live = [
        {"module": 2, "cel_min_v": 2.89, "cel_max_v": 2.95},
        {"module": 3, "cel_min_v": 2.90, "cel_max_v": 2.96},
    ]
    c._inhoud = 0.1
    c.beschikbare_energie_kwh = lambda: c._inhoud
    entries, t = [], datetime(2026, 12, 12, 18, 15, tzinfo=TZ)
    while t < NU + timedelta(hours=14):
        prijs = 0.312 if t.hour == 23 and t.minute == 45 else 0.36
        entries.append((t, t + timedelta(minutes=15), prijs * PRICE_SCALE_FACTOR))
        t += timedelta(minutes=15)
    c._get_forecast_entries = lambda *a, **k: entries
    c._is_emergency_low_battery = lambda: False

    async def plan_nu(now, entries):
        return {"beschikbaar": True, "nu": {"actie": plan_actie}}

    c._async_waardeplan_nu = plan_nu
    c.toegepast = []
    c.waardeplan_aangeroepen = 0

    async def stand(s):
        c.toegepast.append(("stand", s))

    async def manual(w):
        c.toegepast.append(("manual", w))

    async def waardeplan(now, entries):
        c.waardeplan_aangeroepen += 1
        if plan_doet:
            c.last_reason = "waardeplan_laden"
        return plan_doet

    c._async_apply_operation = stand
    c._async_apply_manual = manual
    c._waardeplan_als_nodig = waardeplan
    c._update_financial_tracking = lambda *a, **k: None
    c._update_shortfall_detection = lambda *a, **k: None
    c._finish_decision_tick = lambda *a, **k: None
    return c


def test_plan_wil_laden_tijdens_houden_dan_laadt_het_plan(make_coordinator, hass):
    c = _c(make_coordinator, "laden_net")
    c.celbeschermingsbesluit(NU)
    # Buffer gevuld om 23:45; daarna staat de accu op de buffer.
    c._inhoud = CELBESCHERMING_BUFFER_KWH
    c.celbeschermingsbesluit(datetime(2026, 12, 13, 0, 0, tzinfo=TZ))
    assert c.celbeschermingsbesluit(OCHTEND)["actie"] == "houden"
    assert asyncio.run(c._celbescherming_als_nodig(OCHTEND, [])) is True
    assert c.waardeplan_aangeroepen == 1
    assert c.last_reason == "waardeplan_laden"
    assert c.last_celbescherming.get("plan_laadt") is True
    assert ("stand", OPTION_SMART_CHARGING) not in c.toegepast


def test_plan_wil_verkopen_of_huis_dan_blijft_houden(make_coordinator, hass):
    for actie in ("verkopen", "huis", "houden", None):
        c = _c(make_coordinator, actie)
        assert asyncio.run(c._celbescherming_als_nodig(NU, [])) is True
        assert c.last_reason == "celbescherming_houden"
        assert c.waardeplan_aangeroepen == 0
        assert c.toegepast[-1] == ("stand", OPTION_SMART_CHARGING)


def test_doet_het_plan_toch_niets_dan_blijft_houden(make_coordinator, hass):
    c = _c(make_coordinator, "laden_net", plan_doet=False)
    assert asyncio.run(c._celbescherming_als_nodig(NU, [])) is True
    assert c.waardeplan_aangeroepen == 1
    assert c.last_reason == "celbescherming_houden"
    assert c.last_celbescherming.get("plan_laadt") is False
    assert c.toegepast[-1] == ("stand", OPTION_SMART_CHARGING)


def test_geen_plan_of_fout_dan_blijft_houden(make_coordinator, hass):
    c = _c(make_coordinator, "laden_net")

    async def kapot(now, entries):
        raise RuntimeError("geen plan")

    c._async_waardeplan_nu = kapot
    assert asyncio.run(c._celbescherming_als_nodig(NU, [])) is True
    assert c.last_reason == "celbescherming_houden"

    c2 = _c(make_coordinator, "laden_net")

    async def onbeschikbaar(now, entries):
        return {"beschikbaar": False}

    c2._async_waardeplan_nu = onbeschikbaar
    assert asyncio.run(c2._celbescherming_als_nodig(NU, [])) is True
    assert c2.last_reason == "celbescherming_houden"


def test_bijna_leeg_noodregel_gaat_voor(make_coordinator, hass):
    c = _c(make_coordinator, "laden_net")
    c._is_emergency_low_battery = lambda: True
    assert asyncio.run(c._celbescherming_als_nodig(NU, [])) is True
    assert c.last_reason == "celbescherming_houden"


def test_laden_van_de_bescherming_zelf_ongewijzigd(make_coordinator, hass):
    c = _c(make_coordinator, "houden")
    c.celbeschermingsbesluit(NU)
    om = datetime(2026, 12, 12, 23, 45, tzinfo=TZ)
    assert asyncio.run(c._celbescherming_als_nodig(om, [])) is True
    assert c.last_reason == "celbescherming_laden"
    assert c.toegepast[-1][0] == "manual"
