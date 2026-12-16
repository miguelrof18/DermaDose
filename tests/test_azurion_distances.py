from dataclasses import replace
from types import SimpleNamespace
import pytest

from dermadose.entrada.research_policy import prepare_events
from dermadose.domain import InputError, IrradiationEvent


def equipment(policy='reject'):
    geometry = dict(source_to_detector_mm=1044.3, source_to_isocenter_mm=810., source_to_irp_mm=660.)
    return SimpleNamespace(raw={'azurion_profile': dict(name='philips_azurion',
        allow_research_assumptions=True, invalid_distance_policy=policy)},
        geometry_for=lambda _: geometry)


def event(**kwargs):
    return replace(IrradiationEvent(uid='test', plane='single', sid_mm=996.7,
        sod_mm=810., srp_mm=660., ka_r_gy=.00480598), **kwargs)


def test_distances_completed_from_other_event_and_recorded():
    # Antes se detenía; ahora se completan con el otro evento del mismo plano y queda constancia.
    first, second = prepare_events([event(), event(sid_mm=0, sod_mm=0, srp_mm=0)], equipment())
    assert (second.sid_mm, second.sod_mm, second.srp_mm) == (996.7, 810., 660.)
    assert second.ka_r_gy == .00480598
    assert set(second.original['recuperaciones']) == {'sid_mm', 'sod_mm', 'srp_mm'}


def test_sid_never_from_profile_nominal_value():
    original = event(sid_mm=0, sod_mm=None, srp_mm=0)
    with pytest.raises(InputError, match=r'(?i)evento 1/1 .*sid_mm=0.*Ningún otro evento'):
        prepare_events([original], equipment('configured_research'))
    assert original.sid_mm == 0
    assert not original.quality


def test_valid_distances_are_preserved():
    original = event()
    result, = prepare_events([original], equipment())
    assert result.sid_mm == original.sid_mm
    assert result.sod_mm == original.sod_mm
    assert result.srp_mm == original.srp_mm


def test_removed_research_option_is_rejected():
    from dermadose.caso import main
    with pytest.raises(SystemExit) as exc:
        main(['--research-distances'])
    assert exc.value.code == 2
