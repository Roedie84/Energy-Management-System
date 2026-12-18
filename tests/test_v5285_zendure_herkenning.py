"""v5.285.0: Zendure-units en accumodules zelf herkennen (Ruud 17-12).

"Ik wil dat het EMS flexibel wordt als ik later een 2e 2400ac+ toevoeg of
een accu weghaal dat zonder aanpassingen door het EMS wordt herkend."
De situatie van 18-12: de 2400 AC (achter de kWh-meter, 2 modules) blijft op
2.400 W, de 2400 AC+ komt erbij op een stopcontact met 600 W.
"""
from custom_components.energy_management_system import zendure_inventaris as ZI


def _unit(sn, naam, sfx="", dev=None):
    e = lambda k: f"sensor.solarflow_2400_ac_{k}{sfx}"  # noqa: E731
    n = lambda k: f"number.solarflow_2400_ac_{k}{sfx}"  # noqa: E731
    return {"id": dev or sn, "naam": naam, "model": naam, "sn": sn, "via": None, "entiteiten": {
        "electric_level": e("electric_level"), "total_kwh": e("total_kwh"), "available_kwh": e("available_kwh"),
        "charge_max_limit": e("charge_max_limit"), "inverse_max_power": e("inverse_max_power"),
        "grid_input_power": e("grid_input_power"), "output_home_power": e("output_home_power"),
        "aggr_grid_input_power": e("aggr_grid_input_power"), "aggr_output_home": e("aggr_output_home"),
        "hyper_tmp": e("hyper_tmp"), "min_soc": n("min_soc"), "soc_set": n("soc_set")}}


def _module(nr, via):
    return {"id": f"m{nr}", "naam": f"AB3000 {nr}", "model": "AB3000", "sn": f"FO{nr}", "via": via,
            "entiteiten": {k: f"sensor.ab3000_{nr}_{k}" for k in ZI.MODULE_VELDEN}}


MANAGER = {"id": "mgr", "naam": "Zendure Manager", "model": "", "sn": "", "via": None, "entiteiten": {
    "global_soc": "sensor.zendure_manager_global_soc", "total_kwh": "sensor.zendure_manager_total_kwh",
    "available_kwh": "sensor.zendure_manager_available_kwh", "operation": "select.zendure_manager_operation",
    "manual_power": "number.zendure_manager_manual_power", "operation_state": "sensor.zendure_manager_operation_state"}}

OUD = _unit("HOA1", "SolarFlow 2400 AC", dev="oud")
NIEUW = _unit("HOA2", "SolarFlow 2400 AC+", sfx="_2", dev="nieuw")

CONFIG = {
    "battery_soc_sensor_entity": "sensor.solarflow_2400_ac_electric_level",
    "battery_power_sensor_entity": "sensor.zendure_batterij_vermogen",
    "battery_charge_energy_sensor_entity": "sensor.zendure_batterij_energy_import",
    "invert_battery_power_sign": True,
    "manual_charge_power": -2400.0, "manual_discharge_power": 2400.0, "negative_price_charge_power": -2400.0,
}
IDS = {k: f"sensor.ems_{k}" for k in ("vermogen", "geladen", "geleverd", "max_laden", "max_ontladen")}


def _staten(**extra):
    s = {OUD["entiteiten"]["electric_level"]: "98", OUD["entiteiten"]["charge_max_limit"]: "2400",
         OUD["entiteiten"]["inverse_max_power"]: "2400", NIEUW["entiteiten"]["electric_level"]: "40",
         NIEUW["entiteiten"]["charge_max_limit"]: "2400", NIEUW["entiteiten"]["inverse_max_power"]: "2400"}
    s.update(extra)
    return s


def test_een_unit_achter_de_meter_verandert_niets_aan_de_meting():
    inv = ZI.inventaris([MANAGER, OUD, _module("01", "oud"), _module("02", "oud")], _staten())
    laag = ZI.overlay(inv, CONFIG, meter_unit="HOA1", totaal_ids=IDS, grenzen={}, fabriek_een_unit=2400)
    assert "battery_power_sensor_entity" not in laag  # de meter blijft
    assert laag["battery_soc_sensor_entity"] == "sensor.solarflow_2400_ac_electric_level"
    assert laag["battery_max_charge_power_entity"] == "sensor.solarflow_2400_ac_charge_max_limit"
    assert laag["battery_module_soc_sensor_entities"] == ["sensor.ab3000_01_soc_level", "sensor.ab3000_02_soc_level"]
    assert ZI.handmatige_vermogens(CONFIG, 2400, 2400, 2400) == {
        "manual_charge_power": -2400, "negative_price_charge_power": -2400, "manual_discharge_power": 2400}


def test_ac_plus_erbij_met_600_w_totalen_uit_manager_en_som_van_grenzen():
    inv = ZI.inventaris([MANAGER, OUD, NIEUW, _module("01", "oud")], _staten())
    grenzen = ZI.grenzen_uit_tekst("SolarFlow 2400 AC+=600")
    laag = ZI.overlay(inv, CONFIG, meter_unit="HOA1", totaal_ids=IDS, grenzen=grenzen, fabriek_een_unit=2400)
    assert laag["battery_soc_sensor_entity"] == "sensor.zendure_manager_global_soc"
    assert laag["battery_total_capacity_sensor_entity"] == "sensor.zendure_manager_total_kwh"
    assert laag["available_energy_sensor_entity"] == "sensor.zendure_manager_available_kwh"
    # de meter meet alleen de oude unit: nu de eigen totaalsensoren
    assert laag["battery_power_sensor_entity"] == "sensor.ems_vermogen"
    assert laag["battery_charge_energy_sensor_entity"] == "sensor.ems_geladen"
    assert laag["battery_max_charge_power_entity"] == "sensor.ems_max_laden"
    # ondergrens/bovengrens/temperatuur van de unit die al ingesteld was
    assert laag["battery_min_soc_number_entity"] == "number.solarflow_2400_ac_min_soc"
    assert ZI.max_totaal(inv, _staten(), grenzen, "laden") == 3000
    assert ZI.max_totaal(inv, _staten(), grenzen, "ontladen") == 3000
    assert ZI.handmatige_vermogens(CONFIG, 3000, 3000, 2400) == {
        "manual_charge_power": -3000, "negative_price_charge_power": -3000, "manual_discharge_power": 3000}


def test_een_bewust_lager_handmatig_vermogen_blijft_staan():
    cfg = {**CONFIG, "manual_charge_power": -1200.0}
    assert "manual_charge_power" not in ZI.handmatige_vermogens(cfg, 3000, 3000, 2400)


def test_grens_op_serienummer_en_nooit_boven_de_fabrieksgrens():
    grenzen = ZI.grenzen_uit_tekst("hoa2 = 600W, HOA1=5000")
    assert ZI.unit_grens(NIEUW, _staten(), grenzen, "laden") == 600
    assert ZI.unit_grens(OUD, _staten(), grenzen, "laden") == 2400


def test_offline_unit_telt_niet_mee():
    staten = _staten(**{NIEUW["entiteiten"]["electric_level"]: "unavailable"})
    inv = ZI.inventaris([MANAGER, OUD, NIEUW], staten)
    assert ZI.max_totaal(inv, staten, {}, "laden") == 2400
    assert [u["online"] for u in inv["units"]] == [True, False]


def test_vermogen_totaal_in_de_richting_van_de_meter():
    staten = _staten(**{OUD["entiteiten"]["grid_input_power"]: "2400", OUD["entiteiten"]["output_home_power"]: "0",
                        NIEUW["entiteiten"]["grid_input_power"]: "0", NIEUW["entiteiten"]["output_home_power"]: "600"})
    inv = ZI.inventaris([OUD, NIEUW], staten)
    assert ZI.vermogen_totaal(inv, staten) == 1800  # 2400 laden, 600 ontladen


def test_tellers_lopen_door_als_een_unit_erbij_komt_of_weggaat():
    a_in, a_uit = OUD["entiteiten"]["aggr_grid_input_power"], OUD["entiteiten"]["aggr_output_home"]
    b_in = NIEUW["entiteiten"]["aggr_grid_input_power"]
    t = ZI.tellers_bij(None, ZI.inventaris([OUD], _staten()), {a_in: 100.0, a_uit: 50.0})
    assert t["geladen_kwh"] == 0  # eerste keer: alleen de stand onthouden
    t = ZI.tellers_bij(t, ZI.inventaris([OUD], _staten()), {a_in: 101.0, a_uit: 50.5})
    assert (t["geladen_kwh"], t["geleverd_kwh"]) == (1.0, 0.5)
    # AC+ erbij met een teller van 300: geen sprong
    inv = ZI.inventaris([OUD, NIEUW], _staten())
    t = ZI.tellers_bij(t, inv, {a_in: 101.0, a_uit: 50.5, b_in: 300.0})
    assert t["geladen_kwh"] == 1.0
    t = ZI.tellers_bij(t, inv, {a_in: 101.0, a_uit: 50.5, b_in: 300.4})
    assert t["geladen_kwh"] == 1.4
    # oude unit weg: totaal blijft staan
    t = ZI.tellers_bij(t, ZI.inventaris([NIEUW], _staten()), {b_in: 300.6})
    assert t["geladen_kwh"] == 1.6


def test_alleen_de_nieuwe_unit_niet_achter_de_meter_gebruikt_eigen_metingen():
    inv = ZI.inventaris([MANAGER, NIEUW], _staten())
    laag = ZI.overlay(inv, CONFIG, meter_unit="HOA1", totaal_ids=IDS, grenzen={}, fabriek_een_unit=2400)
    assert laag["battery_power_sensor_entity"] == "sensor.ems_vermogen"
    assert laag["battery_soc_sensor_entity"] == "sensor.solarflow_2400_ac_electric_level_2"


def test_module_weg_uit_de_bewaking_en_gemeld():
    inv1 = ZI.inventaris([OUD, _module("01", "oud"), _module("02", "oud")], _staten())
    inv2 = ZI.inventaris([OUD, _module("02", "oud")], _staten())
    assert ZI.module_lijsten(inv2)["battery_module_soc_sensor_entities"] == ["sensor.ab3000_02_soc_level"]
    zinnen = ZI.wijzigingen(ZI.stand_om_te_bewaren(inv1), inv2)
    assert zinnen == ["Accumodule AB3000 01 is weg; uit de modulebewaking gehaald."]


def test_meldingen_bij_unit_erbij_en_offline_maar_niet_de_eerste_keer():
    inv1 = ZI.inventaris([OUD], _staten())
    assert ZI.wijzigingen(None, inv1) == []
    inv2 = ZI.inventaris([OUD, NIEUW], _staten())
    assert ZI.wijzigingen(ZI.stand_om_te_bewaren(inv1), inv2)[0].startswith("Nieuwe unit herkend: SolarFlow 2400 AC+")
    staten = _staten(**{NIEUW["entiteiten"]["electric_level"]: "unavailable"})
    inv3 = ZI.inventaris([OUD, NIEUW], staten)
    assert ZI.wijzigingen(ZI.stand_om_te_bewaren(inv2), inv3) == [
        "SolarFlow 2400 AC+ is offline; het EMS rekent verder met de andere units."]


def test_tweede_ac_plus_later_ook_zonder_aanpassing():
    derde = _unit("HOA3", "SolarFlow 2400 AC+", sfx="_3", dev="derde")
    staten = _staten(**{derde["entiteiten"]["electric_level"]: "50"})
    inv = ZI.inventaris([MANAGER, OUD, NIEUW, derde], staten)
    assert ZI.max_totaal(inv, staten, {}, "laden") == 7200
    assert len(inv["units"]) == 3


# --- de laag over de instellingen (mixin) -----------------------------------

from types import SimpleNamespace  # noqa: E402

from custom_components.energy_management_system.zendure_herkenning import ZendureHerkenningMixin  # noqa: E402


class _Staten:
    def __init__(self, d):
        self.d = d

    def get(self, e):
        return SimpleNamespace(state=self.d[e]) if e in self.d else None


class _Nep(ZendureHerkenningMixin):
    def __init__(self, apparaten, staten, config):
        self.hass = SimpleNamespace(states=_Staten(staten))
        self.config = dict(config)
        self._apparaten = apparaten
        self.meldingen = []

    def _zendure_apparaten(self):
        return self._apparaten

    def _zendure_eigen_ids(self):
        self._zendure_ids = dict(IDS)
        return self._zendure_ids

    def _zendure_luister(self, inv):
        pass

    def _dispatch_notification(self, **kw):
        self.meldingen.append(kw["message"])


def test_laag_erover_en_weer_eraf_als_de_unit_weggaat():
    staten = _staten(**{OUD["entiteiten"]["grid_input_power"]: "0", OUD["entiteiten"]["output_home_power"]: "300",
                        NIEUW["entiteiten"]["grid_input_power"]: "0", NIEUW["entiteiten"]["output_home_power"]: "200"})
    cfg = {**CONFIG, "zendure_grens_per_unit": "SolarFlow 2400 AC+=600"}
    nep = _Nep([MANAGER, OUD], staten, cfg)
    nep.zendure_herken()
    assert nep.config["battery_power_sensor_entity"] == "sensor.zendure_batterij_vermogen"
    assert nep.zendure_herkenning["meter_unit"] == "HOA1"
    assert nep.meldingen == []
    # de AC+ komt erbij
    nep._apparaten = [MANAGER, OUD, NIEUW]
    nep.zendure_herken()
    assert nep.config["battery_power_sensor_entity"] == "sensor.ems_vermogen"
    assert nep.config["manual_charge_power"] == -3000
    assert nep._zendure_live_waarde("sensor.ems_max_laden") == 3000
    assert nep._zendure_live_waarde("sensor.ems_vermogen") == -500
    assert nep.meldingen and "SolarFlow 2400 AC+" in nep.meldingen[0]
    # de AC+ gaat weer weg: de meter en 2400 W terug
    nep._apparaten = [MANAGER, OUD]
    nep.zendure_herken()
    assert nep.config["battery_power_sensor_entity"] == "sensor.zendure_batterij_vermogen"
    assert nep.config["manual_charge_power"] == -2400
    assert nep.config["battery_soc_sensor_entity"] == "sensor.solarflow_2400_ac_electric_level"


def test_herkenning_uit_zet_de_opgeslagen_instellingen_terug():
    nep = _Nep([MANAGER, OUD, NIEUW], _staten(), CONFIG)
    nep.zendure_herken()
    assert nep.config["battery_soc_sensor_entity"] == "sensor.zendure_manager_global_soc"
    nep.config["zendure_herkenning_aan"] = False
    nep.zendure_herken()
    assert nep.config["battery_soc_sensor_entity"] == "sensor.solarflow_2400_ac_electric_level"
    assert nep.config["battery_power_sensor_entity"] == "sensor.zendure_batterij_vermogen"


def test_zonder_zendure_integratie_verandert_er_niets():
    nep = _Nep([], {}, CONFIG)
    assert nep.zendure_herken() is None
    assert nep.config == CONFIG


def test_v5285_1_grens_op_naam_met_spatie_achteraan():
    unit = {**NIEUW, "naam": "SolarFlow 2400 AC+ "}
    assert ZI.unit_grens(unit, _staten(), ZI.grenzen_uit_tekst("SolarFlow 2400 AC+=600"), "laden") == 600


def test_v5285_1_luisteraars_lopen_in_de_event_loop():
    from pathlib import Path

    import custom_components.energy_management_system as pkg

    for naam in ("zendure_sensoren.py", "zendure_herkenning.py"):
        bron = (Path(pkg.__file__).parent / naam).read_text()
        assert "lambda _e" not in bron, naam
        assert "@callback" in bron, naam


class _Register:
    def __init__(self, ids):
        self.ids = set(ids)

    def async_get(self, e):
        return object() if e in self.ids else None


def test_v5285_2_weggehaalde_module_ook_uit_de_opgeslagen_instellingen(monkeypatch):
    oude = {k: [f"sensor.ab3000_01_{veld}", f"sensor.ab3000_02_{veld}"] for veld, k in ZI.MODULE_VELDEN.items()}
    nep = _Nep([MANAGER, OUD, _module("02", "oud")], _staten(), {**CONFIG, **oude})
    opgeslagen = []
    nep._ontdekking_zet_instelling = lambda lijsten: opgeslagen.append(lijsten) or True
    bestaande = {f"sensor.ab3000_02_{v}" for v in ZI.MODULE_VELDEN} | set(OUD["entiteiten"].values()) | {
        "sensor.zendure_batterij_vermogen", "sensor.zendure_batterij_energy_import"}
    nep._zendure_bestaat_functie = lambda: (lambda e: e in bestaande)
    nep.zendure_herken()
    assert len(opgeslagen) == 1
    assert opgeslagen[0]["battery_module_soc_sensor_entities"] == ["sensor.ab3000_02_soc_level"]
    # een tweede ronde slaat niets meer op
    nep.zendure_herken()
    assert len(opgeslagen) == 1
