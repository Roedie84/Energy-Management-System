"""Automatische airco-sturing voor de woonkamer - de besluitregels (v5.27).

Gevraagd: "Ik wil dat het EMS al wel geschikt wordt voor automatische airco
sturing, echter nog niet actief (dus met aan/uit-knop)." En: "voor zowel
stand aan als uit kunnen zien wat de besluitvorming van het EMS zou zijn,
zodat ik hier al met jou over kan sparren."

Dus: elke ronde een BESLUIT, met de redenen erbij, ook als de knop uit
staat. Alleen met de knop aan wordt het uitgevoerd.

Het economische argument staat al in het verwarmingsadvies (v5.14):
warmte uit gas kost gasprijs / 8,8 per kWh, uit de airco stroomprijs / COP,
dus de cv wint pas boven een stroomprijs van gasprijs / 8,8 x COP. De COP
komt uit `slimme_bronnen.cop_bij`: de algemene lijn (3,0 bij 0 °C), of
sinds v5.59 de fabrieksopgave bij 7 °C als die is ingesteld. Zolang de
airco de woonkamer op temperatuur houdt, slaat de cv-thermostaat niet aan.

Geen rooster: "ik heb een standaard werkweek maar mijn vrouw en dochter
niet". De bestaande aanwezigheidsdetectie (bewegingssensoren, lampen, tv)
ziet wie er thuis is - wie dat ook is.

Alleen de woonkamer: "de airco in de slaapkamer verwarmt sowieso nooit."

Zuivere functies, zonder Home Assistant: los te toetsen en samen bij te
sturen.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import math
import statistics
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

from .const import AIRCO_OCHTEND_MIN_KANS

# "Meer kans dan niet": vanaf deze kans telt een temperatuur als het moment
# waarop jullie de airco op verwarmen zetten.
KANS_MEER_DAN_NIET_PROCENT = 50.0


def een_decimaal(temp_c: float) -> float:
    """Een temperatuur op één decimaal, de helft naar boven (v5.60).

    Zoals de sensor de woonkamertemperatuur toont. Niet met Pythons
    `round`: die rondt een exacte helft naar het even cijfer af
    (round(19.25, 1) == 19.2), waardoor 19,25 °C in bakje 19,0 viel in
    plaats van 19,5. Via de decimale schrijfwijze, zodat 19.25 ook echt
    als 19,25 telt en niet als 19,2499999...
    """
    return float(
        Decimal(repr(float(temp_c))).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    )


def temperatuurbakje(temp_c: float, bakgrootte_c: float = 0.5) -> str:
    """Het bakje waarin een woonkamertemperatuur valt (v5.58, v5.60).

    Sinds v5.60 per halve graad (LIVING_ROOM_TEMP_BUCKET_SIZE_C = 0,5, besluit
    Ruud 9 oktober 2026): de dichtstbijzijnde halve graad, de helft naar
    boven.

    Eerst op één decimaal (`een_decimaal`), zoals de sensor de temperatuur
    toont, zodat de leerstap en de sensor nooit een ander bakje kiezen. Dan
    naar de dichtstbijzijnde halve graad, een exacte helft (x,25 / x,75)
    naar boven:

        18,75-19,24 °C  ->  bakje "19.0"   (getoond: 18,8 tot en met 19,2)
        19,25-19,74 °C  ->  bakje "19.5"   (getoond: 19,3 tot en met 19,7)

    Dus 18,8 -> 19,0; 18,7 -> 18,5; 19,2 -> 19,0; 19,3 -> 19,5.

    Sleutels zijn tekst met één decimaal: "19.0", "19.5". Gerekend met
    Decimal, zodat er geen 19.499999 of 0.1-ruis in een sleutel komt. Met
    bakgrootte_c = 1.0 is het de indeling van v5.58 (hele graden).
    """
    t = Decimal(repr(een_decimaal(temp_c)))
    b = Decimal(repr(float(bakgrootte_c)))
    bakje = (t / b + Decimal("0.5")).to_integral_value(rounding=ROUND_FLOOR) * b
    return str(float(bakje))


def bakje_label(sleutel) -> str:
    """Hoe een bakje op het dashboard staat: "19.5" -> "19,5 °C" (v5.60)."""
    try:
        return f"{float(sleutel):.1f}".replace(".", ",") + " °C"
    except (TypeError, ValueError):
        return "—"


def aanzettemperatuur(bakjes: dict) -> float | None:
    """De hoogste temperatuur waarbij jullie de airco op verwarmen zetten.

    Uit de bestaande leercurve (`get_airco_kansen_per_bakje`): per bakje
    (sinds v5.60 een halve graad, dus ook 19,5 kan het antwoord zijn) de
    kans dat de airco binnen een uur aangaat, en in welke richting. Alleen
    bakjes met genoeg metingen, richting "verwarmen" en meer kans dan niet.
    None zolang dat nog nooit gezien is. De besluittekst toont hem met één
    decimaal (v5.60), anders verscheen 19,5 als 20.
    """
    kandidaten = []
    for sleutel, bakje in (bakjes or {}).items():
        if not bakje.get("voldoende_data"):
            continue
        if bakje.get("richting") != "verwarmen":
            continue
        if (bakje.get("probability_percent") or 0.0) < KANS_MEER_DAN_NIET_PROCENT:
            continue
        try:
            kandidaten.append(float(sleutel))
        except (TypeError, ValueError):
            continue
    if kandidaten:
        return max(kandidaten)
    return aanzettemperatuur_uit_momenten(bakjes)


# v5.134.0: vanaf zoveel keer zelf aangezet telt de aanzettemperatuur.
AANZET_MIN_KEER = 5
# ...en het is de temperatuur waaronder zo'n deel van die keren viel.
AANZET_DEEL = 0.75


def aanzettemperatuur_uit_momenten(bakjes: dict) -> float | None:
    """De aanzettemperatuur uit de keren dat jullie de airco aanzetten (v5.134.0).

    26-10: de kans per bakje haalde nooit 50%. Het huis is vaak 17-19 °C
    terwijl niemand thuis is, iedereen slaapt of de cv loopt; per halve graad
    ging de airco in 5-15% van de uren aan, dus bleef de aanzettemperatuur
    leeg. Nu, als de kans nergens boven de helft komt: de temperatuur waaronder
    3 van de 4 keer viel dat jullie hem op verwarmen zetten (de bakjes met
    richting verwarmen; het aantal keer = kans x metingen). Pas vanaf
    `AANZET_MIN_KEER` keer. Op 26-10: 12 keer tussen 16,5 en 20,5 °C -> 19,0.
    """
    momenten: list[float] = []
    for sleutel, bakje in (bakjes or {}).items():
        if bakje.get("richting") != "verwarmen":
            continue
        try:
            temp = float(sleutel)
            keer = round(float(bakje.get("probability_percent") or 0) * int(bakje.get("sample_count") or 0) / 100)
        except (TypeError, ValueError):
            continue
        momenten.extend([temp] * keer)
    if len(momenten) < AANZET_MIN_KEER:
        return None
    momenten.sort()
    return momenten[max(0, math.ceil(AANZET_DEEL * len(momenten)) - 1)]


def gewenste_temperatuur(setpunten: list, minimaal: int) -> float | None:
    """De temperatuur waarop jullie de airco zetten als hij verwarmt: de
    mediaan van wat jullie zelf kozen. None zolang er te weinig keuzes zijn."""
    waarden = [float(s) for s in (setpunten or []) if s is not None]
    if len(waarden) < minimaal:
        return None
    return round(statistics.median(waarden), 1)


# v5.171.0 (L-EMS-057): tot dit moment (minuten na middernacht) geldt de
# nachtrust; gelijk aan het begin van het ochtendvenster in `airco_ritme`.
NACHTRUST_TOT_MIN = 4 * 60


def in_nachtrust(minuut_nu: int, uit_om_min: int | None, tot_min: int = NACHTRUST_TOT_MIN) -> bool:
    """Valt dit moment tussen de vaste uit en het ochtendvenster? (v5.171.0)

    L-EMS-057: het gewone besluit had geen klok. Met iemand 'thuis' en onder
    de aanzettemperatuur werd het om 23:25 en 01:08 gewoon 'verwarmen' (31-10
    t/m 02-11, n=3 nachten; knop uit, dus niets uitgevoerd). Van de vaste uit
    (`airco_uit_om`, 22:00) tot `tot_min` (04:00) dus geen verwarmen uit het
    gewone besluit. Over middernacht heen; zonder uittijd geen nachtrust.
    """
    if uit_om_min is None or uit_om_min == tot_min:
        return False
    if uit_om_min > tot_min:
        return minuut_nu >= uit_om_min or minuut_nu < tot_min
    return uit_om_min <= minuut_nu < tot_min


#: v5.234.0 (Ruud 14-11: "Eigenlijk wil ik niet meer uitschakelen bij
#: afwezigheid"): 14-11 ging hij om 12:19 uit en om 12:43 weer aan, en na
#: thuiskomst wachtte het EMS tot onder de aanzettemperatuur. False = een airco
#: die verwarmt blijft aan als iedereen weg is; de vaste uit (22:00) en
#: 'iedereen slaapt' blijven. Daarmee vervallen kort-weg (v5.69) en uit of
#: 18 °C vasthouden (v5.199.0) zolang dit False is.
AIRCO_UIT_BIJ_WEG = False
# v5.277.0 (Ruud 06-12: "Haal er maar uit"): de airco gaat niet meer uit, en
# blijft niet meer uit, omdat gas op dat moment goedkoper verwarmt. De cv is
# oud en analoog: die neemt het niet vanzelf over, dus koelde de woonkamer af
# (03-12 07:45 uit bij een stroomprijs boven het omslagpunt). Het advies
# zelf blijft in de cockpit staan; het stuurt alleen niet meer.
AIRCO_UIT_BIJ_GAS_GOEDKOPER = False


def _reden_bij_advies(advies: str | None) -> list[str]:
    """De uitlegregel bij de prijsvergelijking met gas (stuurt niet meer)."""
    if advies == "airco":
        return ["de airco is goedkoper dan gas"]
    if advies is None:
        return []
    return ["gas is nu goedkoper, maar daarvoor gaat de airco niet uit (de cv neemt het niet over)"]


def vaste_stap_voorbij(sinds: datetime | None, nu: datetime, stappen_min) -> bool:
    """v5.280.0 (Ruud 08-12: "Alleen 2"): is er sinds `sinds` een vaste stap
    van de airco voorbijgekomen (bijvoorbeeld 16:00 naar het dagdoel of de
    vaste uit)? Dan houdt zelf bedienen op en neemt het EMS het weer over.

    `stappen_min` zijn minuten na middernacht (lokale tijd van `nu`); een
    stap precies op het moment van zelf bedienen telt niet, een stap op `nu`
    wel. Ook stappen op tussenliggende dagen tellen.
    """
    if sinds is None:
        return False
    stappen = sorted({int(m) for m in stappen_min if m is not None and 0 <= int(m) < 24 * 60})
    if not stappen or nu <= sinds:
        return False
    if sinds.tzinfo is not None and nu.tzinfo is not None:
        sinds = sinds.astimezone(nu.tzinfo)
    dag = sinds.date()
    while dag <= nu.date():
        for m in stappen:
            moment = datetime(dag.year, dag.month, dag.day, m // 60, m % 60, tzinfo=nu.tzinfo)
            if sinds < moment <= nu:
                return True
        dag += timedelta(days=1)
    return False


def advies_voor_sturing(advies: str | None) -> str | None:
    """Het verwarmingsadvies zoals de airco-sturing het meeweegt.

    Zolang `AIRCO_UIT_BIJ_GAS_GOEDKOPER` uit staat telt de prijsvergelijking
    met gas niet mee (ook niet als er even geen prijs is): de airco is dan
    altijd de warmtebron.
    """
    return advies if AIRCO_UIT_BIJ_GAS_GOEDKOPER else "airco"


def besluit(
    *,
    woonkamer_c: float | None,
    aanwezigheid: str | None,
    aanzet_c: float | None,
    doel_c: float | None,
    advies: str | None,
    handmatig: bool,
    airco_stand: str | None,
    door_ems_aan: bool,
    setpunten_gezien: int,
    setpunten_nodig: int,
    vooruit: dict | None = None,
    nachtrust: bool = False,
    ochtend: dict | None = None,
) -> dict:
    """Wat het EMS met de woonkamer-airco zou doen, en waarom.

    Volgorde van voorrang:
    1. geen meting                       -> niets
    2. jullie bedienen hem zelf          -> niets, tot de volgende vaste stap
                                            (v5.280.0) of de aanwezigheid verandert
    3. nog niet geleerd wanneer of waarop -> niets ("leert nog")
    4. niemand thuis, of iedereen slaapt -> uit, als het EMS hem aanzette
    5. gas is nu goedkoper               -> sinds v5.277.0 geen reden meer
       (alleen nog met AIRCO_UIT_BIJ_GAS_GOEDKOPER: uit, als het EMS hem aanzette)
    6. kouder dan de aanzettemperatuur   -> verwarmen tot de gewenste temperatuur
    7. over een uur kouder dan de aanzettemperatuur volgens een projectie
       die nauwkeurig genoeg is (v5.64)  -> vooruit verwarmen
    8. anders                            -> niets

    Sinds v5.171.0 (L-EMS-057): met `nachtrust` (tussen de vaste uit en het
    ochtendvenster, zie `in_nachtrust`) worden 6 en 7 "niets". Handmatig gaat
    nog steeds voor; het uitzetten om 22:00 doet de bedtijdregel.

    Het EMS zet de airco alleen UIT als het hem zelf AANzette; wat een mens
    aanzette, laat het staan.

    v5.177.0 (A16, L-EMS-063): `ochtend` = {"kans", "keer", "ochtenden"} uit
    het dagritme voor deze dagsoort, alleen in het ochtendvenster. Onder
    AIRCO_OCHTEND_MIN_KANS worden 6 en 7 "niets": kouder dan de
    aanzettemperatuur is 's ochtends geen reden als jullie hem dan zelden
    aanzetten. Overdag en 's avonds verandert er niets.
    """
    redenen: list[str] = []

    def uit_of_niets(reden: str) -> dict:
        redenen.append(reden)
        if door_ems_aan and airco_stand == "heat":
            return _uitkomst("uit", "Uitzetten: " + reden, redenen, doel_c, aanzet_c)
        return _uitkomst("niets", reden[0].upper() + reden[1:] + ".", redenen, doel_c, aanzet_c)

    if woonkamer_c is None:
        redenen.append("geen woonkamertemperatuur gemeten")
        return _uitkomst("niets", "Geen woonkamertemperatuur - niets doen.", redenen, doel_c, aanzet_c)
    redenen.append(f"woonkamer {woonkamer_c:.1f} °C")
    if handmatig:
        redenen.append("iemand bedient de airco zelf")
        return _uitkomst(
            "niets",
            "Jullie bedienen de airco zelf; het EMS blijft eraf tot de "
            "volgende vaste stap of tot de aanwezigheid verandert.",
            redenen, doel_c, aanzet_c,
        )
    if aanzet_c is None:
        redenen.append("nog nooit gezien bij welke temperatuur jullie gaan verwarmen")
        return _uitkomst(
            "niets",
            "Leert nog: het EMS heeft nog niet gezien bij welke temperatuur "
            "jullie de airco op verwarmen zetten.",
            redenen, doel_c, aanzet_c,
        )
    redenen.append(f"jullie zetten hem op verwarmen onder {aanzet_c:.1f} °C")
    if doel_c is None:
        redenen.append(
            f"gewenste temperatuur nog niet geleerd ({setpunten_gezien} van "
            f"{setpunten_nodig} keer gezien)"
        )
        return _uitkomst(
            "niets",
            "Leert nog: nog niet genoeg keer gezien op welke temperatuur "
            "jullie de airco zetten.",
            redenen, doel_c, aanzet_c,
        )
    redenen.append(f"gewenste temperatuur {doel_c:.1f} °C")
    if aanwezigheid != "thuis":
        stand = {"weg": "niemand thuis", "slaapt": "iedereen slaapt"}.get(
            aanwezigheid or "", "aanwezigheid onbekend"
        )
        if aanwezigheid == "weg" and not AIRCO_UIT_BIJ_WEG:
            # v5.234.0 (Ruud 14-11): niet meer uit bij afwezigheid. Een airco
            # die al verwarmt blijft aan; aanzetten doet het EMS dan niet.
            redenen.append(stand)
            if door_ems_aan and airco_stand == "heat":
                redenen.append("de airco blijft aan tot jullie terug zijn")
                return _uitkomst(
                    "niets", "Niemand thuis: de airco blijft aan.", redenen, doel_c, aanzet_c
                )
            return _uitkomst("niets", "Niemand thuis.", redenen, doel_c, aanzet_c)
        return uit_of_niets(stand)
    redenen.append("er is iemand thuis")
    if advies != "airco" and AIRCO_UIT_BIJ_GAS_GOEDKOPER:
        return uit_of_niets("gas is nu goedkoper dan de airco")
    redenen.extend(_reden_bij_advies(advies))
    if nachtrust:
        redenen.append("nachtrust: na de vaste uit en vóór 04:00 niet verwarmen")
        return _uitkomst(
            "niets",
            "Nachtrust: tussen de vaste uit en 04:00 verwarmt het EMS niet.",
            redenen, doel_c, aanzet_c,
        )
    if (ochtend or {}).get("kans") is not None and ochtend["kans"] < AIRCO_OCHTEND_MIN_KANS:
        zin = (
            f"jullie zetten hem 's ochtends zelden aan ({ochtend.get('keer', 0)} van "
            f"{ochtend.get('ochtenden', 0)} ochtenden)"
        )
        redenen.append(zin)
        return _uitkomst("niets", zin[0].upper() + zin[1:] + ".", redenen, doel_c, aanzet_c)
    if woonkamer_c < aanzet_c:
        if airco_stand == "heat":
            return _uitkomst("niets", "De airco verwarmt al.", redenen, doel_c, aanzet_c)
        return _uitkomst(
            "verwarmen",
            f"Verwarmen tot {doel_c:.1f} °C: het is {woonkamer_c:.1f} °C, "
            f"onder de {aanzet_c:.1f} °C waarbij jullie hem aanzetten.",
            redenen, doel_c, aanzet_c,
        )
    verwacht_c = (vooruit or {}).get("verwacht_c")
    if verwacht_c is not None and verwacht_c < aanzet_c:
        wind = (vooruit or {}).get("wind")
        redenen.append(
            f"over een uur naar verwachting {verwacht_c:.1f} °C"
            + (f" (wind {wind})" if wind else "")
        )
        if airco_stand == "heat":
            return _uitkomst("niets", "De airco verwarmt al.", redenen, doel_c, aanzet_c)
        return _uitkomst(
            "verwarmen",
            f"Vooruit verwarmen tot {doel_c:.1f} °C: nu {woonkamer_c:.1f} °C, over "
            f"een uur naar verwachting {verwacht_c:.1f} °C - onder de "
            f"{aanzet_c:.1f} °C waarbij jullie hem aanzetten.",
            redenen, doel_c, aanzet_c,
        )
    if (vooruit or {}).get("reden"):
        redenen.append(vooruit["reden"])
    elif verwacht_c is not None:
        redenen.append(f"over een uur naar verwachting {verwacht_c:.1f} °C")
    return _uitkomst(
        "niets",
        f"Warm genoeg: {woonkamer_c:.1f} °C, niet onder de {aanzet_c:.1f} °C.",
        redenen, doel_c, aanzet_c,
    )


def _uitkomst(actie, tekst, redenen, doel_c, aanzet_c) -> dict:
    return {
        "actie": actie,
        "tekst": tekst,
        "redenen": list(redenen),
        "redenen_tekst": " · ".join(redenen),
        "doel_c": doel_c,
        "aanzet_c": aanzet_c,
    }


# --- v5.66: voorverwarmen op goedkope stroom ---------------------------------

BUFFER_C = 0.5
BUFFER_VOORUIT_UREN = 3
BUFFER_MIN_VERSCHIL_EUR = 0.05
BUFFER_VERHOUDING = 0.8


def buffer(doel_c: float | None, prijs_nu: float | None, komende: list) -> dict:
    """Het huis als warmtebuffer (v5.66, gevraagd: "voorverwarmen op goedkope
    stroom").

    `komende`: de prijzen van de komende `BUFFER_VOORUIT_UREN` uur, na dit
    kwartier. Komt er een duur blok aan en is het nu duidelijk goedkoper
    (minstens 5 cent en hoogstens 80% van de duurste), dan een halve graad
    hoger: de kamer slaat warmte op voor straks. Is het nu juist het dure
    blok (de goedkoopste komende prijs is minstens 5 cent en 20% lager), dan
    een halve graad lager: de opgeslagen warmte opmaken en stoken als het
    weer goedkoop is. Daartussen: het gewone doel.

    Altijd binnen een halve graad van wat jullie zelf kiezen.
    """
    if doel_c is None or prijs_nu is None or not komende:
        return {"doel_c": doel_c, "reden": None}
    duurst = max(komende)
    goedkoopst = min(komende)
    if duurst - prijs_nu >= BUFFER_MIN_VERSCHIL_EUR and prijs_nu <= duurst * BUFFER_VERHOUDING:
        return {
            "doel_c": round(doel_c + BUFFER_C, 1),
            "reden": (
                f"voorverwarmen: nu {prijs_nu * 100:.0f} ct, straks tot "
                f"{duurst * 100:.0f} ct - een halve graad warmer"
            ),
        }
    if prijs_nu - goedkoopst >= BUFFER_MIN_VERSCHIL_EUR and goedkoopst <= prijs_nu * BUFFER_VERHOUDING:
        return {
            "doel_c": round(doel_c - BUFFER_C, 1),
            "reden": (
                f"duur kwartier: nu {prijs_nu * 100:.0f} ct, straks "
                f"{goedkoopst * 100:.0f} ct - een halve graad lager"
            ),
        }
    return {"doel_c": doel_c, "reden": None}


# --- v5.77: een raam open = de airco nooit aan -------------------------------


def ramen(toestanden: list) -> dict:
    """Welke ramen open staan, en welke onbekend zijn (v5.77).

    `toestanden`: (naam, toestand) per raamsensor. "on" is open - ook de
    ventilatiestand. "unknown"/"unavailable"/None telt NIET als open (een
    kapotte sensor mag de airco niet blokkeren), maar wordt wel genoemd.
    """
    open_, onbekend = [], []
    for naam, toestand in toestanden or []:
        if toestand == "on":
            open_.append(naam)
        elif toestand not in ("off",):
            onbekend.append(naam)
    return {"open": open_, "onbekend": onbekend}


# --- v5.195.0: niet kort schakelen ------------------------------------------
#
# Ruud 09-11: "Dat korte schakelen (15:22 - 15:43) is niet goed voor de airco,
# dus niet meer voor laten komen." Wat het EMS zelf schakelde, blijft minstens
# zo lang zo staan. Een open raam gaat voor (die regel komt erna).

AIRCO_MIN_AAN_MIN = 30
AIRCO_MIN_UIT_MIN = 30


def niet_kort_schakelen(uit: dict, laatst: tuple | None, nu) -> dict:
    """Houdt een EMS-schakeling tegen die te snel op de vorige volgt.

    `laatst` = (actie, moment) van de laatste keer dat het EMS de airco aan
    ("verwarmen") of uit zette, of None."""
    actie = uit.get("actie")
    if actie not in ("verwarmen", "uit") or not laatst:
        return uit
    vorige, moment = laatst
    if vorige == actie or moment is None:
        return uit
    minimaal = AIRCO_MIN_AAN_MIN if vorige == "verwarmen" else AIRCO_MIN_UIT_MIN
    verstreken = (nu - moment).total_seconds() / 60
    if verstreken >= minimaal:
        return uit
    nog = max(1, round(minimaal - verstreken))
    if actie == "uit":
        reden = f"pas {verstreken:.0f} min aan: minstens {minimaal} min aan laten"
        tekst = f"Blijft nog {nog} min aan: niet kort schakelen."
    else:
        reden = f"pas {verstreken:.0f} min uit: minstens {minimaal} min uit laten"
        tekst = f"Gaat op zijn vroegst over {nog} min weer aan: niet kort schakelen."
    redenen = list(uit.get("redenen") or []) + [reden]
    return dict(uit, actie="niets", tekst=tekst, redenen=redenen,
                redenen_tekst=" · ".join(redenen), kort_schakelen=True)


def raam_open(
    uit: dict,
    raam: dict,
    *,
    airco_stand: str | None,
    door_ems_aan: bool,
    open_sinds_s: float | None = None,
    uitstel_s: float = 0,
) -> dict:
    """Het besluit met de ramen erbij (v5.77, Ruud 10-10).

    Na alle andere stappen (gewoon besluit, dagritme, thuiskomst,
    voorverwarmen), zodat geen enkele weg de airco aanzet of een hoger doel
    zet terwijl een raam open is. Staat de airco aan door het EMS, dan zet het
    EMS hem uit - net als de Home Assistant-automatisering die hetzelfde doet;
    beide zetten hem uit, dus er is geen gevecht. Een "uit" (bijvoorbeeld de
    vaste uittijd van 22:00) blijft staan.
    """
    redenen = list(uit.get("redenen") or [])
    if raam.get("onbekend"):
        redenen.append("raamsensor onbekend (telt niet als open): " + ", ".join(raam["onbekend"]))
    if not raam.get("open"):
        if redenen == list(uit.get("redenen") or []):
            return uit
        return dict(uit, redenen=redenen, redenen_tekst=" · ".join(redenen))
    reden = "raam open: " + ", ".join(raam["open"])
    redenen.append(reden)
    nieuw = dict(uit, redenen=redenen, redenen_tekst=" · ".join(redenen), raam_open=True)
    if uit.get("actie") == "uit":
        return nieuw
    if door_ems_aan and airco_stand == "heat":
        # v5.78 (Ruud 10-10 16:31): pas uit als het raam `uitstel_s` open is,
        # gelijk met de HA-automatisering (5 min). Aanzetten blijft geblokkeerd.
        if open_sinds_s is not None and open_sinds_s < uitstel_s:
            nog = max(1, round((uitstel_s - open_sinds_s) / 60))
            nieuw.update(actie="niets", tekst=f"Raam open: de airco gaat over {nog} min uit.")
        else:
            nieuw.update(actie="uit", tekst="Uitzetten: " + reden + ".")
    else:
        nieuw.update(actie="niets", tekst="Niet aanzetten: " + reden + ".")
    return nieuw


# --- v5.132.0: verwarmen op zonoverschot ------------------------------------


def verwarm_op_zonoverschot(
    uit: dict,
    *,
    woonkamer_c: float | None,
    aanwezigheid: str | None,
    overschot_minuten: float | None,
    airco_stand: str | None,
    zon_aan: bool,
    handmatig: bool,
    onder_c: float,
    doel_c: float,
    minuten_nodig: float,
) -> tuple[dict, bool]:
    """Het besluit met verwarmen op zonoverschot erbij (v5.132.0, Ruud 26-10).

    `overschot_minuten`: hoe lang de accu al vol is met genoeg overschot (None
    als dat nu niet zo is). `zon_aan`: het EMS zette de airco om die reden aan
    en hij verwarmt nog. Geeft het besluit en de nieuwe `zon_aan` terug.

    Aan: woonkamer onder `onder_c`, iemand thuis, overschot lang genoeg, niet
    zelf bediend en de airco verwarmt nog niet. Dan tot `doel_c`, en aan tot die
    temperatuur gehaald is - ook als de zon wegvalt (gekozen door Ruud). Daarna
    uit. Werkt los van de knop Airco automaat (`altijd`).
    """
    if handmatig:
        return uit, False
    if zon_aan:
        if woonkamer_c is not None and woonkamer_c >= doel_c:
            redenen = list(uit.get("redenen") or []) + [f"zonverwarmen klaar: {woonkamer_c:.1f} °C"]
            return dict(
                uit, actie="uit", altijd=True, zon=True, redenen=redenen,
                redenen_tekst=" · ".join(redenen),
                tekst=f"Uitzetten: {doel_c:.0f} °C gehaald met verwarmen op zonoverschot.",
            ), False
        if uit.get("actie") == "uit":
            uit = dict(uit, actie="niets", tekst=(
                f"Verwarmt op zonoverschot tot {doel_c:.0f} °C; blijft aan tot die temperatuur."
            ))
        return dict(uit, zon=True), True
    if (
        woonkamer_c is None or woonkamer_c >= onder_c or aanwezigheid != "thuis"
        or airco_stand == "heat" or overschot_minuten is None
        or overschot_minuten < minuten_nodig
    ):
        return uit, False
    redenen = list(uit.get("redenen") or []) + [
        f"accu vol en zonoverschot sinds {overschot_minuten:.0f} min",
    ]
    return dict(
        uit, actie="verwarmen", altijd=True, zon=True, doel_c=doel_c,
        basis_doel_c=doel_c, redenen=redenen, redenen_tekst=" · ".join(redenen),
        tekst=(
            f"Verwarmen op zonoverschot tot {doel_c:.0f} °C: accu vol, zon over en "
            f"woonkamer {woonkamer_c:.1f} °C (onder {onder_c:.0f} °C)."
        ),
    ), True


# --- v5.199.0: bij langere afwezigheid uit of vasthouden op 18 °C ----------
#
# Ruud 09-11: "bij langere afwezigheid de temperatuur wat lager zetten tot
# terugkomst?" - akkoord op: het EMS rekent uit wat goedkoper is. Uit laat het
# huis verder afkoelen (minder warmteverlies, maar meer opwarmen bij
# thuiskomst, tegen de prijs van dat moment); vasthouden op 18 °C verwarmt een
# beetje tijdens de afwezigheid (tegen de prijzen van dan) en minder bij
# thuiskomst. De keuze wordt één keer per afwezigheid gemaakt; de
# half-uur-regel tegen kort schakelen blijft gelden.

#: De temperatuur waarop het EMS het huis vasthoudt als dat goedkoper is.
AIRCO_WEG_VAST_C = 18.0
#: v5.235.0 (akkoord Ruud 14-11): na zoveel minuten afwezigheid gaat een airco
#: die aan bleef (v5.234.0) terug naar AIRCO_WEG_VAST_C.
AIRCO_WEG_TERUGZETTEN_NA_MIN = 120
#: Afkoeling van de woonkamer per uur per °C verschil met buiten (gemeten
#: 08/09-11: 21 -> 16,5 °C in een nacht).
AIRCO_WEG_AFKOEL_PER_UUR = 0.042
#: Vasthouden moet minstens zoveel goedkoper zijn (EUR) om te kiezen.
AIRCO_WEG_MIN_VOORDEEL_EUR = 0.02


def weg_keuze(
    *,
    binnen_c: float | None,
    buiten_c: float | None,
    doel_c: float | None,
    tempo_c_per_uur: float | None,
    uren_weg: float | None,
    kost_vast: float | None,
    kost_terug: float | None,
    vast_c: float = AIRCO_WEG_VAST_C,
    afkoel_per_uur: float = AIRCO_WEG_AFKOEL_PER_UUR,
    houd_w_graad: float | None = None,
    vermogen_kw: float | None = None,
) -> dict:
    """Uit of vasthouden op `vast_c` tot de verwachte thuiskomst.

    `kost_vast` / `kost_terug`: wat een uur verwarmen op vol vermogen kost
    (EUR) tijdens de afwezigheid (gemiddeld) en bij thuiskomst. Ontbreekt er
    iets, dan "uit" (zoals het altijd ging)."""
    def _uit(reden: str) -> dict:
        return {"keuze": "uit", "reden": reden, "kosten_uit_eur": None, "kosten_vast_eur": None}

    if None in (binnen_c, buiten_c, doel_c, tempo_c_per_uur, uren_weg, kost_vast, kost_terug):
        return _uit("te weinig gegevens om te vergelijken")
    if tempo_c_per_uur <= 0 or uren_weg <= 0:
        return _uit("te weinig gegevens om te vergelijken")
    if doel_c <= vast_c + 0.25 or buiten_c >= vast_c:
        return _uit(f"vasthouden op {vast_c:.0f} °C heeft hier geen zin")
    k = afkoel_per_uur
    # Uit: afkoelen naar buiten toe, bij thuiskomst opwarmen.
    eind_uit = buiten_c + (binnen_c - buiten_c) * math.exp(-k * uren_weg)
    kosten_uit = max(0.0, doel_c - eind_uit) / tempo_c_per_uur * kost_terug
    # Vasthouden: eerst afkoelen tot vast_c, dan het verlies bijverwarmen.
    if binnen_c > vast_c:
        tot_vast = math.log((binnen_c - buiten_c) / (vast_c - buiten_c)) / k
    else:
        tot_vast = 0.0
    uren_vast = max(0.0, uren_weg - tot_vast)
    bijverwarmen = uren_vast * k * (vast_c - buiten_c) / tempo_c_per_uur
    if binnen_c < vast_c:
        bijverwarmen += (vast_c - binnen_c) / tempo_c_per_uur
    eind_vast = max(vast_c, eind_uit)
    kosten_houden = bijverwarmen * kost_vast
    if houd_w_graad is not None and vermogen_kw:
        # v5.200.0: gemeten - wat vasthouden per graad verschil met buiten
        # echt kost (lage frequentie, pauzes meegeteld), tegen de kWh-prijs.
        kosten_houden = (
            uren_vast * houd_w_graad * (vast_c - buiten_c) / 1000 * (kost_vast / vermogen_kw)
            + (max(0.0, vast_c - binnen_c) / tempo_c_per_uur * kost_vast)
        )
    kosten_vast = kosten_houden + max(0.0, doel_c - eind_vast) / tempo_c_per_uur * kost_terug
    uit = {
        "kosten_uit_eur": round(kosten_uit, 3),
        "kosten_vast_eur": round(kosten_vast, 3),
        "eind_uit_c": round(eind_uit, 1),
    }
    if uren_vast <= 0:
        return dict(uit, keuze="uit", reden=f"het huis koelt niet af tot {vast_c:.0f} °C voor jullie terug zijn")
    if kosten_vast + AIRCO_WEG_MIN_VOORDEEL_EUR <= kosten_uit:
        return dict(uit, keuze="vast", reden=(
            f"vasthouden op {vast_c:.0f} °C is goedkoper "
            f"(€ {kosten_vast:.2f} tegen € {kosten_uit:.2f} voor uit)"
        ))
    return dict(uit, keuze="uit", reden=(
        f"uit is goedkoper (€ {kosten_uit:.2f} tegen € {kosten_vast:.2f} voor "
        f"vasthouden op {vast_c:.0f} °C)"
    ))


def wacht_op_beneden(
    uit: dict,
    *,
    ochtend: bool,
    airco_verwarmt: bool,
    ingesteld: bool,
    beneden_gezien: bool,
    vaste_ochtend: bool,
) -> dict:
    """'s Ochtends de airco pas aanzetten na beweging beneden (v5.282.0).

    Ruud 12-12: "Waarom ging de airco vanmorgen aan?" - een wc-bezoek boven
    om 06:49 beeindigde de nacht en de airco ging verwarmen, terwijl er tot
    07:20 niemand beneden kwam. Alleen het AANZETTEN 's ochtends wacht; een
    airco die al verwarmt, uitzetten, en een ingestelde werkdagochtend
    (die juist vooraf opwarmt) blijven zoals ze waren. Zonder ingestelde
    sensoren beneden verandert er niets.
    """
    if (
        not ingesteld
        or not ochtend
        or airco_verwarmt
        or vaste_ochtend
        or beneden_gezien
        or uit.get("actie") != "verwarmen"
    ):
        return uit
    redenen = list(uit.get("redenen") or []) + ["nog geen beweging beneden"]
    return dict(
        uit,
        actie="niets",
        redenen=redenen,
        redenen_tekst=" · ".join(redenen),
        tekst="Er is boven iemand wakker, maar nog niemand beneden; de airco wacht tot er beneden beweging is.",
    )
