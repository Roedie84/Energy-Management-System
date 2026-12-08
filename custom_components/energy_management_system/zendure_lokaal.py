"""De Zendure-accu rechtstreeks meelezen, naast de Zendure-integratie (v5.50).

Stap 1 van "Zendure in het EMS": ALLEEN LEZEN. Gevraagd op 8 oktober,
na een dag waarop de Zendure-integratie bij het hernoemen van entiteiten
vastliep en meldingen gaf over code die in Home Assistant 2027.8 stopt.
Het idee: het EMS praat op termijn zelf met de accu, zonder tussenlaag.
Eerst moet blijken dat wat het EMS zelf leest klopt met wat de
Zendure-integratie laat zien.

Wat deze module doet:

- elke 2 seconden `GET http://<accu>/properties/report` (de lokale
  ZenSDK-API van de SolarFlow, die al aan staat);
- de ruwe waarden omrekenen naar dezelfde eenheden als de
  Zendure-integratie (temperatuur in tiende kelvin, spanning in
  centivolt, stroom in tiende ampère met teken, laadgrenzen in promille);
- per waarde vergelijken met de entiteit van de Zendure-integratie en
  bijhouden hoe vaak ze binnen de marge overeenkomen;
- wat de Zendure-integratie niet laat zien, afgeleid uit hetzelfde
  rapport (idee uit Gielz1986/Zendure-HA-zenSDK): celbalans per module,
  relaisschakelingen per dag (elke wissel laden/ontladen slijt het
  relais), opslagmodus (RAM of flash), kalibratie, foutmelding,
  laad-/ontlaadgrens en het omzetrendement laden en ontladen;
- bij elke duidelijke wijziging (vermogen, limiet, laad-/ontlaadstand)
  meten welke bron hem het eerst ziet en hoeveel seconden eerder: het
  eigen lezen of de Zendure-integratie (die volgt het EMS via
  toestandswijzigingen, dus op de seconde);
- de tellingen bewaren, zodat een herstart ze niet wist.

Wat deze module NOOIT doet: schrijven naar de accu. Geen POST, geen
`properties/write`, geen dienstaanroep. Een broncodetoets bewaakt dat.

v5.82: terugval bij lezen. Is een Zendure-entiteit die het EMS leest
onbeschikbaar (de Zendure-integratie herstart, verliest de verbinding of
laadt niet), dan geeft `vervanging()` de eigen lezing van dezelfde waarde,
mits die hooguit VERVANG_MAX_LEEFTIJD_S oud is. Alleen dan: zolang de
Zendure-entiteit een waarde heeft, blijft die leidend. Onderbouwing: 2,7
dagen meelezen (8-11 oktober) gaf 99,996% geslaagde rondes, 99,9%
overeenkomst over 36 velden en gelijkwaardige nauwkeurigheid tegen de
stekker. Het schrijven blijft bij de Zendure-integratie.

Het adres van de accu wordt niet ingesteld maar afgeleid, zoals de
Zendure-integratie dat zelf ook doet: `zendure-<model zonder spaties>-<serienummer>.local`,
uit het apparaat in het apparaatregister.
"""
from __future__ import annotations

import logging
import re
import statistics
import time
import unicodedata
from datetime import timedelta
from typing import Any, Callable

from . import accuteller

_LOGGER = logging.getLogger(__name__)

ZENDURE_DOMEIN = "zendure_ha"
INTERVAL = timedelta(seconds=2)
TIMEOUT_S = 5
OPSLAG_SLEUTEL = "energy_management_system.zendure_lokaal"
OPSLAG_VERSIE = 1
BEWAAR_ELKE_RONDES = 150
# Pas na zoveel vergelijkingen per veld een oordeel.
MIN_VERGELIJKINGEN = 20
# Overeenkomst per veld waarboven het "gelijk" heet.
DREMPEL_GELIJK = 0.95
# Na zoveel mislukte rondes op rij: geen verbinding.
MISLUKT_OP_RIJ_GEEN_VERBINDING = 3
LATENTIE_STEEKPROEF = 200
# v5.82: een eigen lezing mag een onbeschikbare Zendure-entiteit vervangen
# als hij hooguit zo oud is (5 rondes van 2 s).
VERVANG_MAX_LEEFTIJD_S = 10.0
# Niet vervangen: tekst in de Zendure-integratie, of een stand die alleen
# met de integratie zelf betekenis heeft.
NIET_VERVANGEN = frozenset({"acMode", "smartMode"})

# veld: (eenheid, omrekening, marge). Omrekening van de ruwe ZenSDK-waarde
# naar wat de Zendure-integratie toont (entity.py, createEntity).


def _getekend(waarde: float, deler: float) -> float:
    """16-bits waarde met teken, zoals de Zendure-sjablonen voor batcur/BatVolt."""
    w = int(waarde)
    if w >= 32768:
        w = (w ^ 0x8000) - 0x8000
    return w / deler


def _kelvin(waarde: float) -> float:
    return round((float(waarde) - 2731) / 10, 1)


def _deel(deler: float) -> Callable[[float], float]:
    return lambda w: float(w) / deler


def _gelijk(w: float) -> float:
    return float(w)


def _vermogensmarge(a: float, b: float) -> float:
    """Vermogens schommelen en worden niet op hetzelfde moment gelezen."""
    return max(25.0, 0.10 * max(abs(a), abs(b)))


APPARAAT_VELDEN: dict[str, tuple[str, Callable[[float], float], Any]] = {
    "electricLevel": ("%", _gelijk, 1.0),
    "outputHomePower": ("W", _gelijk, _vermogensmarge),
    "gridInputPower": ("W", _gelijk, _vermogensmarge),
    "outputPackPower": ("W", _gelijk, _vermogensmarge),
    "packInputPower": ("W", _gelijk, _vermogensmarge),
    "solarInputPower": ("W", _gelijk, _vermogensmarge),
    "inputLimit": ("W", _gelijk, _vermogensmarge),
    "outputLimit": ("W", _gelijk, _vermogensmarge),
    "minSoc": ("%", _deel(10), 0.5),
    "socSet": ("%", _deel(10), 0.5),
    "hyperTmp": ("°C", _kelvin, 1.0),
    "BatVolt": ("V", lambda w: _getekend(w, 100), 0.3),
    "smartMode": ("", _gelijk, 0.0),
    "acMode": ("", _gelijk, 0.0),
    "packNum": ("", _gelijk, 0.0),
}

MODULE_VELDEN: dict[str, tuple[str, Callable[[float], float], Any]] = {
    "socLevel": ("%", _gelijk, 1.0),
    "power": ("W", _gelijk, _vermogensmarge),
    "maxTemp": ("°C", _kelvin, 1.0),
    "totalVol": ("V", _deel(100), 0.3),
    "maxVol": ("V", _deel(100), 0.02),
    "minVol": ("V", _deel(100), 0.02),
    "batcur": ("A", lambda w: _getekend(w, 10), 1.5),
    "state": ("", _gelijk, 0.0),
}

# v5.56: snel wisselende vermogensvelden. Die werden elke ronde vergeleken,
# en omdat de twee bronnen niet op hetzelfde moment lezen meldde het
# meelezen "wijkt af" terwijl het alleen timing was. Ze tellen nu alleen mee
# als de waarde aan BEIDE kanten minstens STABIEL_S seconden stabiel is;
# anders "niet vergelijkbaar". Langzame velden (SoC, spanning, temperatuur,
# instellingen zoals inputLimit/outputLimit/minSoc) worden gewoon vergeleken.
# batcur (de stroom per module) volgt het vermogen en hoort er dus bij.
SNELLE_APPARAAT_VELDEN = frozenset({
    "outputHomePower", "gridInputPower", "outputPackPower", "packInputPower",
    "solarInputPower",
})
SNELLE_MODULE_VELDEN = frozenset({"power", "batcur"})
STABIEL_S = 5.0
# Stabiel = binnen deze band rond de waarde waarmee het stabiele stuk begon.
# Krapper dan de vergelijkingsmarge (25 W of 10%), zodat twee stabiele
# waarden die toch verschillen ook echt verschillen.
STABIEL_BAND_W = 15.0
STABIEL_BAND_A = 0.5
STABIEL_BAND_FRACTIE = 0.05


def snel_veld(sleutel: str) -> bool:
    """Is dit een snel wisselend vermogensveld? (`sn.veld` = module)."""
    if "." in sleutel:
        return sleutel.rsplit(".", 1)[-1] in SNELLE_MODULE_VELDEN
    return sleutel in SNELLE_APPARAAT_VELDEN


def stabiel_sinds(volg: dict, sleutel: str, waarde: float, t: float) -> float:
    """Hoe lang is deze waarde al stabiel, in seconden? (v5.56)

    `volg` bewaart per sleutel het anker (waarde en moment). Wijkt de nieuwe
    waarde meer dan de band af van het anker, dan begint er een nieuw stabiel
    stuk. Wordt per bron apart bijgehouden, elke ronde.
    """
    band_basis = STABIEL_BAND_A if sleutel.endswith("batcur") else STABIEL_BAND_W
    anker = volg.get(sleutel)
    if anker is not None:
        band = max(band_basis, STABIEL_BAND_FRACTIE * max(abs(anker[0]), abs(waarde)))
        if abs(waarde - anker[0]) <= band and t >= anker[1]:
            return t - anker[1]
    volg[sleutel] = (waarde, t)
    return 0.0


# De Zendure-integratie toont acMode als select met tekst.
AC_MODE_TEKST = {"input": 1.0, "output": 2.0}


def snakecase(waarde: str) -> str:
    """Zoals de Zendure-integratie unique_ids maakt (entity.py, snakecase)."""
    waarde = unicodedata.normalize("NFKD", waarde).encode("ascii", "ignore").decode("ascii")
    waarde = waarde.replace("+", "_plus")
    waarde = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", waarde)
    waarde = re.sub(r"[^a-z0-9]", "_", waarde.lower())
    return re.sub(r"_+", "_", waarde).strip("_")


def hostnaam(model: str | None, serienummer: str | None) -> str | None:
    """`zendure-<model zonder spaties>-<sn>.local`, als de Zendure-integratie."""
    if not model or not serienummer:
        return None
    return f"zendure-{model.replace(' ', '')}-{serienummer}.local"


# --- omrekenen ---------------------------------------------------------------


def _getal(waarde: Any) -> float | None:
    if waarde is None or isinstance(waarde, bool):
        return None
    try:
        return float(waarde)
    except (TypeError, ValueError):
        return None


def normaliseer(rapport: dict) -> dict:
    """Het ruwe ZenSDK-rapport in de eenheden van de Zendure-integratie.

    Uit: {"sn", "apparaat": {veld: waarde}, "modules": {sn: {veld: waarde}}}.
    Onbekende of ontbrekende velden worden weggelaten, niet als 0 gelezen.
    """
    eigenschappen = rapport.get("properties") or {}
    apparaat: dict[str, float] = {}
    for veld, (_eenheid, omreken, _marge) in APPARAAT_VELDEN.items():
        ruw = _getal(eigenschappen.get(veld))
        if ruw is not None:
            apparaat[veld] = round(omreken(ruw), 3)
    modules: dict[str, dict[str, float]] = {}
    for pak in rapport.get("packData") or []:
        sn = pak.get("sn") if isinstance(pak, dict) else None
        if not sn:
            continue
        waarden: dict[str, float] = {}
        for veld, (_eenheid, omreken, _marge) in MODULE_VELDEN.items():
            ruw = _getal(pak.get(veld))
            if ruw is not None:
                waarden[veld] = round(omreken(ruw), 3)
        modules[str(sn)] = waarden
    return {"sn": rapport.get("sn"), "apparaat": apparaat, "modules": modules}


def ha_waarde(veld: str, toestand: str | None) -> float | None:
    """De toestand van een Zendure-entiteit als getal (acMode als tekst)."""
    if toestand is None or toestand in ("unknown", "unavailable", ""):
        return None
    if veld == "acMode":
        return AC_MODE_TEKST.get(str(toestand).lower())
    return _getal(toestand)


def marge_voor(marge: Any, lokaal: float, ha: float) -> float:
    return float(marge(lokaal, ha)) if callable(marge) else float(marge)


def vergelijk(
    lokaal: dict,
    zoek_toestand: Callable[[str | None, str], str | None],
    stabiliteit: dict | None = None,
    nu: float | None = None,
) -> list[dict]:
    """Per veld: lokaal tegen de Zendure-integratie.

    `zoek_toestand(sn_of_None, veld)` geeft de toestand van de
    Zendure-entiteit (None = apparaat, anders het serienummer van de module),
    of None als die entiteit er niet is.

    v5.56: met `stabiliteit` (per bron een volg-dict, zie `stabiel_sinds`) en
    `nu` worden snelle vermogensvelden alleen vergeleken als ze aan beide
    kanten minstens STABIEL_S seconden stabiel zijn; anders krijgt de regel
    `vergelijkbaar: False` en telt hij niet als gelijk of ongelijk.
    """
    uit: list[dict] = []

    def _een(sn: str | None, veld: str, waarde: float, marge: Any) -> None:
        ha = ha_waarde(veld, zoek_toestand(sn, veld))
        if ha is None:
            return
        sleutel = veld if sn is None else f"{sn}.{veld}"
        verschil = abs(waarde - ha)
        regel = {
            "sleutel": sleutel,
            "lokaal": waarde,
            "zendure": ha,
            "verschil": round(verschil, 3),
            "gelijk": verschil <= marge_voor(marge, waarde, ha) + 1e-9,
        }
        if stabiliteit is not None and nu is not None and snel_veld(sleutel):
            # Beide bronnen elke ronde bijwerken, ook als de ene al niet
            # stabiel is - anders loopt het anker van de andere achter.
            s_lokaal = stabiel_sinds(stabiliteit.setdefault("lokaal", {}), sleutel, waarde, nu)
            s_zendure = stabiel_sinds(stabiliteit.setdefault("zendure", {}), sleutel, ha, nu)
            if min(s_lokaal, s_zendure) < STABIEL_S:
                regel["vergelijkbaar"] = False
                regel["gelijk"] = None
        uit.append(regel)

    for veld, waarde in (lokaal.get("apparaat") or {}).items():
        _een(None, veld, waarde, APPARAAT_VELDEN[veld][2])
    for sn, waarden in (lokaal.get("modules") or {}).items():
        for veld, waarde in waarden.items():
            _een(sn, veld, waarde, MODULE_VELDEN[veld][2])
    return uit


# --- afgeleid: wat de Zendure-integratie niet laat zien -------------------
#
# Overgenomen uit Gielz1986/Zendure-HA-zenSDK (een volledig lokale
# YAML-oplossing op dezelfde API), op verzoek van 8 oktober: "Neem het
# beste uit deze integratie ook mee". Alleen de dingen die iets zeggen over
# de gezondheid van de accu of over wat het sturen kost; hun eigen
# regelmodi en schrijfopdrachten horen bij stap 2, niet hier.

# Celbalans: verschil tussen de hoogste en laagste celspanning in een module.
CELBALANS_GRENZEN_MV = ((20, "uitstekend"), (50, "goed"), (80, "lichte onbalans"))
SOC_LIMIET = {0: "normaal", 16: "normaal", 1: "laadgrens bereikt", 17: "laadgrens bereikt",
              2: "ontlaadgrens bereikt", 18: "ontlaadgrens bereikt"}
RELAIS_STAND = {1: "laden", 2: "ontladen"}
# v5.55: de cumulatieve relaisteller van de accu zelf (ZenSDK-veld; de
# Zendure-integratie noemt de entiteit "Switch Count").
APPARAAT_SCHAKELTELLER = "switchCount"
# Zoveel dagen per-dag-tellingen bewaren.
RELAIS_DAGEN = 14
# smartMode bepaalt waar een schrijfopdracht wordt bewaard. 1 = in het
# werkgeheugen (geen slijtage), 0 = in het flashgeheugen (slijt bij elke
# opdracht). Belangrijk voor stap 2: elke regelopdracht hoort smartMode 1
# mee te sturen.
OPSLAGMODUS = {1: "werkgeheugen (RAM)", 0: "flash"}
# Omzetrendement alleen meten bij een duidelijk vermogen en zonder zon,
# anders zegt de verhouding niets.
RENDEMENT_MIN_W = 300
RENDEMENT_STEEKPROEF = 500


def celbalans(max_cv: float | None, min_cv: float | None) -> dict | None:
    if max_cv is None or min_cv is None:
        return None
    verschil_mv = round((max_cv - min_cv) * 10)
    for grens, naam in CELBALANS_GRENZEN_MV:
        if verschil_mv <= grens:
            return {"verschil_mv": verschil_mv, "oordeel": naam}
    return {"verschil_mv": verschil_mv, "oordeel": "onbalans"}


def afgeleid(rapport: dict) -> dict:
    """Gezondheid en toestand uit het ruwe rapport (geen vergelijking)."""
    p = rapport.get("properties") or {}

    def _int(w):
        g = _getal(w)
        return int(g) if g is not None else None

    dc_laden = dc_ontladen = 0.0
    modules = {}
    for pak in rapport.get("packData") or []:
        if not isinstance(pak, dict) or not pak.get("sn"):
            continue
        toestand = _int(pak.get("state"))
        vermogen = _getal(pak.get("power")) or 0.0
        if toestand == 1:
            dc_laden += vermogen
        elif toestand == 2:
            dc_ontladen += vermogen
        modules[str(pak["sn"])] = {
            "celbalans": celbalans(_getal(pak.get("maxVol")), _getal(pak.get("minVol"))),
            "toestand": {0: "rust", 1: "laden", 2: "ontladen"}.get(toestand, toestand),
            "verwarming": bool(_int(pak.get("heatState"))),
        }
    uit = {
        "relais_stand": RELAIS_STAND.get(_int(p.get("acMode")), p.get("acMode")),
        "opslagmodus": OPSLAGMODUS.get(_int(p.get("smartMode")), p.get("smartMode")),
        "kalibreert": _int(p.get("socStatus")) == 1,
        "foutmelding": 1 in (_int(p.get("is_error")), _int(p.get("isError"))),
        "storingsniveau": _int(p.get("faultLevel")),
        "soc_limiet": SOC_LIMIET.get(_int(p.get("socLimit")), p.get("socLimit")),
        "dc_laden_w": dc_laden,
        "dc_ontladen_w": dc_ontladen,
        "wifi_dbm": _int(p.get("rssi")),
        "modules": modules,
    }
    # v5.55: de eigen relaisteller van de accu (cumulatief, telt nooit
    # terug), als het rapport hem meestuurt. De Zendure-integratie maakt er
    # `sensor.<accu>_switch_count` van; komt hij niet in het rapport, dan
    # leest de meelezer die entiteit (alleen lezen).
    teller = _int(p.get(APPARAAT_SCHAKELTELLER))
    if teller is not None:
        uit["apparaat_schakelingen"] = teller
    # Omzetrendement van dit moment: wisselstroom in -> gelijkstroom in de
    # modules (laden), en gelijkstroom uit de modules -> wisselstroom naar
    # huis (ontladen).
    zon = _getal(p.get("solarInputPower")) or 0.0
    net_in = _getal(p.get("gridInputPower")) or 0.0
    naar_huis = _getal(p.get("outputHomePower")) or 0.0
    if zon == 0 and net_in >= RENDEMENT_MIN_W and dc_laden > 0:
        uit["rendement_laden"] = round(dc_laden / net_in, 3)
    if zon == 0 and naar_huis >= RENDEMENT_MIN_W and dc_ontladen > 0:
        uit["rendement_ontladen"] = round(naar_huis / dc_ontladen, 3)
    return uit


def _lokale_dag(nu: float) -> str:
    """De kalenderdag in de tijdzone van Home Assistant.

    v5.55: `datetime.fromtimestamp(nu)` volgt de tijdzone van het PROCES.
    Draait Home Assistant in een container op UTC, dan begon "vandaag" om
    02:00 ('s zomers); dezelfde fout als v1.48.0 in het uurprofiel.
    """
    from datetime import datetime, timezone

    moment = datetime.fromtimestamp(nu, tz=timezone.utc)
    try:
        from homeassistant.util import dt as dt_util

        moment = dt_util.as_local(moment)
    except Exception:  # noqa: BLE001 - buiten Home Assistant: procestijd
        moment = moment.astimezone()
    return moment.date().isoformat()


def verwerk_afgeleid(tellingen: dict, afg: dict, nu: float) -> bool:
    """Relaisschakelingen per dag en het omzetrendement over de tijd.

    v5.55: geeft True terug als de relaistellingen veranderden (een wissel,
    een nieuwe dag of een nieuwe beginstand van de apparaatteller); dan
    bewaart de meelezer ze meteen, zie `_ronde`.
    """
    dag = _lokale_dag(nu)
    gewijzigd = False
    relais = tellingen.setdefault("relais", {"dag": dag, "vandaag": 0, "totaal": 0, "stand": None, "per_dag": {}})
    if relais.get("dag") is None:
        relais["dag"] = dag
        gewijzigd = True
    teller = afg.get("apparaat_schakelingen")
    if relais.get("dag") != dag:
        relais.setdefault("per_dag", {})[relais["dag"]] = relais.get("vandaag", 0)
        for oud in sorted(relais["per_dag"])[:-RELAIS_DAGEN]:
            relais["per_dag"].pop(oud, None)
        # v5.55: ook de telling van de accu zelf per dag bewaren, en de
        # nieuwe dag laten beginnen bij de laatst geziene stand (de wissels
        # tussen de laatste lezing van gisteren en nu tellen dan voor
        # vandaag, niet voor niemand).
        if relais.get("apparaat_begin") is not None and relais.get("apparaat_laatst") is not None:
            per_dag_app = relais.setdefault("per_dag_apparaat", {})
            per_dag_app[relais["dag"]] = max(0, int(relais["apparaat_laatst"]) - int(relais["apparaat_begin"]))
            for oud in sorted(per_dag_app)[:-RELAIS_DAGEN]:
                per_dag_app.pop(oud, None)
            relais["apparaat_begin"] = relais["apparaat_laatst"]
        relais["dag"], relais["vandaag"] = dag, 0
        gewijzigd = True
    stand = afg.get("relais_stand")
    if stand in ("laden", "ontladen"):
        if relais.get("stand") in ("laden", "ontladen") and relais["stand"] != stand:
            relais["vandaag"] += 1
            relais["totaal"] += 1
            gewijzigd = True
        if relais.get("stand") != stand:
            gewijzigd = True
        relais["stand"] = stand
    if isinstance(teller, (int, float)) and not isinstance(teller, bool):
        teller = int(teller)
        begin = relais.get("apparaat_begin")
        # Eerste lezing, of de teller ging terug (accu teruggezet): hier
        # opnieuw beginnen in plaats van een negatief getal te tonen.
        if begin is None or teller < int(begin):
            relais["apparaat_begin"] = teller
            relais["apparaat_begin_tijd"] = nu
            gewijzigd = True
        if relais.get("apparaat_laatst") != teller:
            relais["apparaat_laatst"] = teller
            gewijzigd = True
    rend = tellingen.setdefault("rendement", {"laden": [], "ontladen": []})
    for soort in ("laden", "ontladen"):
        w = afg.get(f"rendement_{soort}")
        if w is not None and 0.5 <= w <= 1.05:
            rend[soort].append(w)
            del rend[soort][:-RENDEMENT_STEEKPROEF]
    return gewijzigd


def relais_samenvatting(tellingen: dict) -> dict:
    """De relaisschakelingen voor de kaart: eigen telling en die van de accu.

    v5.55: `apparaat_vandaag` is de teller van de accu nu min de stand aan
    het begin van de dag (of bij de eerste lezing, zie `apparaat_sinds`).
    Zo zijn de eigen telling en die van de accu naast elkaar te leggen.
    """
    relais = tellingen.get("relais") or {}
    uit = {
        "vandaag": relais.get("vandaag", 0),
        "totaal": relais.get("totaal", 0),
        "per_dag": relais.get("per_dag", {}),
    }
    begin, laatst = relais.get("apparaat_begin"), relais.get("apparaat_laatst")
    if begin is not None and laatst is not None:
        uit["apparaat_vandaag"] = max(0, int(laatst) - int(begin))
        uit["apparaat_totaal"] = int(laatst)
        uit["apparaat_sinds"] = _tijd(relais.get("apparaat_begin_tijd"))
    if relais.get("per_dag_apparaat"):
        uit["per_dag_apparaat"] = relais["per_dag_apparaat"]
    return uit


# v5.268.0: uitval van de omvormer. Gevonden op 27 november na de vraag
# "af en toe houdt de accu de meter niet op nul": sinds 26-11 15:01 meldt de
# SolarFlow af en toe een fout (is_error), stopt met leveren en komt na
# ongeveer anderhalve minuut terug. In die tijd komt het verbruik van het
# net. Home Assistant liet dat nergens zien. Hier wordt elke uitval geteld,
# met het vermogen van vlak ervoor; de coordinator meldt het vanaf
# UITVAL_MELD_VANAF keer op een dag. Alleen meten en melden, stuurt niets.
UITVAL_BEWAAR = 60
UITVAL_DAGEN = 14
UITVAL_MELD_VANAF = 3
# Na zo lang zonder lezing geldt een lopende uitval als afgesloten op de
# laatste lezing (herstart, accu onbereikbaar); anders zou een herstart
# midden in een storing een uitval van uren opleveren.
UITVAL_MAX_GAT_S = 120.0
# v5.269.0: het volledige ruwe rapport rond een uitval (vlak ervoor, bij het
# begin, de laatste lezing tijdens en de eerste erna). De lokale API kent geen
# foutcode of logboek; dit is het meeste wat de accu zelf vertelt. Alleen in
# de diagnose (te groot voor een attribuut), de laatste UITVAL_MOMENTOPNAMEN.
UITVAL_MOMENTOPNAMEN = 10
# Velden die elke lezing anders zijn en niets over de storing zeggen.
_RUIS_VELDEN = frozenset({"ts", "timestamp", "messageId"})
# Hooguit zoveel verschillende waarden per veld tijdens een storing.
UITVAL_TIJDENS_MAX = 8


def _lokale_klok(ts) -> str | None:
    """UU:MM in de tijdzone van Home Assistant (zie `_lokale_dag`)."""
    if not isinstance(ts, (int, float)):
        return None
    from datetime import datetime, timezone

    moment = datetime.fromtimestamp(ts, tz=timezone.utc)
    try:
        from homeassistant.util import dt as dt_util

        moment = dt_util.as_local(moment)
    except Exception:  # noqa: BLE001 - buiten Home Assistant: procestijd
        moment = moment.astimezone()
    return moment.strftime("%H:%M")


def lege_uitval() -> dict:
    return {"lopend": None, "gebeurtenissen": [], "per_dag": {}, "voor_w": None, "gezien": None, "gemeld_dag": None,
            "momentopnamen": []}


def _plat(rapport: dict | None) -> dict:
    """Ruw rapport -> {veld: waarde}; modules als `module.<sn>.<veld>`."""
    if not isinstance(rapport, dict):
        return {}
    uit = {k: v for k, v in (rapport.get("properties") or {}).items() if k not in _RUIS_VELDEN}
    for pak in rapport.get("packData") or []:
        if isinstance(pak, dict) and pak.get("sn"):
            for k, v in pak.items():
                if k != "sn":
                    uit[f"module.{pak['sn']}.{k}"] = v
    return uit


def rapport_verschil(voor: dict | None, na: dict | None) -> dict:
    """Welke velden van het ruwe rapport veranderden: {veld: [voor, na]}."""
    a, b = _plat(voor), _plat(na)
    return {k: [a.get(k), b.get(k)] for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)}


def _sluit_uitval(u: dict, eind: float) -> None:
    lopend = u.get("lopend")
    if not isinstance(lopend, dict):
        u["lopend"] = None
        return
    lopend["eind"] = eind
    lopend["duur_s"] = round(max(0.0, eind - float(lopend.get("begin") or eind)), 0)
    rapporten = lopend.pop("rapporten", None)
    tijdens = lopend.pop("tijdens_waarden", None)
    if isinstance(rapporten, dict) and rapporten.get("begin") is not None:
        opname = {"begin": lopend.get("begin"), "duur_s": lopend["duur_s"], "rapporten": rapporten,
                  "verschil_bij_begin": rapport_verschil(rapporten.get("voor"), rapporten.get("begin")),
                  "verschil_na": rapport_verschil(rapporten.get("begin"), rapporten.get("na")),
                  "tijdens_waarden": tijdens or {}}
        lopend["velden_veranderd"] = sorted(opname["verschil_bij_begin"])[:40]
        u.setdefault("momentopnamen", []).append(opname)
        del u["momentopnamen"][:-UITVAL_MOMENTOPNAMEN]
    u.setdefault("gebeurtenissen", []).append(lopend)
    del u["gebeurtenissen"][:-UITVAL_BEWAAR]
    u["lopend"] = None


def verwerk_uitval(tellingen: dict, afg: dict, apparaat: dict, nu: float,
                   rapport: dict | None = None, vorig_rapport: dict | None = None) -> bool:
    """Telt elke keer dat de omvormer een fout meldt. True = iets veranderd (bewaren).

    v5.269.0: met `rapport` (ruw, deze lezing) en `vorig_rapport` (ruw, de
    lezing ervoor) wordt rond elke uitval een momentopname bewaard.
    """
    u = tellingen.get("uitval")
    if not isinstance(u, dict):
        u = tellingen["uitval"] = lege_uitval()
    gewijzigd = False
    gezien = u.get("gezien")
    lopend = u.get("lopend")
    if isinstance(lopend, dict) and isinstance(gezien, (int, float)) and nu - gezien > UITVAL_MAX_GAT_S:
        _sluit_uitval(u, float(gezien))
        lopend = None
        gewijzigd = True
    u["gezien"] = nu
    fout = bool(afg.get("foutmelding"))
    niveau = afg.get("storingsniveau")
    if fout and not isinstance(lopend, dict):
        dag = _lokale_dag(nu)
        per_dag = u.setdefault("per_dag", {})
        per_dag[dag] = int(per_dag.get(dag) or 0) + 1
        for oud in sorted(per_dag)[:-UITVAL_DAGEN]:
            per_dag.pop(oud, None)
        u["lopend"] = {
            "begin": nu,
            "vermogen_voor_w": u.get("voor_w"),
            "soc": apparaat.get("electricLevel"),
            "storingsniveau": niveau,
        }
        if rapport is not None:
            u["lopend"]["rapporten"] = {"voor": vorig_rapport, "begin": rapport, "laatste_tijdens": rapport, "na": None}
            u["lopend"]["tijdens_waarden"] = {}
        gewijzigd = True
    elif fout:
        if isinstance(niveau, int) and niveau > int(lopend.get("storingsniveau") or 0):
            lopend["storingsniveau"] = niveau
        rapporten = lopend.get("rapporten")
        if rapport is not None and isinstance(rapporten, dict):
            # Wat er tijdens de storing nog verandert, per veld de waarden.
            tijdens = lopend.setdefault("tijdens_waarden", {})
            for veld, (_oud, nieuw) in rapport_verschil(rapporten.get("laatste_tijdens"), rapport).items():
                rij = tijdens.setdefault(veld, [])
                if nieuw not in rij and len(rij) < UITVAL_TIJDENS_MAX:
                    rij.append(nieuw)
            rapporten["laatste_tijdens"] = rapport
    elif isinstance(lopend, dict):
        if rapport is not None and isinstance(lopend.get("rapporten"), dict):
            lopend["rapporten"]["na"] = rapport
        _sluit_uitval(u, nu)
        gewijzigd = True
    if not fout:
        # Wat de accu vlak voor een storing deed: + = leveren aan huis, - = laden.
        uit_w, in_w = apparaat.get("outputHomePower"), apparaat.get("gridInputPower")
        if uit_w is not None or in_w is not None:
            u["voor_w"] = float(uit_w or 0.0) - float(in_w or 0.0)
    return gewijzigd


def uitval_samenvatting(tellingen: dict, nu: float) -> dict:
    """De uitval van de omvormer voor de sensor en de diagnose."""
    u = tellingen.get("uitval") if isinstance(tellingen.get("uitval"), dict) else lege_uitval()
    per_dag = dict(u.get("per_dag") or {})
    dag = _lokale_dag(nu)
    # v5.278.0 (dagcontrole 08-12): de zeven KALENDERdagen t/m vandaag. Het
    # waren de laatste zeven dagen MET uitval: 08-12 stond er nog "20 in 7
    # dagen" voor 27 en 28-11.
    try:
        from datetime import date as _date
        grens = (_date.fromisoformat(dag) - timedelta(days=6)).isoformat()
        week = [d for d in per_dag if grens <= d <= dag]
    except (TypeError, ValueError):
        week = sorted(per_dag)[-7:]
    lopend = u.get("lopend") if isinstance(u.get("lopend"), dict) else None

    def _regel(g: dict) -> dict:
        return {
            "begin": _tijd(g.get("begin")),
            "duur_s": g.get("duur_s"),
            "vermogen_voor_w": g.get("vermogen_voor_w"),
            "soc": g.get("soc"),
            "storingsniveau": g.get("storingsniveau"),
            "velden_veranderd": g.get("velden_veranderd"),
        }

    return {
        "vandaag": int(per_dag.get(dag) or 0),
        "laatste_7_dagen": sum(int(per_dag[d] or 0) for d in week),
        "per_dag": per_dag,
        "nu_in_storing": lopend is not None,
        "lopend_sinds": _tijd(lopend.get("begin")) if lopend else None,
        "laatste": [_regel(g) for g in (u.get("gebeurtenissen") or [])[-10:]],
        "meldt_vanaf_per_dag": UITVAL_MELD_VANAF,
        "uitleg": "De omvormer meldt een fout en levert of laadt even niet; alleen tellen en melden.",
    }


def uitval_momentopnamen(tellingen: dict) -> list[dict]:
    """De ruwe rapporten rond de laatste uitvallen (alleen voor de diagnose)."""
    u = tellingen.get("uitval")
    if not isinstance(u, dict):
        return []
    return [{**o, "begin": _tijd(o.get("begin"))} for o in (u.get("momentopnamen") or [])]


def uitval_te_melden(tellingen: dict, nu: float) -> dict | None:
    """Eens per dag, zodra de omvormer UITVAL_MELD_VANAF keer is uitgevallen."""
    u = tellingen.get("uitval")
    if not isinstance(u, dict):
        return None
    dag = _lokale_dag(nu)
    aantal = int((u.get("per_dag") or {}).get(dag) or 0)
    if aantal < UITVAL_MELD_VANAF or u.get("gemeld_dag") == dag:
        return None
    u["gemeld_dag"] = dag
    klaar = [g for g in (u.get("gebeurtenissen") or []) if g.get("duur_s") is not None]
    laatste = klaar[-1] if klaar else (u.get("lopend") or {})
    return {
        "aantal": aantal,
        "laatste_om": _lokale_klok(laatste.get("begin")),
        "laatste_duur_s": laatste.get("duur_s"),
    }


def rendement_samenvatting(tellingen: dict) -> dict:
    rend = tellingen.get("rendement") or {}
    uit = {}
    for soort in ("laden", "ontladen"):
        reeks = rend.get(soort) or []
        uit[soort] = {"mediaan": round(statistics.median(reeks), 3), "n": len(reeks)} if reeks else None
    if uit.get("laden") and uit.get("ontladen"):
        uit["retour"] = round(uit["laden"]["mediaan"] * uit["ontladen"]["mediaan"], 3)
    return uit


# --- reactiesnelheid: wie ziet een wijziging het eerst? ---------------------
#
# Gevraagd op 8 oktober: "Ik wil eigenlijk ook zien welke er sneller
# reageert". Per veld: zodra een bron een duidelijke sprong ziet, opent er
# een wijziging; zodra de andere bron dezelfde waarde laat zien, sluit hij
# met de voorsprong in seconden. De Zendure-integratie wordt gevolgd via
# toestandswijzigingen (tijdstempel van Home Assistant), het eigen lezen per
# ronde - de resolutie daarvan is het leesinterval.

REACTIE_VELDEN = ("gridInputPower", "outputPackPower", "packInputPower", "outputHomePower",
                  "inputLimit", "outputLimit", "acMode")
# Limieten en de laad-/ontlaadstand zijn OPDRACHTEN: de Zendure-integratie
# zet haar entiteit op de nieuwe waarde zodra het EMS de opdracht geeft, nog
# voor de accu iets doet. Die tellen niet mee in de race (de Zendure-kant
# wint dan altijd); voor die velden wordt gemeten hoe lang het duurt tot de
# accu de opdracht zelf laat zien (v5.51.1).
OPDRACHT_VELDEN = ("inputLimit", "outputLimit", "acMode")
REACTIE_MIN_SPRONG_W = 150.0
REACTIE_MAX_WACHT_S = 60.0
REACTIE_LAATSTE = 20
REACTIE_STEEKPROEF = 300
BRONNEN = ("lokaal", "zendure")


def _sprong(veld: str, oud: float | None, nieuw: float) -> bool:
    if oud is None:
        return False
    if veld == "acMode":
        return oud != nieuw
    return abs(nieuw - oud) >= max(REACTIE_MIN_SPRONG_W, 0.15 * max(abs(oud), abs(nieuw)))


def _zelfde(veld: str, a: float | None, b: float) -> bool:
    if a is None:
        return False
    if veld == "acMode":
        return a == b
    return abs(a - b) <= max(50.0, 0.10 * max(abs(a), abs(b)))


def lege_reactie() -> dict:
    return {"laatst": {}, "open": {}, "eerst": {"lokaal": 0, "zendure": 0}, "niet_gevolgd": 0,
            "voorsprong": {"lokaal": [], "zendure": []}, "recent": [], "bevestiging": []}


def reactie_waarneming(r: dict, bron: str, veld: str, waarde: float | None, t: float) -> None:
    """Eén waarneming van een bron. Opent of sluit een wijziging."""
    if waarde is None or veld not in REACTIE_VELDEN or bron not in BRONNEN:
        return
    ander = "zendure" if bron == "lokaal" else "lokaal"
    laatst = r.setdefault("laatst", {}).setdefault(veld, {})
    open_ = r.setdefault("open", {})
    # verlopen wijzigingen opruimen
    for v in [v for v, w in open_.items() if t - w["t"] > REACTIE_MAX_WACHT_S]:
        open_.pop(v)
        r["niet_gevolgd"] = r.get("niet_gevolgd", 0) + 1
    w = open_.get(veld)
    if w is not None and w["bron"] == ander and _zelfde(veld, w["waarde"], waarde):
        voorsprong = round(max(0.0, t - w["t"]), 1)
        open_.pop(veld)
        if veld in OPDRACHT_VELDEN:
            if ander == "zendure":
                reeks = r.setdefault("bevestiging", [])
                reeks.append(voorsprong)
                del reeks[:-REACTIE_STEEKPROEF]
                r["recent"].append({"veld": veld, "soort": "opdracht", "accu_bevestigt_na_s": voorsprong,
                                    "waarde": waarde, "t": round(t)})
                del r["recent"][:-REACTIE_LAATSTE]
            laatst[bron] = waarde
            return
        r["eerst"][ander] = r["eerst"].get(ander, 0) + 1
        reeks = r["voorsprong"].setdefault(ander, [])
        reeks.append(voorsprong)
        del reeks[:-REACTIE_STEEKPROEF]
        r["recent"].append({"veld": veld, "eerst": ander, "voorsprong_s": voorsprong,
                            "waarde": waarde, "t": round(t)})
        del r["recent"][:-REACTIE_LAATSTE]
    elif _sprong(veld, laatst.get(bron), waarde) and not _zelfde(veld, laatst.get(ander), waarde):
        open_[veld] = {"bron": bron, "waarde": waarde, "t": t}
    laatst[bron] = waarde


def zonder_lopende_wijzigingen(vergelijking: list[dict], r: dict, nu: float) -> list[dict]:
    """Niet vergelijken wat net verspringt (v5.50).

    Loopt er een wijziging die de andere bron nog niet heeft gezien, dan
    meet een vergelijking alleen het tijdsverschil - dat meet de
    reactiesnelheid al. Bij een lopende vermogenssprong geldt dat ook voor
    het vermogen en de stroom per module.
    """
    lopend = {v for v, w in (r.get("open") or {}).items() if nu - w["t"] <= REACTIE_MAX_WACHT_S}
    if not lopend:
        return vergelijking
    vermogen = bool(lopend - {"acMode"})
    uit = []
    for regel in vergelijking:
        veld = regel["sleutel"].rsplit(".", 1)[-1]
        if "." not in regel["sleutel"] and veld in lopend:
            continue
        if "." in regel["sleutel"] and vermogen and veld in ("power", "batcur"):
            continue
        uit.append(regel)
    return uit


def reactie_samenvatting(r: dict, interval_s: float) -> dict:
    eerst = r.get("eerst") or {}
    totaal = sum(eerst.values())
    uit = {"wijzigingen": totaal, "niet_gevolgd": r.get("niet_gevolgd", 0),
           "resolutie_lokaal_s": interval_s}
    for bron in BRONNEN:
        reeks = (r.get("voorsprong") or {}).get(bron) or []
        uit[bron] = {
            "eerst": eerst.get(bron, 0),
            "aandeel_procent": round(100 * eerst.get(bron, 0) / totaal, 1) if totaal else None,
            "mediaan_voorsprong_s": round(statistics.median(reeks), 1) if reeks else None,
        }
    if totaal:
        winnaar = max(BRONNEN, key=lambda b: eerst.get(b, 0))
        uit["sneller"] = winnaar if eerst.get(winnaar, 0) * 2 > totaal else "gelijk op"
    else:
        uit["sneller"] = None
    bev = r.get("bevestiging") or []
    uit["opdracht_bevestigd"] = {
        "n": len(bev),
        "mediaan_s": round(statistics.median(bev), 1) if bev else None,
    }
    uit["recent"] = list(r.get("recent") or [])[-5:]
    return uit


# --- welke bron is de beste? -------------------------------------------------
#
# Gevraagd op 8 oktober: "Afwijken van elkaar kan natuurlijk, maar van belang
# is natuurlijk welke is de best". Twee bronnen die het oneens zijn zeggen
# niet wie gelijk heeft. Daarvoor is een onafhankelijke meting nodig, en die
# is er: de HomeWizard-stekker waar de accu op hangt (de accuvermogensensor
# van het EMS). Die meet het wisselstroomvermogen aan de stekker, elke paar
# seconden, los van Zendure.
#
# Beide bronnen worden daartegen gelegd op het netto wisselstroomvermogen
# (naar huis min van het net; ontladen positief):
#
# - nauwkeurigheid: elke leesronde, alleen als de stekker de laatste 5 s
#   stabiel was (binnen 50 W): hoeveel wijkt de waarde af die je OP DAT
#   MOMENT van elke bron zou krijgen. Bij de Zendure-integratie telt dus ook
#   mee hoe oud haar waarde is - precies wat het EMS ziet als het die leest;
# - vertraging: na een sprong van de stekker (>= 300 W), hoeveel seconden
#   tot elke bron de nieuwe waarde laat zien (binnen 50 W of 15%). Het eigen
#   lezen heeft een resolutie van het leesinterval.

# v5.53: de stekker zelf uitlezen. Via Home Assistant komt zijn waarde maar
# elke 5 s binnen (de HomeWizard-integratie peilt zo vaak); daarmee was hij
# trager dan de bronnen die hij moest beoordelen, en scoorde de bron die het
# minst vers was het best. Is de stekker een HomeWizard, dan leest deze
# module hem elke seconde zelf via zijn lokale API (GET /api/v1/data).
REFERENTIE_INTERVAL = timedelta(seconds=1)
HOMEWIZARD_DOMEIN = "homewizard"
REFERENTIE_SPRONG_W = 300.0
REFERENTIE_STABIEL_W = 50.0
REFERENTIE_STABIEL_S = 5.0
REFERENTIE_MAX_WACHT_S = 60.0
REFERENTIE_GESCHIEDENIS_S = 90.0
REFERENTIE_MIN_STEEKPROEF = 30
REFERENTIE_MIN_SPRONGEN = 3
REFERENTIE_STEEKPROEF = 1000


def lege_referentie() -> dict:
    return {
        "afwijking": {"lokaal": [], "zendure": []},
        "vertraging": {"lokaal": [], "zendure": []},
        "gemist": {"lokaal": 0, "zendure": 0},
        "sprongen": 0,
        "sprong": None,
        "geschiedenis": [],
    }


def netto_ac(apparaat: dict) -> float | None:
    """Naar huis min van het net: ontladen positief, laden negatief."""
    thuis, net = apparaat.get("outputHomePower"), apparaat.get("gridInputPower")
    if thuis is None or net is None:
        return None
    return float(thuis) - float(net)


def _dichtbij(a: float, b: float) -> bool:
    return abs(a - b) <= max(REFERENTIE_STABIEL_W, 0.15 * max(abs(a), abs(b)))


def _sluit_sprong(ref: dict) -> None:
    sprong = ref.get("sprong")
    if sprong is None:
        return
    for bron in BRONNEN:
        if bron not in sprong["gezien"]:
            ref["gemist"][bron] = ref["gemist"].get(bron, 0) + 1
    ref["sprong"] = None


def ref_waarneming(ref: dict, t: float, waarde: float | None) -> None:
    """Een nieuwe waarde van de stekker."""
    if waarde is None:
        return
    gesch = ref.setdefault("geschiedenis", [])
    sprong = ref.get("sprong")
    if sprong is not None and t - sprong["t"] > REFERENTIE_MAX_WACHT_S:
        _sluit_sprong(ref)
    vorige = gesch[-1][1] if gesch else None
    if vorige is not None and abs(waarde - vorige) >= REFERENTIE_SPRONG_W:
        _sluit_sprong(ref)
        ref["sprong"] = {"t": t, "waarde": waarde, "gezien": {}}
        ref["sprongen"] = ref.get("sprongen", 0) + 1
    elif ref.get("sprong") is not None and not _dichtbij(waarde, ref["sprong"]["waarde"]):
        # de stekker loopt nog door naar een andere waarde: daar meten we naartoe
        ref["sprong"]["waarde"] = waarde
    gesch.append((t, waarde))
    while gesch and t - gesch[0][0] > REFERENTIE_GESCHIEDENIS_S:
        gesch.pop(0)


def bron_waarneming(ref: dict, bron: str, t: float, waarde: float | None) -> None:
    """Een nieuwe waarde van een bron: ziet die de lopende sprong?"""
    sprong = ref.get("sprong")
    if waarde is None or sprong is None or bron in sprong["gezien"] or t < sprong["t"]:
        return
    if _dichtbij(waarde, sprong["waarde"]):
        vertraging = round(t - sprong["t"], 1)
        sprong["gezien"][bron] = vertraging
        reeks = ref["vertraging"].setdefault(bron, [])
        reeks.append(vertraging)
        del reeks[:-REFERENTIE_STEEKPROEF]
        if all(b in sprong["gezien"] for b in BRONNEN):
            ref["sprong"] = None


def ref_stabiel(ref: dict, t: float) -> float | None:
    """De waarde van de stekker op t, als die de laatste 5 s stabiel was."""
    gesch = [w for w in ref.get("geschiedenis") or [] if w[0] <= t]
    if not gesch:
        return None
    nu_w = gesch[-1][1]
    begin = t - REFERENTIE_STABIEL_S
    ervoor = [w for (tt, w) in gesch if tt <= begin]
    venster = [w for (tt, w) in gesch if tt > begin] + [nu_w] + ervoor[-1:]
    if max(venster) - min(venster) > REFERENTIE_STABIEL_W:
        return None
    return nu_w


def steekproef(ref: dict, t: float, waarden: dict[str, float | None]) -> None:
    """Afwijking van elke bron tegen de stekker, op hetzelfde moment."""
    echt = ref_stabiel(ref, t)
    if echt is None:
        return
    for bron, waarde in waarden.items():
        if waarde is None:
            continue
        reeks = ref["afwijking"].setdefault(bron, [])
        reeks.append(round(abs(waarde - echt), 1))
        del reeks[:-REFERENTIE_STEEKPROEF]
        # v5.52.1: met teken, om een vaste afwijking (offset) te herkennen
        # naast toevallige; positief = de bron geeft meer ontladen dan de stekker
        teken = ref.setdefault("met_teken", {}).setdefault(bron, [])
        teken.append(round(waarde - echt, 1))
        del teken[:-REFERENTIE_STEEKPROEF]


def referentie_samenvatting(ref: dict, entiteit: str | None) -> dict:
    uit: dict[str, Any] = {
        "meetpunt": entiteit,
        "sprongen": ref.get("sprongen", 0),
        "stekker_direct_gelezen": ref.get("direct", 0),
        "stekker_direct_mislukt": ref.get("direct_mislukt", 0),
    }
    for bron in BRONNEN:
        afw = sorted((ref.get("afwijking") or {}).get(bron) or [])
        ver = (ref.get("vertraging") or {}).get(bron) or []
        uit[bron] = {
            "n": len(afw),
            "gem_afwijking_w": round(sum(afw) / len(afw), 1) if afw else None,
            "p90_afwijking_w": afw[int(0.9 * (len(afw) - 1))] if afw else None,
            "binnen_50w_procent": round(100 * sum(1 for a in afw if a <= 50) / len(afw), 1) if afw else None,
            "sprongen_gezien": len(ver),
            "mediaan_vertraging_s": round(statistics.median(ver), 1) if ver else None,
            "gemist": (ref.get("gemist") or {}).get(bron, 0),
            "vaste_afwijking_w": (
                round(statistics.median((ref.get("met_teken") or {}).get(bron)), 1)
                if (ref.get("met_teken") or {}).get(bron) else None
            ),
        }
    uit["beste"], uit["toelichting"] = beste_bron(uit)
    return uit


def beste_bron(s: dict) -> tuple[str | None, str]:
    lok, zen = s.get("lokaal") or {}, s.get("zendure") or {}
    if min(lok.get("n", 0), zen.get("n", 0)) < REFERENTIE_MIN_STEEKPROEF:
        return None, f"verzamelt (minstens {REFERENTIE_MIN_STEEKPROEF} stabiele metingen per bron)"
    punten = {"lokaal": 0, "zendure": 0}
    redenen = []
    a_l, a_z = lok["gem_afwijking_w"], zen["gem_afwijking_w"]
    if abs(a_l - a_z) > max(5.0, 0.10 * max(a_l, a_z)):
        w = "lokaal" if a_l < a_z else "zendure"
        punten[w] += 1
        redenen.append(f"nauwkeuriger ({min(a_l, a_z):.0f} tegen {max(a_l, a_z):.0f} W)")
    if min(lok.get("sprongen_gezien", 0), zen.get("sprongen_gezien", 0)) >= REFERENTIE_MIN_SPRONGEN:
        v_l, v_z = lok["mediaan_vertraging_s"], zen["mediaan_vertraging_s"]
        if abs(v_l - v_z) > 1.0:
            w = "lokaal" if v_l < v_z else "zendure"
            punten[w] += 1
            redenen.append(f"sneller ({min(v_l, v_z):.1f} tegen {max(v_l, v_z):.1f} s)".replace(".", ","))
    if punten["lokaal"] and punten["zendure"]:
        return "verschilt", "de een is nauwkeuriger, de ander sneller"
    if punten["lokaal"] or punten["zendure"]:
        w = "lokaal" if punten["lokaal"] else "zendure"
        return w, " en ".join(redenen)
    return "gelijkwaardig", "geen wezenlijk verschil in nauwkeurigheid en snelheid"


# --- tellingen ---------------------------------------------------------------


# v5.53 (schema 3): de beste-bronmeting van v5.52 gebruikte de stekker via
# Home Assistant, die maar elke 5 s ververst; die tellingen beginnen opnieuw.
# v5.51.1: de vergelijking en de reactiemeting van v5.50/v5.51.0 telden
# timingverschillen en opdrachten mee; die tellingen beginnen één keer opnieuw.
# Relaisschakelingen en rendement blijven.
SCHEMA = 3


def lokale_waarde(laatste: dict | None, sleutel: tuple[str | None, str]) -> float | None:
    """De eigen lezing van één veld (v5.82). `sleutel` = (None|module-sn, veld)."""
    if not laatste:
        return None
    sn, veld = sleutel
    if veld in NIET_VERVANGEN:
        return None
    bron = laatste.get("apparaat") if sn is None else (laatste.get("modules") or {}).get(sn)
    waarde = (bron or {}).get(veld)
    return float(waarde) if isinstance(waarde, (int, float)) and not isinstance(waarde, bool) else None


def lege_terugval() -> dict:
    return {"keer": 0, "per_entiteit": {}, "laatst": None, "geweigerd_te_oud": 0}


def terugval_samenvatting(t: dict, nu: float) -> dict:
    laatst = t.get("laatst")
    return {
        "actief": laatst is not None and nu - laatst < 120,
        "keer": t.get("keer", 0),
        "laatst": _tijd(laatst),
        "geweigerd_te_oud": t.get("geweigerd_te_oud", 0),
        "per_entiteit": dict(t.get("per_entiteit") or {}),
        "max_leeftijd_s": VERVANG_MAX_LEEFTIJD_S,
    }


def lege_tellingen() -> dict:
    return {
        "schema": SCHEMA,
        "rondes": 0,
        "gelukt": 0,
        "mislukt": 0,
        "mislukt_op_rij": 0,
        "laatste_fout": None,
        "laatste_gelukt": None,
        "velden": {},
        "latentie_ms": [],
        "sinds": None,
        "relais": {"dag": None, "vandaag": 0, "totaal": 0, "stand": None, "per_dag": {}},
        "rendement": {"laden": [], "ontladen": []},
        "reactie": lege_reactie(),
        "referentie": lege_referentie(),
        # v5.56: de vergelijking van snelle vermogensvelden telt alleen
        # stabiele waarden; zie `herstel`.
        "stabiel_vergelijk": True,
        # v5.103: de eigen laad-/ontlaadteller en de vergelijking met de
        # tellers van de Zendure-integratie (accuteller.py).
        "eigen_teller": accuteller.leeg(),
        "teller_vergelijking": accuteller.lege_vergelijking(),
        "teller_ingevuld": 0,
        # v5.268.0: uitval van de omvormer (is_error), zie verwerk_uitval.
        "uitval": lege_uitval(),
    }


def herstel(bewaard: dict) -> dict:
    """Wat er uit de opslag terugkomt; een ouder schema verliest de vergelijking."""
    basis = lege_tellingen()
    uit = {k: v for k, v in bewaard.items() if k in basis}
    if bewaard.get("schema") != SCHEMA:
        for sleutel in ("velden", "reactie", "referentie", "latentie_ms", "rondes", "gelukt", "mislukt", "sinds"):
            uit.pop(sleutel, None)
        uit["schema"] = SCHEMA
    # v5.56: de oude tellingen van de snelle vermogensvelden zijn vervuild
    # door timing ("wijkt af"); die beginnen één keer opnieuw. De rest van
    # de vergelijking, de relais en de bronmeting blijven staan.
    if not bewaard.get("stabiel_vergelijk"):
        velden = uit.get("velden")
        if isinstance(velden, dict):
            uit["velden"] = {k: v for k, v in velden.items() if not snel_veld(k)}
        uit["stabiel_vergelijk"] = True
    return uit


def verwerk_ronde(tellingen: dict, vergelijking: list[dict], nu: float, latentie_ms: float) -> None:
    tellingen["rondes"] += 1
    tellingen["gelukt"] += 1
    tellingen["mislukt_op_rij"] = 0
    tellingen["laatste_gelukt"] = nu
    if tellingen.get("sinds") is None:
        tellingen["sinds"] = nu
    reeks = tellingen.setdefault("latentie_ms", [])
    reeks.append(round(latentie_ms, 1))
    del reeks[:-LATENTIE_STEEKPROEF]
    for regel in vergelijking:
        v = tellingen["velden"].setdefault(
            regel["sleutel"], {"n": 0, "gelijk": 0, "max_verschil": 0.0}
        )
        if regel.get("vergelijkbaar") is False:
            # v5.56: niet stabiel aan beide kanten - telt niet mee.
            v["niet_vergelijkbaar"] = int(v.get("niet_vergelijkbaar") or 0) + 1
            continue
        v["n"] += 1
        v["gelijk"] += 1 if regel["gelijk"] else 0
        v["max_verschil"] = max(float(v.get("max_verschil") or 0.0), regel["verschil"])
        v["laatst"] = {"lokaal": regel["lokaal"], "zendure": regel["zendure"]}


def verwerk_fout(tellingen: dict, fout: str, nu: float) -> None:
    tellingen["rondes"] += 1
    tellingen["mislukt"] += 1
    tellingen["mislukt_op_rij"] += 1
    tellingen["laatste_fout"] = {"wanneer": nu, "fout": fout[:200]}


def oordeel(tellingen: dict) -> str:
    """verzamelt / gelijk / wijkt af / geen verbinding / niet gevonden."""
    if tellingen.get("niet_gevonden"):
        return "niet gevonden"
    if tellingen.get("mislukt_op_rij", 0) >= MISLUKT_OP_RIJ_GEEN_VERBINDING:
        return "geen verbinding"
    velden = tellingen.get("velden") or {}
    rijp = {k: v for k, v in velden.items() if v.get("n", 0) >= MIN_VERGELIJKINGEN}
    if not rijp:
        return "verzamelt"
    if all(v["gelijk"] / v["n"] >= DREMPEL_GELIJK for v in rijp.values()):
        return "gelijk"
    return "wijkt af"


def _tijd(ts: Any) -> str | None:
    if not isinstance(ts, (int, float)):
        return None
    from datetime import datetime

    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def samenvatting(tellingen: dict, host: str | None) -> dict:
    velden = tellingen.get("velden") or {}
    afwijkend = sorted(
        (
            {
                "veld": k,
                "overeenkomst_procent": round(100 * v["gelijk"] / v["n"], 1),
                "n": v["n"],
                "max_verschil": v.get("max_verschil"),
                "laatst": v.get("laatst"),
            }
            for k, v in velden.items()
            if v.get("n", 0) >= MIN_VERGELIJKINGEN and v["gelijk"] / v["n"] < DREMPEL_GELIJK
        ),
        key=lambda r: r["overeenkomst_procent"],
    )
    totaal_n = sum(v.get("n", 0) for v in velden.values())
    totaal_gelijk = sum(v.get("gelijk", 0) for v in velden.values())
    niet_vergelijkbaar = sum(int(v.get("niet_vergelijkbaar") or 0) for v in velden.values())
    lat = list(tellingen.get("latentie_ms") or [])
    lat_s = sorted(lat)
    return {
        "modus": "alleen lezen - stuurt niets; terugval bij lezen (v5.82)",
        "adres": host,
        "rondes": tellingen.get("rondes", 0),
        "gelukt": tellingen.get("gelukt", 0),
        "mislukt": tellingen.get("mislukt", 0),
        "sinds": _tijd(tellingen.get("sinds")),
        "laatste_gelukt": _tijd(tellingen.get("laatste_gelukt")),
        "laatste_fout": (
            {**tellingen["laatste_fout"], "wanneer": _tijd(tellingen["laatste_fout"].get("wanneer"))}
            if isinstance(tellingen.get("laatste_fout"), dict) else None
        ),
        "velden_vergeleken": len(velden),
        # v5.56: snelle vermogensvelden die niet aan beide kanten stabiel
        # waren; die tellen niet als gelijk of ongelijk.
        "niet_vergelijkbaar": niet_vergelijkbaar,
        "stabiel_vereist_s": STABIEL_S,
        "overeenkomst_totaal_procent": round(100 * totaal_gelijk / totaal_n, 1) if totaal_n else None,
        "afwijkende_velden": afwijkend,
        "latentie_mediaan_ms": round(statistics.median(lat), 0) if lat else None,
        "latentie_p90_ms": lat_s[int(0.9 * (len(lat_s) - 1))] if lat_s else None,
        "per_veld": {
            k: {
                "overeenkomst_procent": round(100 * v["gelijk"] / v["n"], 1) if v.get("n") else None,
                "n": v.get("n", 0),
                "max_verschil": v.get("max_verschil"),
                "niet_vergelijkbaar": int(v.get("niet_vergelijkbaar") or 0),
            }
            for k, v in sorted(velden.items())
        },
    }


def _s2(w) -> str:
    return "-" if w is None else f"{w:.1f}".replace(".", ",")


def _procent(r: dict | None) -> str:
    return f"{r['mediaan'] * 100:.1f}%".replace(".", ",") if r else "-"


def tekst(status: str, a: dict) -> str:
    """De Proefstand-kaart als markdown; het dashboard rekent zelf niets."""
    accu = a.get("accu") or {}
    relais = a.get("relaisschakelingen") or {}
    rend = a.get("omzetrendement") or {}
    gelijk = a.get("overeenkomst_totaal_procent")
    regels = [
        f"**{status}** · {('-' if gelijk is None else str(gelijk).replace('.', ','))}% gelijk "
        f"met de Zendure-integratie · {a.get('rondes', 0)} rondes · "
        f"latentie {a.get('latentie_mediaan_ms') or '-'} ms"
        # v5.56: hoeveel vermogenslezingen niet stabiel genoeg waren.
        + (
            f" · {a['niet_vergelijkbaar']} vermogenslezingen niet vergelijkbaar "
            f"(niet {a.get('stabiel_vereist_s', STABIEL_S):.0f} s stabiel)"
            if a.get("niet_vergelijkbaar")
            else ""
        ),
    ]
    if accu:
        extra = ""
        if accu.get("kalibreert"):
            extra += " · kalibreert"
        if accu.get("foutmelding"):
            extra += " · **foutmelding (zie Zendure-app)**"
        # v5.55: de telling van de accu zelf ernaast, als die er is.
        app = relais.get("apparaat_vandaag")
        app_tekst = f" (accu telt {app})" if app is not None else ""
        regels.append(
            f"Relais: {accu.get('relais_stand', '-')} · {relais.get('vandaag', 0)} wissels vandaag{app_tekst}"
            f" · opslag {accu.get('opslagmodus', '-')} · {accu.get('soc_limiet', '-')}{extra}"
        )
        regels.append(
            f"Omzetrendement laden {_procent(rend.get('laden'))} · ontladen {_procent(rend.get('ontladen'))}"
        )
        for sn, m in (accu.get("modules") or {}).items():
            cb = m.get("celbalans") or {}
            regels.append(
                f"Module …{sn[-5:]}: {m.get('toestand', '-')}, celbalans "
                f"{cb.get('verschil_mv', '-')} mV ({cb.get('oordeel', '-')})"
            )
    reactie = a.get("reactiesnelheid") or {}
    beste = a.get("beste_bron") or {}
    if beste.get("meetpunt"):
        naam = {"lokaal": "het EMS zelf", "zendure": "de Zendure-integratie",
                "verschilt": "verschilt per aspect", "gelijkwaardig": "gelijkwaardig"}.get(beste.get("beste"))
        regels.append(
            f"Beste bron: **{naam or 'nog onbekend'}** · {beste.get('toelichting', '')} "
            f"· stekker gelezen {beste.get('stekker_gelezen', '-')}"
        )
        for bron, label in (("lokaal", "EMS zelf"), ("zendure", "Zendure")):
            b = beste.get(bron) or {}
            regels.append(
                f"{label}: gem. {_s2(b.get('gem_afwijking_w'))} W naast de stekker "
                f"({_s2(b.get('binnen_50w_procent'))}% binnen 50 W, n={b.get('n', 0)}) · "
                f"ziet een sprong na {_s2(b.get('mediaan_vertraging_s'))} s "
                f"({b.get('sprongen_gezien', 0)} gezien, {b.get('gemist', 0)} gemist)"
            )
    else:
        regels.append("Beste bron: geen onafhankelijke meting ingesteld (accuvermogensensor)")
    bev = reactie.get("opdracht_bevestigd") or {}
    if bev.get("n"):
        regels.append(
            f"Opdracht → accu: {bev['n']}× gemeten, de accu laat de nieuwe instelling "
            f"na {_s2(bev.get('mediaan_s'))} s zien (mediaan, resolutie {reactie.get('resolutie_lokaal_s')} s)"
        )
    for v in a.get("afwijkende_velden") or []:
        laatst = v.get("laatst") or {}
        regels.append(
            f"⚠️ {v['veld']}: {str(v['overeenkomst_procent']).replace('.', ',')}% gelijk "
            f"(lokaal {laatst.get('lokaal')}, Zendure {laatst.get('zendure')})"
        )
    terug = a.get("terugval") or {}
    if terug.get("keer"):
        regels.append(
            f"Terugval: {'**actief**' if terug.get('actief') else 'niet actief'} · "
            f"{terug['keer']}× een onbeschikbare Zendure-waarde vervangen "
            f"(laatst {terug.get('laatst') or '-'})"
        )
    else:
        regels.append("Terugval: paraat, nog niet nodig geweest")
    fout = a.get("laatste_fout")
    if status == "geen verbinding" and fout:
        regels.append(f"Laatste fout: {fout.get('fout')}")
    return "\n\n".join(regels)


# --- Home Assistant ----------------------------------------------------------


class ZendureLokaalMeelezer:
    """Leest de accu elke 2 s zelf uit en vergelijkt. Schrijft nooit."""

    def __init__(self, hass, referentie: str | None = None, referentie_omkeren: bool = False) -> None:
        self._hass = hass
        self.referentie = referentie
        self._referentie_omkeren = referentie_omkeren
        self.referentie_adres: str | None = None
        self._afmelden_ref: Callable[[], None] | None = None
        self._afmelden: Callable[[], None] | None = None
        self._opslag = None
        self.tellingen: dict = lege_tellingen()
        self.host: str | None = None
        self.apparaat_sn: str | None = None
        self.laatste: dict | None = None
        self.afgeleid: dict | None = None
        self._luisteraar: Callable[[], None] | None = None
        self._entiteiten: dict[tuple[str | None, str], str] = {}
        self._relais_gewijzigd = False
        # v5.269.0: het ruwe rapport van de vorige lezing (momentopname bij uitval).
        self._vorig_rapport: dict | None = None
        # v5.56: per bron hoe lang elk snel vermogensveld stabiel is.
        self._stabiliteit: dict = {"lokaal": {}, "zendure": {}}
        # v5.82: wanneer de laatste eigen lezing binnenkwam (monotoon), en
        # hoe vaak die een onbeschikbare Zendure-entiteit verving.
        self.laatste_t: float | None = None
        self.terugval: dict = lege_terugval()

    # adres en entiteiten uit de registers ---------------------------------

    def _zoek_apparaat(self) -> bool:
        from homeassistant.helpers import device_registry as dr

        dreg = dr.async_get(self._hass)
        omvormer = None
        sn_naar_apparaat: dict[str, Any] = {}
        apparaten = [
            apparaat
            for entry in self._hass.config_entries.async_entries(ZENDURE_DOMEIN)
            for apparaat in dr.async_entries_for_config_entry(dreg, entry.entry_id)
        ]
        for apparaat in apparaten:
            for domein, ident in apparaat.identifiers:
                if domein != ZENDURE_DOMEIN:
                    continue
                sn_naar_apparaat[str(ident)] = apparaat
                if omvormer is None and "solarflow" in str(apparaat.model or "").lower() and apparaat.serial_number:
                    omvormer = apparaat
        if omvormer is None:
            return False
        self.apparaat_sn = omvormer.serial_number
        self.host = hostnaam(omvormer.model, omvormer.serial_number)

        self._entiteiten = {}
        omv = self._entiteiten_van(omvormer)
        for veld in (*APPARAAT_VELDEN, APPARAAT_SCHAKELTELLER):
            eid = next((e for u, e in omv.items() if u.endswith("_" + snakecase(veld))), None)
            if eid:
                self._entiteiten[(None, veld)] = eid
        self._sn_naar_apparaat = sn_naar_apparaat
        return True

    def _entiteiten_van(self, apparaat) -> dict[str, str]:
        """unique_id -> entity_id van de Zendure-entiteiten van één apparaat."""
        from homeassistant.helpers import entity_registry as er

        ereg = er.async_get(self._hass)
        uit = {}
        for ent in er.async_entries_for_device(ereg, apparaat.id, include_disabled_entities=False):
            if ent.platform == ZENDURE_DOMEIN and ent.unique_id:
                uit[str(ent.unique_id)] = ent.entity_id
        return uit

    def _module_entiteit(self, sn: str, veld: str) -> str | None:
        sleutel = (sn, veld)
        if sleutel in self._entiteiten:
            return self._entiteiten[sleutel]
        apparaat = getattr(self, "_sn_naar_apparaat", {}).get(sn)
        if apparaat is None:
            return None
        for u, e in self._entiteiten_van(apparaat).items():
            for v in MODULE_VELDEN:
                if u.endswith("_" + snakecase(v)):
                    self._entiteiten[(sn, v)] = e
        return self._entiteiten.get(sleutel)

    def _zoek_toestand(self, sn: str | None, veld: str) -> str | None:
        eid = self._entiteiten.get((None, veld)) if sn is None else self._module_entiteit(sn, veld)
        if not eid:
            return None
        st = self._hass.states.get(eid)
        return st.state if st is not None else None

    # levenscyclus ----------------------------------------------------------

    async def async_start(self) -> None:
        from homeassistant.helpers.event import async_track_time_interval
        from homeassistant.helpers.storage import Store

        self._opslag = Store(self._hass, OPSLAG_VERSIE, OPSLAG_SLEUTEL)
        try:
            bewaard = await self._opslag.async_load()
        except Exception as err:  # noqa: BLE001 - meelezen mag het EMS niet raken
            _LOGGER.debug("Zendure-meelezen: opslag niet te lezen: %s", err)
            bewaard = None
        if isinstance(bewaard, dict):
            basis = lege_tellingen()
            basis.update(herstel(bewaard))
            basis["mislukt_op_rij"] = 0
            self.tellingen = basis
        self._afmelden = async_track_time_interval(self._hass, self._ronde, INTERVAL)
        self.referentie_adres = self._zoek_referentie_adres()
        if self.referentie_adres:
            self._afmelden_ref = async_track_time_interval(
                self._hass, self._ref_ronde, REFERENTIE_INTERVAL
            )

    def _zoek_referentie_adres(self) -> str | None:
        """Het IP-adres van de stekker, als die een HomeWizard is."""
        if not self.referentie:
            return None
        try:
            from homeassistant.helpers import entity_registry as er

            ent = er.async_get(self._hass).async_get(self.referentie)
            if ent is None or ent.platform != HOMEWIZARD_DOMEIN or not ent.config_entry_id:
                return None
            entry = self._hass.config_entries.async_get_entry(ent.config_entry_id)
            adres = (entry.data or {}).get("ip_address") if entry is not None else None
            return str(adres) if adres else None
        except Exception:  # noqa: BLE001
            return None

    async def _ref_ronde(self, _nu=None) -> None:
        """De stekker elke seconde zelf lezen. Alleen lezen; fouten tellen niet."""
        import asyncio

        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        try:
            sessie = async_get_clientsession(self._hass)
            async with asyncio.timeout(TIMEOUT_S):
                antwoord = await sessie.get(f"http://{self.referentie_adres}/api/v1/data")
                gegevens = await antwoord.json(content_type=None)
            w = _getal((gegevens or {}).get("active_power_w"))
            if w is None:
                return
            ref = self.tellingen.setdefault("referentie", lege_referentie())
            ref_waarneming(ref, time.time(), -w if self._referentie_omkeren else w)
            ref["direct"] = ref.get("direct", 0) + 1
        except Exception:  # noqa: BLE001 - de maatstaf mag het meelezen niet raken
            ref = self.tellingen.setdefault("referentie", lege_referentie())
            ref["direct_mislukt"] = ref.get("direct_mislukt", 0) + 1

    def _volg_zendure(self) -> None:
        """Toestandswijzigingen van de Zendure-entiteiten volgen (alleen luisteren)."""
        from homeassistant.helpers.event import async_track_state_change_event

        per_entiteit = {
            self._entiteiten[(None, veld)]: veld
            for veld in REACTIE_VELDEN
            if (None, veld) in self._entiteiten
        }
        volgen = list(per_entiteit)
        if self.referentie:
            volgen.append(self.referentie)
        if not volgen:
            return

        def _gewijzigd(event) -> None:
            nieuw = event.data.get("new_state")
            eid = event.data.get("entity_id")
            if nieuw is None:
                return
            try:
                t = event.time_fired.timestamp()
            except AttributeError:
                t = time.time()
            ref = self.tellingen.setdefault("referentie", lege_referentie())
            if eid == self.referentie:
                if not self.referentie_adres:
                    ref_waarneming(ref, t, self._referentiewaarde(nieuw.state))
                return
            veld = per_entiteit.get(eid)
            if veld is None:
                return
            reactie_waarneming(
                self.tellingen.setdefault("reactie", lege_reactie()),
                "zendure", veld, ha_waarde(veld, nieuw.state), t,
            )
            if veld in ("outputHomePower", "gridInputPower"):
                bron_waarneming(ref, "zendure", t, self._zendure_netto())

        self._luisteraar = async_track_state_change_event(self._hass, volgen, _gewijzigd)

    def _referentiewaarde(self, toestand: str | None) -> float | None:
        w = _getal(toestand) if toestand not in (None, "unknown", "unavailable", "") else None
        if w is None:
            return None
        return -w if self._referentie_omkeren else w

    def _zendure_netto(self) -> float | None:
        return netto_ac({
            veld: ha_waarde(veld, self._zoek_toestand(None, veld))
            for veld in ("outputHomePower", "gridInputPower")
        })

    async def async_stop(self) -> None:
        afmelden, self._afmelden = self._afmelden, None
        if afmelden is not None:
            afmelden()
        afmelden_ref, self._afmelden_ref = self._afmelden_ref, None
        if afmelden_ref is not None:
            afmelden_ref()
        luisteraar, self._luisteraar = self._luisteraar, None
        if luisteraar is not None:
            luisteraar()
        await self._bewaar()

    async def _bewaar(self) -> None:
        if self._opslag is None:
            return
        try:
            await self._opslag.async_save(self.tellingen)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Zendure-meelezen: opslaan mislukt: %s", err)

    async def _ronde(self, _nu=None) -> None:
        """Eén leesronde. Vangt alles af: dit mag nooit het EMS raken."""
        try:
            await self._ronde_binnen()
        except Exception as err:  # noqa: BLE001
            verwerk_fout(self.tellingen, f"{type(err).__name__}: {err}", time.time())
        # v5.55: relaistellingen meteen bewaren als ze veranderen. Gevonden
        # bij de doorlichting van 8 oktober: na een herstart stond "vandaag"
        # op 27 terwijl de accu 48 telde. Home Assistant ontlaadt bij een
        # herstart de integratie niet, dus `async_stop` (en het bewaren
        # daarin) draait dan niet; wat sinds de laatste bewaarronde (elke
        # 150 rondes, 5 minuten) was geteld, ging verloren. Een wissel is
        # zeldzaam (tientallen per dag), dus direct bewaren kost niets. Een
        # herstart mag de geschiedenis nooit raken.
        if self._relais_gewijzigd or self.tellingen["rondes"] % BEWAAR_ELKE_RONDES == 0:
            self._relais_gewijzigd = False
            await self._bewaar()

    async def _ronde_binnen(self) -> None:
        import asyncio
        import json

        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        if self.host is None and not self._zoek_apparaat():
            self.tellingen["niet_gevonden"] = True
            return
        if self._luisteraar is None:
            self._volg_zendure()
        self.tellingen.pop("niet_gevonden", None)
        sessie = async_get_clientsession(self._hass)
        begin = time.monotonic()
        async with asyncio.timeout(TIMEOUT_S):
            antwoord = await sessie.get(f"http://{self.host}/properties/report")
            tekst = await antwoord.text()
        latentie = (time.monotonic() - begin) * 1000
        rapport = json.loads(tekst)
        if not isinstance(rapport, dict) or "properties" not in rapport:
            raise ValueError("geen ZenSDK-rapport")
        lokaal = normaliseer(rapport)
        self.laatste = lokaal
        self.laatste_t = time.monotonic()
        nu = time.time()
        # v5.103: de eigen kWh-teller, los van de Zendure-integratie.
        accuteller.integreer(self.tellingen.setdefault("eigen_teller", accuteller.leeg()), lokaal["apparaat"], nu)
        r = self.tellingen.setdefault("reactie", lege_reactie())
        verwerk_ronde(self.tellingen, zonder_lopende_wijzigingen(
            vergelijk(lokaal, self._zoek_toestand, self._stabiliteit, nu), r, nu), nu, latentie)
        self.afgeleid = afgeleid(rapport)
        if "apparaat_schakelingen" not in self.afgeleid:
            teller = _getal(self._zoek_toestand(None, APPARAAT_SCHAKELTELLER))
            if teller is not None:
                self.afgeleid["apparaat_schakelingen"] = int(teller)
        if verwerk_afgeleid(self.tellingen, self.afgeleid, nu):
            self._relais_gewijzigd = True
        # v5.268.0: uitval van de omvormer tellen; een wijziging meteen bewaren.
        if verwerk_uitval(self.tellingen, self.afgeleid, lokaal["apparaat"], nu,
                          rapport=rapport, vorig_rapport=self._vorig_rapport):
            self._relais_gewijzigd = True
        self._vorig_rapport = rapport
        for veld in REACTIE_VELDEN:
            reactie_waarneming(r, "lokaal", veld, lokaal["apparaat"].get(veld), nu)
        ref = self.tellingen.setdefault("referentie", lege_referentie())
        lokaal_netto = netto_ac(lokaal["apparaat"])
        bron_waarneming(ref, "lokaal", nu, lokaal_netto)
        steekproef(ref, nu, {"lokaal": lokaal_netto, "zendure": self._zendure_netto()})

    # eigen accuteller (v5.103) ----------------------------------------------

    def eigen_standen(self) -> dict | None:
        """De eigen laad-/ontlaadstanden (kWh) per koppeling, of None als ze niet vers zijn."""
        try:
            return accuteller.standen(self.tellingen.get("eigen_teller"), time.time())
        except Exception:  # noqa: BLE001 - mag het EMS nooit raken
            return None

    def vergelijk_teller(self, zendure: dict, eigen: dict) -> None:
        accuteller.vergelijk_kwartier(
            self.tellingen.setdefault("teller_vergelijking", accuteller.lege_vergelijking()), zendure, eigen)

    def betrouwbare_koppeling(self) -> str | None:
        return accuteller.beste_koppeling(self.tellingen.get("teller_vergelijking") or {})

    def noteer_ingevuld(self) -> None:
        self.tellingen["teller_ingevuld"] = int(self.tellingen.get("teller_ingevuld") or 0) + 1

    # terugval (v5.82) -------------------------------------------------------

    def vervanging(self, entity_id: str | None) -> float | None:
        """De eigen lezing voor een ONBESCHIKBARE Zendure-entiteit, of None.

        Alleen als de lezing vers is (VERVANG_MAX_LEEFTIJD_S) en de entiteit
        bij een veld hoort dat dit meelezen kent. De waarde is al omgerekend
        naar de eenheid van de Zendure-integratie. Mag nooit een fout geven.
        """
        try:
            if not entity_id or not self.laatste or self.laatste_t is None:
                return None
            sleutel = next((k for k, e in self._entiteiten.items() if e == entity_id), None)
            if sleutel is None:
                return None
            if time.monotonic() - self.laatste_t > VERVANG_MAX_LEEFTIJD_S:
                self.terugval["geweigerd_te_oud"] = self.terugval.get("geweigerd_te_oud", 0) + 1
                return None
            waarde = lokale_waarde(self.laatste, sleutel)
            if waarde is None:
                return None
            self.terugval["keer"] = self.terugval.get("keer", 0) + 1
            per = self.terugval.setdefault("per_entiteit", {})
            per[entity_id] = per.get(entity_id, 0) + 1
            self.terugval["laatst"] = time.time()
            return waarde
        except Exception:  # noqa: BLE001 - de terugval mag het EMS nooit raken
            return None

    # weergave --------------------------------------------------------------

    def status(self) -> str:
        return oordeel(self.tellingen)

    def attributen(self) -> dict:
        uit = samenvatting(self.tellingen, self.host)
        uit["laatste_lezing"] = self.laatste
        uit["accu"] = self.afgeleid
        uit["relaisschakelingen"] = relais_samenvatting(self.tellingen)
        uit["omzetrendement"] = rendement_samenvatting(self.tellingen)
        uit["omvormer_uitval"] = uitval_samenvatting(self.tellingen, time.time())
        # v5.244.0: deed de accu zelf wat het EMS opdroeg (stap a)?
        from . import opdracht_accu
        uit["opdrachten_gevolgd"] = opdracht_accu.overzicht(self.tellingen.get("opdracht_accu"))
        uit["reactiesnelheid"] = reactie_samenvatting(
            self.tellingen.get("reactie") or {}, INTERVAL.total_seconds()
        )
        uit["beste_bron"] = referentie_samenvatting(
            self.tellingen.get("referentie") or {}, self.referentie
        )
        uit["beste_bron"]["stekker_gelezen"] = (
            f"zelf, elke seconde ({self.referentie_adres})" if self.referentie_adres
            else "via Home Assistant"
        )
        uit["terugval"] = terugval_samenvatting(self.terugval, time.time())
        uit["eigen_accuteller"] = accuteller.samenvatting(
            self.tellingen.get("eigen_teller"), self.tellingen.get("teller_vergelijking"),
            int(self.tellingen.get("teller_ingevuld") or 0))
        uit["tekst"] = tekst(self.status(), uit)
        return uit
