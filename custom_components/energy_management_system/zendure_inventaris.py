"""Welke Zendure-units en accumodules er zijn, en wat het EMS daarmee instelt (v5.285.0).

Ruud 17-12: "Ik wil dat het EMS flexibel wordt als ik later een 2e 2400ac+
toevoeg of een accu weghaal, dat zonder aanpassingen door het EMS wordt
herkend." Morgen komt een SolarFlow 2400 AC+ (eigen accu van 2,4 kWh) erbij,
tijdelijk op een stopcontact met 600 W; de 2400 AC blijft op 2.400 W.

Dit bestand rekent alleen (zuivere functies). De coordinator leest de
apparaat- en entiteitenregisters van de Zendure-integratie (`zendure_ha`) en
past de uitkomst toe (`zendure_herkenning`).

Herkenning gaat op de `translation_key` van de entiteiten, niet op de naam:
twee units met dezelfde naam ("SolarFlow 2400 AC" en "SolarFlow 2400 AC+")
krijgen in Home Assistant entiteiten als `..._electric_level` en
`..._electric_level_2`, en dan zegt de naam niets meer.

Afspraken (Ruud 17-12, alle punten akkoord):
1. units en modules zelf vinden, ook als er een bijkomt of weggaat;
2. de totalen (laadniveau, inhoud, beschikbaar) uit de Zendure-manager;
3. een vermogensgrens per unit: de laagste van fabrieksgrens en eigen grens,
   het totaal is de som; handmatig laden/ontladen volgt dat totaal;
4. de modulebewaking volgt de gevonden modules (geen valse meldingen);
5. een unit die offline is telt niet mee;
6. aantallen modules en units uit de herkenning;
7. widget en tablet tonen het totaal.
"""
from __future__ import annotations

import re
from typing import Any

PLATFORM = "zendure_ha"

#: Een modulesensor: welke instelling van het EMS hij vult.
MODULE_VELDEN = {
    "soc_level": "battery_module_soc_sensor_entities",
    "power": "battery_module_power_sensor_entities",
    "max_temp": "battery_module_temperature_sensor_entities",
    "max_vol": "battery_module_cell_voltage_max_sensor_entities",
    "min_vol": "battery_module_cell_voltage_min_sensor_entities",
}

#: Wat een unit (omvormer met accu) kenmerkt.
UNIT_KENMERK = "electric_level"
UNIT_VERMOGEN = ("grid_input_power", "output_home_power")
#: Wat de manager kenmerkt.
MANAGER_KENMERK = "global_soc"

#: Fabrieksgrens als de unit hem (nog) niet meldt.
STANDAARD_FABRIEKSGRENS_W = 2400.0
#: Zo groot mag een gemelde grens zijn om mee te tellen.
GRENS_MIN_W = 50.0
GRENS_MAX_W = 12000.0
#: Een tellerstap groter dan dit (kWh) in één ronde is geen energie maar een
#: wissel of herstart van de teller.
MAX_TELLERSTAP_KWH = 5.0

# Instellingen die de herkenning vult (sleutels van de EMS-opties).
SOC = "battery_soc_sensor_entity"
INHOUD = "battery_total_capacity_sensor_entity"
BESCHIKBAAR = "available_energy_sensor_entity"
VERMOGEN = "battery_power_sensor_entity"
GELADEN = "battery_charge_energy_sensor_entity"
GELEVERD = "battery_discharge_energy_sensor_entity"
MAX_LADEN = "battery_max_charge_power_entity"
MAX_ONTLADEN = "battery_max_discharge_power_entity"
MIN_SOC = "battery_min_soc_number_entity"
MAX_SOC = "battery_max_soc_number_entity"
TEMPERATUUR = "battery_temperature_sensor_entity"
OMKEREN = "invert_battery_power_sign"
HANDMATIG_LADEN = "manual_charge_power"
HANDMATIG_ONTLADEN = "manual_discharge_power"
NEGATIEF_LADEN = "negative_price_charge_power"
STAND = "operation_select_entity"
HANDMATIG_GETAL = "manual_power_number_entity"
TOESTAND = "battery_state_sensor_entity"


def _getal(waarde: Any) -> float | None:
    try:
        uit = float(waarde)
    except (TypeError, ValueError):
        return None
    return uit if uit == uit else None  # NaN weg


def inventaris(apparaten: list[dict], staten: dict[str, Any]) -> dict:
    """De manager, de units en de modules uit de registers.

    `apparaten`: per apparaat van de Zendure-integratie
    `{"id", "naam", "model", "sn", "via", "entiteiten": {translation_key: entity_id}}`.
    `staten`: de huidige toestand per entity_id (tekst of getal).

    Een unit is 'online' als zijn laadniveau een getal is.
    """
    manager = None
    units: list[dict] = []
    modules: list[dict] = []
    for a in apparaten or []:
        ent = dict(a.get("entiteiten") or {})
        if MANAGER_KENMERK in ent and UNIT_KENMERK not in ent:
            manager = {"id": a.get("id"), "naam": a.get("naam"), "entiteiten": ent}
        elif UNIT_KENMERK in ent:
            units.append({
                "id": a.get("id"), "naam": str(a.get("naam") or ""), "model": str(a.get("model") or ""),
                "sn": str(a.get("sn") or ""), "entiteiten": ent,
                "online": _getal(staten.get(ent[UNIT_KENMERK])) is not None,
            })
        elif "soc_level" in ent:
            modules.append({
                "id": a.get("id"), "naam": str(a.get("naam") or ""), "model": str(a.get("model") or ""),
                "sn": str(a.get("sn") or ""), "via": a.get("via"), "entiteiten": ent,
                "online": _getal(staten.get(ent["soc_level"])) is not None,
            })
    units.sort(key=lambda u: (u["sn"] or u["naam"]))
    unit_ids = {u["id"]: u for u in units}
    for m in modules:
        m["unit"] = (unit_ids.get(m.get("via")) or {}).get("sn")
    modules.sort(key=lambda m: (m.get("unit") or "", m["sn"] or m["naam"]))
    return {"manager": manager, "units": units, "modules": modules}


def grenzen_uit_tekst(tekst: Any) -> dict[str, float]:
    """'HOA1NPN4N230457=2400, SolarFlow 2400 AC+=600' -> {sleutel (klein): watt}.

    De sleutel is een serienummer of een apparaatnaam (hoofdletters maken
    niet uit). Wat niet te lezen is, valt weg.
    """
    uit: dict[str, float] = {}
    for deel in re.split(r"[;,\n]", str(tekst or "")):
        sleutel, _, waarde = deel.partition("=")
        w = _getal(waarde.strip().lower().removesuffix("w").strip())
        if sleutel.strip() and w is not None and w > 0:
            uit[sleutel.strip().lower()] = w
    return uit


def eigen_grens(unit: dict, grenzen: dict[str, float]) -> float | None:
    for sleutel in (unit.get("sn"), unit.get("naam")):
        # v5.285.1: Zendure geeft de AC+ de naam "SolarFlow 2400 AC+ " (spatie achteraan)
        if sleutel and str(sleutel).strip().lower() in grenzen:
            return grenzen[str(sleutel).strip().lower()]
    return None


def fabrieksgrens(unit: dict, staten: dict, soort: str) -> float:
    """Wat de unit zelf als hoogste vermogen meldt; anders 2.400 W."""
    sleutel = "charge_max_limit" if soort == "laden" else "inverse_max_power"
    w = _getal(staten.get((unit.get("entiteiten") or {}).get(sleutel)))
    if w is not None and GRENS_MIN_W <= abs(w) <= GRENS_MAX_W:
        return abs(w)
    return STANDAARD_FABRIEKSGRENS_W


def unit_grens(unit: dict, staten: dict, grenzen: dict[str, float], soort: str) -> float:
    """De laagste van fabrieksgrens en eigen grens (punt 3)."""
    fabriek = fabrieksgrens(unit, staten, soort)
    eigen = eigen_grens(unit, grenzen)
    return min(fabriek, eigen) if eigen is not None else fabriek


def max_totaal(inv: dict, staten: dict, grenzen: dict[str, float], soort: str) -> float | None:
    """De som van de grenzen van de units die online zijn (punt 3 en 5)."""
    online = [u for u in inv.get("units") or [] if u.get("online")]
    if not online:
        return None
    return float(sum(unit_grens(u, staten, grenzen, soort) for u in online))


def vermogen_totaal(inv: dict, staten: dict) -> float | None:
    """Het AC-vermogen van alle units samen, in de richting van een kWh-meter
    op de accugroep: laden positief, ontladen negatief (W).

    Per unit: wat hij uit het net haalt min wat hij aan het huis levert.
    """
    som = 0.0
    gemeten = False
    for u in inv.get("units") or []:
        if not u.get("online"):
            continue
        ent = u.get("entiteiten") or {}
        net = _getal(staten.get(ent.get("grid_input_power")))
        huis = _getal(staten.get(ent.get("output_home_power")))
        if net is None and huis is None:
            continue
        som += (net or 0.0) - (huis or 0.0)
        gemeten = True
    return som if gemeten else None


def vermogen_overige_units(inv: dict, staten: dict, sn: str | None) -> float | None:
    """v5.286.1: het AC-vermogen van de andere units dan `sn`, met het teken van
    een opdracht (ontladen positief, laden negatief, W).

    De eigen lezing van `zendure_lokaal` ziet maar één unit; een opdracht aan
    de manager geldt voor alle units samen. 0,0 als er geen andere unit online
    is; None als een andere unit online is zonder vermogen (dan valt er niet
    te vergelijken).
    """
    eigen = str(sn or "").strip().lower()
    som = 0.0
    for u in inv.get("units") or []:
        if not u.get("online") or (eigen and str(u.get("sn") or "").strip().lower() == eigen):
            continue
        ent = u.get("entiteiten") or {}
        net = _getal(staten.get(ent.get("grid_input_power")))
        huis = _getal(staten.get(ent.get("output_home_power")))
        if net is None and huis is None:
            return None
        som += (huis or 0.0) - (net or 0.0)
    return som


def inhoud_totaal(inv: dict, staten: dict) -> float | None:
    """v5.287.1: de inhoud (kWh) van alle units samen, nooit minder dan de som van de units.

    Na een herstart meldt de Zendure-manager zijn totaal een minuut lang voor
    een deel van de units (19-12 12:20: 2,88 kWh, 16:26: 2,40 kWh, terwijl het
    8,16 kWh is). De beschikbare energie kwam wel compleet terug (7,33 kWh);
    de kruistoets 'accustand tegen beschikbare energie' rekende daardoor
    315,6 % en stuurde Ruud de melding 'fout in de integratie'.
    De grootste van manager en som van de units telt; None als geen van
    beide een getal is.
    """
    mgr = ((inv.get("manager") or {}).get("entiteiten") or {}).get("total_kwh")
    waarden = []
    manager = _getal(staten.get(mgr)) if mgr else None
    if manager is not None:
        waarden.append(manager)
    som = [_getal(staten.get((u.get("entiteiten") or {}).get("total_kwh"))) for u in inv.get("units") or []]
    som = [w for w in som if w is not None]
    if som:
        waarden.append(sum(som))
    return max(waarden) if waarden else None


def tellers_bij(oud: dict | None, inv: dict, staten: dict) -> dict:
    """De doorlopende laad- en ontlaadteller over alle units (kWh).

    Per unit wordt alleen de STAP sinds de vorige ronde opgeteld (`aggr_grid_input_power`
    voor laden, `aggr_output_home` voor ontladen). Een unit die erbij komt,
    begint dus bij zijn huidige stand en een unit die weggaat laat het totaal
    staan: de som blijft een nette, stijgende teller.
    """
    oud = dict(oud or {})
    laatst = dict(oud.get("laatst") or {})
    geladen = float(oud.get("geladen_kwh") or 0.0)
    geleverd = float(oud.get("geleverd_kwh") or 0.0)
    nieuw_laatst: dict[str, dict] = dict(laatst)
    for u in inv.get("units") or []:
        sn = u.get("sn") or u.get("naam")
        if not sn:
            continue
        ent = u.get("entiteiten") or {}
        nu_in = _getal(staten.get(ent.get("aggr_grid_input_power")))
        nu_uit = _getal(staten.get(ent.get("aggr_output_home")))
        vorig = laatst.get(sn) or {}
        stand = dict(vorig)
        for veld, nu in (("in", nu_in), ("uit", nu_uit)):
            if nu is None:
                continue
            v = _getal(vorig.get(veld))
            if v is not None:
                stap = nu - v
                if 0 < stap <= MAX_TELLERSTAP_KWH:
                    if veld == "in":
                        geladen += stap
                    else:
                        geleverd += stap
            stand[veld] = nu
        nieuw_laatst[sn] = stand
    return {"geladen_kwh": round(geladen, 4), "geleverd_kwh": round(geleverd, 4), "laatst": nieuw_laatst}


def meter_past(inv: dict, meter_unit: str | None) -> bool:
    """Meet de kWh-meter op de accugroep precies de accu?

    Alleen als er één unit is en dat de unit is die er stond toen de meter
    werd ingesteld (`meter_unit`). Komt er een unit bij of staat er een andere,
    dan telt het EMS met de eigen metingen van de units.
    """
    units = inv.get("units") or []
    return bool(meter_unit) and len(units) == 1 and units[0].get("sn") == meter_unit


def hoofdunit(inv: dict, config: dict) -> dict | None:
    """De unit waarvan de losse instellingen (ondergrens, bovengrens,
    temperatuur) komen: die al in de instellingen stond, anders de eerste
    die online is, anders de eerste."""
    units = inv.get("units") or []
    if not units:
        return None
    ingesteld = {str(config.get(k)) for k in (SOC, MIN_SOC, MAX_SOC, TEMPERATUUR) if config.get(k)}
    for u in units:
        if ingesteld & set((u.get("entiteiten") or {}).values()):
            return u
    return next((u for u in units if u.get("online")), units[0])


def module_lijsten(inv: dict) -> dict[str, list[str]]:
    """De vijf modulelijsten uit de gevonden modules (punt 4)."""
    uit: dict[str, list[str]] = {sleutel: [] for sleutel in MODULE_VELDEN.values()}
    for m in inv.get("modules") or []:
        ent = m.get("entiteiten") or {}
        for veld, sleutel in MODULE_VELDEN.items():
            if ent.get(veld):
                uit[sleutel].append(ent[veld])
    return uit


def overlay(inv: dict, config: dict, *, meter_unit: str | None, totaal_ids: dict[str, str],
            grenzen: dict[str, float], fabriek_een_unit: float | None) -> dict:
    """De instellingen die de herkenning boven de opgeslagen instellingen legt.

    `totaal_ids`: de entity_ids van de eigen totaalsensoren van het EMS
    (`vermogen`, `geladen`, `geleverd`, `max_laden`, `max_ontladen`).
    `fabriek_een_unit`: de fabrieksgrens van één unit (om te zien of de
    handmatige vermogens 'vol vermogen' bedoelen).
    Leeg als er niets gevonden is: dan blijven de instellingen zoals ze zijn.
    """
    units = inv.get("units") or []
    if not units:
        return {}
    hoofd = hoofdunit(inv, config) or units[0]
    h = hoofd.get("entiteiten") or {}
    mgr = (inv.get("manager") or {}).get("entiteiten") or {}
    uit: dict[str, Any] = {}

    def zet(sleutel: str, entity_id: str | None) -> None:
        if entity_id:
            uit[sleutel] = entity_id

    meer = len(units) > 1
    # Punt 2: totalen uit de manager; met één unit mag het ook de unit zelf zijn.
    zet(SOC, mgr.get("global_soc") if meer or not h.get("electric_level") else h.get("electric_level"))
    zet(INHOUD, mgr.get("total_kwh") if meer or not h.get("total_kwh") else h.get("total_kwh"))
    zet(BESCHIKBAAR, mgr.get("available_kwh") if meer or not h.get("available_kwh") else h.get("available_kwh"))
    zet(MIN_SOC, h.get("min_soc"))
    zet(MAX_SOC, h.get("soc_set"))
    zet(TEMPERATUUR, h.get("hyper_tmp"))
    zet(STAND, mgr.get("operation"))
    zet(HANDMATIG_GETAL, mgr.get("manual_power"))
    zet(TOESTAND, mgr.get("operation_state"))
    # Vermogen en tellers: de kWh-meter alleen als hij precies de accu meet.
    if not meter_past(inv, meter_unit) and totaal_ids.get("vermogen"):
        uit[VERMOGEN] = totaal_ids["vermogen"]
        uit[OMKEREN] = True  # de totaalsensor telt laden positief, net als de meter
        zet(GELADEN, totaal_ids.get("geladen"))
        zet(GELEVERD, totaal_ids.get("geleverd"))
    # Punt 3: grenzen. Met een eigen grens of meer units de totaalsensor.
    if meer or any(eigen_grens(u, grenzen) is not None for u in units):
        zet(MAX_LADEN, totaal_ids.get("max_laden"))
        zet(MAX_ONTLADEN, totaal_ids.get("max_ontladen"))
    else:
        zet(MAX_LADEN, h.get("charge_max_limit"))
        zet(MAX_ONTLADEN, h.get("inverse_max_power"))
    # Punt 4: modules.
    uit.update(module_lijsten(inv))
    return uit


def handmatige_vermogens(config: dict, max_laden: float | None, max_ontladen: float | None,
                         fabriek_een_unit: float) -> dict:
    """Punt 3: handmatig laden/ontladen en laden bij negatieve prijs volgen het
    totaal - als ze op 'vol vermogen' van één unit (of meer) stonden. Een
    bewust lagere instelling blijft staan."""
    uit: dict[str, float] = {}
    for sleutel, totaal, teken in ((HANDMATIG_LADEN, max_laden, -1.0), (NEGATIEF_LADEN, max_laden, -1.0),
                                  (HANDMATIG_ONTLADEN, max_ontladen, 1.0)):
        waarde = _getal(config.get(sleutel))
        if totaal is None or waarde is None:
            continue
        if abs(waarde) >= fabriek_een_unit - 1:
            uit[sleutel] = round(teken * totaal)
    return uit


def samenvatting(inv: dict, staten: dict, grenzen: dict[str, float]) -> dict:
    """Voor de cockpit en de attributen."""
    units = []
    for u in inv.get("units") or []:
        ent = u.get("entiteiten") or {}
        units.append({
            "naam": u.get("naam"), "model": u.get("model"), "sn": u.get("sn"), "online": u.get("online"),
            "laadniveau": _getal(staten.get(ent.get("electric_level"))),
            "inhoud_kwh": _getal(staten.get(ent.get("total_kwh"))),
            "grens_laden_w": unit_grens(u, staten, grenzen, "laden"),
            "grens_ontladen_w": unit_grens(u, staten, grenzen, "ontladen"),
            "eigen_grens_w": eigen_grens(u, grenzen),
            "modules": [m.get("naam") for m in inv.get("modules") or [] if m.get("unit") == u.get("sn")],
        })
    return {
        "units": units,
        "aantal_units": len(units),
        "aantal_online": sum(1 for u in units if u["online"]),
        "aantal_modules": len(inv.get("modules") or []),
        "manager": bool(inv.get("manager")),
    }


def wijzigingen(oud: dict | None, inv: dict) -> list[str]:
    """Wat er sinds de vorige ronde veranderde, in gewone zinnen (punt 1, 4 en 5).

    `oud`: {"units": {sn: {"naam", "online"}}, "modules": {sn: naam}}.
    Eerste keer (oud None): niets melden.
    """
    if oud is None:
        return []
    zinnen = []
    oud_units = dict(oud.get("units") or {})
    oud_modules = dict(oud.get("modules") or {})
    nu_units = {u["sn"] or u["naam"]: u for u in inv.get("units") or []}
    nu_modules = {m["sn"] or m["naam"]: m for m in inv.get("modules") or []}
    for sn, u in nu_units.items():
        if sn not in oud_units:
            zinnen.append(f"Nieuwe unit herkend: {u['naam']} ({sn}). Telt mee in capaciteit, vermogen en plan.")
        elif bool(oud_units[sn].get("online")) != bool(u.get("online")):
            zinnen.append(f"{u['naam']} is weer online." if u.get("online")
                          else f"{u['naam']} is offline; het EMS rekent verder met de andere units.")
    for sn, u in oud_units.items():
        if sn not in nu_units:
            zinnen.append(f"Unit {u.get('naam') or sn} is weg; het EMS rekent zonder.")
    for sn, m in nu_modules.items():
        if sn not in oud_modules:
            zinnen.append(f"Nieuwe accumodule herkend: {m['naam']}. Toegevoegd aan de modulebewaking.")
    for sn, naam in oud_modules.items():
        if sn not in nu_modules:
            zinnen.append(f"Accumodule {naam or sn} is weg; uit de modulebewaking gehaald.")
    return zinnen


#: Zo lang moet een unit onafgebroken offline zijn voor het gemeld wordt (v5.287.2).
OFFLINE_MELDEN_NA_S = 600


def pas_na_wachttijd_offline(oud: dict | None, inv: dict, sinds: dict | None, nu_ts: float) -> tuple[dict, dict]:
    """De inventaris voor de melding: een unit telt daar pas als offline na OFFLINE_MELDEN_NA_S.

    v5.287.2: na elke HA-herstart is `electric_level` een paar seconden leeg.
    20-12 11:10:51 gaf dat de push 'SolarFlow 2400 AC+ is offline', terwijl
    de unit 23 seconden later weer meetelde. Alleen voor de melding: in het
    plan telt een unit zonder laadniveau meteen niet mee.
    Geeft (inventaris, {sn: tijdstip waarop hij wegviel}).
    """
    oud_units = dict((oud or {}).get("units") or {})
    vorig = dict(sinds or {})
    units, nieuw = [], {}
    for u in inv.get("units") or []:
        sleutel = u.get("sn") or u.get("naam")
        if not u.get("online"):
            begin = vorig.get(sleutel)
            if begin is None or begin > nu_ts:
                begin = nu_ts
            nieuw[sleutel] = begin
            was_online = sleutel not in oud_units or bool(oud_units[sleutel].get("online"))
            if was_online and nu_ts - begin < OFFLINE_MELDEN_NA_S:
                u = {**u, "online": True}
        units.append(u)
    return {**inv, "units": units}, nieuw


def stand_om_te_bewaren(inv: dict) -> dict:
    return {
        "units": {(u["sn"] or u["naam"]): {"naam": u["naam"], "online": bool(u.get("online"))}
                  for u in inv.get("units") or []},
        "modules": {(m["sn"] or m["naam"]): m["naam"] for m in inv.get("modules") or []},
    }
