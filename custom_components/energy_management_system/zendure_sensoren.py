"""De totaalsensoren van alle Zendure-units samen (v5.285.0).

Het EMS rekent met deze sensoren zodra er meer dan één unit is, of een unit
die niet achter de kWh-meter op de accugroep zit. Met alleen de unit achter
de meter rekent het EMS met de meter, zoals altijd; deze sensoren lopen dan
mee.

Het vermogen telt zoals een kWh-meter op de accugroep: laden positief,
ontladen negatief.
"""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import callback

from .const import DEFAULT_NAME, DOMAIN, GEEN_ATTRIBUTEN_IN_RECORDER
from .zendure_herkenning import TOTAAL_SENSOREN

#: sleutel: (naam, eenheid, apparaatklasse, toestandsklasse, icoon, afronding)
VELDEN: dict[str, tuple] = {
    "vermogen": ("Thuisaccu totaal vermogen", "W", "power", "measurement", "mdi:home-battery", 0),
    "geladen": ("Thuisaccu totaal geladen", "kWh", "energy", "total_increasing", "mdi:battery-plus", 3),
    "geleverd": ("Thuisaccu totaal geleverd", "kWh", "energy", "total_increasing", "mdi:battery-minus", 3),
    "max_laden": ("Thuisaccu totaal maximaal laadvermogen", "W", "power", None, "mdi:battery-arrow-up", 0),
    "max_ontladen": ("Thuisaccu totaal maximaal ontlaadvermogen", "W", "power", None, "mdi:battery-arrow-down", 0),
}


def maak(coordinator, entry_id: str) -> list:
    return [ZendureTotaalSensor(coordinator, entry_id, sleutel) for sleutel in VELDEN]


class ZendureTotaalSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = True
    _unrecorded_attributes = GEEN_ATTRIBUTEN_IN_RECORDER

    def __init__(self, coordinator, entry_id: str, sleutel: str) -> None:
        naam, eenheid, klasse, toestandsklasse, icoon, self._afronding = VELDEN[sleutel]
        self._coordinator = coordinator
        self._sleutel = sleutel
        self._attr_name = naam
        self._attr_unique_id = f"{entry_id}_{TOTAAL_SENSOREN[sleutel]}"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry_id)}, "name": DEFAULT_NAME}
        self._attr_native_unit_of_measurement = eenheid
        self._attr_device_class = klasse
        if toestandsklasse:
            self._attr_state_class = toestandsklasse
        self._attr_icon = icoon
        self._afmelden = None

    async def async_added_to_hass(self) -> None:
        # Vermogen: meeschrijven bij elke verandering van een unit, niet alleen per poll.
        if self._sleutel == "vermogen":
            self._volg()

    def _volg(self) -> None:
        inv = getattr(self._coordinator, "_zendure_inv", None) or {}
        ids = sorted({e for u in inv.get("units") or [] for k, e in (u.get("entiteiten") or {}).items()
                      if k in ("grid_input_power", "output_home_power", "electric_level")})
        if not ids or getattr(self, "_gevolgd", None) == ids:
            return
        vorige = self._afmelden
        if vorige is not None:
            vorige()
        from homeassistant.helpers.event import async_track_state_change_event

        self._gevolgd = ids

        # v5.285.1: als @callback in de event loop; een kale lambda draaide in
        # een thread en async_write_ha_state gaf daar een fout (254x op 18-12).
        @callback
        def _schrijf(_event) -> None:
            self.async_write_ha_state()

        self._afmelden = async_track_state_change_event(self.hass, ids, _schrijf)

    async def async_update(self) -> None:
        if self._sleutel == "vermogen":
            self._volg()

    async def async_will_remove_from_hass(self) -> None:
        afmelden, self._afmelden = self._afmelden, None
        if afmelden is not None:
            afmelden()

    @property
    def available(self) -> bool:
        return self.native_value is not None

    @property
    def native_value(self) -> float | None:
        try:
            waarde = self._coordinator.zendure_totaal(self._sleutel)
        except Exception:  # noqa: BLE001 - een sensor mag nooit omvallen
            return None
        return round(waarde, self._afronding) if waarde is not None else None

    @property
    def extra_state_attributes(self) -> dict:
        if self._sleutel != "vermogen":
            return {}
        try:
            return self._coordinator.get_zendure_herkenning()
        except Exception:  # noqa: BLE001
            return {}
