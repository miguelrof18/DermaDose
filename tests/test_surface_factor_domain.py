"""Domain of the tabulated surface factors and the opt-in small-field clamp."""
import csv
from collections import defaultdict
from importlib.resources import files
from types import SimpleNamespace

import numpy as np
import pytest

from skindose_verifier.domain import InputError
from skindose_verifier.surface_factors import make_event_provider

DATA = files("skindose_verifier").joinpath("data")
CLINICAL = ["benmakhlouf_2011/table3_clinical.csv", *(f"{d}/derived_clinical.csv" for d in (
    "derived_azurion_hvl", "derived_azurion_spekpy", "derived_azurion_qc_conditional", "derived_mrc200_nominal"))]


@pytest.mark.parametrize("name", CLINICAL)
def test_combined_factor_increases_with_field_side(name):
    """Premise of clamp_small_field_conservative: k_BS*k_f grows with the field."""
    groups = defaultdict(dict)
    for row in csv.DictReader(DATA.joinpath(name).read_text(encoding="utf-8").splitlines()):
        key = (row["kvp"], row["inherent_al_mm"], row["added_cu_mm"])
        groups[key][float(row["field_side_cm"])] = float(row["k_bs"])*float(row["k_f"])
    for values in groups.values():
        sides = sorted(values)
        assert all(values[b] >= values[a] for a, b in zip(sides, sides[1:]))


def provider(**changes):
    spec = {"provider": "benmakhlouf_2011", "inherent_al_mm": 3.1, "target": "W", "field_shape_policy": "square_only",
            "incident_kerma_basis": "free_in_air_without_backscatter",
            "quality_basis": "event_kvp_filtration_proxy_at_surface", "provenance": "test",
            "allow_water_phantom_approximation": True, **changes}
    return make_event_provider(spec)


EVENT = SimpleNamespace(uid="1", kvp=80., filtration_mm_cu=0.1, field_width_mm=100., field_height_mm=100.,
                        original={}, quality={"filtration_mm_cu": "copper"})


def test_small_field_stops_by_default():
    with pytest.raises(InputError, match="field_side_cm"):
        provider().evaluate_event(EVENT, np.array([16., 100.]))


def test_small_field_clamp_uses_smallest_side_and_is_audited():
    clamped = provider(out_of_domain="clamp_small_field_conservative").evaluate_event(EVENT, np.array([9., 25., 100.]))
    reference = provider().evaluate_event(EVENT, np.array([25., 25., 100.]))
    np.testing.assert_array_equal(clamped.k_bs, reference.k_bs)
    np.testing.assert_array_equal(clamped.k_f, reference.k_f)
    audit = clamped.audit["field_side_clamp"]
    assert audit["clamped_points"] == 1 and audit["clamped_side_cm"] == 5. and audit["smallest_requested_side_cm"] == 3.
    assert provider().evaluate_event(EVENT, np.array([100.])).audit["field_side_clamp"] is None


def test_clamp_never_extends_large_fields_or_beam_quality():
    p = provider(out_of_domain="clamp_small_field_conservative")
    with pytest.raises(InputError, match="field_side_cm"):
        p.evaluate_event(EVENT, np.array([40.**2]))
    with pytest.raises(InputError, match="kvp"):
        p.evaluate_event(SimpleNamespace(**{**vars(EVENT), "kvp": 45.}), np.array([100.]))


def test_unknown_out_of_domain_policy_rejected():
    with pytest.raises(InputError, match="out_of_domain"):
        provider(out_of_domain="nearest")
