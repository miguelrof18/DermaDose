"""RDSR value extraction on SR trees built in memory (no pydicom needed).

The parser only walks ContentSequence attributes, so plain namespaces stand in
for pydicom datasets. Codes and VM follow DICOM PS3.16 TID 10003/10003B/10003C.
"""
from types import SimpleNamespace as N

import pytest

from skindose_verifier.domain import InputError
from skindose_verifier.rdsr import parse_event


def code(value, scheme="DCM"):
    return N(CodeValue=value, CodingSchemeDesignator=scheme, CodeMeaning=value)


def num(concept, value, unit):
    return N(ValueType="NUM", ConceptNameCodeSequence=[code(concept)],
             MeasuredValueSequence=[N(NumericValue=str(value), MeasurementUnitsCodeSequence=[code(unit, "UCUM")])])


def container(concept, *children):
    return N(ValueType="CONTAINER", ConceptNameCodeSequence=[code(concept)], ContentSequence=list(children))


def event(*extra, kvp=(80,), pulses=None):
    source = [num("113738", 1.5, "mGy"), *(num("113733", v, "kV") for v in kvp)]
    if pulses is not None:
        source.append(num("113768", pulses, "{pulse}"))
    return container(
        "113706",
        N(ValueType="UIDREF", ConceptNameCodeSequence=[code("113769")], UID="1.2.3.4"),
        N(ValueType="CODE", ConceptNameCodeSequence=[code("113764")], ConceptCodeSequence=[code("113622")]),
        num("122130", 25, "dGy.cm2"), num("113750", 120, "cm"), num("113748", 810, "mm"),
        num("113737", 0.66, "m"), num("112011", -30, "deg"), num("112012", 15, "deg"),
        *source, *extra)  # TID 10003B rows are included directly in the event


def test_units_are_converted_to_gy_mm_and_gy_m2():
    ev = parse_event(event())
    assert ev.ka_r_gy == pytest.approx(1.5e-3)
    assert ev.kap_gy_m2 == pytest.approx(25e-5)
    assert (ev.sid_mm, ev.sod_mm, ev.srp_mm) == pytest.approx((1200., 810., 660.))
    assert (ev.primary_deg, ev.secondary_deg) == (-30., 15.)


def test_per_pulse_kvp_is_averaged_and_audited():
    ev = parse_event(event(kvp=(78, 80, 82, 80), pulses=4))
    assert ev.kvp == pytest.approx(80.)
    assert ev.quality["kvp"] == "mean_of_per_pulse_values"
    audit = ev.original["per_pulse_aggregation"]["kvp"]
    assert (audit["count"], audit["minimum"], audit["maximum"]) == (4, 78., 82.)


def test_per_pulse_kvp_count_must_match_number_of_pulses():
    with pytest.raises(InputError, match="Number of Pulses"):
        parse_event(event(kvp=(78, 82), pulses=3))


def test_per_pulse_exposure_is_summed_only_with_pulse_count():
    exposures = [num("113736", v, "uA.s") for v in (1000, 1500, 2000)]
    with_count = event(*exposures, pulses=3)
    ev = parse_event(with_count)
    assert ev.exposure_mas == pytest.approx(4.5)
    assert ev.quality["exposure_mas"] == "sum_of_per_pulse_values"
    with pytest.raises(InputError, match="Number of Pulses"):
        parse_event(event(*exposures))


def test_repeated_single_valued_concept_still_rejected():
    with pytest.raises(InputError, match="múltiples distintas"):
        parse_event(event(num("113750", 1100, "mm")))


def test_identical_repeats_are_one_value():
    ev = parse_event(event(kvp=(80, 80)))
    assert ev.kvp == 80. and ev.quality["kvp"] == "present"
