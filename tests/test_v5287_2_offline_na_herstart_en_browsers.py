"""v5.287.2: valse meldingen 'nieuw apparaat gevonden' (20-12 11:10).

Vlak na een herstart heeft een Zendure-unit nog geen laadniveau; dat gaf de
push 'SolarFlow 2400 AC+ is offline'. En Browser Mod-browsers wachtten sinds
29-11 als 'bewegingssensor' op akkoord.
"""
import time

from custom_components.energy_management_system import ontdekking, zendure_herkenning
from custom_components.energy_management_system import zendure_inventaris as ZI

from tests.test_v5285_zendure_herkenning import CONFIG, MANAGER, NIEUW, OUD, _Nep, _staten

NIVEAU = NIEUW["entiteiten"]["electric_level"]


def _nep(monkeypatch):
    klok = {"t": 1_000_000.0}
    monkeypatch.setattr(zendure_herkenning.time, "time", lambda: klok["t"])
    nep = _Nep([MANAGER, OUD, NIEUW], _staten(), CONFIG)
    nep.zendure_herken()
    assert nep.meldingen == []
    return nep, klok


def test_herstart_geeft_geen_melding(monkeypatch):
    nep, klok = _nep(monkeypatch)
    nep.hass.states.d[NIVEAU] = "unknown"
    klok["t"] += 60
    nep.zendure_herken()
    # voor het plan telt hij meteen niet mee
    assert nep._zendure_live_waarde("sensor.ems_max_laden") == 2400
    nep.hass.states.d[NIVEAU] = "98"
    klok["t"] += 30
    nep.zendure_herken()
    assert nep.meldingen == []
    assert nep.zendure_herkenning["offline_sinds"] == {}


def test_echt_offline_meldt_een_keer_en_daarna_weer_online(monkeypatch):
    nep, klok = _nep(monkeypatch)
    nep.hass.states.d[NIVEAU] = "unavailable"
    for _ in range(15):
        klok["t"] += 60
        nep.zendure_herken()
    assert len(nep.meldingen) == 1 and "is offline" in nep.meldingen[0]
    nep.hass.states.d[NIVEAU] = "55"
    klok["t"] += 60
    nep.zendure_herken()
    assert len(nep.meldingen) == 2 and "weer online" in nep.meldingen[1]


def test_wachttijd_loopt_door_over_een_herstart_en_klok_terug():
    inv = ZI.inventaris([OUD, NIEUW], _staten(**{NIVEAU: "unknown"}))
    oud = ZI.stand_om_te_bewaren(ZI.inventaris([OUD, NIEUW], _staten()))
    sn = NIEUW["sn"]
    nu = time.time()
    voor, sinds = ZI.pas_na_wachttijd_offline(oud, inv, {sn: nu - 601}, nu)
    assert [u["online"] for u in voor["units"]] == [True, False] and sinds == {sn: nu - 601}
    voor, sinds = ZI.pas_na_wachttijd_offline(oud, inv, {sn: nu + 999}, nu)
    assert [u["online"] for u in voor["units"]] == [True, True] and sinds == {sn: nu}
    assert [u["online"] for u in inv["units"]] == [True, False]  # origineel ongemoeid


def test_browser_is_geen_sensor_in_huis():
    regel = {"entity_id": "binary_sensor.browser_mod_020d9fca_2bac2604", "device_class": "motion",
             "platform": "browser_mod"}
    assert ontdekking.soort_van(regel) is None
    assert ontdekking.soort_van({**regel, "platform": "hue"})[0] == "bewegingssensor"


def test_oude_browsers_uit_het_logboek_de_rest_blijft():
    log = [{"id": 4, "entiteiten": ["binary_sensor.browser_mod_d7443779_00120811"]},
           {"id": 5, "entiteiten": ["binary_sensor.beweging_gang"]},
           {"id": 6, "entiteiten": []}]
    assert [r["id"] for r in ontdekking.zonder_browsers(log)] == [5, 6]
    assert ontdekking.zonder_browsers(None) == []
