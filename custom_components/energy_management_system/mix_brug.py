"""Een of twee SolarFlow Mix-units lokaal aansturen: de brug naar de units (v5.275.0).

`mix_lokaal` rekent; deze module leest de units elke 2 seconden uit
(`GET /properties/report`), stuurt ze aan (`POST /properties/write`) en biedt
het EMS dezelfde bediening als de Zendure-integratie: een stand (manual,
smart, smart_discharging, smart_charging) en een handmatig vermogen. De
entiteiten daarvoor staan in `select`, `number` en `sensor`; de coordinator
schrijft er naartoe zoals nu naar de Zendure-integratie en hoeft niet te
weten welke accu erachter zit.

Veiligheid:
- De lokale API kent geen verlooptijd: een opdracht blijft staan tot er een
  nieuwe komt. Daarom zet de brug de units op 0 W als Home Assistant stopt
  of het EMS wordt ontladen. Valt Home Assistant hard uit, dan blijft de
  laatste opdracht staan tot de unit zijn eigen laadgrens bereikt.
- Elke opdracht gaat met smartMode 1 (werkgeheugen, geen flash-slijtage).
- Na een herstart: een slimme stand regelt meteen weer; een handmatig
  vermogen wordt pas weer verstuurd als het EMS het opnieuw opdraagt.
- Een unit zonder vers rapport doet niet mee; de andere neemt het over.

Niet actief zolang er geen adressen zijn ingesteld (optie `mix_lokaal_adressen`).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import timedelta
from typing import Any, Callable

from . import mix_lokaal as ml

_LOGGER = logging.getLogger(__name__)

INTERVAL = timedelta(seconds=2)
TIMEOUT_S = 3.0
OPSLAG_SLEUTEL = "energy_management_system.mix_lokaal"
OPSLAG_VERSIE = 1
#: Elke zoveel rondes de tellers bewaren (5 minuten).
BEWAAR_ELKE_RONDES = 150
#: De sensoren elke zoveel rondes verversen (10 s); een wijziging van stand
#: of vermogen meldt zich meteen.
MELD_ELKE_RONDES = 5
#: Een meterwaarde ouder dan dit is geen meting meer: de opdracht blijft staan.
METER_MAX_LEEFTIJD_S = 60.0
#: Tussen twee rondes telt de energieteller hooguit zoveel seconden.
TELLER_MAX_STAP_S = 10.0
LAATSTE_FOUTEN = 10


class MixBrug:
    """Leest en stuurt een of twee Mix-units; één aanspreekpunt voor het EMS."""

    def __init__(self, hass, coordinator, adressen: list[str], *, max_w: float = ml.STANDAARD_MAX_W,
                 capaciteit_kwh: float = ml.STANDAARD_KWH) -> None:
        self._hass = hass
        self._coordinator = coordinator
        self.adressen = list(adressen)
        self._max_w = float(max_w)
        self._kwh = float(capaciteit_kwh)
        self.units: dict[str, dict] = {a: {} for a in self.adressen}
        self._gelezen_t: dict[str, float] = {}
        self.stand: str | None = None
        self.handmatig_w: float = 0.0
        # Handmatig: pas sturen nadat het EMS het vermogen in deze sessie opdroeg.
        self._handmatig_opgedragen = False
        self._doel: dict[str, float] = {a: 0.0 for a in self.adressen}
        self._richting_w = 0.0
        self._wissel_t: float | None = None
        self._teller_t: float | None = None
        self.laden_kwh = 0.0
        self.ontladen_kwh = 0.0
        self.rondes = 0
        self.schrijfacties = 0
        self.fouten: list[dict] = []
        self._luisteraars: list[Callable[[], None]] = []
        self._afmelden: list[Callable[[], None]] = []
        self._opslag = None
        self._slot = asyncio.Lock()
        self._gestopt = False

    # -- verbinding met de units (los te vervangen in de tests) ------------

    async def _haal(self, adres: str) -> dict:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        sessie = async_get_clientsession(self._hass)
        async with asyncio.timeout(TIMEOUT_S):
            antwoord = await sessie.get(f"http://{adres}/properties/report")
            return json.loads(await antwoord.text())

    async def _stuur(self, adres: str, bericht: dict) -> bool:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        sessie = async_get_clientsession(self._hass)
        async with asyncio.timeout(TIMEOUT_S):
            antwoord = await sessie.post(f"http://{adres}/properties/write", json=bericht)
            await antwoord.read()
            return 200 <= int(antwoord.status) < 300

    # -- start en stop ------------------------------------------------------

    async def async_start(self) -> None:
        from homeassistant.helpers.event import async_track_time_interval
        from homeassistant.helpers.storage import Store

        self._opslag = Store(self._hass, OPSLAG_VERSIE, OPSLAG_SLEUTEL)
        try:
            self.herstel(await self._opslag.async_load())
        except Exception:  # noqa: BLE001 - zonder opslag begint de brug leeg
            _LOGGER.debug("Opslag van de Mix-brug niet gelezen", exc_info=True)
        self._afmelden.append(async_track_time_interval(self._hass, self._ronde, INTERVAL))
        self._afmelden.append(self._hass.bus.async_listen_once("homeassistant_stop", self._bij_stop))

    def herstel(self, bewaard: Any) -> None:
        if not isinstance(bewaard, dict):
            return
        if bewaard.get("stand") in ml.STANDEN:
            self.stand = bewaard["stand"]
        try:
            self.handmatig_w = float(bewaard.get("handmatig_w") or 0.0)
            self.laden_kwh = max(0.0, float(bewaard.get("laden_kwh") or 0.0))
            self.ontladen_kwh = max(0.0, float(bewaard.get("ontladen_kwh") or 0.0))
        except (TypeError, ValueError):
            pass

    def te_bewaren(self) -> dict:
        return {"stand": self.stand, "handmatig_w": self.handmatig_w,
                "laden_kwh": round(self.laden_kwh, 4), "ontladen_kwh": round(self.ontladen_kwh, 4)}

    async def _bewaar(self) -> None:
        if self._opslag is None:
            return
        try:
            await self._opslag.async_save(self.te_bewaren())
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Opslag van de Mix-brug niet geschreven", exc_info=True)

    async def _bij_stop(self, _event=None) -> None:
        await self.async_stop()

    async def async_stop(self) -> None:
        """Stoppen: de units op 0 W, zodat er geen opdracht blijft staan."""
        if self._gestopt:
            return
        self._gestopt = True
        for afmelden in self._afmelden:
            try:
                afmelden()
            except Exception:  # noqa: BLE001
                pass
        self._afmelden.clear()
        async with self._slot:
            for adres in self.adressen:
                if self._doel.get(adres):
                    await self._schrijf(adres, 0.0)
        await self._bewaar()

    # -- de ronde -----------------------------------------------------------

    async def _ronde(self, _nu=None) -> None:
        """Eén ronde. Vangt alles af: dit mag het EMS nooit raken."""
        if self._gestopt:
            return
        try:
            async with self._slot:
                await self._lees_alle()
                await self._stuur_bij()
        except Exception as fout:  # noqa: BLE001
            self._noteer_fout("ronde", f"{type(fout).__name__}: {fout}")
        self.rondes += 1
        if self.rondes % MELD_ELKE_RONDES == 0:
            self._meld()
        if self.rondes % BEWAAR_ELKE_RONDES == 0:
            await self._bewaar()

    async def _lees_een(self, adres: str) -> None:
        try:
            toestand = ml.lees(await self._haal(adres))
        except Exception as fout:  # noqa: BLE001 - de andere unit loopt door
            self._noteer_fout(adres, f"lezen: {type(fout).__name__}: {fout}")
            return
        if toestand is None:
            self._noteer_fout(adres, "lezen: geen ZenSDK-rapport")
            return
        toestand["max_w"] = self._max_w
        toestand["capaciteit_kwh"] = self._kwh
        self.units[adres] = toestand
        self._gelezen_t[adres] = time.monotonic()

    async def _lees_alle(self) -> None:
        await asyncio.gather(*(self._lees_een(a) for a in self.adressen))
        nu = time.monotonic()
        for adres in self.adressen:
            gelezen = self._gelezen_t.get(adres)
            if self.units.get(adres):
                self.units[adres]["leeftijd_s"] = None if gelezen is None else nu - gelezen
        self._tel(nu)

    def _tel(self, nu: float) -> None:
        """De eigen kWh-tellers (laden en ontladen aan de wisselstroomkant)."""
        vorige, self._teller_t = self._teller_t, nu
        if vorige is None:
            return
        stap = min(TELLER_MAX_STAP_S, max(0.0, nu - vorige))
        for unit in self.units.values():
            if not ml.doet_mee(unit):
                continue
            self.laden_kwh += max(0.0, float(unit.get("laden_w") or 0.0)) * stap / 3.6e6
            self.ontladen_kwh += max(0.0, float(unit.get("ontladen_w") or 0.0)) * stap / 3.6e6

    def _meter_w(self) -> float | None:
        """Wat de meter nog afwijkt (het P1-regeldoel van het EMS), of None."""
        entity_id = None
        try:
            entity_id = self._coordinator.p1_regeldoel_entity_id or self._coordinator.p1_regeldoel_bron_entity()
        except Exception:  # noqa: BLE001
            entity_id = getattr(self._coordinator, "p1_regeldoel_entity_id", None)
        if not entity_id:
            return None
        staat = self._hass.states.get(entity_id)
        if staat is None:
            return None
        try:
            waarde = float(staat.state)
        except (TypeError, ValueError):
            return None
        moment = getattr(staat, "last_reported", None) or getattr(staat, "last_updated", None)
        if moment is not None:
            try:
                from homeassistant.util import dt as dt_util

                if (dt_util.utcnow() - moment).total_seconds() > METER_MAX_LEEFTIJD_S:
                    return None
            except Exception:  # noqa: BLE001 - zonder leeftijd telt de waarde
                pass
        return waarde

    def _gewenst(self) -> float | None:
        """Het totaalvermogen dat de stand nu vraagt; None = niets sturen."""
        s = ml.samenvatting(self.units)
        vorige = sum(self._doel.values())
        if self.stand == ml.STAND_HANDMATIG:
            return self.handmatig_w if self._handmatig_opgedragen else None
        if self.stand in (ml.STAND_SLIM, ml.STAND_SLIM_LADEN, ml.STAND_SLIM_ONTLADEN):
            if not s["bereikbaar"]:
                return None
            return ml.regel(self.stand, self._meter_w(), s["netto_w"], vorige,
                            s["max_laden_w"], s["max_ontladen_w"])
        return None

    async def _stuur_bij(self) -> None:
        gewenst = self._gewenst()
        if gewenst is None:
            return
        nu = time.monotonic()
        sinds = None if self._wissel_t is None else nu - self._wissel_t
        gewenst = ml.relais_mag(gewenst, self._richting_w, sinds)
        actief = {a for a, w in self._doel.items() if w}
        ideaal = ml.verdeel(gewenst, self.units, actief)
        totaal_nu, totaal_ideaal = sum(self._doel.values()), sum(ideaal.values())
        if self.stand == ml.STAND_HANDMATIG:
            # De verdeling laten staan zolang hij nog klopt (de laadstanden verschuiven langzaam).
            if abs(totaal_nu - totaal_ideaal) < ml.MIN_STAP_W and not ml.herverdelen(self._doel, ideaal):
                return
        for adres in self.adressen:
            oud, nieuw = self._doel.get(adres, 0.0), ideaal.get(adres, 0.0)
            if abs(nieuw - oud) < ml.MIN_STAP_W and (nieuw == 0.0) == (oud == 0.0):
                continue
            await self._schrijf(adres, nieuw)
        totaal = sum(self._doel.values())
        if totaal:
            richting = 1.0 if totaal > 0 else -1.0
            if self._richting_w and richting != self._richting_w:
                self._wissel_t = nu
            self._richting_w = richting

    async def _schrijf(self, adres: str, vermogen_w: float) -> bool:
        sn = (self.units.get(adres) or {}).get("sn")
        if not sn:
            self._noteer_fout(adres, "schrijven: serienummer nog niet gelezen")
            return False
        try:
            gelukt = await self._stuur(adres, {"sn": sn, "properties": ml.opdracht(vermogen_w)})
        except Exception as fout:  # noqa: BLE001
            self._noteer_fout(adres, f"schrijven: {type(fout).__name__}: {fout}")
            return False
        if not gelukt:
            self._noteer_fout(adres, "schrijven: geweigerd door de unit")
            return False
        self._doel[adres] = float(round(vermogen_w))
        self.schrijfacties += 1
        return True

    def _noteer_fout(self, waar: str, wat: str) -> None:
        self.fouten.append({"moment": time.time(), "waar": waar, "fout": wat})
        del self.fouten[:-LAATSTE_FOUTEN]

    # -- bediening door het EMS (via de entiteiten) -------------------------

    async def async_zet_stand(self, stand: str) -> None:
        if stand not in ml.STANDEN:
            raise ValueError(f"onbekende stand {stand}")
        self.stand = stand
        if stand != ml.STAND_HANDMATIG:
            self._handmatig_opgedragen = False
        async with self._slot:
            await self._stuur_bij()
        self._meld()
        await self._bewaar()

    async def async_zet_handmatig(self, vermogen_w: float) -> None:
        s = ml.samenvatting(self.units)
        grens = max(s["max_laden_w"], s["max_ontladen_w"], self._max_w * len(self.adressen))
        self.handmatig_w = max(-grens, min(grens, float(vermogen_w)))
        self._handmatig_opgedragen = True
        async with self._slot:
            await self._stuur_bij()
        self._meld()
        await self._bewaar()

    async def async_zet_grens(self, soort: str, procent: float) -> bool:
        """De onder- of bovengrens van de laadstand op alle units (blijvend, in de unit)."""
        veld = {"min": "minSoc", "max": "socSet"}[soort]
        waarde = int(round(float(procent) * 10))
        gelukt = True
        async with self._slot:
            for adres in self.adressen:
                sn = (self.units.get(adres) or {}).get("sn")
                if not sn:
                    gelukt = False
                    continue
                try:
                    if not await self._stuur(adres, {"sn": sn, "properties": {veld: waarde}}):
                        gelukt = False
                except Exception as fout:  # noqa: BLE001
                    self._noteer_fout(adres, f"grens: {type(fout).__name__}: {fout}")
                    gelukt = False
        self._meld()
        return gelukt

    # -- voor de entiteiten ---------------------------------------------------

    def luister(self, terugroep: Callable[[], None]) -> Callable[[], None]:
        self._luisteraars.append(terugroep)

        def _af() -> None:
            if terugroep in self._luisteraars:
                self._luisteraars.remove(terugroep)

        return _af

    def _meld(self) -> None:
        for terugroep in list(self._luisteraars):
            try:
                terugroep()
            except Exception:  # noqa: BLE001 - een entiteit mag de brug niet raken
                _LOGGER.debug("Entiteit van de Mix-brug niet bijgewerkt", exc_info=True)

    @property
    def beschikbaar(self) -> bool:
        return ml.samenvatting(self.units)["bereikbaar"] > 0

    def samenvatting(self) -> dict:
        return ml.samenvatting(self.units)

    def attributen(self) -> dict:
        s = ml.samenvatting(self.units)
        return {
            "bron": "lokaal (ZenSDK), aangestuurd door het EMS",
            "stand": self.stand,
            "handmatig_w": self.handmatig_w,
            "opdracht_w": sum(self._doel.values()),
            "opdracht_per_unit_w": dict(self._doel),
            "units": {
                adres: {k: u.get(k) for k in ("sn", "product", "soc", "netto_w", "min_soc", "max_soc",
                                                "temperatuur_c", "ac_stand", "werkgeheugen", "fout", "leeftijd_s")}
                for adres, u in self.units.items()
            },
            "bereikbaar": s["bereikbaar"],
            "rondes": self.rondes,
            "schrijfacties": self.schrijfacties,
            "laatste_fouten": list(self.fouten[-5:]),
        }
