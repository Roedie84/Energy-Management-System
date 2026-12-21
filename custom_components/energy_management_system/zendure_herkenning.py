"""Zendure-units en accumodules zelf herkennen: de koppeling met Home Assistant (v5.285.0).

Het rekenwerk staat in `zendure_inventaris`. Dit deel:
- leest de apparaten en entiteiten van de Zendure-integratie uit de registers;
- legt de uitkomst als laag over `self.config` (de opgeslagen instellingen
  blijven zoals ze zijn; zet je de herkenning uit, dan gelden die weer);
- houdt de totaalwaarden bij voor de eigen totaalsensoren (vermogen,
  tellers, grenzen) en geeft ze live aan `_read_sensor_float`;
- meldt één keer wat er veranderde (unit of module erbij, weg, offline).
"""
from __future__ import annotations

import logging
import time
from typing import Any

from . import zendure_inventaris as ZI
from .const import (
    CONF_APPLIANCE_NOTIFY_SERVICE,
    CONF_BATTERY_POWER_SENSOR,
    CONF_ZENDURE_GRENZEN,
    CONF_ZENDURE_HERKENNING,
    CONF_ZENDURE_METER_UNIT,
    DEFAULT_ZENDURE_HERKENNING,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

#: De eigen totaalsensoren: sleutel -> achtervoegsel van de unique_id.
TOTAAL_SENSOREN = {
    "vermogen": "zendure_totaal_vermogen",
    "geladen": "zendure_totaal_geladen",
    "geleverd": "zendure_totaal_geleverd",
    "max_laden": "zendure_totaal_max_laden",
    "max_ontladen": "zendure_totaal_max_ontladen",
}


class ZendureHerkenningMixin:
    """Wordt door de coordinator ingemengd."""

    #: Persistent (zie PERSISTED_FIELDS): bekende units/modules, tellers, meterunit.
    zendure_herkenning: dict | None = None
    _zendure_inv: dict | None = None
    _zendure_basis: dict | None = None
    _zendure_ids: dict | None = None
    _zendure_luisteraars: list | None = None

    # --- lezen ---------------------------------------------------------------

    def zendure_herkenning_aan(self) -> bool:
        waarde = (self.config or {}).get(CONF_ZENDURE_HERKENNING)
        return DEFAULT_ZENDURE_HERKENNING if waarde is None else bool(waarde)

    def _zendure_apparaten(self) -> list[dict]:
        """De apparaten van de Zendure-integratie met hun entiteiten per translation_key."""
        from homeassistant.helpers import device_registry as dr, entity_registry as er

        entiteiten = er.async_get(self.hass)
        apparaten = dr.async_get(self.hass)
        per_apparaat: dict[str, dict[str, str]] = {}
        for regel in list(entiteiten.entities.values()):
            if regel.platform != ZI.PLATFORM or not regel.device_id or regel.disabled_by is not None:
                continue
            sleutel = regel.translation_key or str(regel.unique_id or "").rsplit("_", 1)[-1]
            if sleutel:
                per_apparaat.setdefault(regel.device_id, {}).setdefault(sleutel, regel.entity_id)
        uit = []
        for device_id, ent in per_apparaat.items():
            a = apparaten.async_get(device_id)
            if a is None or a.disabled_by is not None:
                continue
            uit.append({
                "id": device_id, "naam": a.name_by_user or a.name or "", "model": a.model or "",
                "sn": a.serial_number or "", "via": a.via_device_id, "entiteiten": ent,
            })
        return uit

    def _zendure_staten(self, apparaten: list[dict] | None = None) -> dict[str, Any]:
        staten: dict[str, Any] = {}
        inv = self._zendure_inv or {}
        bron = apparaten if apparaten is not None else [
            *(inv.get("units") or []), *(inv.get("modules") or []), *([inv["manager"]] if inv.get("manager") else []),
        ]
        for a in bron:
            for e in (a.get("entiteiten") or {}).values():
                s = self.hass.states.get(e)
                staten[e] = s.state if s is not None else None
        return staten

    def _zendure_eigen_ids(self) -> dict[str, str]:
        """De entity_ids van de eigen totaalsensoren (via hun unique_id)."""
        if self._zendure_ids and len(self._zendure_ids) == len(TOTAAL_SENSOREN):
            return self._zendure_ids
        from homeassistant.helpers import entity_registry as er

        gevonden: dict[str, str] = {}
        for regel in list(er.async_get(self.hass).entities.values()):
            if regel.platform != DOMAIN:
                continue
            for sleutel, achter in TOTAAL_SENSOREN.items():
                if str(regel.unique_id or "").endswith("_" + achter):
                    gevonden[sleutel] = regel.entity_id
        self._zendure_ids = gevonden
        return gevonden

    # --- totalen ------------------------------------------------------------

    def _zendure_grenzen(self) -> dict[str, float]:
        return ZI.grenzen_uit_tekst((self._zendure_basis or {}).get(CONF_ZENDURE_GRENZEN,
                                                                    (self.config or {}).get(CONF_ZENDURE_GRENZEN)))

    def zendure_totaal(self, sleutel: str) -> float | None:
        """De live waarde van een totaalsensor."""
        inv = self._zendure_inv
        if not inv or not inv.get("units"):
            return None
        staten = self._zendure_staten(inv.get("units") or [])
        inv = self._zendure_online_bij(inv, staten)
        if sleutel == "vermogen":
            return ZI.vermogen_totaal(inv, staten)
        if sleutel == "max_laden":
            return ZI.max_totaal(inv, staten, self._zendure_grenzen(), "laden")
        if sleutel == "max_ontladen":
            return ZI.max_totaal(inv, staten, self._zendure_grenzen(), "ontladen")
        tellers = (self.zendure_herkenning or {}).get("tellers") or {}
        if sleutel == "geladen":
            return tellers.get("geladen_kwh") if tellers else None
        if sleutel == "geleverd":
            return tellers.get("geleverd_kwh") if tellers else None
        return None

    def zendure_overige_units_w(self, sn: str | None) -> float | None:
        """v5.286.1: vermogen van de andere units dan `sn` (ontladen positief).
        0,0 zonder herkenning of met één unit."""
        inv = self._zendure_inv
        if not inv or not inv.get("units"):
            return 0.0
        staten = self._zendure_staten(inv.get("units") or [])
        return ZI.vermogen_overige_units(self._zendure_online_bij(inv, staten), staten, sn)

    @staticmethod
    def _zendure_online_bij(inv: dict, staten: dict) -> dict:
        """'online' opnieuw bepalen uit de huidige staten (tussen twee rondes in)."""
        units = []
        for u in inv.get("units") or []:
            u = dict(u)
            u["online"] = ZI._getal(staten.get((u.get("entiteiten") or {}).get(ZI.UNIT_KENMERK))) is not None
            units.append(u)
        return {**inv, "units": units}

    def zendure_tellers_bij(self) -> None:
        """De doorlopende tellers bijwerken (bij elke stap van een unitteller en elke ronde)."""
        inv = self._zendure_inv
        if not inv or not inv.get("units"):
            return
        staat = dict(self.zendure_herkenning or {})
        staat["tellers"] = ZI.tellers_bij(staat.get("tellers"), inv, self._zendure_staten(inv.get("units") or []))
        self.zendure_herkenning = staat

    def _zendure_live_waarde(self, entity_id: str | None) -> float | None:
        """Voor `_read_sensor_float`: de eigen totaalsensoren live, niet de vorige ronde."""
        ids = self._zendure_ids
        if not entity_id or not ids:
            return None
        # v5.287.1: het totaal van de manager is na een herstart even te laag.
        inv = self._zendure_inv
        if inv and len(inv.get("units") or []) > 1:
            mgr = ((inv.get("manager") or {}).get("entiteiten") or {}).get("total_kwh")
            if mgr and entity_id == mgr:
                return ZI.inhoud_totaal(inv, self._zendure_staten([*(inv.get("units") or []), inv["manager"]]))
        for sleutel, e in ids.items():
            if e == entity_id:
                return self.zendure_totaal(sleutel)
        return None

    # --- toepassen ----------------------------------------------------------

    def _zendure_herstel_basis(self) -> None:
        basis = self._zendure_basis or {}
        if basis:
            self.config = {**self.config, **basis}
        self._zendure_basis = {}

    def _zendure_pas_toe(self, laag: dict) -> None:
        """De laag over `self.config`; wat eerder overschreven was en nu niet
        meer, krijgt zijn opgeslagen waarde terug."""
        basis = dict(self._zendure_basis or {})
        nieuw = dict(self.config or {})
        for sleutel in list(basis):
            if sleutel not in laag:
                nieuw[sleutel] = basis.pop(sleutel)
        for sleutel, waarde in laag.items():
            if sleutel not in basis:
                basis[sleutel] = nieuw.get(sleutel)
            nieuw[sleutel] = waarde
        self._zendure_basis = basis
        self.config = nieuw

    def _zendure_basiswaarde(self, sleutel: str):
        basis = self._zendure_basis or {}
        return basis[sleutel] if sleutel in basis else (self.config or {}).get(sleutel)

    def zendure_herken(self) -> dict | None:
        """Eén ronde herkennen en toepassen. Geeft de inventaris, of None."""
        if not self.zendure_herkenning_aan():
            self._zendure_herstel_basis()
            self._zendure_inv = None
            return None
        try:
            apparaten = self._zendure_apparaten()
        except Exception:  # noqa: BLE001 - zonder registers valt er niets te herkennen
            _LOGGER.debug("Zendure-herkenning: registers niet te lezen", exc_info=True)
            return None
        if not apparaten:
            return None  # de Zendure-integratie (nog) niet geladen: niets veranderen
        staten = self._zendure_staten(apparaten)
        inv = ZI.inventaris(apparaten, staten)
        if not inv["units"]:
            return None
        self._zendure_inv = inv
        staat = dict(self.zendure_herkenning or {})

        # De unit achter de kWh-meter: eenmalig, de unit die er nu stond.
        meter_unit = staat.get("meter_unit") or self._zendure_basiswaarde(CONF_ZENDURE_METER_UNIT)
        vermogen_bron = str(self._zendure_basiswaarde(CONF_BATTERY_POWER_SENSOR) or "")
        eigen = self._zendure_eigen_ids()
        if not meter_unit and vermogen_bron and vermogen_bron not in eigen.values():
            hoofd = ZI.hoofdunit(inv, self._zendure_basis_config())
            meter_unit = (hoofd or {}).get("sn") or None
        staat["meter_unit"] = meter_unit

        grenzen = self._zendure_grenzen()
        hoofd = ZI.hoofdunit(inv, self._zendure_basis_config()) or inv["units"][0]
        fabriek = ZI.fabrieksgrens(hoofd, staten, "laden")
        laag = ZI.overlay(inv, self._zendure_basis_config(), meter_unit=meter_unit, totaal_ids=eigen,
                          grenzen=grenzen, fabriek_een_unit=fabriek)
        laag.update(ZI.handmatige_vermogens(
            self._zendure_basis_config(),
            ZI.max_totaal(inv, staten, grenzen, "laden"),
            ZI.max_totaal(inv, staten, grenzen, "ontladen"),
            fabriek,
        ))
        # Zonder eigen vermogensbron (de meter) en zonder totaalsensor: niets aan het vermogen doen.
        self._zendure_pas_toe(laag)

        self._zendure_bewaar(laag)

        # v5.287.2: een unit is voor de melding pas offline na tien minuten (herstart van HA).
        voor_melding, staat["offline_sinds"] = ZI.pas_na_wachttijd_offline(
            staat.get("stand"), inv, staat.get("offline_sinds"), time.time())
        zinnen = ZI.wijzigingen(staat.get("stand"), voor_melding)
        staat["stand"] = ZI.stand_om_te_bewaren(voor_melding)
        staat["tellers"] = ZI.tellers_bij(staat.get("tellers"), inv, staten)
        staat["samenvatting"] = ZI.samenvatting(inv, staten, grenzen)
        self.zendure_herkenning = staat
        self._zendure_luister(inv)
        if zinnen:
            self._zendure_meld(zinnen)
        return inv

    def _zendure_bewaar(self, laag: dict) -> None:
        """v5.285.2: de opgeslagen instellingen bijwerken als ze naar entiteiten
        wijzen die er niet meer zijn (Spook meldt dat als reparatie).

        - De vijf modulelijsten: opslaan zodra de gevonden modules anders zijn.
        - Losse entiteiten: alleen als de opgeslagen entiteit uit het register
          verdwenen is. Een bestaande opgeslagen keuze blijft staan.
        """
        bestaat = self._zendure_bestaat_functie()
        if bestaat is None:
            return
        basis = self._zendure_basis_config()
        nieuw: dict = {}
        for sleutel in ZI.MODULE_VELDEN.values():
            gevonden = list(laag.get(sleutel) or [])
            if gevonden and sorted(gevonden) != sorted(basis.get(sleutel) or []):
                nieuw[sleutel] = gevonden
        for sleutel, waarde in laag.items():
            if sleutel in ZI.MODULE_VELDEN.values() or not isinstance(waarde, str) or "." not in waarde:
                continue
            opgeslagen = basis.get(sleutel)
            if isinstance(opgeslagen, str) and "." in opgeslagen and not bestaat(opgeslagen) and bestaat(waarde):
                nieuw[sleutel] = waarde
        if not nieuw:
            return
        if self._ontdekking_zet_instelling(nieuw):
            # de laag hoeft deze sleutels niet meer over te nemen: ze staan nu opgeslagen
            basis_laag = dict(self._zendure_basis or {})
            for sleutel, waarde in nieuw.items():
                basis_laag[sleutel] = waarde
            self._zendure_basis = basis_laag

    def _zendure_bestaat_functie(self):
        """Of een entiteit in het register staat; None als het register niet te lezen is."""
        try:
            from homeassistant.helpers import entity_registry as er

            register = er.async_get(self.hass)
        except Exception:  # noqa: BLE001 - zonder register niets opslaan
            return None
        return lambda e: bool(e) and register.async_get(str(e)) is not None

    def _zendure_basis_config(self) -> dict:
        """De instellingen zonder de laag van de herkenning."""
        return {**(self.config or {}), **(self._zendure_basis or {})}

    def _zendure_meld(self, zinnen: list[str]) -> None:
        try:
            self._dispatch_notification(
                notify_service=(self.config or {}).get(CONF_APPLIANCE_NOTIFY_SERVICE),
                title="EMS: thuisaccu gewijzigd",
                message=" ".join(zinnen),
                notification_id="ems_zendure_herkenning",
                kind="ontdekking",
            )
        except Exception:  # noqa: BLE001 - melden mag de herkenning niet breken
            _LOGGER.debug("Melding over de thuisaccu niet verstuurd", exc_info=True)

    def _zendure_luister(self, inv: dict) -> None:
        """De tellers bij elke stap van een unitteller bijwerken."""
        nodig = sorted({e for u in inv.get("units") or [] for k, e in (u.get("entiteiten") or {}).items()
                        if k in ("aggr_grid_input_power", "aggr_output_home")})
        vorige = getattr(self, "_zendure_luister_ids", None)
        if vorige == nodig:
            return
        for afmelden in self._zendure_luisteraars or []:
            try:
                afmelden()
            except Exception:  # noqa: BLE001
                pass
        self._zendure_luisteraars = []
        self._zendure_luister_ids = nodig
        if not nodig:
            return
        try:
            from homeassistant.core import callback
            from homeassistant.helpers.event import async_track_state_change_event

            @callback
            def _bij(_event) -> None:  # v5.285.1: in de event loop, niet in een thread
                self.zendure_tellers_bij()

            self._zendure_luisteraars.append(async_track_state_change_event(self.hass, nodig, _bij))
        except Exception:  # noqa: BLE001 - dan alleen per ronde
            _LOGGER.debug("Geen luisteraar op de Zendure-tellers", exc_info=True)

    def zendure_stop(self) -> None:
        for afmelden in self._zendure_luisteraars or []:
            try:
                afmelden()
            except Exception:  # noqa: BLE001
                pass
        self._zendure_luisteraars = []

    def get_zendure_herkenning(self) -> dict:
        """Voor de attributen en de cockpit."""
        staat = self.zendure_herkenning or {}
        return {
            "aan": self.zendure_herkenning_aan(),
            **(staat.get("samenvatting") or {}),
            "meter_unit": staat.get("meter_unit"),
            "overschreven": sorted((self._zendure_basis or {}).keys()),
            "tellers": {k: v for k, v in (staat.get("tellers") or {}).items() if k != "laatst"},
        }
