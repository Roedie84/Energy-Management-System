"""Het berekende airco-vermogen nameten op de P1-meter (v5.265.0).

Ruud 26-11: "Hoe nauwkeurig is nu het airco-verbruik?" Het EMS rekent het
vermogen uit de compressorfrequentie, geleerd van de teller van Daikin zelf.
Er hangt geen eigen meter aan. Wel zit de airco op een eigen fase achter de
P1-meter. Met de hand nagemeten op 26-11 06:30-08:16: 1,54 kWh op de meter
tegen 1,63 kWh berekend (+6 %).

Deze module doet dat elke dag: per blok van tien minuten het gemiddelde
vermogen per fase en de gemiddelde frequentie. Blokken met de compressor uit
geven de rustwaarde van elke fase; blokken met de compressor aan geven wat de
fase boven die rustwaarde trok (rust binnen twee uur ervoor of erna). De fase die het meeste meebeweegt is de fase
van de airco.

Tot v5.273.0 alleen een METING. L-EMS-087 (dagcontrole 03-12, akkoord Ruud):
na 220 blokken over 8 dagen rekende het EMS 8 % te hoog (meter 24,1 W/Hz -
93 W tegen 27,7 W/Hz - 159 W uit de Daikin-teller). Vanaf OMREKENING_MIN_BLOKKEN
blokken over OMREKENING_MIN_DAGEN dagen rekent het EMS met de lijn van de
meter (`meter_omrekening`) en schaalt het de Daikin-teller met
`teller_factor`; zonder genoeg metingen blijft de teller de bron.

Alleen pure functies; de toestand staat in het dagritme (`ritme["ijking"]`),
het lopende blok in een dict die de coordinator vasthoudt.
"""
from __future__ import annotations

import math
import statistics
from datetime import datetime, timedelta

BLOK_MIN = 10
#: Zoveel metingen nodig in een blok (één per ronde van een minuut).
BLOK_MIN_METINGEN = 6
#: Een rustwaarde telt zo lang mee voor een blok met de compressor aan.
RUST_GELDIG_MIN = 120
RUST_MIN_BLOKKEN = 2
RUST_BEWAREN = 36
#: Een blok zonder rustwaarde wacht hooguit zo lang op een rustblok erna.
WACHT_MAX_MIN = 360
WACHT_BEWAREN = 40
BLOKKEN_BEWAREN = 700
#: Een oordeel pas vanaf zoveel blokken met de compressor aan.
OORDEEL_MIN_BLOKKEN = 30
#: Stabiel: de frequentie bewoog binnen het blok hooguit zoveel.
STABIEL_HZ = 10.0
#: De fase moet zo sterk met de frequentie meebewegen (vanaf zoveel blokken).
FASE_SAMENHANG_MIN = 0.5
FASE_SAMENHANG_VANAF = 5
#: L-EMS-087: vanaf zoveel blokken over zoveel dagen rekent het EMS met de meter.
OMREKENING_MIN_BLOKKEN = OORDEEL_MIN_BLOKKEN
OMREKENING_MIN_DAGEN = 4
#: De teller wordt hooguit zoveel bijgesteld (anders klopt er iets anders niet).
TELLER_FACTOR_MIN = 0.7
TELLER_FACTOR_MAX = 1.3


def leeg() -> dict:
    return {"rust": [], "blokken": [], "wacht": []}


def geldig(model) -> dict:
    if not isinstance(model, dict):
        return leeg()
    model.setdefault("rust", [])
    model.setdefault("blokken", [])
    model.setdefault("wacht", [])
    return model


def nieuw_blok(now: datetime) -> dict:
    return {"begin": now.isoformat(), "hz": [], "fasen": [], "storing": False}


def ronde(model: dict, blok: dict, now: datetime, *, hz, fasen_w, storing: bool) -> dict:
    """Een meting erbij; geeft het (eventueel nieuwe) lopende blok terug."""
    model = geldig(model)
    begin = datetime.fromisoformat(blok["begin"])
    if now - begin >= timedelta(minutes=BLOK_MIN):
        _sluit(model, blok, begin)
        blok = nieuw_blok(now)
    if hz is None or not fasen_w or any(w is None for w in fasen_w):
        blok["storing"] = True
        return blok
    blok["hz"].append(float(hz))
    blok["fasen"].append([float(w) for w in fasen_w])
    if storing:
        blok["storing"] = True
    return blok


def _rust_rond(model: dict, begin: datetime, aantal: int) -> list | None:
    """De rustwaarde per fase uit de blokken met de compressor uit binnen
    `RUST_GELDIG_MIN` voor of na dit blok; None bij te weinig."""
    venster = timedelta(minutes=RUST_GELDIG_MIN)
    recent = [
        r["w"] for r in model["rust"]
        if abs(datetime.fromisoformat(r["t"]) - begin) <= venster and len(r["w"]) == aantal
    ]
    if len(recent) < RUST_MIN_BLOKKEN:
        return None
    return [statistics.median(r[i] for r in recent) for i in range(aantal)]


def _boek(model: dict, regel: dict, rust: list) -> None:
    model["blokken"].append({
        "t": regel["t"], "hz": regel["hz"], "stabiel": regel["stabiel"],
        "extra_w": [round(regel["w"][i] - rust[i], 1) for i in range(len(rust))],
    })
    model["blokken"].sort(key=lambda b: b["t"])
    del model["blokken"][:-BLOKKEN_BEWAREN]


def _sluit(model: dict, blok: dict, begin: datetime) -> None:
    if blok.get("storing") or len(blok["hz"]) < BLOK_MIN_METINGEN:
        return
    aantal = len(blok["fasen"][0])
    if any(len(f) != aantal for f in blok["fasen"]):
        return
    gem = [round(statistics.mean(f[i] for f in blok["fasen"]), 1) for i in range(aantal)]
    hz = blok["hz"]
    if max(hz) <= 0:
        model["rust"].append({"t": begin.isoformat(), "w": gem})
        del model["rust"][:-RUST_BEWAREN]
        # blokken die op een rustwaarde wachtten: de compressor liep langer
        # dan `RUST_GELDIG_MIN` aan een stuk
        nog = []
        for regel in model["wacht"]:
            tijd = datetime.fromisoformat(regel["t"])
            rust = _rust_rond(model, tijd, len(regel["w"]))
            if rust is not None:
                _boek(model, regel, rust)
            elif begin - tijd <= timedelta(minutes=WACHT_MAX_MIN):
                nog.append(regel)
        model["wacht"] = nog
        return
    regel = {
        "t": begin.isoformat(),
        "hz": round(statistics.mean(hz), 2),
        "stabiel": (max(hz) - min(hz)) <= STABIEL_HZ and min(hz) > 0,
        "w": gem,
    }
    rust = _rust_rond(model, begin, aantal)
    if rust is not None:
        _boek(model, regel, rust)
    else:
        model["wacht"].append(regel)
        del model["wacht"][:-WACHT_BEWAREN]


def _samenhang(blokken: list, i: int) -> float:
    """Hoe sterk de fase meebeweegt met de frequentie (-1..1)."""
    paren = [(b["hz"], b["extra_w"][i]) for b in blokken if len(b["extra_w"]) > i]
    n = len(paren)
    if n < 3:
        return 0.0
    gx = sum(x for x, _y in paren) / n
    gy = sum(y for _x, y in paren) / n
    sx = sum((x - gx) ** 2 for x, _y in paren)
    sy = sum((y - gy) ** 2 for _x, y in paren)
    if sx <= 0:
        return 1.0      # de frequentie bewoog niet: niets te toetsen
    if sy <= 0:
        return 0.0
    return sum((x - gx) * (y - gy) for x, y in paren) / math.sqrt(sx * sy)


def _fase(blokken: list) -> int | None:
    """De fase van de airco: die het meeste MEER trekt als de compressor
    draait, en duidelijk.

    v5.267.0 (dagcontrole 27-11: na 15 blokken geen fase herkend): een fase
    die juist MINDER trekt telt niet als tegenstem. De accu en de panelen
    zitten op een andere fase; volgt de accu het huis, dan levert die fase
    precies terug wat de airco op zijn eigen fase vraagt. Eerst woog die
    negatieve som even zwaar mee en kwam geen fase er duidelijk bovenuit.
    Met maar een paar blokken beslist de som; vanaf vijf blokken moet de
    fase ook met de frequentie meebewegen."""
    if not blokken:
        return None
    aantal = len(blokken[0]["extra_w"])
    geldig_ = [b for b in blokken if len(b["extra_w"]) == aantal]
    som = [sum(b["extra_w"][i] for b in geldig_) for i in range(aantal)]
    beste = max(range(aantal), key=lambda i: som[i])
    rest = max([som[i] for i in range(aantal) if i != beste and som[i] > 0] or [0.0])
    if som[beste] <= 0 or som[beste] < 3 * rest:
        return None
    if len(geldig_) >= FASE_SAMENHANG_VANAF and _samenhang(geldig_, beste) < FASE_SAMENHANG_MIN:
        return None
    return beste


def overzicht(model, w_per_hz: float | None, basis_w: float | None) -> dict:
    """Wat de meter zegt tegen wat het EMS rekent."""
    model = geldig(model)
    blokken = model["blokken"]
    uit = {
        "blokken": len(blokken),
        "blokken_nodig": OORDEEL_MIN_BLOKKEN,
        "toelichting": (
            "Het berekende airco-vermogen naast de P1-meter gelegd, per blok van "
            f"{BLOK_MIN} minuten. Alleen een meting; de omrekening van het EMS verandert hier niet door."
        ),
    }
    fase = _fase(blokken)
    if fase is None or w_per_hz is None or basis_w is None:
        uit["oordeel"] = "nog geen fase herkend" if blokken else "nog geen metingen"
        return uit
    paren = [(b["hz"], b["extra_w"][fase], bool(b.get("stabiel"))) for b in blokken]
    gemeten = sum(w for _hz, w, _s in paren)
    berekend = sum(max(w_per_hz * hz + basis_w, 0.0) for hz, _w, _s in paren)
    uit.update({
        "fase": fase + 1,
        "dagen": len({b["t"][:10] for b in blokken}),
        "gemeten_kwh": round(gemeten * BLOK_MIN / 60 / 1000, 2),
        "berekend_kwh": round(berekend * BLOK_MIN / 60 / 1000, 2),
    })
    if gemeten > 0:
        uit["afwijking_procent"] = round((berekend / gemeten - 1) * 100, 1)
    stabiel = [(hz, w) for hz, w, s in paren if s]
    if stabiel and sum(w for _hz, w in stabiel) > 0:
        uit["afwijking_stabiel_procent"] = round(
            (sum(max(w_per_hz * hz + basis_w, 0.0) for hz, _w in stabiel) / sum(w for _hz, w in stabiel) - 1) * 100, 1
        )
    n = len(paren)
    gx = sum(hz for hz, _w, _s in paren) / n
    gy = gemeten / n
    noemer = sum((hz - gx) ** 2 for hz, _w, _s in paren)
    if noemer > 0:
        a = sum((hz - gx) * (w - gy) for hz, w, _s in paren) / noemer
        uit["meter_w_per_hz"] = round(a, 1)
        uit["meter_basis_w"] = round(gy - a * gx, 0)
    uit["rekent_w_per_hz"] = round(w_per_hz, 1)
    uit["rekent_basis_w"] = round(basis_w, 0)
    uit["spreiding_w"] = round(math.sqrt(sum((max(w_per_hz * hz + basis_w, 0.0) - w) ** 2 for hz, w, _s in paren) / n), 0)
    uit["oordeel"] = "genoeg metingen" if n >= OORDEEL_MIN_BLOKKEN else "nog te weinig metingen"
    return uit


def _paren(model) -> tuple[int | None, list]:
    model = geldig(model)
    blokken = model["blokken"]
    fase = _fase(blokken)
    if fase is None:
        return None, []
    return fase, [
        (b["hz"], b["extra_w"][fase], b["t"][:10])
        for b in blokken if len(b.get("extra_w") or []) > fase
    ]


def _redelijk(a: float, b: float) -> bool:
    """Dezelfde grenzen als de eigen fit in airco_frequentie."""
    return 10.0 <= a <= 60.0 and a * 16 + b >= 50.0 and 800.0 <= a * 66 + b <= 3500.0


def meter_omrekening(model) -> dict | None:
    """L-EMS-087 (v5.273.0): W per Hz en basis-W zoals de P1-meter ze ziet,
    of None zolang er te weinig metingen zijn, de fase niet herkend is of de
    lijn niet redelijk is."""
    fase, paren = _paren(model)
    if fase is None or len(paren) < OMREKENING_MIN_BLOKKEN:
        return None
    dagen = len({d for _hz, _w, d in paren})
    if dagen < OMREKENING_MIN_DAGEN:
        return None
    n = len(paren)
    gx = sum(hz for hz, _w, _d in paren) / n
    gy = sum(w for _hz, w, _d in paren) / n
    noemer = sum((hz - gx) ** 2 for hz, _w, _d in paren)
    if noemer <= 0:
        return None
    a = sum((hz - gx) * (w - gy) for hz, w, _d in paren) / noemer
    b = gy - a * gx
    if not _redelijk(a, b):
        return None
    return {"w_per_hz": a, "basis_w": b, "fase": fase + 1, "blokken": n, "dagen": dagen}


def teller_factor(model, w_per_hz: float | None, basis_w: float | None) -> float | None:
    """L-EMS-087: meter gedeeld door wat de omrekening uit de Daikin-teller
    voor dezelfde blokken geeft. Daarmee wordt het uurverbruik uit de teller
    bijgesteld. None zolang `meter_omrekening` er niet is."""
    if w_per_hz is None or basis_w is None or meter_omrekening(model) is None:
        return None
    _fase_, paren = _paren(model)
    gemeten = sum(w for _hz, w, _d in paren)
    berekend = sum(max(w_per_hz * hz + basis_w, 0.0) for hz, _w, _d in paren)
    if gemeten <= 0 or berekend <= 0:
        return None
    return max(TELLER_FACTOR_MIN, min(TELLER_FACTOR_MAX, gemeten / berekend))
