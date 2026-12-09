"""The generated MIIO table (miot/miio_specs.py).

scripts/transpile_miio.py compiles every hass-xiaomi-miot entry into
lambdas: template reads, set_template writes; miot_lan.py calls them as
(value, props, max_val): props holds the device values of the lambda's
deps (read_deps for template, write_deps for set_template), max_val is
the range maximum or None.
These tests read the real generated file and check its structure, the same
way for every model.
"""
import inspect
import re

import pytest

from custom_components.xiaomi_home.miot.miot_lan import MIIO_SPECS

VALID_FIELDS = {'prop', 'setter', 'read_deps', 'write_deps', 'template',
                'set_template'}


def _all_models():
    return sorted(MIIO_SPECS)


def _all_entries():
    return [(model, key, cfg) for model in _all_models()
            for key, cfg in MIIO_SPECS[model]['miio_specs'].items()]


# --- structure ------------------------------------------------------------

def test_the_table_loads() -> None:
    assert MIIO_SPECS, 'MIIO_SPECS must not be empty'


def test_every_model_has_miio_specs() -> None:
    for model in _all_models():
        assert MIIO_SPECS[model].get('miio_specs'), model


@pytest.mark.parametrize('model,key,cfg', _all_entries())
def test_entry_shape(model, key, cfg) -> None:
    """'prop.<siid>.<piid>' keys; known fields only: every conversion is a
    lambda (a dict or a format left in the table would not be applied); a
    miio property name; setter True or a method."""
    parts = key.split('.')
    assert len(parts) == 3 and parts[0] == 'prop', (model, key)
    assert all(p.isdigit() and int(p) > 0 for p in parts[1:]), (model, key)
    assert not set(cfg) - VALID_FIELDS, (model, key, set(cfg))
    assert isinstance(cfg.get('prop'), str) and cfg['prop'], (model, key)
    setter = cfg.get('setter')
    assert setter is None or setter is True or isinstance(setter, str), (
        model, key)


@pytest.mark.parametrize('model,key,cfg', _all_entries())
def test_templates_take_value_props_max(model, key, cfg) -> None:
    """miot_lan.py calls both templates as (value, props, max_val)."""
    for field in ('template', 'set_template'):
        if field in cfg:
            assert callable(cfg[field]), (model, key, field)
            assert len(inspect.signature(cfg[field]).parameters) == 3, (
                model, key, field)


@pytest.mark.parametrize('model,key,cfg', _all_entries())
def test_each_deps_list_is_what_its_lambda_reads(model, key, cfg) -> None:
    """The translator reads read_deps before template, write_deps before
    set_template: a name a lambda reads and its list lacks is a value the
    lambda never gets."""
    for field, deps in (('template', 'read_deps'),
                        ('set_template', 'write_deps')):
        if field in cfg:
            read = re.findall(r'props\.get\(\s*["\'](\w+)',
                              inspect.getsource(cfg[field]))
            assert sorted(set(read)) == cfg.get(deps, []), (model, key, field)


@pytest.mark.parametrize('model,key,cfg', _all_entries())
def test_templates_run_on_plausible_values(model, key, cfg) -> None:
    """The lambdas run on the inputs the translator gives them: props with
    the deps (or without them, when the device does not answer), max_val
    None on reads and the range maximum or None on writes."""
    if 'template' in cfg:
        cfg['template'](50, {}, None)
    if 'set_template' in cfg:
        for max_val in (None, 4, 100):
            result = cfg['set_template'](1, {}, max_val)
            assert isinstance(result, (list, dict, int, float)), (
                model, key, result)
