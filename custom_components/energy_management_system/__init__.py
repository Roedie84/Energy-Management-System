"""The Energy Management System integration."""
from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall

try:  # pragma: no cover - afhankelijk van de Home Assistant-versie
    from homeassistant.core import SupportsResponse
except ImportError:  # v2.3.0: oudere versies kennen dit niet
    SupportsResponse = None
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, PLATFORMS
from .const import CONF_BATTERY_POWER_SENSOR, CONF_INVERT_BATTERY_POWER_SIGN
from .const import (
    CONF_VERKOOP_MIN_WINST_CT,
    CONF_VERKOOP_MIN_WINST_GEMIGREERD,
    DEFAULT_VERKOOP_MIN_WINST_CT,
    VERKOOP_MIN_WINST_OUDE_STANDAARD_CT,
)
from .coordinator import EnergyManagementSystemCoordinator
from .solar_forecast import SolarForecastAccuracyTracker
from .zendure_lokaal import ZendureLokaalMeelezer
from .luchtreiniger_lokaal import LuchtreinigerLokaalMeelezer

# v3.81.0: de lijst staat in const.py, zodat de platformcontrole er
# niet naast kan zitten. Twee lijsten met dezelfde inhoud is precies de
# vorm die op 26 augustus fout bleek bij de cyclusverwachting.

_LOGGER = logging.getLogger(__name__)

DASHBOARD_FILENAME = "energy_management_system_dashboard.yaml"
#: v5.221.0: de achtergrondtekening van het vervallen dashboard; de kopie
#: onder `www/` wordt bij de start opgeruimd.
OUDE_ACHTERGROND_PAD = "www/energy_management_system_overview.svg"

SERVICE_CONFIRM_NILM_DEVICE = "confirm_nilm_device"
# v2.3.0: een vraag stellen over de eigen gegevens.
SERVICE_VRAAG = "vraag"
VRAAG_SERVICE_SCHEMA = vol.Schema({vol.Required("vraag"): cv.string})
SERVICE_REJECT_NILM_DEVICE = "reject_nilm_device"
SERVICE_UNCONFIRM_NILM_DEVICE = "unconfirm_nilm_device"
# v1.1.7: drift accepteren als nieuw normaal, zonder de leergeschiedenis
# weg te gooien.
SERVICE_ACCEPT_NILM_DRIFT = "accept_nilm_device_drift"
# v0.63.118: duplicaatparen beoordelen, spiegelbeeld van confirm/reject
# voor losse apparaten.
SERVICE_DISMISS_NILM_DUPLICATE = "dismiss_nilm_duplicate_pair"
SERVICE_CONFIRM_NILM_DUPLICATE = "confirm_nilm_duplicate_pair"
NILM_SERVICE_SCHEMA = vol.Schema({vol.Required("entity_id"): cv.entity_id})
NILM_DUPLICATE_SERVICE_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id_1"): cv.entity_id,
        vol.Required("entity_id_2"): cv.entity_id,
    }
)


def _verwijder_oude_dashboardkopie(hass: HomeAssistant) -> None:
    """Ruimt de kopie van het vervallen detaildashboard op (v5.219.0).

    Tot v5.218.0 kopieerde de integratie bij elke start een dashboard met 32
    detailpagina's naar de configuratiemap. Die pagina's zijn vervallen (Ruud
    11-11: "Ik heb ze niet gemist"); de cockpit is het enige dashboard. De
    oude kopie blijft anders voorgoed staan.

    Blokkerende bestandsoperatie - alleen aanroepen via
    hass.async_add_executor_job.
    """
    for naam in (DASHBOARD_FILENAME, OUDE_ACHTERGROND_PAD):
        oud = Path(hass.config.path(naam))
        try:
            if oud.is_file():
                oud.unlink()
                _LOGGER.info("Oud bestand van het detaildashboard verwijderd: %s", oud)
        except OSError as err:
            _LOGGER.warning("Oud bestand van het detaildashboard niet verwijderd (%s): %s", oud, err)


# v4.11: de services die deze integratie registreert, zodat ze met de
# LAATSTE config-entry weer verdwijnen. Ze werden bij het opzetten
# geregistreerd en nooit verwijderd; na het opruimen wezen ze naar een
# coordinator die er niet meer was.
EIGEN_SERVICES = (
    SERVICE_CONFIRM_NILM_DEVICE,
    SERVICE_REJECT_NILM_DEVICE,
    SERVICE_UNCONFIRM_NILM_DEVICE,
    SERVICE_ACCEPT_NILM_DRIFT,
    SERVICE_DISMISS_NILM_DUPLICATE,
    SERVICE_CONFIRM_NILM_DUPLICATE,
    SERVICE_VRAAG,
    "confirm_water_source",
    "accumodule_melding",
    "profiel_ronde",
)

def migreer_verkoop_min_winst(opties: dict, data: dict | None = None) -> dict | None:
    """v5.177.0 (B1, akkoord Ruud): de standaard verkoopmarge gaat van 10 naar
    2 ct/kWh. Het optieformulier slaat de standaard mee op, dus een opgeslagen
    10 is niet van een bewuste keuze te onderscheiden: precies 10 wordt
    eenmalig 2; elke andere waarde blijft. Een vlag voorkomt dat een later
    bewust gekozen 10 opnieuw wordt omgezet. None = niets te doen."""
    if opties.get(CONF_VERKOOP_MIN_WINST_GEMIGREERD):
        return None
    nieuw = {**opties, CONF_VERKOOP_MIN_WINST_GEMIGREERD: True}
    try:
        oud = opties.get(CONF_VERKOOP_MIN_WINST_CT, (data or {}).get(CONF_VERKOOP_MIN_WINST_CT))
        if oud is not None and abs(float(oud) - VERKOOP_MIN_WINST_OUDE_STANDAARD_CT) < 1e-9:
            nieuw[CONF_VERKOOP_MIN_WINST_CT] = DEFAULT_VERKOOP_MIN_WINST_CT
    except (TypeError, ValueError):
        pass
    return nieuw


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Energy Management System from a config entry."""
    # v5.177.0 (B1): eenmalig de oude standaard verkoopmarge omzetten.
    try:
        if (nieuw := migreer_verkoop_min_winst(dict(entry.options or {}), dict(entry.data or {}))) is not None:
            hass.config_entries.async_update_entry(entry, options=nieuw)
    except Exception as err:  # noqa: BLE001 - een migratie mag de start nooit tegenhouden
        _LOGGER.warning("Verkoopmarge niet gemigreerd: %s", err)
    config = {**entry.data, **entry.options}

    # v5.71: de cockpit (kaart en strategie) aan de frontend geven.
    # v5.126.2: als ALLEREERSTE. Stond aan het eind van de setup (na het laden
    # van de opslag, de platforms en de meelezers); een dashboard dat in die
    # tijd opende kreeg een 404 op het script en toonde "Configuratiefout" tot
    # de pagina werd herladen (gemeld 25-10).
    try:
        from homeassistant.loader import async_get_integration

        from .cockpit_frontend import async_registreer_cockpit

        integratie = await async_get_integration(hass, DOMAIN)
        await async_registreer_cockpit(hass, str(integratie.version or "0"))
    except Exception as err:  # noqa: BLE001 - het dashboard mag het EMS nooit tegenhouden
        _LOGGER.warning("Cockpitdashboard niet geregistreerd: %s", err)

    coordinator = EnergyManagementSystemCoordinator(hass, config)
    coordinator._wacht_op_eerste_ronde = True  # v5.99.8: zware sensoren wachten
    solar_tracker = SolarForecastAccuracyTracker(hass, config)
    coordinator.solar_tracker = solar_tracker
    solar_tracker.dag_uitsluiten = coordinator.zon_dag_niet_leren  # v5.190.0 (L-EMS-072)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator
    hass.data[DOMAIN][f"{entry.entry_id}_solar_tracker"] = solar_tracker

    # v0.63.115: de opgeslagen NILM-staat MOET geladen zijn voordat de
    # platforms worden opgezet. `NilmConfirmedDevicesSensor.
    # async_added_to_hass` heeft een migratiepad vanuit de eigen
    # herstelde entiteit-state, en die entiteit-attributen zijn met
    # opzet afgekapt op 20 items. Draaide platform-setup eerst (zoals
    # tot en met v0.63.114), dan zag die migratie altijd lege lijsten,
    # sloeg elke herstart opnieuw toe, en overschreef de volledige
    # Store met een afgekapte kopie - waardoor bevestigde apparaten én
    # afgewezen entiteiten permanent op 20 bleven steken en de rest bij
    # elke herstart terugkwam als "onbevestigde kandidaat". Zie
    # `_async_load_nilm_confirmed_devices_store`'s docstring.
    # v1.0.4: alle opgebouwde toestand terugzetten voordat de platforms
    # draaien - zelfde volgorde-eis als de NILM-store (v0.63.115).
    await coordinator.async_load_persisted_state()
    await coordinator.async_load_persisted_nilm_state()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # v5.9: de opslag wint van het sensorherstel. Elke sensor zette in
    # `async_added_to_hass` zijn door HA bewaarde toestand over de
    # coördinator heen - 38 velden, met attributen die afgekapt zijn op
    # 20 items. Nu wordt de opslag daarna nog een keer teruggezet.
    coordinator.herstel_de_opslag_na_de_sensoren()
    await coordinator.async_setup()
    await solar_tracker.async_setup()
    # v5.50: de Zendure-accu zelf meelezen, naast de Zendure-integratie.
    # Alleen lezen en vergelijken. v5.82: ook terugval - is een
    # Zendure-entiteit onbeschikbaar, dan leest het EMS de eigen lezing
    # (`_lokale_vervanging`). Een fout hier mag het EMS nooit tegenhouden.
    try:
        # v5.52: de accuvermogensensor (HomeWizard-stekker) is de
        # onafhankelijke meting waartegen beide bronnen worden gelegd.
        meelezer = ZendureLokaalMeelezer(
            hass,
            referentie=config.get(CONF_BATTERY_POWER_SENSOR),
            referentie_omkeren=bool(config.get(CONF_INVERT_BATTERY_POWER_SIGN, False)),
        )
        await meelezer.async_start()
        coordinator.zendure_lokaal = meelezer
        entry.async_on_unload(meelezer.async_stop)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Zendure-meelezen niet gestart: %s", err)
    # v5.84: de luchtreiniger zelf meelezen via het lokale Tuya-protocol.
    # Alleen lezen; een fout hier mag het EMS nooit tegenhouden.
    try:
        luchtreiniger = LuchtreinigerLokaalMeelezer(hass)
        await luchtreiniger.async_start()
        coordinator.luchtreiniger_lokaal = luchtreiniger
        entry.async_on_unload(luchtreiniger.async_stop)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Luchtreiniger-meelezen niet gestart: %s", err)
    await _start_mix_brug(hass, entry, coordinator, config)
    # v5.219.0: het detaildashboard is vervallen; alleen de oude kopie opruimen.
    await hass.async_add_executor_job(_verwijder_oude_dashboardkopie, hass)

    entry.async_on_unload(entry.add_update_listener(async_update_options))

    # v5.249.0: een tik op een knop in de melding "nieuw apparaat gevonden".
    def _ontdekking_actie(event) -> None:
        try:
            actie = str((event.data or {}).get("action") or "")
            # v5.263.0: de knop "Minder hiervan" loopt via dezelfde luisteraar.
            if coordinator.melding_minder_antwoord(actie) is None:
                coordinator.ontdekking_antwoord(actie)
        except Exception:  # noqa: BLE001 - een knop mag het EMS nooit raken
            _LOGGER.warning("Antwoord op een ontdekking niet verwerkt", exc_info=True)

    entry.async_on_unload(hass.bus.async_listen("mobile_app_notification_action", _ontdekking_actie))
    _async_register_nilm_services(hass)
    _async_register_module_service(hass)
    # v5.251.0: de economische schaduw (v5.187.0) is afgerond en uit de code;
    # het opslagbestand (~0,8 MB) eenmalig opruimen.
    hass.async_create_background_task(_ruim_schaduwopslag_op(hass), "ems_schaduwopslag_opruimen")
    _async_register_profiel_service(hass)

    return True


async def _start_mix_brug(hass: HomeAssistant, entry: ConfigEntry, coordinator, config: dict) -> None:
    """v5.275.0: een of twee SolarFlow Mix-units lokaal aansturen.

    Alleen als er adressen zijn ingesteld; een fout hier mag het EMS nooit
    tegenhouden.
    """
    try:
        from . import mix_lokaal
        from .const import CONF_MIX_ADRESSEN, CONF_MIX_MAX_W, CONF_MIX_P1_ADRES
        from .mix_brug import MixBrug

        mix_adressen = mix_lokaal.adressen(config.get(CONF_MIX_ADRESSEN))
        if mix_adressen:
            p1 = mix_lokaal.adressen(config.get(CONF_MIX_P1_ADRES))
            mix_brug = MixBrug(hass, coordinator, mix_adressen, p1_adres=p1[0] if p1 else None,
                               max_w=mix_lokaal.max_per_unit(config.get(CONF_MIX_MAX_W)))
            await mix_brug.async_start()
            coordinator.mix_brug = mix_brug
            entry.async_on_unload(mix_brug.async_stop)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Lokale aansturing van de Mix niet gestart: %s", err)


async def _ruim_schaduwopslag_op(hass: HomeAssistant) -> None:
    from homeassistant.helpers.storage import Store

    try:
        await Store(hass, 1, "energy_management_system.economische_schaduw").async_remove()
    except Exception:  # noqa: BLE001 - opruimen mag de start nooit raken
        _LOGGER.debug("Opslag economische schaduw niet verwijderd", exc_info=True)


def _async_register_profiel_service(hass: HomeAssistant) -> None:
    """v5.224.0: de eerstvolgende ronde onder de profiler (alleen meten)."""
    if hass.services.has_service(DOMAIN, "profiel_ronde"):
        return

    async def _handle(call: ServiceCall) -> None:
        for key, value in hass.data.get(DOMAIN, {}).items():
            if isinstance(key, str) and key.endswith("_solar_tracker"):
                continue
            if hasattr(value, "vraag_rondeprofiel"):
                value.vraag_rondeprofiel()

    hass.services.async_register(DOMAIN, "profiel_ronde", _handle, schema=vol.Schema({}))



def _async_register_module_service(hass: HomeAssistant) -> None:
    """De melding "Accumodule loopt uit de pas" per module uit- of weer
    aanzetten (v5.68.2), op apparaatnaam - een nieuwe module met een andere
    naam wordt dus vanzelf weer bewaakt."""
    if hass.services.has_service(DOMAIN, "accumodule_melding"):
        return

    async def _handle(call: ServiceCall) -> None:
        naam = str(call.data["naam"]).strip()
        aan = bool(call.data.get("melden", False))
        for key, value in hass.data.get(DOMAIN, {}).items():
            if isinstance(key, str) and key.endswith("_solar_tracker"):
                continue
            if hasattr(value, "zet_module_melding"):
                value.zet_module_melding(naam, aan)

    hass.services.async_register(
        DOMAIN,
        "accumodule_melding",
        _handle,
        schema=vol.Schema(
            {vol.Required("naam"): cv.string, vol.Optional("melden", default=False): cv.boolean}
        ),
    )


def _async_register_nilm_services(hass: HomeAssistant) -> None:
    """Register the confirm/reject NILM-device services (v0.63.39) once
    per Home Assistant instance - not per config entry, to avoid a
    "service already registered" error if the integration's options are
    ever reloaded. Applies the action to every coordinator this
    integration has set up (in practice, just one per household) -
    confirming/rejecting an entity_id that a particular coordinator
    doesn't currently have as a candidate is a harmless no-op there.
    """
    if hass.services.has_service(DOMAIN, SERVICE_CONFIRM_NILM_DEVICE):
        return

    def _iter_coordinators():
        for key, value in hass.data.get(DOMAIN, {}).items():
            if isinstance(key, str) and key.endswith("_solar_tracker"):
                continue
            yield value

    async def _handle_confirm(call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        confirmed_anywhere = False
        for coordinator in _iter_coordinators():
            if coordinator.confirm_nilm_device(entity_id):
                confirmed_anywhere = True
        if not confirmed_anywhere:
            _LOGGER.warning(
                "confirm_nilm_device: %s was not a known NILM candidate",
                entity_id,
            )

    async def _handle_reject(call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        for coordinator in _iter_coordinators():
            coordinator.reject_nilm_device(entity_id)

    async def _handle_unconfirm(call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        unconfirmed_anywhere = False
        for coordinator in _iter_coordinators():
            if coordinator.unconfirm_nilm_device(entity_id):
                unconfirmed_anywhere = True
        if not unconfirmed_anywhere:
            _LOGGER.warning(
                "unconfirm_nilm_device: %s was not a confirmed NILM device",
                entity_id,
            )

    async def _handle_dismiss_duplicate(call: ServiceCall) -> None:
        entity_1 = call.data["entity_id_1"]
        entity_2 = call.data["entity_id_2"]
        for coordinator in _iter_coordinators():
            coordinator.dismiss_nilm_duplicate_pair(entity_1, entity_2)

    async def _handle_confirm_duplicate(call: ServiceCall) -> None:
        entity_1 = call.data["entity_id_1"]
        entity_2 = call.data["entity_id_2"]
        handled_anywhere = False
        for coordinator in _iter_coordinators():
            if coordinator.confirm_nilm_duplicate_pair(entity_1, entity_2):
                handled_anywhere = True
        if not handled_anywhere:
            _LOGGER.warning(
                "confirm_nilm_duplicate_pair: %s is not a confirmed NILM device",
                entity_2,
            )

    async def _handle_accept_drift(call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        geaccepteerd = False
        for coordinator in _iter_coordinators():
            if coordinator.accept_nilm_device_drift(entity_id):
                geaccepteerd = True
        if not geaccepteerd:
            _LOGGER.warning(
                "accept_nilm_device_drift: %s is geen bevestigd NILM-apparaat",
                entity_id,
            )

    async def _handle_vraag(call: ServiceCall) -> dict:
        """v2.3.0, gevraagd: "zodat ik ook vragen kan stellen als: Wat is
        het verwachte verbruik vandaag, wat zijn de kosten vandaag? Hoe
        laat was iedereen thuis, weg etc."

        Geeft het antwoord terug als dienstuitvoer, zodat het in een
        automatisering of script te gebruiken is - en in de
        ontwikkelaarshulpmiddelen direct te lezen.
        """
        vraag = call.data.get("vraag", "")
        for coordinator in _iter_coordinators():
            return coordinator.beantwoord_vraag(vraag)
        return {"gevonden": False, "antwoord": "Geen actieve integratie."}

    hass.services.async_register(
        DOMAIN,
        SERVICE_VRAAG,
        _handle_vraag,
        schema=VRAAG_SERVICE_SCHEMA,
        # v2.3.0: het antwoord komt terug als dienstuitvoer, zodat het in
        # een automatisering te gebruiken is. Home Assistant kent dat pas
        # vanaf 2023.7; op oudere versies wordt de dienst gewoon
        # geregistreerd zonder antwoord.
        **(
            {"supports_response": SupportsResponse.ONLY}
            if SupportsResponse is not None
            else {}
        ),
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CONFIRM_NILM_DEVICE, _handle_confirm, schema=NILM_SERVICE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_ACCEPT_NILM_DRIFT,
        _handle_accept_drift,
        schema=NILM_SERVICE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DISMISS_NILM_DUPLICATE,
        _handle_dismiss_duplicate,
        schema=NILM_DUPLICATE_SERVICE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_CONFIRM_NILM_DUPLICATE,
        _handle_confirm_duplicate,
        schema=NILM_DUPLICATE_SERVICE_SCHEMA,
    )
    async def _handle_confirm_water_source(call: ServiceCall) -> None:
        """v1.18.0, gevraagd: "Misschien is er een mechanisme te
        bedenken zodat ik ook daadwerkelijk kan bevestigen dat
        bijvoorbeeld de wc is doorgespoeld, en je daarvan leert?"

        Dezelfde opzet als de NILM-bevestiging: het vermoeden is een
        startpunt, de bevestiging maakt er een feit van.
        """
        bron = call.data["bron"]
        # v5.48: hass.data bevat de coordinators zelf (en de zonvolgers),
        # geen dicts met een sleutel "coordinator". `.get` op een
        # coordinator gaf een AttributeError: de dienst werkte nooit.
        for coordinator in _iter_coordinators():
            if hasattr(coordinator, "confirm_water_source"):
                coordinator.confirm_water_source(bron)

    hass.services.async_register(
        DOMAIN,
        "confirm_water_source",
        _handle_confirm_water_source,
        schema=vol.Schema({vol.Required("bron"): cv.string}),
    )
    hass.services.async_register(
        DOMAIN, SERVICE_REJECT_NILM_DEVICE, _handle_reject, schema=NILM_SERVICE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_UNCONFIRM_NILM_DEVICE,
        _handle_unconfirm,
        schema=NILM_SERVICE_SCHEMA,
    )


async def async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle options being updated via the options flow."""
    coordinator: EnergyManagementSystemCoordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.config = {**entry.data, **entry.options}

    solar_tracker: SolarForecastAccuracyTracker = hass.data[DOMAIN][
        f"{entry.entry_id}_solar_tracker"
    ]
    solar_tracker.config = {**entry.data, **entry.options}

    await coordinator.async_update()
    # v5.251.0: de jaarafrekening niet pas na een uur met de nieuwe instellingen.
    try:
        coordinator.jaarafrekening_direct_verversen()
    except Exception:  # noqa: BLE001 - verversen mag het opslaan nooit raken
        _LOGGER.debug("Jaarafrekening niet direct ververst", exc_info=True)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    coordinator: EnergyManagementSystemCoordinator = hass.data[DOMAIN][entry.entry_id]
    await coordinator.async_unload()

    solar_tracker: SolarForecastAccuracyTracker = hass.data[DOMAIN][
        f"{entry.entry_id}_solar_tracker"
    ]
    await solar_tracker.async_unload()

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
        hass.data[DOMAIN].pop(f"{entry.entry_id}_solar_tracker")
        # v4.11: en de services, maar alleen met de LAATSTE entry. Ze
        # werden bij het opzetten geregistreerd en nooit verwijderd; na
        # het opruimen wezen ze naar een coordinator die er niet meer
        # was. Met twee entries mag het opruimen van de ene de services
        # van de andere niet weghalen - vandaar de telling.
        resterend = [
            sleutel
            for sleutel in hass.data.get(DOMAIN, {})
            if isinstance(sleutel, str) and not sleutel.endswith("_solar_tracker")
        ]
        if not resterend:
            for naam in EIGEN_SERVICES:
                if hass.services.has_service(DOMAIN, naam):
                    hass.services.async_remove(DOMAIN, naam)

    return unload_ok
