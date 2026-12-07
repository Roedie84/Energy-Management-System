"""v5.277.1 (dagcontrole 07-12-2026).

1. De tv stond als "mogelijk defect, +80 %": het daggemiddelde steeg
   (22, 25, 30 W tegen 16 W) omdat er langer gekeken werd; aan trok hij
   gewoon 112-124 W. Bij een apparaat dat de gebruiker zelf aanzet is een
   hoger daggemiddelde met een gewoon aan- en rustvermogen gebruik.
2. Drie bevestigde NILM-apparaten bestaan niet meer in HA (hernoemd);
   ze kregen nooit meer een dag erbij en hielden de gereedheid op
   "49/52 volgroeid" vast.
"""
from datetime import datetime, timezone

DAY0 = datetime(2026, 8, 4, tzinfo=timezone.utc)


def _tv(dagen=10):
    return {
        "friendly_name": "Televisie",
        "daily_avg_history": [16.0] * dagen,
        "reference_avg_w": 16.0,
        "cusum_accumulator": 0.0,
        "anomaly_detected": False,
        "_normal_streak_days": 0,
    }


def _dag(c, apparaat, aan_w, aan_fractie, rust_w, n=1000):
    aan = int(n * aan_fractie)
    apparaat["_today_on_count"] = aan
    apparaat["_today_on_sum"] = aan_w * aan
    apparaat["_today_count"] = n
    apparaat["_today_sum"] = aan_w * aan + rust_w * (n - aan)
    apparaat["_check_date"] = DAY0.date()
    gem = apparaat["_today_sum"] / n
    c._finalize_nilm_device_day("sensor.tv", apparaat, gem)
    return gem


def _leer(c, apparaat, dagen=8):
    # normale dagen: 14 % aan op 115 W, rust 0,4 W -> ~16 W gemiddeld
    for _ in range(dagen):
        _dag(c, apparaat, 115.0, 0.14, 0.4)


def test_langer_tv_kijken_is_geen_defect(make_coordinator, hass):
    c = make_coordinator({})
    tv = _tv()
    c.nilm_confirmed_devices["sensor.tv"] = tv
    _leer(c, tv)
    for _ in range(8):
        gem = _dag(c, tv, 117.0, 0.26, 0.4)  # ~30 W gemiddeld
    assert gem > 25
    assert tv["anomaly_detected"] is False
    assert tv["gebruik_verklaard_dagen"] >= 8


def test_hoger_aanvermogen_blijft_melden(make_coordinator, hass):
    c = make_coordinator({})
    tv = _tv()
    c.nilm_confirmed_devices["sensor.tv"] = tv
    _leer(c, tv)
    for _ in range(8):
        _dag(c, tv, 180.0, 0.14, 0.4)  # zelfde kijktijd, veel meer vermogen
    assert tv["anomaly_detected"] is True


def test_hoger_rustvermogen_blijft_melden(make_coordinator, hass):
    c = make_coordinator({})
    tv = _tv()
    c.nilm_confirmed_devices["sensor.tv"] = tv
    _leer(c, tv)
    for _ in range(8):
        _dag(c, tv, 115.0, 0.14, 12.0)  # standby springt naar 12 W
    assert tv["anomaly_detected"] is True


def test_zonder_eigen_geschiedenis_geen_vrijstelling(make_coordinator, hass):
    c = make_coordinator({})
    tv = _tv()
    c.nilm_confirmed_devices["sensor.tv"] = tv
    for _ in range(8):
        _dag(c, tv, 117.0, 0.26, 0.4)
    assert tv["anomaly_detected"] is True


def test_gebruiksdagen_resetten_een_staand_alarm(make_coordinator, hass):
    c = make_coordinator({})
    tv = _tv()
    c.nilm_confirmed_devices["sensor.tv"] = tv
    _leer(c, tv)
    tv["cusum_accumulator"] = 1.2
    tv["anomaly_detected"] = True
    for _ in range(6):
        _dag(c, tv, 117.0, 0.26, 0.4)
    assert tv["anomaly_detected"] is False


def test_grenzen_van_het_gebruiksoordeel(make_coordinator, hass):
    c = make_coordinator({})
    assert c._nilm_rise_is_gebruik(None, 1.0, [1.0] * 10, [1.0] * 10) is False
    assert c._nilm_rise_is_gebruik(100.0, 0.5, [100.0] * 6, [0.5] * 6) is False
    assert c._nilm_rise_is_gebruik(110.0, 0.9, [100.0] * 7, [0.5] * 7) is True


def test_verdwenen_apparaten_houden_gereedheid_niet_vast(make_coordinator, hass):
    c = make_coordinator({})
    hass.states.set("sensor.a", "1")
    hass.states.set("sensor.b", "1")
    c.nilm_confirmed_devices = {
        "sensor.a": {"friendly_name": "A", "daily_avg_history": [1.0] * 30},
        "sensor.b": {"friendly_name": "B", "daily_avg_history": [1.0] * 30},
        "sensor.weg": {"friendly_name": "Weg", "daily_avg_history": [1.0] * 4},
    }
    c._update_advisory_readiness(DAY0)
    nilm = c.advisory_readiness["nilm"]
    assert nilm["status"] == "klaar"
    assert nilm["verdwenen"] == ["sensor.weg"]
    assert "sensor.weg" in nilm["reden"]


def test_bestaand_apparaat_in_opbouw_blijft_bijna_klaar(make_coordinator, hass):
    c = make_coordinator({})
    hass.states.set("sensor.a", "1")
    hass.states.set("sensor.b", "1")
    c.nilm_confirmed_devices = {
        "sensor.a": {"friendly_name": "A", "daily_avg_history": [1.0] * 30},
        "sensor.b": {"friendly_name": "B", "daily_avg_history": [1.0] * 5},
        "sensor.weg": {"friendly_name": "Weg", "daily_avg_history": [1.0] * 4},
    }
    c._update_advisory_readiness(DAY0)
    nilm = c.advisory_readiness["nilm"]
    assert nilm["status"] == "bijna_klaar"
    assert nilm["reden"].startswith("1/2 ")
