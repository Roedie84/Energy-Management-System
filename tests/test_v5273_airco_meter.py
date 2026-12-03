"""v5.273.0 - L-EMS-087 (dagcontrole 03-12, akkoord Ruud 03-12): het airco-
vermogen rekenen met de lijn van de P1-meter zodra er genoeg nametingen zijn
(30 blokken over 4 dagen); de Daikin-teller wordt met dezelfde verhouding
bijgesteld. Zonder genoeg metingen verandert er niets."""
from datetime import datetime, timedelta, timezone

from custom_components.energy_management_system import airco_frequentie as af
from custom_components.energy_management_system import airco_ijking as ij
from custom_components.energy_management_system import airco_ritme as ar

TZ = timezone(timedelta(hours=1))


def _blokken(dagen=5, per_dag=8, a=24.1, b=-93.0):
    """Gesloten blokken op fase 2, zoals airco_ijking ze bewaart."""
    uit = []
    for d in range(dagen):
        for k in range(per_dag):
            hz = (20.0, 35.0, 50.0, 65.0)[k % 4]
            t = datetime(2026, 11, 26 + d, 8, 0, tzinfo=TZ) + timedelta(minutes=10 * k)
            uit.append({"t": t.isoformat(), "hz": hz, "extra_w": [0.0, a * hz + b, 0.0],
                        "stabiel": True})
    return {"rust": [], "blokken": uit, "wacht": []}


def test_genoeg_metingen_geeft_de_lijn_van_de_meter():
    uit = ij.meter_omrekening(_blokken())
    assert uit is not None
    assert round(uit["w_per_hz"], 1) == 24.1 and round(uit["basis_w"]) == -93
    assert uit["fase"] == 2 and uit["blokken"] == 40 and uit["dagen"] == 5


def test_te_weinig_blokken_of_dagen_geen_lijn():
    assert ij.meter_omrekening(_blokken(dagen=3, per_dag=12)) is None   # 36 blokken, 3 dagen
    assert ij.meter_omrekening(_blokken(dagen=5, per_dag=5)) is None    # 25 blokken
    assert ij.meter_omrekening(None) is None
    assert ij.meter_omrekening(ij.leeg()) is None


def test_een_onredelijke_lijn_telt_niet():
    # 5 W per Hz: de compressor zou bijna niets trekken
    assert ij.meter_omrekening(_blokken(a=5.0, b=100.0)) is None


def test_de_teller_factor():
    model = _blokken()
    # de teller rekent 27,7 W/Hz - 159 W: dat is te hoog, factor onder 1
    f = ij.teller_factor(model, 27.7, -159.0)
    assert 0.85 < f < 0.95, f
    # zonder ijking geen factor
    assert ij.teller_factor(ij.leeg(), 27.7, -159.0) is None
    # begrensd
    assert ij.teller_factor(model, 60.0, 0.0) == ij.TELLER_FACTOR_MIN


def test_vermogen_met_de_meter_gaat_voor_de_teller():
    model = af.leeg()
    zonder = af.vermogen_w(model, 40.0)
    met = af.vermogen_w(model, 40.0, (24.1, -93.0))
    assert zonder == af.STANDAARD_W_PER_HZ * 40 + af.STANDAARD_BASIS_W
    assert round(met, 1) == round(24.1 * 40 - 93.0, 1)
    assert af.vermogen_w(model, 0.0, (24.1, -93.0)) == 0.0
    assert af.vermogen_w(model, None, (24.1, -93.0)) is None


def test_de_stand_blijft_in_tellereenheid_het_opwarmen_met_de_meter():
    model, loop = af.leeg(), af.nieuwe_teller()
    loop["teller"] = 1.0
    af.ronde(model, loop, hz=50.0, teller_kwh=1.0, uren=0.25, binnen_c=17.0,
             buiten_c=2.0, doel_c=21.0, verwarmt=True, omrekening=(24.1, -93.0))
    teller_w = af.STANDAARD_W_PER_HZ * 50 + af.STANDAARD_BASIS_W
    assert round(loop["rest_kwh"], 4) == round(teller_w / 1000 * 0.25, 4)
    assert model["opwarm_w"] == [round(24.1 * 50 - 93.0, 0)]


def test_de_coordinator_rekent_met_de_meter(make_coordinator, hass):
    c = make_coordinator({})
    ritme = ar.leeg()
    c.airco_ritme = ritme
    assert c._airco_meter_lijn() is None and c._airco_teller_factor() == 1.0
    assert c.get_airco_vermogen()["omrekening_bron"] in ("startwaarden", "Daikin-teller")
    ritme["ijking"] = _blokken()
    lijn = c._airco_meter_lijn()
    assert lijn is not None and round(lijn[0], 1) == 24.1
    uit = c.get_airco_vermogen()
    assert uit["omrekening_bron"] == "P1-meter"
    assert uit["w_per_hz"] == 24.1 and uit["basis_w"] == -93.0
    assert uit["teller_w_per_hz"] == af.STANDAARD_W_PER_HZ
    assert 0.7 <= uit["teller_factor"] < 1.0
    # tegen de meter zelf rekent het EMS nu goed; tegen de teller niet
    assert abs(uit["ijking_p1"]["afwijking_procent"]) < 0.5
    assert uit["ijking_p1_daikin_teller_procent"] > 5


def test_het_uurverbruik_uit_de_teller_wordt_bijgesteld(make_coordinator, hass):
    c = make_coordinator({})
    ritme = ar.leeg()
    ritme["ijking"] = _blokken()
    c.airco_ritme = ritme
    factor = c._airco_teller_factor()
    c._airco_vermogen_w = lambda: 1000.0
    c._airco_buiten_nu = lambda now: 2.0
    loop = af.nieuwe_teller()
    loop["teller"] = 0.0
    c._airco_freq_loop = loop
    t = datetime(2026, 12, 3, 9, 0, tzinfo=TZ)
    c._noteer_airco_verbruik(t, ritme)                       # begin uur 9: stand 0
    loop["totaal_kwh"] = 1.0                                 # de teller liep 1,0 kWh
    c._noteer_airco_verbruik(t + timedelta(hours=1), ritme)  # uur 9 afgesloten
    assert ritme["uurverbruik"]["9"] == [round(1.0 * factor, 3)]
