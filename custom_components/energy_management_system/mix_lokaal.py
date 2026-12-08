"""Een of twee Zendure SolarFlow Mix-units lokaal aansturen: de rekenkern (v5.275.0).

Ruud 05-12: "voorbereiden zowel voor 1 anders 2 units". De SolarFlow 3000 Mix
AC+ wordt door de Zendure-integratie niet herkend; het EMS stuurt hem daarom
zelf aan over de lokale ZenSDK-API (dezelfde API die `zendure_lokaal` sinds
v5.50 meeleest). Deze module bevat alleen zuivere functies: lezen van een
rapport, verdelen van een vermogen over de units, de nulregeling op de
P1-meter en de opdracht per unit. Het praten met Home Assistant en met de
units zelf staat in `mix_brug`.

Tekens: positief = ontladen (naar het huis), negatief = laden - zoals het
handmatige vermogen van de Zendure-integratie, zodat de rest van het EMS
niets merkt.

Niet actief zolang er geen adressen zijn ingesteld.
"""
from __future__ import annotations

from typing import Any

#: De standen die het EMS kent (de keuzelijst van de Zendure-integratie).
STAND_HANDMATIG = "manual"
STAND_SLIM = "smart"
STAND_SLIM_ONTLADEN = "smart_discharging"
STAND_SLIM_LADEN = "smart_charging"
STANDEN = (STAND_HANDMATIG, STAND_SLIM, STAND_SLIM_ONTLADEN, STAND_SLIM_LADEN)

#: SolarFlow 3000 Mix AC+: 3 kW laden en ontladen, 8,04 kWh.
STANDAARD_MAX_W = 3000.0
STANDAARD_KWH = 8.04
#: Een rapport ouder dan dit telt niet meer: de unit doet dan niet mee.
MAX_LEEFTIJD_S = 10.0
#: Onder dit vermogen krijgt een unit niets (de omvormer draait dan vooral verlies).
MIN_UNIT_W = 40.0
#: Tot dit totaal draait er maar één unit; daarboven verdelen (twee omvormers
#: op elk een paar honderd watt verliezen meer dan één op het dubbele).
ENKEL_TOT_W = 800.0
#: Zoveel procent van de grens af telt een unit als vol of leeg.
GRENSMARGE_PROCENT = 0.5
#: Nulregeling: binnen deze afwijking op de meter blijft de opdracht staan.
DODE_BAND_W = 15.0
#: Een nieuwe opdracht pas sturen als hij zoveel van de vorige afwijkt.
MIN_STAP_W = 10.0
#: Wisselen tussen laden en ontladen schakelt een relais. Pas wisselen als de
#: vraag zo groot is en de vorige wissel zo lang geleden (v5.276.0: 10 s, was
#: 30 s; Ruud 05-12: "regeling op de P1-meter moet zo snel mogelijk zijn").
WISSEL_MIN_W = 60.0
RELAIS_RUST_S = 10.0
#: v5.276.0 - de regeling telt de meter en de units bij elkaar op; die twee
#: moeten van hetzelfde moment zijn, anders telt een unit die net op gang is
#: dubbel en schiet de regeling door. Daarom: na een grote stap wachten tot de
#: units er zijn (of dit maximum), en een meterwaarde telt als zo oud als een
#: telegram van de slimme meter kan zijn (DSMR 5: elke seconde een nieuwe).
GROTE_STAP_W = 100.0
STABIEL_W = 40.0
STABIEL_FRACTIE = 0.05
STABIEL_MAX_S = 4.0
TELEGRAM_S = 1.0
#: Handmatig: de verdeling pas herzien als het ideaal zoveel is verschoven.
HERVERDEEL_FRACTIE = 0.15
HERVERDEEL_MIN_W = 100.0

AC_LADEN = 1
AC_ONTLADEN = 2


def _getal(waarde: Any) -> float | None:
    if isinstance(waarde, bool) or waarde is None:
        return None
    try:
        return float(waarde)
    except (TypeError, ValueError):
        return None


def lees(rapport: Any) -> dict | None:
    """Een ZenSDK-rapport (`GET /properties/report`) als toestand van één unit.

    None als het geen rapport is. Ontbrekende velden blijven None: een
    ontbrekende waarde is geen nul.
    """
    if not isinstance(rapport, dict) or not isinstance(rapport.get("properties"), dict):
        return None
    p = rapport["properties"]
    laden, ontladen = _getal(p.get("gridInputPower")), _getal(p.get("outputHomePower"))
    netto = None if laden is None or ontladen is None else ontladen - laden
    min_soc, max_soc = _getal(p.get("minSoc")), _getal(p.get("socSet"))
    temp = _getal(p.get("hyperTmp"))
    ac = _getal(p.get("acMode"))
    slim = _getal(p.get("smartMode"))
    return {
        "sn": str(rapport.get("sn") or "") or None,
        "product": rapport.get("product"),
        "soc": _getal(p.get("electricLevel")),
        # De grenzen staan in promille in het rapport (1000 = 100 %).
        "min_soc": None if min_soc is None else min_soc / 10.0,
        "max_soc": None if max_soc is None else max_soc / 10.0,
        "laden_w": laden,
        "ontladen_w": ontladen,
        "netto_w": netto,
        "zon_w": _getal(p.get("solarInputPower")),
        "laadgrens_w": _getal(p.get("inputLimit")),
        "ontlaadgrens_w": _getal(p.get("outputLimit")),
        "ac_stand": None if ac is None else int(ac),
        "werkgeheugen": None if slim is None else int(slim) == 1,
        "temperatuur_c": None if temp is None else round((temp - 2731) / 10.0, 1),
        "fout": 1 in (_getal(p.get("is_error")), _getal(p.get("isError"))),
        "kalibreert": _getal(p.get("socStatus")) == 1,
        "modules": len([m for m in (rapport.get("packData") or []) if isinstance(m, dict)]),
    }


def doet_mee(unit: dict | None) -> bool:
    """Is deze unit bruikbaar: een vers rapport met een laadstand, zonder fout."""
    if not unit:
        return False
    leeftijd = unit.get("leeftijd_s")
    if leeftijd is None or leeftijd > MAX_LEEFTIJD_S:
        return False
    return unit.get("soc") is not None and not unit.get("fout")


def _ruimte_kwh(unit: dict, ontladen: bool) -> float:
    """Energie boven de ondergrens (ontladen) of ruimte tot de bovengrens (laden)."""
    soc = float(unit.get("soc") or 0.0)
    kwh = float(unit.get("capaciteit_kwh") or STANDAARD_KWH)
    if ontladen:
        grens = float(unit.get("min_soc") if unit.get("min_soc") is not None else 10.0)
        deel = soc - grens - GRENSMARGE_PROCENT
    else:
        grens = float(unit.get("max_soc") if unit.get("max_soc") is not None else 100.0)
        deel = grens - soc - GRENSMARGE_PROCENT
    return max(0.0, deel) / 100.0 * kwh


def max_per_unit(waarde) -> float:
    """v5.279.0: het ingestelde vermogen per unit, binnen 100-3000 W (leeg of onzin = 3000)."""
    try:
        w = float(waarde)
    except (TypeError, ValueError):
        return STANDAARD_MAX_W
    if w != w or w <= 0:
        return STANDAARD_MAX_W
    return max(100.0, min(STANDAARD_MAX_W, w))


def verdeel(doel_w: float, units: dict[str, dict], actief: set | frozenset = frozenset()) -> dict[str, float]:
    """Verdeel `doel_w` (positief = ontladen) over de units die meedoen.

    - een unit die vol is laadt niet, een lege ontlaadt niet;
    - tot ENKEL_TOT_W draait er één unit: bij voorkeur de unit die al draait
      (`actief`), anders die met de meeste ruimte;
    - daarboven naar verhouding van de ruimte, zodat de laadstanden naar
      elkaar toe lopen; wat boven het vermogen van een unit valt gaat naar
      de andere.

    Geeft per unit het vermogen terug; units die niet meedoen krijgen 0.
    Het totaal kan lager uitvallen dan gevraagd als de units het niet kunnen.
    """
    uit = {naam: 0.0 for naam in units}
    try:
        doel = float(doel_w)
    except (TypeError, ValueError):
        return uit
    if abs(doel) < MIN_UNIT_W:
        return uit
    ontladen = doel > 0
    kan = {
        naam: (_ruimte_kwh(u, ontladen), float(u.get("max_w") or STANDAARD_MAX_W))
        for naam, u in units.items() if doet_mee(u)
    }
    kan = {naam: v for naam, v in kan.items() if v[0] > 0 and v[1] > 0}
    if not kan:
        return uit
    rest = abs(doel)
    teken = 1.0 if ontladen else -1.0
    if rest <= ENKEL_TOT_W or len(kan) == 1:
        lopend = [n for n in kan if n in actief]
        naam = max(lopend or kan, key=lambda n: (kan[n][0], n))
        uit[naam] = teken * min(rest, kan[naam][1])
        return uit
    open_ = dict(kan)
    while rest > 0.5 and open_:
        totaal = sum(v[0] for v in open_.values())
        vol = False
        for naam, (ruimte, max_w) in list(open_.items()):
            deel = rest * ruimte / totaal
            vrij = max_w - abs(uit[naam])
            if deel >= vrij - 1e-9:
                uit[naam] = teken * max_w
                rest -= vrij
                del open_[naam]
                vol = True
                break
        if vol:
            continue
        for naam, (ruimte, _max) in open_.items():
            uit[naam] += teken * rest * ruimte / totaal
        rest = 0.0
    # Een restje onder de ondergrens naar de grootste; anders draait een unit op verlies.
    klein = [n for n, w in uit.items() if 0 < abs(w) < MIN_UNIT_W]
    for naam in klein:
        groot = max((n for n in uit if n != naam and abs(uit[n]) >= MIN_UNIT_W),
                    key=lambda n: abs(uit[n]), default=None)
        if groot is not None and abs(uit[groot]) + abs(uit[naam]) <= kan[groot][1]:
            uit[groot] += uit[naam]
        uit[naam] = 0.0
    return {naam: float(round(w)) for naam, w in uit.items()}


def opdracht(vermogen_w: float) -> dict:
    """De schrijfopdracht voor één unit (`POST /properties/write`, veld properties).

    Altijd met smartMode 1: de opdracht staat dan in het werkgeheugen en
    slijt het flashgeheugen niet. Bij 0 W blijft de laad-/ontlaadstand staan,
    zodat het relais niet schakelt.
    """
    w = int(round(float(vermogen_w)))
    if w > 0:
        return {"acMode": AC_ONTLADEN, "outputLimit": w, "inputLimit": 0, "smartMode": 1}
    if w < 0:
        return {"acMode": AC_LADEN, "inputLimit": -w, "outputLimit": 0, "smartMode": 1}
    return {"inputLimit": 0, "outputLimit": 0, "smartMode": 1}


def grenzen(stand: str, max_laden_w: float, max_ontladen_w: float) -> tuple[float, float]:
    """Laagste en hoogste totaalvermogen dat een slimme stand toelaat."""
    if stand == STAND_SLIM_LADEN:
        return -abs(max_laden_w), 0.0
    if stand == STAND_SLIM_ONTLADEN:
        return 0.0, abs(max_ontladen_w)
    return -abs(max_laden_w), abs(max_ontladen_w)


def regel(stand: str, meter_w: float | None, gemeten_w: float | None, vorige_w: float,
          max_laden_w: float, max_ontladen_w: float) -> float:
    """De nulregeling: het nieuwe totaalvermogen voor een slimme stand.

    `meter_w` is wat de meter (het P1-regeldoel) nog afwijkt: positief =
    afname van het net. `gemeten_w` is wat de units samen nu echt doen. Hun
    som is wat het huis vraagt; dat wordt de opdracht. Zo telt een unit die
    nog op gang komt niet dubbel en schiet de regeling niet door.

    Geen meetwaarde: de vorige opdracht blijft staan.
    """
    if meter_w is None or gemeten_w is None:
        return vorige_w
    laag, hoog = grenzen(stand, max_laden_w, max_ontladen_w)
    if abs(meter_w) < DODE_BAND_W:
        return min(hoog, max(laag, vorige_w))
    return min(hoog, max(laag, gemeten_w + meter_w))


def relais_mag(nieuw_w: float, vorige_w: float, sinds_wissel_s: float | None) -> float:
    """Houd een wissel tussen laden en ontladen tegen als hij te klein of te snel is.

    Geeft het vermogen terug dat verstuurd mag worden: `nieuw_w`, of 0 als de
    wissel nog niet mag (de unit staat dan stil in de oude stand).
    """
    wissel = (nieuw_w > 0 > vorige_w) or (nieuw_w < 0 < vorige_w)
    if not wissel:
        return nieuw_w
    if abs(nieuw_w) < WISSEL_MIN_W:
        return 0.0
    if sinds_wissel_s is not None and sinds_wissel_s < RELAIS_RUST_S:
        return 0.0
    return nieuw_w


def gestabiliseerd(gemeten_w: float | None, opdracht_w: float, sinds_s: float) -> bool:
    """Zijn de units na een grote stap aangekomen bij de opdracht (of duurt het te lang)?

    Te lang: een unit die de opdracht niet haalt (vol, leeg, begrensd) mag de
    regeling niet laten stilstaan.
    """
    if sinds_s >= STABIEL_MAX_S or gemeten_w is None:
        return sinds_s >= STABIEL_MAX_S
    return abs(gemeten_w - opdracht_w) <= max(STABIEL_W, STABIEL_FRACTIE * abs(opdracht_w))


def herverdelen(huidig: dict[str, float], ideaal: dict[str, float]) -> bool:
    """Wijkt de lopende verdeling genoeg af van het ideaal om opnieuw te sturen?"""
    for naam in set(huidig) | set(ideaal):
        a, b = float(huidig.get(naam) or 0.0), float(ideaal.get(naam) or 0.0)
        if (a == 0.0) != (b == 0.0):
            return True
        if abs(a - b) > max(HERVERDEEL_MIN_W, HERVERDEEL_FRACTIE * max(abs(a), abs(b))):
            return True
    return False


def samenvatting(units: dict[str, dict]) -> dict:
    """De units samen, zoals één accu: laadstand (gewogen), vermogen, energie."""
    mee = {naam: u for naam, u in units.items() if doet_mee(u)}
    kwh = sum(float(u.get("capaciteit_kwh") or STANDAARD_KWH) for u in mee.values())
    if not mee or kwh <= 0:
        return {"units": len(units), "bereikbaar": 0, "soc": None, "netto_w": None, "laden_w": None,
                "ontladen_w": None, "capaciteit_kwh": None, "beschikbaar_kwh": None, "min_soc": None,
                "max_soc": None, "max_laden_w": 0.0, "max_ontladen_w": 0.0, "temperatuur_c": None,
                "toestand": "onbereikbaar"}
    soc = sum(float(u["soc"]) * float(u.get("capaciteit_kwh") or STANDAARD_KWH) for u in mee.values()) / kwh

    def som(sleutel: str) -> float | None:
        waarden = [u.get(sleutel) for u in mee.values()]
        return None if any(w is None for w in waarden) else float(sum(waarden))

    netto = som("netto_w")
    min_soc = [u["min_soc"] for u in mee.values() if u.get("min_soc") is not None]
    max_soc = [u["max_soc"] for u in mee.values() if u.get("max_soc") is not None]
    temp = [u["temperatuur_c"] for u in mee.values() if u.get("temperatuur_c") is not None]
    toestand = "rust"
    if netto is not None and netto > MIN_UNIT_W / 2:
        toestand = "ontladen"
    elif netto is not None and netto < -MIN_UNIT_W / 2:
        toestand = "laden"
    return {
        "units": len(units),
        "bereikbaar": len(mee),
        "soc": round(soc, 1),
        "netto_w": netto,
        "laden_w": som("laden_w"),
        "ontladen_w": som("ontladen_w"),
        "capaciteit_kwh": round(kwh, 2),
        "beschikbaar_kwh": round(sum(_ruimte_kwh(u, True) for u in mee.values()), 2),
        # De strengste grens telt voor het geheel.
        "min_soc": max(min_soc) if min_soc else None,
        "max_soc": min(max_soc) if max_soc else None,
        "max_laden_w": sum(float(u.get("max_w") or STANDAARD_MAX_W) for u in mee.values()),
        "max_ontladen_w": sum(float(u.get("max_w") or STANDAARD_MAX_W) for u in mee.values()),
        "temperatuur_c": max(temp) if temp else None,
        "toestand": toestand,
    }


def adressen(tekst: Any) -> list[str]:
    """De ingestelde adressen: gescheiden door komma, puntkomma of spatie; zonder dubbelen."""
    if not tekst:
        return []
    uit: list[str] = []
    for deel in str(tekst).replace(";", ",").replace(" ", ",").split(","):
        adres = deel.strip().removeprefix("http://").removeprefix("https://").strip("/")
        if adres and adres not in uit:
            uit.append(adres)
    return uit[:4]
