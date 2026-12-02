"""v5.271.0 - met een ingestelde vroegste begin geen ochtendstart daarvoor.

02-12 zette de gewone aanzetregel de airco om 05:28 aan (woonkamer 16,6 °C,
onder de aanzettemperatuur), terwijl 06:30 als vroegste begin was ingesteld
(Ruud: "We hadden half 7 toch vast gezet"). De nachtrust loopt nu op zo'n dag
door tot die tijd.
"""
from datetime import datetime, timedelta, timezone

from custom_components.energy_management_system import airco_ritme
from custom_components.energy_management_system import airco_sturing as a

TZ = timezone(timedelta(hours=1))
WOENSDAG = datetime(2026, 12, 2, 5, 28, tzinfo=TZ)
ZATERDAG = datetime(2026, 12, 5, 5, 28, tzinfo=TZ)
INSTELLING = {"airco_werkdag_warm_om": "07:00", "airco_werkdag_aan_om": "06:30"}


def test_werkdag_nachtrust_tot_de_vaste_begin(make_coordinator):
    c = make_coordinator(INSTELLING)
    assert c._airco_nachtrust_tot(WOENSDAG) == 6 * 60 + 30


def test_0528_op_een_werkdag_is_nachtrust(make_coordinator):
    c = make_coordinator(INSTELLING)
    tot = c._airco_nachtrust_tot(WOENSDAG)
    assert a.in_nachtrust(5 * 60 + 28, 22 * 60, tot) is True
    assert a.in_nachtrust(6 * 60 + 30, 22 * 60, tot) is False


def test_weekend_blijft_04_00(make_coordinator):
    c = make_coordinator(INSTELLING)
    assert c._airco_nachtrust_tot(ZATERDAG) == airco_ritme.OCHTEND_VAN


def test_zonder_vaste_begin_blijft_04_00(make_coordinator):
    c = make_coordinator({"airco_werkdag_warm_om": "07:00"})
    assert c._airco_nachtrust_tot(WOENSDAG) == airco_ritme.OCHTEND_VAN
    assert make_coordinator({})._airco_nachtrust_tot(WOENSDAG) == airco_ritme.OCHTEND_VAN
