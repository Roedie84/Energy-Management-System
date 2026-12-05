"""Getallen van het EMS (v5.275.0): de lokale aansturing van de SolarFlow Mix.

Alleen als er adressen zijn ingesteld (`mix_lokaal_adressen`). Het handmatige
vermogen heeft dezelfde tekens als dat van de Zendure-integratie: positief =
ontladen, negatief = laden. De coordinator schrijft ernaar met
`number.set_value`, zoals nu naar de Zendure-integratie.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.components.number import NumberEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import mix_lokaal as ml
from .const import CONF_MIX_ADRESSEN, DEFAULT_NAME, DOMAIN, GEEN_ATTRIBUTEN_IN_RECORDER

_LOGGER = logging.getLogger(__name__)

# De brug start na de platforms; tot die er is kijkt de entiteit elke 10 s.
SCAN_INTERVAL = timedelta(seconds=10)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]
    adressen = ml.adressen((coordinator.config or {}).get(CONF_MIX_ADRESSEN))
    if not adressen:
        return
    async_add_entities([
        MixHandmatigVermogen(coordinator, entry.entry_id, len(adressen)),
        MixLaadgrens(coordinator, entry.entry_id, "min"),
        MixLaadgrens(coordinator, entry.entry_id, "max"),
    ])


class _MixGetal(NumberEntity):
    _attr_has_entity_name = True
    _attr_should_poll = True
    _attr_mode = "box"
    _unrecorded_attributes = GEEN_ATTRIBUTEN_IN_RECORDER

    def __init__(self, coordinator, entry_id: str, sleutel: str) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry_id}_{sleutel}"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry_id)}, "name": DEFAULT_NAME}
        self._afmelden = None

    @property
    def _brug(self):
        return getattr(self._coordinator, "mix_brug", None)

    def _meld_aan(self) -> None:
        brug = self._brug
        if brug is not None and self._afmelden is None:
            self._afmelden = brug.luister(self.async_write_ha_state)

    async def async_added_to_hass(self) -> None:
        self._meld_aan()

    async def async_update(self) -> None:
        self._meld_aan()

    async def async_will_remove_from_hass(self) -> None:
        afmelden, self._afmelden = self._afmelden, None
        if afmelden is not None:
            afmelden()

    def _vereis_brug(self):
        brug = self._brug
        if brug is None:
            raise HomeAssistantError("De lokale aansturing van de Mix is nog niet gestart.")
        return brug


class MixHandmatigVermogen(_MixGetal):
    """Het handmatige vermogen: positief = ontladen, negatief = laden."""

    _attr_name = "Mix handmatig vermogen"
    _attr_icon = "mdi:battery-sync"
    _attr_native_unit_of_measurement = "W"
    _attr_native_step = 1.0

    def __init__(self, coordinator, entry_id: str, units: int) -> None:
        super().__init__(coordinator, entry_id, "mix_handmatig_vermogen")
        grens = ml.STANDAARD_MAX_W * max(1, units)
        self._attr_native_min_value = -grens
        self._attr_native_max_value = grens

    @property
    def available(self) -> bool:
        return self._brug is not None

    @property
    def native_value(self):
        brug = self._brug
        return None if brug is None else brug.handmatig_w

    async def async_set_native_value(self, value: float) -> None:
        await self._vereis_brug().async_zet_handmatig(float(value))
        self.async_write_ha_state()


class MixLaadgrens(_MixGetal):
    """De onder- of bovengrens van de laadstand, in de units zelf."""

    _attr_native_unit_of_measurement = "%"
    _attr_native_step = 1.0

    def __init__(self, coordinator, entry_id: str, soort: str) -> None:
        super().__init__(coordinator, entry_id, f"mix_{soort}_laadstand")
        self._soort = soort
        if soort == "min":
            self._attr_name = "Mix minimale laadstand"
            self._attr_icon = "mdi:battery-low"
            self._attr_native_min_value, self._attr_native_max_value = 0.0, 50.0
        else:
            self._attr_name = "Mix maximale laadstand"
            self._attr_icon = "mdi:battery-high"
            self._attr_native_min_value, self._attr_native_max_value = 70.0, 100.0

    @property
    def available(self) -> bool:
        brug = self._brug
        return bool(brug is not None and brug.beschikbaar)

    @property
    def native_value(self):
        brug = self._brug
        if brug is None:
            return None
        return brug.samenvatting().get(f"{self._soort}_soc")

    async def async_set_native_value(self, value: float) -> None:
        if not await self._vereis_brug().async_zet_grens(self._soort, float(value)):
            raise HomeAssistantError("De laadgrens is niet op alle units gezet.")
        self.async_write_ha_state()
