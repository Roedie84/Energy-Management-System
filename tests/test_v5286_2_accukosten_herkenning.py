"""v5.286.2: accukosten pas in het geheugen na de eerste Zendure-herkenning.

Live 19-12 12:20: na de herstart stond er een kwartier lang 4,75 ct slijtage in
de accukosten, terwijl het plan met 1,68 ct rekende (de capaciteit van de AC+
telde nog niet mee).
"""
from datetime import datetime, timezone

import pytest


@pytest.mark.parametrize("aan, herkenning, bewaard", [
    (True, {}, False),
    (True, {"stand": {}}, True),
    (False, {}, True),
])
def test_cache_wacht_op_herkenning(make_coordinator, aan, herkenning, bewaard):
    c = make_coordinator()
    c.zendure_herkenning_aan = lambda: aan
    c.zendure_herkenning = herkenning
    c.get_wear_cost_overview = lambda: {"slijtage_ct_per_kwh": 1.68}
    c._accukosten_cache = None
    c.get_accukosten(datetime(2026, 12, 19, 11, 20, tzinfo=timezone.utc))
    assert (c._accukosten_cache is not None) is bewaard
