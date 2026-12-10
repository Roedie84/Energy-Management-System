"""v5.281.0 (akkoord Ruud 10-12): een feestdag telt voor het verbruiksprofiel
als weekenddag, net als bij de prijsverwachting."""
from datetime import date, datetime, timedelta, timezone

from custom_components.energy_management_system.prijsverwachting import verbruik_dagtype

TZ = timezone(timedelta(hours=1))
KERST = datetime(2026, 12, 25, 10, 0, tzinfo=TZ)      # vrijdag
GEWONE_VRIJDAG = datetime(2026, 12, 18, 10, 0, tzinfo=TZ)


def test_dagtype():
    assert verbruik_dagtype(date(2026, 12, 25)) == "weekend"     # eerste kerstdag (vr)
    assert verbruik_dagtype(date(2026, 4, 27)) == "weekend"      # Koningsdag (ma)
    assert verbruik_dagtype(date(2026, 12, 19)) == "weekend"     # zaterdag
    assert verbruik_dagtype(date(2026, 12, 18)) == "werkdag"


def test_verbruik_op_een_feestdag_volgt_het_weekendprofiel(make_coordinator):
    c = make_coordinator({})
    c.hourly_consumption_profile = {10: [0.40] * 7}
    c.daytype_consumption_profile = {"weekend-10": [0.60] * 4, "werkdag-10": [0.30] * 4}
    assert c.verbruik_uur_kw(10, KERST) == 0.60
    assert c.verbruik_uur_kw(10, GEWONE_VRIJDAG) == 0.30


def test_een_feestdag_leert_in_het_weekendprofiel(make_coordinator):
    c = make_coordinator({})
    c.daytype_consumption_profile = {}
    c._current_tracked_hour = 10
    c._hour_energy_kwh = 0.5
    c._hour_duration_hours = 1.0
    c._finalize_hourly_bucket(KERST)
    assert c.daytype_consumption_profile == {"weekend-10": [0.5]}
