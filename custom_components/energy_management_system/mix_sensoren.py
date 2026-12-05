"""Sensoren van de lokaal aangestuurde SolarFlow Mix (v5.275.0).

Een of twee units samen, zoals één accu: laadstand, vermogen, energie,
toestand en de eigen kWh-tellers. Alleen als er adressen zijn ingesteld.
Het vermogen is positief bij ontladen en negatief bij laden.
"""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity

from . import mix_lokaal as ml
from .const import CONF_MIX_ADRESSEN, DEFAULT_NAME, DOMAIN, GEEN_ATTRIBUTEN_IN_RECORDER

#: sleutel: (naam, eenheid, apparaatklasse, toestandsklasse, icoon, afronding)
VELDEN: dict[str, tuple] = {
    "soc": ("Mix laadstand", "%", "battery", "measurement", None, 1),
    "netto_w": ("Mix vermogen", "W", "power", "measurement", "mdi:battery-charging", 0),
    "beschikbaar_kwh": ("Mix beschikbare energie", "kWh", "energy_storage", "measurement", None, 2),
    "capaciteit_kwh": ("Mix capaciteit", "kWh", "energy_storage", None, None, 2),
    "temperatuur_c": ("Mix temperatuur", "°C", "temperature", "measurement", None, 1),
    "max_laden_w": ("Mix maximaal laadvermogen", "W", "power", None, "mdi:battery-arrow-up", 0),
    "max_ontladen_w": ("Mix maximaal ontlaadvermogen", "W", "power", None, "mdi:battery-arrow-down", 0),
    "toestand": ("Mix toestand", None, None, None, "mdi:home-battery-outline", None),
    "laden_kwh": ("Mix geladen", "kWh", "energy", "total_increasing", "mdi:battery-plus", 3),
    "ontladen_kwh": ("Mix ontladen", "kWh", "energy", "total_increasing", "mdi:battery-minus", 3),
}


def maak(coordinator, entry_id: str) -> list:
    """De sensoren, of een lege lijst als de lokale aansturing niet is ingesteld."""
    if not ml.adressen((coordinator.config or {}).get(CONF_MIX_ADRESSEN)):
        return []
    return [MixSensor(coordinator, entry_id, sleutel) for sleutel in VELDEN]


class MixSensor(SensorEntity):
    _attr_has_entity_name = True
    # De brug start na de platforms; tot die er is kijkt de sensor zelf.
    _attr_should_poll = True
    _unrecorded_attributes = GEEN_ATTRIBUTEN_IN_RECORDER

    def __init__(self, coordinator, entry_id: str, sleutel: str) -> None:
        naam, eenheid, klasse, toestandsklasse, icoon, self._afronding = VELDEN[sleutel]
        self._coordinator = coordinator
        self._sleutel = sleutel
        self._attr_name = naam
        self._attr_unique_id = f"{entry_id}_mix_{sleutel}"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry_id)}, "name": DEFAULT_NAME}
        if eenheid:
            self._attr_native_unit_of_measurement = eenheid
        if klasse:
            self._attr_device_class = klasse
        if toestandsklasse:
            self._attr_state_class = toestandsklasse
        if icoon:
            self._attr_icon = icoon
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

    @property
    def available(self) -> bool:
        brug = self._brug
        if brug is None:
            return False
        # De tellers en de toestand blijven staan als de units even weg zijn.
        if self._sleutel in ("laden_kwh", "ontladen_kwh", "toestand"):
            return True
        return bool(brug.beschikbaar)

    @property
    def native_value(self):
        brug = self._brug
        if brug is None:
            return None
        if self._sleutel == "laden_kwh":
            waarde = brug.laden_kwh
        elif self._sleutel == "ontladen_kwh":
            waarde = brug.ontladen_kwh
        else:
            waarde = brug.samenvatting().get(self._sleutel)
        if waarde is None or self._afronding is None:
            return waarde
        return round(float(waarde), self._afronding)

    @property
    def extra_state_attributes(self) -> dict:
        brug = self._brug
        if brug is None or self._sleutel != "toestand":
            return {}
        return brug.attributen()
