"""v5.287.3: een spiegelbevinding pas melden als ze vijf minuten blijft staan.

Gemeten: sensor.zendure_manager_available_kwh gaf op 24-12 09:56 één minuut
2,18 in plaats van 7,25 kWh en op 28-12 18:59 twee minuten 3,40-3,57 in plaats
van 5,18 kWh. Beide keren ging 'Der klopt wat neet in de sommen' naar de
telefoon, terwijl de stand een minuut later weer klopte.
"""

from datetime import datetime, timedelta, timezone

from custom_components.energy_management_system.const import (
    ZELFCONTROLE_SPIEGEL_BEVESTIG_SECONDEN,
)

NU = datetime(2026, 12, 28, 18, 0, tzinfo=timezone.utc)

SPIEGEL = {
    "naam": "Spiegel: Accustand tegen beschikbare energie",
    "ernst": "fout",
    "uitleg": "53.8 tegen 72.0",
}
ANDERS = {"naam": "Accubalans", "ernst": "fout", "uitleg": "x"}


def _c(make_coordinator, hass, reeks):
    c = make_coordinator({})
    it = iter(reeks)
    c.get_consistency_checks = lambda now: {"bevindingen": next(it)}
    verstuurd = []
    c._dispatch_notification = lambda **kw: verstuurd.append(kw)
    return c, verstuurd


def test_een_hapering_van_twee_minuten_wordt_niet_gemeld(make_coordinator, hass):
    c, verstuurd = _c(
        make_coordinator, hass, [[SPIEGEL], [SPIEGEL], [SPIEGEL], [], []]
    )
    for minuut in range(5):
        c._meld_zelfcontrole(NU + timedelta(minutes=minuut))
    assert verstuurd == []
    assert c._zelfcontrole_spiegel_sinds == {}


def test_een_blijvend_verschil_wordt_na_vijf_minuten_gemeld(
    make_coordinator, hass
):
    rondes = ZELFCONTROLE_SPIEGEL_BEVESTIG_SECONDEN // 60 + 3
    c, verstuurd = _c(make_coordinator, hass, [[SPIEGEL]] * rondes)
    for minuut in range(rondes):
        c._meld_zelfcontrole(NU + timedelta(minutes=minuut))
    assert len(verstuurd) == 1
    assert "Accustand tegen beschikbare energie" in verstuurd[0]["message"]


def test_een_onderbroken_verschil_begint_opnieuw_te_tellen(
    make_coordinator, hass
):
    reeks = [[SPIEGEL]] * 4 + [[]] + [[SPIEGEL]] * 4
    c, verstuurd = _c(make_coordinator, hass, reeks)
    for minuut in range(len(reeks)):
        c._meld_zelfcontrole(NU + timedelta(minutes=minuut))
    assert verstuurd == []


def test_een_eigen_rekenfout_wordt_nog_steeds_direct_gemeld(
    make_coordinator, hass
):
    c, verstuurd = _c(make_coordinator, hass, [[ANDERS, SPIEGEL]])
    c._meld_zelfcontrole(NU)
    assert len(verstuurd) == 1
    assert "Accubalans" in verstuurd[0]["message"]
    assert "Spiegel" not in verstuurd[0]["message"]
