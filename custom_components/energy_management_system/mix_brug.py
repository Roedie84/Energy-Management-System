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

#: De vaste ronde. De slimme standen wachten daar niet op: die regelen bij
#: elke nieuwe meterwaarde meteen (v5.276.0), deze ronde is het vangnet.
INTERVAL = timedelta(seconds=1)
TIMEOUT_S = 3.0
#: Tussen twee regelrondes minstens zoveel tijd, zodat de units niet worden
#: overspoeld als de meter sneller meldt dan zij kunnen antwoorden.
SNEL_MIN_TUSSEN_S = 0.2
OPSLAG_SLEUTEL = "energy_management_system.mix_lokaal"
OPSLAG_VERSIE = 1
#: Elke zoveel vaste rondes de tellers bewaren (5 minuten).
BEWAAR_ELKE_RONDES = 300
#: De sensoren elke zoveel vaste rondes verversen (10 s); een wijziging van stand
#: of vermogen meldt zich meteen.
MELD_ELKE_RONDES = 10
#: Een meterwaarde ouder dan dit is geen meting meer: de opdracht blijft staan.
METER_MAX_LEEFTIJD_S = 60.0
#: Tussen twee rondes telt de energieteller hooguit zoveel seconden.
TELLER_MAX_STAP_S = 10.0
LAATSTE_FOUTEN = 10
#: De rechtstreeks gelezen P1-meter telt zolang hij zo vers is; anders valt de
#: regeling terug op de sensor in Home Assistant (die elke 5 s ververst).
P1_MAX_LEEFTIJD_S = 3.0


class MixBrug:
    """Leest en stuurt een of twee Mix-units; één aanspreekpunt voor het EMS."""

    def __init__(self, hass, coordinator, adressen: list[str], *, max_w: float = ml.STANDAARD_MAX_W,
                 capaciteit_kwh: float = ml.STANDAARD_KWH, p1_adres: str | None = None) -> None:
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
        # v5.276.0: regelen op elke nieuwe meterwaarde.
        self._meter_entity: str | None = None
        self._meter_afmelden: Callable[[], None] | None = None
        self._ronde_t: float | None = None
        self._nog_een = False
        self.snelle_rondes = 0
        # v5.276.0: de P1-meter (HomeWizard) rechtstreeks lezen, elke ronde.
        self.p1_adres = (p1_adres or "").strip() or None
        self._p1_direct: tuple[float, float] | None = None
        self.p1_metingen = 0
        # De regeling gebruikt elke meterwaarde één keer, en na een grote stap
        # pas weer een waarde van nadat de units waren aangekomen.
        self._monster_t = float("-inf")
        # v5.281.0: meter weggevallen -> units op 0 W (zie _gewenst).
        self._meter_weg = False
        self.meter_weg_keren = 0
        self._stabiel_t = float("-inf")
        self._bezig_sinds: float | None = None

    # -- verbinding met de units (los te vervangen in de tests) ------------

    async def _haal(self, adres: str) -> dict:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        sessie = async_get_clientsession(self._hass)
        async with asyncio.timeout(TIMEOUT_S):
            antwoord = await sessie.get(f"http://{adres}/properties/report")
            return json.loads(await antwoord.text())

    async def _haal_p1(self) -> float:
        """Het vermogen op de P1-meter, rechtstreeks van de HomeWizard (lokale API v1)."""
        from homeassistant.helpers.aiohttp_client import async_get_clientsession

        sessie = async_get_clientsession(self._hass)
        async with asyncio.timeout(TIMEOUT_S):
            antwoord = await sessie.get(f"http://{self.p1_adres}/api/v1/data")
            return float(json.loads(await antwoord.text())["active_power_w"])

    async def _lees_p1(self) -> None:
        if not self.p1_adres:
            return
        try:
            waarde = await self._haal_p1()
        except Exception as fout:  # noqa: BLE001 - dan regelt de sensor in Home Assistant
            self._noteer_fout("P1-meter", f"lezen: {type(fout).__name__}: {fout}")
            return
        self._p1_direct = (waarde, time.monotonic())
        self.p1_metingen += 1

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
        self._abonneer_meter()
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

    def _meter_entity_id(self) -> str | None:
        try:
            return self._coordinator.p1_regeldoel_entity_id or self._coordinator.p1_regeldoel_bron_entity()
        except Exception:  # noqa: BLE001
            return getattr(self._coordinator, "p1_regeldoel_entity_id", None)

    def _abonneer_meter(self) -> None:
        """Luister naar de meter, zodat een nieuwe waarde meteen een regelronde geeft.

        De sensor bestaat soms pas even na de start; de vaste ronde probeert
        het daarom opnieuw tot het is gelukt (of de sensor is gewisseld).
        """
        entity_id = self._meter_entity_id()
        if not entity_id or entity_id == self._meter_entity:
            return
        try:
            from homeassistant.helpers.event import async_track_state_change_event

            afmelden = async_track_state_change_event(self._hass, [entity_id], self._bij_meter)
        except Exception:  # noqa: BLE001 - zonder abonnement regelt de vaste ronde
            _LOGGER.debug("Meter van de Mix-brug niet gevolgd", exc_info=True)
            return
        vorige = self._meter_afmelden
        if vorige is not None:
            try:
                vorige()
            except Exception:  # noqa: BLE001
                pass
        self._meter_afmelden, self._meter_entity = afmelden, entity_id

    def _bij_meter(self, _event=None) -> None:
        """Een nieuwe meterwaarde: in een slimme stand meteen regelen."""
        if self._gestopt or self.stand not in (ml.STAND_SLIM, ml.STAND_SLIM_LADEN, ml.STAND_SLIM_ONTLADEN):
            return
        if self._p1_vers() is not None:
            # De meter wordt rechtstreeks gelezen: de vaste ronde regelt al elke seconde.
            return
        if self._slot.locked():
            # Er loopt al een ronde: daarna nog één keer, met de nieuwste waarde.
            self._nog_een = True
            return
        self._hass.async_create_task(self._snelle_ronde())

    async def _snelle_ronde(self) -> None:
        """Lezen en bijsturen, buiten de vaste ronde om."""
        for _ in range(2):
            if self._gestopt:
                return
            nu = time.monotonic()
            if self._ronde_t is not None and nu - self._ronde_t < SNEL_MIN_TUSSEN_S:
                return
            self._nog_een = False
            try:
                async with self._slot:
                    self._ronde_t = time.monotonic()
                    await self._lees_alle()
                    await self._stuur_bij()
                self.snelle_rondes += 1
            except Exception as fout:  # noqa: BLE001
                self._noteer_fout("snelle ronde", f"{type(fout).__name__}: {fout}")
            if not self._nog_een:
                return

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
        meter_af, self._meter_afmelden = self._meter_afmelden, None
        if meter_af is not None:
            try:
                meter_af()
            except Exception:  # noqa: BLE001
                pass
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
        self._abonneer_meter()
        try:
            async with self._slot:
                self._ronde_t = time.monotonic()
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
        # Units en meter tegelijk: de regeling telt ze bij elkaar op, dus ze
        # moeten van hetzelfde moment zijn.
        await asyncio.gather(self._lees_p1(), *(self._lees_een(a) for a in self.adressen))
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

    def _p1_vers(self) -> float | None:
        """De rechtstreeks gelezen meterwaarde als die vers is, anders None."""
        if self._p1_direct is None:
            return None
        waarde, moment = self._p1_direct
        return waarde if time.monotonic() - moment <= P1_MAX_LEEFTIJD_S else None

    def _getal_uit_staat(self, entity_id: str | None, attribuut: str | None = None) -> float | None:
        staat = self._hass.states.get(entity_id) if entity_id else None
        if staat is None:
            return None
        kandidaten = [staat.state]
        if attribuut:
            kandidaten.insert(0, (getattr(staat, "attributes", None) or {}).get(attribuut))
        for kandidaat in kandidaten:
            try:
                return float(kandidaat)
            except (TypeError, ValueError):
                continue
        return None

    def _meter_verschuiving(self) -> float:
        """Wat het P1-regeldoel afwijkt van de kale meter (in Home Assistant).

        Het regeldoel van het EMS is de meter plus een vaste verschuiving, met
        het Quooker-filter van het template en vanaf 2027 het doel op de
        meter. Dat verschil wordt op de rechtstreeks gelezen waarde gezet,
        zodat de snelle regeling op hetzelfde doel mikt.
        """
        doel = self._getal_uit_staat(self._meter_entity_id(), "ongedempt_w")
        echt = None
        try:
            from .const import CONF_CONSUMPTION_POWER_SENSOR

            echt = self._getal_uit_staat((self._coordinator.config or {}).get(CONF_CONSUMPTION_POWER_SENSOR))
        except Exception:  # noqa: BLE001
            echt = None
        if doel is None or echt is None:
            return 0.0
        return doel - echt

    @staticmethod
    def _utcnu():
        from homeassistant.util import dt as dt_util

        return dt_util.utcnow()

    def _meter_monster(self) -> tuple[float, float] | None:
        """De afwijking op de meter en het moment waarop die gemeten kan zijn, of None.

        Bij voorkeur de P1-meter zelf, elke ronde vers gelezen (v5.276.0:
        Ruud 05-12 "regeling op de P1-meter moet zo snel mogelijk zijn"; de
        sensor in Home Assistant ververst maar elke 5 s). Anders het
        P1-regeldoel van het EMS, ongedempt: de demping (grote afwijkingen
        maar voor een deel doorgeven) is bedoeld voor de regeling van de
        Zendure-integratie en zou deze regeling alleen trager maken.

        Het moment is voorzichtig: de waarde kan een telegram oud zijn.
        """
        nu = time.monotonic()
        if self._p1_direct is not None:
            waarde, gelezen = self._p1_direct
            if nu - gelezen <= P1_MAX_LEEFTIJD_S:
                return waarde + self._meter_verschuiving(), gelezen - ml.TELEGRAM_S
        entity_id = self._meter_entity_id()
        waarde = self._getal_uit_staat(entity_id, "ongedempt_w")
        if waarde is None:
            return None
        staat = self._hass.states.get(entity_id)
        moment = getattr(staat, "last_reported", None) or getattr(staat, "last_updated", None)
        leeftijd = 0.0
        if moment is not None:
            try:
                leeftijd = max(0.0, (self._utcnu() - moment).total_seconds())
            except Exception:  # noqa: BLE001 - zonder leeftijd telt de waarde als vers
                leeftijd = 0.0
        if leeftijd > METER_MAX_LEEFTIJD_S:
            return None
        return waarde, nu - leeftijd - ml.TELEGRAM_S

    def _meter_w(self) -> float | None:
        """Alleen de afwijking op de meter (voor de diagnose en de tests)."""
        monster = self._meter_monster()
        return None if monster is None else monster[0]

    def _gewenst(self) -> float | None:
        """Het totaalvermogen dat de stand nu vraagt; None = niets sturen."""
        s = ml.samenvatting(self.units)
        vorige = sum(self._doel.values())
        if self.stand == ml.STAND_HANDMATIG:
            return self.handmatig_w if self._handmatig_opgedragen else None
        if self.stand in (ml.STAND_SLIM, ml.STAND_SLIM_LADEN, ml.STAND_SLIM_ONTLADEN):
            if not s["bereikbaar"]:
                return None
            monster = self._meter_monster()
            if monster is None:
                # v5.281.0 (akkoord Ruud 10-12): zonder verse meterwaarde (P1
                # en sensor ouder dan een minuut) niet doorgaan op de laatste
                # opdracht, maar de units op 0 W. Anders kan 4800 W ontladen
                # ongemerkt naar het net gaan, of laden uit het net blijven.
                if not self._meter_weg:
                    self._meter_weg = True
                    self.meter_weg_keren += 1
                    self._noteer_fout("meter", "geen verse meterwaarde: units op 0 W")
                self._bezig_sinds = None
                return 0.0
            if self._meter_weg:
                # De meter is terug: opnieuw beginnen vanaf 0 W.
                self._meter_weg = False
                self._stabiel_t = time.monotonic()
            meter_w, gemeten_t = monster
            nu = time.monotonic()
            if self._bezig_sinds is not None:
                # Na een grote stap: wachten tot de units er zijn.
                if not ml.gestabiliseerd(s["netto_w"], vorige, nu - self._bezig_sinds):
                    return None
                self._bezig_sinds, self._stabiel_t = None, nu
            # Elke meterwaarde één keer, en alleen een waarde van na de laatste stap.
            if gemeten_t <= self._monster_t or gemeten_t < self._stabiel_t:
                return None
            self._monster_t = gemeten_t
            return ml.regel(self.stand, meter_w, s["netto_w"], vorige,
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
        if self.stand != ml.STAND_HANDMATIG and abs(totaal - totaal_nu) >= ml.GROTE_STAP_W:
            self._bezig_sinds = nu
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
            "snelle_rondes": self.snelle_rondes,
            "regelt_op": (f"P1-meter rechtstreeks ({self.p1_adres})" if self._p1_vers() is not None
                          else self._meter_entity),
            "p1_metingen": self.p1_metingen,
            "meter_weg": self._meter_weg,
            "meter_weg_keren": self.meter_weg_keren,
            "meter_w": self._meter_w(),
            "schrijfacties": self.schrijfacties,
            "laatste_fouten": list(self.fouten[-5:]),
        }
