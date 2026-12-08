"""v5.278.0 (dagcontrole 08-12-2026).

1. "Hoge kast Vermogen mogelijk defect, +119 %": de stekker trekt normaal
   ~9,5 W (nooit boven 15 W); 06-12 en 07-12 kwam er 's avonds tot 22:00
   45-54 W bij, de rest van de dag bleef hij op 9,7 W. Een extra apparaat
   aan dezelfde stekker is gebruik, geen defect.
2. omvormer_uitval.laatste_7_dagen telde de laatste zeven dagen MET uitval:
   op 08-12 stond er "20" voor 27 en 28-11.
"""
from datetime import datetime, timezone

from custom_components.energy_management_system import zendure_lokaal as zl

DAY0 = datetime(2026, 12, 7, tzinfo=timezone.utc)


def _kast(dagen=20):
    return {
        "friendly_name": "Hoge kast Vermogen",
        "daily_avg_history": [9.5] * dagen,
        "reference_avg_w": 9.5,
        "cusum_accumulator": 0.0,
        "anomaly_detected": False,
        "_normal_streak_days": 0,
    }


def _dag(c, apparaat, aan_w, aan_fractie, rust_w, n=1440):
    aan = int(n * aan_fractie)
    apparaat["_today_on_count"] = aan
    apparaat["_today_on_sum"] = aan_w * aan
    apparaat["_today_count"] = n
    apparaat["_today_sum"] = aan_w * aan + rust_w * (n - aan)
    apparaat["_check_date"] = DAY0.date()
    gem = apparaat["_today_sum"] / n
    c._finalize_nilm_device_day("sensor.hoge_kast_vermogen", apparaat, gem)
    return gem


def test_avondverlichting_op_de_stekker_is_geen_defect(make_coordinator, hass):
    c = make_coordinator({})
    kast = _kast()
    c.nilm_confirmed_devices["sensor.hoge_kast_vermogen"] = kast
    for _ in range(6):
        gem = _dag(c, kast, 47.0, 7 / 24, 9.7)  # 15-22 u 47 W, rest 9,7 W
    assert gem > 20
    assert kast["anomaly_detected"] is False
    assert kast["gebruik_verklaard_dagen"] >= 6


def test_hogere_rust_blijft_een_defect(make_coordinator, hass):
    c = make_coordinator({})
    kast = _kast()
    c.nilm_confirmed_devices["sensor.hoge_kast_vermogen"] = kast
    for _ in range(4):
        _dag(c, kast, 0.0, 0.0, 16.5)  # hele dag hoger, nooit 'aan'
    assert kast["anomaly_detected"] is True


def test_extra_verbruik_met_hogere_rust_blijft_melden(make_coordinator, hass):
    c = make_coordinator({})
    kast = _kast()
    c.nilm_confirmed_devices["sensor.hoge_kast_vermogen"] = kast
    for _ in range(4):
        _dag(c, kast, 47.0, 7 / 24, 13.5)
    assert kast["anomaly_detected"] is True


def test_staand_alarm_gaat_uit_op_een_gebruiksdag(make_coordinator, hass):
    c = make_coordinator({})
    kast = _kast()
    kast["cusum_accumulator"] = 1.0
    kast["anomaly_detected"] = True
    c.nilm_confirmed_devices["sensor.hoge_kast_vermogen"] = kast
    _dag(c, kast, 50.0, 7 / 24, 9.7)
    assert kast["anomaly_detected"] is False


def test_grenzen_extra_verbruiker(make_coordinator, hass):
    c = make_coordinator({})
    f = c._nilm_extra_verbruiker
    # geen aan-stand vandaag: geen oordeel
    assert f(None, 9.7, [], [], [9.5] * 10) is False
    # te weinig geschiedenis
    assert f(47.0, 9.7, [], [], [9.5] * 6) is False
    # apparaat met een eigen aan-niveau (tv): niet deze regel
    assert f(117.0, 0.4, [115.0] * 7, [], [16.0] * 10) is False
    # normaal verbruik boven de aan-drempel (tv ~16 W): niet deze regel
    assert f(117.0, 0.4, [], [], [16.0] * 10) is False
    # rust binnen de band (9,5 x 1,15 + 1 = 11,9 W)
    assert f(47.0, 11.8, [], [], [9.5] * 10) is True
    assert f(47.0, 12.0, [], [], [9.5] * 10) is False
    # eigen rustreeks gaat voor de daggemiddelden
    assert f(47.0, 11.8, [], [5.0] * 7, [9.5] * 10) is False


T = datetime(2026, 12, 8, 5, 45, tzinfo=timezone.utc).timestamp()


def test_zeven_dagen_zijn_kalenderdagen():
    t = {"uitval": zl.lege_uitval()}
    t["uitval"]["per_dag"] = {"2026-11-27": 16, "2026-11-28": 4}
    s = zl.uitval_samenvatting(t, T)
    assert s["vandaag"] == 0
    assert s["laatste_7_dagen"] == 0
    t["uitval"]["per_dag"].update({"2026-12-02": 2, "2026-12-08": 1, "2026-12-01": 5})
    s = zl.uitval_samenvatting(t, T)
    assert s["laatste_7_dagen"] == 3
    assert s["vandaag"] == 1
