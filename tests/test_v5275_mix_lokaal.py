"""v5.275.0: een of twee SolarFlow Mix-units lokaal aansturen (voorbereiding).

Ruud 05-12: "voorbereiden zowel voor 1 anders 2 units". De rekenkern
(`mix_lokaal`) en de brug (`mix_brug`) worden hier getoetst tegen een
nagebootste Mix: een unit met een laadstand, grenzen, een vermogen dat in
stappen op gang komt en dezelfde lokale API (rapport lezen, opdracht
schrijven). Zonder ingestelde adressen gebeurt er niets.
"""
import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import custom_components.energy_management_system as pkg
from custom_components.energy_management_system import mix_brug as mb
from custom_components.energy_management_system import mix_lokaal as ml

MAP = Path(pkg.__file__).parent


def unit(soc=50.0, **extra):
    basis = {"sn": "SN", "soc": soc, "min_soc": 10.0, "max_soc": 100.0, "netto_w": 0.0, "laden_w": 0.0,
             "ontladen_w": 0.0, "max_w": 3000.0, "capaciteit_kwh": 8.04, "leeftijd_s": 0.5, "fout": False}
    basis.update(extra)
    return basis


# --- lezen -----------------------------------------------------------------

RAPPORT = {
    "sn": "MIX0001", "product": "solarFlow3000MixAC",
    "properties": {"electricLevel": 62, "gridInputPower": 0, "outputHomePower": 1480, "solarInputPower": 0,
                   "acMode": 2, "inputLimit": 0, "outputLimit": 1500, "socSet": 1000, "minSoc": 100,
                   "smartMode": 1, "hyperTmp": 3011, "is_error": 0, "socStatus": 0},
    "packData": [{"sn": "P1"}],
}


def test_rapport_lezen():
    u = ml.lees(RAPPORT)
    assert u["sn"] == "MIX0001" and u["soc"] == 62
    assert u["netto_w"] == 1480 and u["ontladen_w"] == 1480 and u["laden_w"] == 0
    assert u["min_soc"] == 10.0 and u["max_soc"] == 100.0      # promille in het rapport
    assert u["ac_stand"] == ml.AC_ONTLADEN and u["werkgeheugen"] is True
    assert u["temperatuur_c"] == 28.0 and u["fout"] is False and u["modules"] == 1


def test_geen_rapport_en_ontbrekend_is_niet_nul():
    assert ml.lees(None) is None and ml.lees({"x": 1}) is None
    u = ml.lees({"properties": {}})
    assert u["soc"] is None and u["netto_w"] is None and u["min_soc"] is None
    assert not ml.doet_mee(u)


def test_oud_rapport_of_fout_doet_niet_mee():
    assert ml.doet_mee(unit())
    assert not ml.doet_mee(unit(leeftijd_s=ml.MAX_LEEFTIJD_S + 1))
    assert not ml.doet_mee(unit(leeftijd_s=None))
    assert not ml.doet_mee(unit(fout=True))


# --- verdelen --------------------------------------------------------------

def test_een_unit_krijgt_alles_tot_zijn_vermogen():
    assert ml.verdeel(1200, {"a": unit()}) == {"a": 1200.0}
    assert ml.verdeel(-5000, {"a": unit()}) == {"a": -3000.0}
    assert ml.verdeel(20, {"a": unit()}) == {"a": 0.0}


def test_klein_vermogen_draait_op_een_unit_en_blijft_daar():
    units = {"a": unit(soc=40), "b": unit(soc=70)}
    # ontladen: de volste; laden: die met de meeste ruimte
    assert ml.verdeel(500, units) == {"a": 0.0, "b": 500.0}
    assert ml.verdeel(-500, units) == {"a": -500.0, "b": 0.0}
    # draait a al, dan blijft a draaien (geen heen en weer springen)
    assert ml.verdeel(500, units, actief={"a"}) == {"a": 500.0, "b": 0.0}


def test_groot_vermogen_naar_verhouding_van_de_ruimte():
    units = {"a": unit(soc=40), "b": unit(soc=70)}
    uit = ml.verdeel(3000, units)
    assert sum(uit.values()) == pytest.approx(3000, abs=1)
    assert uit["b"] > uit["a"] > 0                       # de volste levert het meest
    laden = ml.verdeel(-3000, units)
    assert sum(laden.values()) == pytest.approx(-3000, abs=1)
    assert laden["a"] < laden["b"] < 0                   # de leegste laadt het meest


def test_boven_het_vermogen_van_een_unit_gaat_de_rest_naar_de_andere():
    units = {"a": unit(soc=20), "b": unit(soc=90)}
    uit = ml.verdeel(5000, units)
    assert uit == {"a": 2000.0, "b": 3000.0}
    assert ml.verdeel(9000, units) == {"a": 3000.0, "b": 3000.0}   # meer kan niet


def test_volle_unit_laadt_niet_en_lege_ontlaadt_niet():
    units = {"a": unit(soc=100), "b": unit(soc=60)}
    assert ml.verdeel(-4000, units) == {"a": 0.0, "b": -3000.0}
    units = {"a": unit(soc=10), "b": unit(soc=60)}
    assert ml.verdeel(4000, units) == {"a": 0.0, "b": 3000.0}
    assert ml.verdeel(2000, {"a": unit(soc=10), "b": unit(soc=10.2)}) == {"a": 0.0, "b": 0.0}


def test_onbereikbare_unit_valt_weg_de_andere_neemt_over():
    units = {"a": unit(leeftijd_s=60), "b": unit()}
    assert ml.verdeel(2500, units) == {"a": 0.0, "b": 2500.0}
    assert ml.verdeel(2500, {"a": unit(leeftijd_s=60)}) == {"a": 0.0}


def test_verdeling_laat_de_laadstanden_naar_elkaar_lopen():
    a, b = unit(soc=30), unit(soc=80)
    for _ in range(200):
        uit = ml.verdeel(3000, {"a": a, "b": b})
        for u, w in ((a, uit["a"]), (b, uit["b"])):
            u["soc"] -= w * (60 / 3600) / 1000 / 8.04 * 100      # een minuut
        if a["soc"] <= 11 or b["soc"] <= 11:
            break
    assert abs(a["soc"] - b["soc"]) < 12                     # was 50 procentpunt


# --- opdracht --------------------------------------------------------------

def test_opdracht_altijd_in_het_werkgeheugen():
    assert ml.opdracht(1500) == {"acMode": 2, "outputLimit": 1500, "inputLimit": 0, "smartMode": 1}
    assert ml.opdracht(-2400.4) == {"acMode": 1, "inputLimit": 2400, "outputLimit": 0, "smartMode": 1}
    nul = ml.opdracht(0)
    assert nul == {"inputLimit": 0, "outputLimit": 0, "smartMode": 1}
    assert "acMode" not in nul                               # het relais blijft staan


# --- nulregeling -----------------------------------------------------------

def test_regeling_stuurt_op_wat_het_huis_vraagt():
    # huis vraagt 1000 W, de accu doet nog niets
    assert ml.regel(ml.STAND_SLIM, 1000, 0, 0, 3000, 3000) == 1000
    # de accu is op gang (400 W), de meter ziet nog 600 W: de opdracht blijft 1000
    assert ml.regel(ml.STAND_SLIM, 600, 400, 1000, 3000, 3000) == 1000
    # zonoverschot van 800 W: laden
    assert ml.regel(ml.STAND_SLIM, -800, 0, 0, 3000, 3000) == -800


def test_regeling_dode_band_en_ontbrekende_meting():
    assert ml.regel(ml.STAND_SLIM, 8, 990, 1000, 3000, 3000) == 1000
    assert ml.regel(ml.STAND_SLIM, None, 990, 1000, 3000, 3000) == 1000
    assert ml.regel(ml.STAND_SLIM, 500, None, 1000, 3000, 3000) == 1000


def test_slim_laden_ontlaadt_nooit_en_slim_ontladen_laadt_nooit():
    assert ml.regel(ml.STAND_SLIM_LADEN, 1200, 0, 0, 3000, 3000) == 0
    assert ml.regel(ml.STAND_SLIM_LADEN, -1200, 0, 0, 3000, 3000) == -1200
    assert ml.regel(ml.STAND_SLIM_ONTLADEN, -1200, 0, 0, 3000, 3000) == 0
    assert ml.regel(ml.STAND_SLIM_ONTLADEN, 1200, 0, 0, 3000, 3000) == 1200
    assert ml.regel(ml.STAND_SLIM, 9000, 0, 0, 6000, 6000) == 6000
    assert ml.regel(ml.STAND_SLIM, -9000, 0, 0, 6000, 6000) == -6000
    # een oude opdracht buiten de grenzen van de nieuwe stand wordt binnen de grenzen gebracht
    assert ml.regel(ml.STAND_SLIM_LADEN, 5, 0, 800, 3000, 3000) == 0


def test_relais_wisselt_niet_voor_een_klein_of_snel_verschil():
    assert ml.relais_mag(500, 300, 5) == 500                 # zelfde richting
    assert ml.relais_mag(-30, 400, 100) == 0                 # te klein om te wisselen
    assert ml.relais_mag(-500, 400, 5) == 0                  # te snel na de vorige wissel
    assert ml.relais_mag(-500, 400, 11) == -500
    assert ml.relais_mag(-500, 400, None) == -500            # eerste wissel
    assert ml.relais_mag(-500, 0, 1) == -500                 # vanuit stilstand


def test_herverdelen_alleen_bij_een_echte_verschuiving():
    assert not ml.herverdelen({"a": 1000, "b": 2000}, {"a": 1050, "b": 1950})
    assert ml.herverdelen({"a": 1000, "b": 2000}, {"a": 1500, "b": 1500})
    assert ml.herverdelen({"a": 1000, "b": 0}, {"a": 0, "b": 1000})


# --- samen als een accu ----------------------------------------------------

def test_samenvatting_weegt_de_laadstand_en_telt_op():
    s = ml.samenvatting({"a": unit(soc=40, netto_w=500, ontladen_w=500), "b": unit(soc=80, netto_w=700, ontladen_w=700)})
    assert s["soc"] == 60.0 and s["netto_w"] == 1200 and s["capaciteit_kwh"] == 16.08
    assert s["max_ontladen_w"] == 6000 and s["bereikbaar"] == 2 and s["toestand"] == "ontladen"
    assert s["beschikbaar_kwh"] == pytest.approx((29.5 + 69.5) / 100 * 8.04, abs=0.02)
    een = ml.samenvatting({"a": unit(soc=40, netto_w=-900, laden_w=900)})
    assert een["soc"] == 40.0 and een["capaciteit_kwh"] == 8.04 and een["toestand"] == "laden"
    weg = ml.samenvatting({"a": unit(leeftijd_s=99)})
    assert weg["soc"] is None and weg["toestand"] == "onbereikbaar" and weg["bereikbaar"] == 0


def test_strengste_laadgrens_telt():
    s = ml.samenvatting({"a": unit(min_soc=10, max_soc=100), "b": unit(min_soc=20, max_soc=90)})
    assert s["min_soc"] == 20 and s["max_soc"] == 90


def test_adressen_uit_de_instelling():
    assert ml.adressen("192.168.2.80") == ["192.168.2.80"]
    assert ml.adressen(" 192.168.2.80 , 192.168.2.81;192.168.2.80 ") == ["192.168.2.80", "192.168.2.81"]
    assert ml.adressen("http://mix-a.local/") == ["mix-a.local"]
    assert ml.adressen(None) == [] and ml.adressen("") == []


# --- de brug tegen een nagebootste Mix ---------------------------------------

class NepMix:
    """Een Mix zoals de lokale API hem laat zien; het vermogen komt in stappen op gang."""

    def __init__(self, sn, soc=50.0, stap_w=1200.0):
        self.sn, self.soc, self.stap = sn, soc, stap_w
        self.eigenschappen = {"acMode": 2, "inputLimit": 0, "outputLimit": 0, "smartMode": 0,
                              "minSoc": 100, "socSet": 1000}
        self.netto = 0.0
        self.weg = False
        self.opdrachten: list[dict] = []

    def doel(self):
        p = self.eigenschappen
        if p["acMode"] == 2 and p["outputLimit"] and self.soc > p["minSoc"] / 10:
            return float(p["outputLimit"])
        if p["acMode"] == 1 and p["inputLimit"] and self.soc < p["socSet"] / 10:
            return -float(p["inputLimit"])
        return 0.0

    def tik(self, seconden=2.0):
        doel = self.doel()
        self.netto += max(-self.stap, min(self.stap, doel - self.netto))
        self.soc -= self.netto * seconden / 3600 / 1000 / 8.04 * 100

    def rapport(self):
        if self.weg:
            raise ConnectionError("geen verbinding")
        p = dict(self.eigenschappen)
        p.update(electricLevel=round(self.soc), outputHomePower=max(0.0, self.netto),
                 gridInputPower=max(0.0, -self.netto), solarInputPower=0, hyperTmp=2981, is_error=0)
        return {"sn": self.sn, "product": "solarFlow3000MixAC", "properties": p, "packData": [{"sn": "P"}]}

    def schrijf(self, bericht):
        if self.weg:
            raise ConnectionError("geen verbinding")
        assert bericht["sn"] == self.sn
        self.opdrachten.append(dict(bericht["properties"]))
        self.eigenschappen.update(bericht["properties"])
        return True


class _Staat:
    def __init__(self, waarde, attributen=None, moment=None):
        self.state, self.last_updated, self.last_reported = str(waarde), moment, moment
        self.attributes = attributen or {}


class _Hass:
    def __init__(self):
        self.waarden = {}
        self.attributen = {}
        self.momenten = {}
        self.states = self
        self.taken = []

    def get(self, entity_id):
        w = self.waarden.get(entity_id)
        return None if w is None else _Staat(w, self.attributen.get(entity_id), self.momenten.get(entity_id))

    def async_create_task(self, coroutine):
        self.taken.append(coroutine)


class _Coordinator:
    p1_regeldoel_entity_id = "sensor.p1_regeldoel"

    def __init__(self):
        self.config = {"consumption_power_sensor_entity": "sensor.p1_echt"}

    def p1_regeldoel_bron_entity(self):
        return None


class Huis:
    """Brug, units en een huis met een meter: alles in stappen van 2 seconden."""

    def __init__(self, monkeypatch, aantal=2, soc=(50.0, 50.0), max_w=ml.STANDAARD_MAX_W):
        self.klok = 1000.0
        monkeypatch.setattr(mb.time, "monotonic", lambda: self.klok)
        self.mixen = {f"10.0.0.{i + 1}": NepMix(f"MIX{i + 1}", soc[i]) for i in range(aantal)}
        self.hass = _Hass()
        self.brug = mb.MixBrug(self.hass, _Coordinator(), list(self.mixen), max_w=max_w)

        async def haal(adres):
            return json.loads(json.dumps(self.mixen[adres].rapport()))

        async def stuur(adres, bericht):
            return self.mixen[adres].schrijf(bericht)

        self.brug._haal, self.brug._stuur = haal, stuur
        self.verbruik = 0.0

    @property
    def meter(self):
        return self.verbruik - sum(m.netto for m in self.mixen.values())

    def rond(self, rondes=1):
        async def _loop():
            for _ in range(rondes):
                self.hass.waarden["sensor.p1_regeldoel"] = self.meter
                await self.brug._ronde()
                for m in self.mixen.values():
                    m.tik()
                self.klok += 2.0
        asyncio.run(_loop())

    def doe(self, coroutine):
        asyncio.run(coroutine)


@pytest.mark.parametrize("aantal", [1, 2])
def test_slim_regelt_de_meter_naar_nul(monkeypatch, aantal):
    h = Huis(monkeypatch, aantal)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    h.verbruik = 1800.0
    h.rond(8)
    assert abs(h.meter) < 20
    h.verbruik = -900.0                                      # zonoverschot
    h.rond(25)                                               # incl. de rust van het relais
    assert abs(h.meter) < 20
    assert sum(m.netto for m in h.mixen.values()) == pytest.approx(-900, abs=20)


def test_slim_schiet_niet_door_bij_een_lastsprong(monkeypatch):
    h = Huis(monkeypatch, 2)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    h.verbruik = 4200.0
    laagste = 0.0
    for _ in range(12):
        h.rond()
        laagste = min(laagste, h.meter)
    assert abs(h.meter) < 20
    assert laagste > -60                                     # nooit merkbaar terugleveren door doorschieten


def test_slim_laden_laadt_alleen_overschot(monkeypatch):
    h = Huis(monkeypatch, 2)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM_LADEN))
    h.verbruik = 1500.0
    h.rond(6)
    assert all(m.netto == 0 for m in h.mixen.values())       # het huis wordt niet gedekt
    h.verbruik = -1000.0
    h.rond(8)
    assert sum(m.netto for m in h.mixen.values()) == pytest.approx(-1000, abs=20)


def test_slim_ontladen_laadt_niet(monkeypatch):
    h = Huis(monkeypatch, 1)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM_ONTLADEN))
    h.verbruik = -1000.0
    h.rond(6)
    assert all(m.netto == 0 for m in h.mixen.values())
    h.verbruik = 700.0
    h.rond(8)
    assert abs(h.meter) < 20


def test_handmatig_verdeelt_over_twee_units(monkeypatch):
    h = Huis(monkeypatch, 2)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_HANDMATIG))
    h.doe(h.brug.async_zet_handmatig(-5000))
    h.rond(5)
    assert sum(m.netto for m in h.mixen.values()) == pytest.approx(-5000, abs=5)
    assert all(m.netto < -1500 for m in h.mixen.values())
    assert all(m.eigenschappen["smartMode"] == 1 for m in h.mixen.values())
    schrijf = h.brug.schrijfacties
    h.rond(30)
    assert h.brug.schrijfacties == schrijf                   # geen gepraat als er niets verandert


def test_handmatig_met_een_unit_begrenst_op_drie_kilowatt(monkeypatch):
    h = Huis(monkeypatch, 1)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_HANDMATIG))
    h.doe(h.brug.async_zet_handmatig(5000))
    h.rond(5)
    assert h.brug.handmatig_w == 3000
    assert list(h.mixen.values())[0].netto == pytest.approx(3000, abs=5)


def test_valt_een_unit_weg_dan_neemt_de_andere_over(monkeypatch):
    h = Huis(monkeypatch, 2)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_HANDMATIG))
    h.doe(h.brug.async_zet_handmatig(2400))
    h.rond(4)
    a, b = h.mixen.values()
    a.weg = True
    h.rond(8)                                                # rapport van a veroudert
    assert b.eigenschappen["outputLimit"] == 2400
    assert h.brug.samenvatting()["bereikbaar"] == 1
    assert h.brug.fouten                                     # het is genoteerd


def test_volle_unit_stopt_de_andere_laadt_door(monkeypatch):
    h = Huis(monkeypatch, 2, soc=(99.6, 40.0))
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_HANDMATIG))
    h.doe(h.brug.async_zet_handmatig(-4000))
    h.rond(3)
    a, b = h.mixen.values()
    assert a.eigenschappen["inputLimit"] == 0 and b.eigenschappen["inputLimit"] == 3000


def test_stoppen_zet_de_units_op_nul(monkeypatch):
    h = Huis(monkeypatch, 2)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_HANDMATIG))
    h.doe(h.brug.async_zet_handmatig(4000))
    h.rond(3)
    h.doe(h.brug.async_stop())
    for m in h.mixen.values():
        assert m.eigenschappen["outputLimit"] == 0 and m.eigenschappen["inputLimit"] == 0
    schrijf = h.brug.schrijfacties
    h.rond(3)
    assert h.brug.schrijfacties == schrijf                   # na het stoppen wordt er niets meer gestuurd


def test_na_een_herstart_handmatig_pas_sturen_na_een_nieuwe_opdracht(monkeypatch):
    h = Huis(monkeypatch, 1)
    h.brug.herstel({"stand": "manual", "handmatig_w": 2000, "laden_kwh": 12.5, "ontladen_kwh": 9.25})
    assert h.brug.stand == "manual" and h.brug.laden_kwh == 12.5
    h.rond(5)
    assert h.brug.schrijfacties == 0                         # de unit blijft zoals hij stond
    h.doe(h.brug.async_zet_handmatig(2000))
    assert h.brug.schrijfacties == 1


def test_na_een_herstart_regelt_een_slimme_stand_meteen_weer(monkeypatch):
    h = Huis(monkeypatch, 1)
    h.brug.herstel({"stand": "smart"})
    h.verbruik = 900.0
    h.rond(8)
    assert abs(h.meter) < 20


@pytest.mark.parametrize("verbruik", [1000.0, -1500.0])
def test_zonder_meterwaarde_gaan_de_units_naar_0_w(monkeypatch, verbruik):
    """v5.281.0 (akkoord Ruud 10-12): valt de meter weg, dan niet doorgaan op
    de laatste opdracht (ontladen naar het net of laden uit het net), maar 0 W."""
    h = Huis(monkeypatch, 2)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    h.verbruik = verbruik
    h.rond(8)
    assert abs(sum(m.netto for m in h.mixen.values())) > 500
    echte = h.brug._coordinator.p1_regeldoel_entity_id
    h.brug._coordinator.p1_regeldoel_entity_id = "sensor.bestaat_niet"
    h.rond(3)
    assert all(abs(m.netto) < 1 for m in h.mixen.values())
    assert h.brug.attributen()["meter_weg"] is True
    assert h.brug.meter_weg_keren == 1
    schrijf = h.brug.schrijfacties
    h.rond(5)                                               # blijft 0 W, niet elke ronde schrijven
    assert h.brug.schrijfacties == schrijf and h.brug.meter_weg_keren == 1
    # De meter is terug: de regeling pakt het weer op.
    h.brug._coordinator.p1_regeldoel_entity_id = echte
    h.rond(10)
    assert h.brug.attributen()["meter_weg"] is False
    assert abs(h.meter) < 20


def test_zonder_meterwaarde_doet_handmatig_niets_anders(monkeypatch):
    h = Huis(monkeypatch, 1)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_HANDMATIG))
    h.doe(h.brug.async_zet_handmatig(800.0))
    h.brug._coordinator.p1_regeldoel_entity_id = "sensor.bestaat_niet"
    h.rond(3)
    assert h.brug.meter_weg_keren == 0


def test_relais_krijgt_rust_tussen_laden_en_ontladen(monkeypatch):
    h = Huis(monkeypatch, 1)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    m = list(h.mixen.values())[0]
    h.verbruik = 1000.0
    h.rond(6)
    h.verbruik = -1000.0
    h.rond(2)                                                # eerste wissel mag
    assert m.eigenschappen["acMode"] == 1
    h.verbruik = 1000.0
    h.rond(2)                                                # een paar seconden later: nog niet terug
    assert m.eigenschappen["acMode"] == 1 and m.eigenschappen["inputLimit"] == 0
    h.rond(8)                                                # na de rust wel
    assert m.eigenschappen["acMode"] == 2 and abs(h.meter) < 20


def test_eigen_tellers_lopen_mee(monkeypatch):
    h = Huis(monkeypatch, 2)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_HANDMATIG))
    h.doe(h.brug.async_zet_handmatig(3600))
    h.rond(1800)                                             # een uur
    assert h.brug.ontladen_kwh == pytest.approx(3.6, rel=0.03)
    assert h.brug.laden_kwh == 0
    assert h.brug.te_bewaren()["ontladen_kwh"] > 3


def test_laadgrens_gaat_naar_alle_units(monkeypatch):
    h = Huis(monkeypatch, 2)
    h.rond()
    asyncio.run(h.brug.async_zet_grens("min", 15))
    asyncio.run(h.brug.async_zet_grens("max", 95))
    for m in h.mixen.values():
        assert m.eigenschappen["minSoc"] == 150 and m.eigenschappen["socSet"] == 950
    h.rond()
    s = h.brug.samenvatting()
    assert s["min_soc"] == 15 and s["max_soc"] == 95


def test_onbekende_stand_wordt_geweigerd(monkeypatch):
    h = Huis(monkeypatch, 1)
    with pytest.raises(ValueError):
        h.doe(h.brug.async_zet_stand("turbo"))


# --- v5.276.0: zo snel mogelijk regelen op de meter ---------------------------

def test_nieuwe_meterwaarde_regelt_meteen_in_een_slimme_stand(monkeypatch):
    h = Huis(monkeypatch, 1)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    h.verbruik = 1500.0
    h.hass.waarden["sensor.p1_regeldoel"] = h.meter
    h.klok += 0.5                                            # tussen twee vaste rondes
    h.brug._bij_meter()
    assert len(h.hass.taken) == 1                            # er is meteen een ronde gestart
    asyncio.run(h.hass.taken.pop())
    assert h.brug.snelle_rondes == 1
    assert list(h.mixen.values())[0].eigenschappen["outputLimit"] == 1500


def test_meterwaarde_doet_niets_in_handmatig_en_stapelt_niet(monkeypatch):
    h = Huis(monkeypatch, 1)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_HANDMATIG))
    h.brug._bij_meter()
    assert h.hass.taken == []
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    h.verbruik = 800.0
    h.hass.waarden["sensor.p1_regeldoel"] = h.meter
    h.klok += 0.5
    h.brug._bij_meter()
    asyncio.run(h.hass.taken.pop())
    # direct daarna nog een melding: te kort na de vorige ronde, de units worden niet overspoeld
    h.brug._bij_meter()
    asyncio.run(h.hass.taken.pop())
    assert h.brug.snelle_rondes == 1


def test_regelt_op_de_ongedempte_waarde(monkeypatch):
    h = Huis(monkeypatch, 2)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    # het regeldoel geeft boven 150 W maar de helft door; de brug neemt het hele bedrag
    h.hass.waarden["sensor.p1_regeldoel"] = 1075.0
    h.hass.attributen["sensor.p1_regeldoel"] = {"ongedempt_w": 2000.0}
    assert h.brug._meter_w() == 2000.0
    del h.hass.attributen["sensor.p1_regeldoel"]
    assert h.brug._meter_w() == 1075.0


class HuisMetP1(Huis):
    """De brug leest de P1-meter rechtstreeks; Home Assistant loopt 5 s achter."""

    def __init__(self, monkeypatch, aantal=2, verschuiving=10.0):
        super().__init__(monkeypatch, aantal)
        self.verschuiving = verschuiving
        self.p1_weg = False
        self.brug.p1_adres = "p1meter.local"

        # De slimme meter geeft elke seconde een telegram: wat de brug leest
        # is de stand van een seconde geleden (het ongunstigste geval).
        self.telegram = 0.0

        async def haal_p1():
            if self.p1_weg:
                raise ConnectionError("geen verbinding")
            return self.telegram

        self.brug._haal_p1 = haal_p1
        self.brug._utcnu = self.nu
        self._ha_tik = 0
        self.hoogste = self.laagste = 0.0

    def nu(self):
        return datetime(2026, 1, 1) + timedelta(seconds=self.klok)

    def rond(self, rondes=1):
        async def _loop():
            for _ in range(rondes):
                if self._ha_tik % 5 == 0:                    # Home Assistant ververst elke 5 s
                    self.hass.waarden["sensor.p1_echt"] = self.telegram
                    self.hass.waarden["sensor.p1_regeldoel"] = self.telegram + self.verschuiving
                    self.hass.attributen["sensor.p1_regeldoel"] = {"ongedempt_w": self.telegram + self.verschuiving}
                    self.hass.momenten["sensor.p1_regeldoel"] = self.nu()
                self._ha_tik += 1
                await self.brug._ronde()
                self.telegram = self.meter
                for m in self.mixen.values():
                    m.tik(1.0)
                self.klok += 1.0
                self.hoogste, self.laagste = max(self.hoogste, self.meter), min(self.laagste, self.meter)
        asyncio.run(_loop())


@pytest.mark.parametrize("stap_w", [600.0, 1200.0, 6000.0])
def test_p1_meter_rechtstreeks_regelt_binnen_een_paar_seconden(monkeypatch, stap_w):
    """Trage, gewone en zeer snelle units: snel en zonder doorschieten."""
    h = HuisMetP1(monkeypatch, 2)
    for m in h.mixen.values():
        m.stap = stap_w
    h.rond(6)
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    h.rond(5)
    h.laagste = 0.0
    h.verbruik = 2400.0                                      # lastsprong
    h.rond(2)                                                # een telegram later weet de brug het
    assert sum(m.eigenschappen["outputLimit"] for m in h.mixen.values()) == pytest.approx(2400, abs=30)
    h.rond(10)
    # het doel is het regeldoel (meter + verschuiving) op 0, dus -10 W op de kale meter
    assert h.meter == pytest.approx(-10, abs=25)
    assert h.laagste > -80                                   # nooit merkbaar doorgeschoten
    assert h.brug.attributen()["regelt_op"].startswith("P1-meter rechtstreeks")
    # en terug: het huis valt weg
    h.hoogste = 0.0
    h.verbruik = 300.0
    h.rond(12)
    assert h.meter == pytest.approx(-10, abs=25)
    assert h.hoogste < 80


@pytest.mark.parametrize("stap_w", [600.0, 1200.0, 6000.0])
def test_met_de_sensor_van_home_assistant_trager_maar_stabiel(monkeypatch, stap_w):
    h = HuisMetP1(monkeypatch, 2)
    for m in h.mixen.values():
        m.stap = stap_w
    h.p1_weg = True                                          # geen rechtstreekse meting
    h.rond(6)
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    h.rond(5)
    h.laagste = 0.0
    h.verbruik = 2400.0
    h.rond(1)
    assert sum(m.eigenschappen["outputLimit"] for m in h.mixen.values()) == 0   # HA weet het nog niet
    h.rond(20)
    assert h.meter == pytest.approx(-10, abs=25)             # maar het komt goed
    assert h.laagste > -80                                   # en een oude meterwaarde telt niet dubbel


def test_valt_de_p1_meter_weg_dan_regelt_de_sensor_van_home_assistant(monkeypatch):
    h = HuisMetP1(monkeypatch, 1)
    h.rond(3)
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    h.verbruik = 900.0
    h.rond(8)
    assert h.meter == pytest.approx(-10, abs=25)
    h.p1_weg = True
    h.rond(4)                                                # de laatste meting veroudert
    h.verbruik = 1700.0
    h.rond(20)
    assert h.meter == pytest.approx(-10, abs=25)
    assert not h.brug.attributen()["regelt_op"].startswith("P1-meter rechtstreeks")
    assert any(f["waar"] == "P1-meter" for f in h.brug.fouten)


def test_zonder_gegevens_uit_home_assistant_regelt_de_kale_meter_naar_nul(monkeypatch):
    h = HuisMetP1(monkeypatch, 1)
    h.brug._coordinator.config = {}
    h.brug._coordinator.p1_regeldoel_entity_id = None
    h._ha_tik = 1                                            # Home Assistant levert niets
    for _ in range(2):
        h._ha_tik = 1
        h.rond(1)
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    h.verbruik = 1200.0
    for _ in range(8):
        h._ha_tik = 1
        h.rond(1)
    assert abs(h.meter) < 25


def test_unit_die_de_opdracht_niet_haalt_houdt_de_regeling_niet_vast():
    assert ml.gestabiliseerd(2400, 2400, 0.5)
    assert ml.gestabiliseerd(2330, 2400, 0.5)                # binnen 5 %
    assert not ml.gestabiliseerd(1200, 2400, 1.0)            # nog op gang
    assert ml.gestabiliseerd(1200, 2400, ml.STABIEL_MAX_S)   # na het maximum toch door
    assert not ml.gestabiliseerd(None, 2400, 1.0)


# --- uit zolang er niets is ingesteld ----------------------------------------

def test_zonder_adressen_geen_entiteiten_en_geen_brug():
    from custom_components.energy_management_system import mix_sensoren

    class C:
        config = {}

    assert mix_sensoren.maak(C(), "x") == []
    C.config = {"mix_lokaal_adressen": "10.0.0.1, 10.0.0.2"}
    assert len(mix_sensoren.maak(C(), "x")) == len(mix_sensoren.VELDEN)
    start = (MAP / "__init__.py").read_text(encoding="utf-8")
    assert "if mix_adressen:" in start and "coordinator.mix_brug = mix_brug" in start
    for bestand in ("number.py", "select.py"):
        bron = (MAP / bestand).read_text(encoding="utf-8")
        assert "ml.adressen((coordinator.config or {}).get(CONF_MIX_ADRESSEN))" in bron


def test_de_rekenkern_praat_met_niets_en_alleen_de_brug_schrijft():
    kern = (MAP / "mix_lokaal.py").read_text(encoding="utf-8")
    for verboden in ("import asyncio", "aiohttp", "hass", ".post(", ".get(f\"http"):
        assert verboden not in kern
    brug = (MAP / "mix_brug.py").read_text(encoding="utf-8")
    assert brug.count("properties/write") == 2               # de uitleg en de ene schrijfplek
    assert brug.count(".post(") == 1                           # naar de P1-meter wordt nooit geschreven
    assert "homeassistant_stop" in brug                      # op 0 W als Home Assistant stopt
    # de meelezer van de oude accu blijft alleen lezen
    assert ".post(" not in (MAP / "zendure_lokaal.py").read_text(encoding="utf-8")


def test_instelling_platform_en_vertalingen():
    from custom_components.energy_management_system.const import (
        CONF_MIX_ADRESSEN, PLATFORM_MINIMUM_ENTITEITEN, PLATFORMS,
    )

    assert "number" in PLATFORMS and PLATFORM_MINIMUM_ENTITEITEN["number"] == 0
    assert (MAP / "number.py").exists()
    assert "_optioneel(CONF_MIX_ADRESSEN, defaults): selector.TextSelector()" in (
        MAP / "config_flow.py").read_text(encoding="utf-8")
    for bestand in ("strings.json", "translations/nl.json", "translations/en.json"):
        tekst = (MAP / bestand).read_text(encoding="utf-8")
        assert tekst.count(f'"{CONF_MIX_ADRESSEN}"') == 2
        assert tekst.count('"mix_lokaal_p1_adres"') == 2


# --- v5.279.0: grens per unit (Ruud 08-12: 2 x 2400 W op aparte groepen) ------

def test_grens_per_unit_uit_de_instelling():
    assert ml.max_per_unit(2400) == 2400
    assert ml.max_per_unit("2400") == 2400
    assert ml.max_per_unit(None) == ml.max_per_unit("") == ml.max_per_unit("onzin") == 3000
    assert ml.max_per_unit(0) == ml.max_per_unit(-5) == 3000
    assert ml.max_per_unit(5000) == 3000 and ml.max_per_unit(50) == 100


@pytest.mark.parametrize("vraag", [5000, -5000])
def test_handmatig_twee_units_begrensd_op_2400_per_unit(monkeypatch, vraag):
    h = Huis(monkeypatch, 2, max_w=2400)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_HANDMATIG))
    h.doe(h.brug.async_zet_handmatig(vraag))
    h.rond(5)
    assert h.brug.handmatig_w == pytest.approx(4800 if vraag > 0 else -4800)
    for m in h.mixen.values():
        assert abs(m.netto) <= 2400 + 1
        assert max(m.eigenschappen["outputLimit"], m.eigenschappen["inputLimit"]) <= 2400
    assert sum(m.netto for m in h.mixen.values()) == pytest.approx(vraag * 4800 / 5000, abs=5)


def test_valt_een_unit_weg_dan_blijft_de_andere_onder_2400(monkeypatch):
    h = Huis(monkeypatch, 2, max_w=2400)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_HANDMATIG))
    h.doe(h.brug.async_zet_handmatig(4000))
    h.rond(5)
    list(h.mixen.values())[0].weg = True
    h.rond(10)
    over = list(h.mixen.values())[1]
    assert over.netto == pytest.approx(2400, abs=5)


def test_slim_met_2400_per_unit_regelt_een_grote_last_tot_4800(monkeypatch):
    h = Huis(monkeypatch, 2, max_w=2400)
    h.rond()
    h.doe(h.brug.async_zet_stand(ml.STAND_SLIM))
    h.verbruik = 6000.0
    h.rond(20)
    assert sum(m.netto for m in h.mixen.values()) == pytest.approx(4800, abs=10)
    assert all(m.netto <= 2401 for m in h.mixen.values())


def test_grens_per_unit_in_instellingen_start_en_vertalingen():
    from custom_components.energy_management_system.const import CONF_MIX_MAX_W, DEFAULT_MIX_MAX_W

    assert CONF_MIX_MAX_W == "mix_lokaal_max_w" and DEFAULT_MIX_MAX_W == 3000.0
    start = (MAP / "__init__.py").read_text(encoding="utf-8")
    assert "max_w=mix_lokaal.max_per_unit(config.get(CONF_MIX_MAX_W))" in start
    assert "CONF_MIX_MAX_W, default=defaults.get(CONF_MIX_MAX_W, DEFAULT_MIX_MAX_W)" in (
        MAP / "config_flow.py").read_text(encoding="utf-8")
    for bestand in ("strings.json", "translations/nl.json", "translations/en.json"):
        assert (MAP / bestand).read_text(encoding="utf-8").count('"mix_lokaal_max_w"') == 2
