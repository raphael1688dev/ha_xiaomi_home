"""The MIIO table generator (scripts/transpile_miio.py), synthetic models.

- Every hass-xiaomi-miot entry becomes lambdas: a {miio: MIoT} dict reads
  into MIoT and writes back, format onoff and value_ratio become lambdas
  too, templates become translated lambdas.
- extend_model replaces the parent's entry whole; None in a child or in
  FIXES removes the entry, an inherited one included.
- Whatever the generator cannot translate stops it, and no table is
  written; emit() produces runnable Python and escapes strings.
- read_deps and write_deps are taken from the lambda texts: what template,
  resp. set_template, reads in props.
"""
import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest

_PATH = Path(__file__).parent.parent / 'scripts' / 'transpile_miio.py'
_SPEC = importlib.util.spec_from_file_location('transpile_miio', _PATH)
transpile = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(transpile)

PARENT = 'test.synthetic.parent'
CHILD = 'test.synthetic.child'
ALIAS = 'test.synthetic.alias'


def _source() -> dict:
    return {
        PARENT: {
            'chunk_properties': 1,
            'miio_commands': [{'method': 'get_status', 'values': True}],
            'miio_specs': {
                'prop.2.1': {'prop': 'power', 'setter': True,
                             'format': 'onoff'},
                'prop.2.2': {'prop': 'mode', 'setter': 'set_mode',
                             'dict': {'idle': 0, 'auto': 1, 'boost': 1},
                             'default': 0},
                'prop.2.3': {'prop': 'temp', 'value_ratio': 0.1},
                'prop.2.4': {
                    'prop': 'level', 'setter': True,
                    'template': '{{ props.natural_level|default(value,true)'
                                '|int(0) }}',
                    'set_template': '{{ [value|int] }}'},
            },
        },
        CHILD: {
            'extend_model': PARENT,
            'chunk_properties': 15,
            'miio_specs': {
                'prop.2.2': {'prop': 'speed'},
                'prop.2.3': None,
            },
        },
        ALIAS: CHILD,
    }


def _compile(source: dict, fixes: dict = None) -> tuple[dict, list]:
    errors = []
    with patch.object(transpile, 'ERRORS', errors), \
            patch.dict(transpile.FIXES, fixes or {}):
        table = {model: transpile.compile_model(model, source)
                 for model in source}
    return table, errors


def _table(source: dict, fixes: dict = None) -> dict:
    """The table as the integration loads it: the emit() text is executed."""
    table, errors = _compile(source, fixes)
    assert not errors, errors
    namespace = {}
    exec(transpile.emit(table), namespace)  # pylint: disable=exec-used
    return namespace['MIIO_SPECS']


def test_a_dict_reads_miio_into_miot_and_writes_back() -> None:
    entry = _table(_source())[PARENT]['miio_specs']['prop.2.2']
    assert entry['setter'] == 'set_mode'
    assert entry['template']('auto', {}, None) == 1
    assert entry['template']('unknown', {}, None) == 0      # default
    # one MIoT value with two miio values: the first is written
    assert entry['set_template'](1, {}, None) == ['auto']
    assert entry['set_template'](0, {}, None) == ['idle']


def test_onoff_and_value_ratio_become_lambdas() -> None:
    specs = _table(_source())[PARENT]['miio_specs']
    power, temp = specs['prop.2.1'], specs['prop.2.3']
    assert power['template']('on', {}, None) is True
    assert power['template']('off', {}, None) is False
    assert power['set_template'](False, {}, None) == ['off']
    assert temp['template'](215, {}, None) == 21.5
    assert 'set_template' not in temp                       # not writable


def test_a_template_becomes_a_lambda() -> None:
    entry = _table(_source())[PARENT]['miio_specs']['prop.2.4']
    assert entry['template'](3, {'natural_level': 50}, None) == 50
    # default(value, true): a zero in props falls back to the property's value
    assert entry['template'](3, {'natural_level': 0}, None) == 3
    assert entry['set_template']('4', {}, None) == [4]


def test_each_lambda_gets_its_own_deps() -> None:
    """read_deps is what template reads in props, write_deps what
    set_template reads: a read asks the device for read_deps only, so the
    mode, whose write needs the level, is read with one request."""
    specs = _table({PARENT: {'miio_specs': {
        'prop.2.1': {
            'prop': 'natural_level', 'setter': True,
            'template': '{{ 1 if value|int(0) > 0 else 0 }}',
            'set_template': (
                '{% set nlv = props.natural_level|default(0)|int(0) %}'
                '{{ {"method": "set_natural_level" if nlv else '
                '"set_speed_level","params": [value|int(0)],} }}')},
        'prop.2.2': {
            'prop': 'speed_level', 'setter': True,
            'template': '{{ props.natural_level|default(value,true)|int(0) }}',
            'set_template': '{{ [value,"smooth",500] }}'},
        'prop.2.3': {'prop': 'power', 'setter': True, 'format': 'onoff'},
    }}})[PARENT]['miio_specs']
    assert specs['prop.2.1']['write_deps'] == ['natural_level']
    assert 'read_deps' not in specs['prop.2.1']
    assert specs['prop.2.2']['read_deps'] == ['natural_level']
    assert 'write_deps' not in specs['prop.2.2']
    assert 'read_deps' not in specs['prop.2.3']
    assert 'write_deps' not in specs['prop.2.3']


def test_a_child_entry_replaces_the_parent_entry_whole() -> None:
    table = _table(_source())
    child = table[CHILD]
    assert child['chunk_properties'] == 15
    assert child['miio_commands'] == _source()[PARENT]['miio_commands']
    assert child['miio_specs']['prop.2.2'] == {'prop': 'speed'}
    assert 'prop.2.3' not in child['miio_specs']            # None in the child
    assert set(child['miio_specs']) == {'prop.2.1', 'prop.2.2', 'prop.2.4'}
    assert set(table[ALIAS]['miio_specs']) == set(child['miio_specs'])


def test_fixes_replace_or_remove_entries_even_inherited_ones() -> None:
    fix = {'prop': 'speed', 'setter': True,
           'template': 'lambda value, props, max_val: value * 2',
           'set_template': 'lambda value, props, max_val: [value // 2]'}
    table = _table(_source(), fixes={
        CHILD: {'prop.2.1': None, 'prop.2.2': fix, 'prop.2.9': None}})
    child = table[CHILD]['miio_specs']
    assert 'prop.2.1' not in child
    assert 'prop.2.1' in table[PARENT]['miio_specs']
    assert child['prop.2.2']['template'](3, {}, None) == 6
    assert child['prop.2.2']['set_template'](6, {}, None) == [3]
    assert set(child) == {'prop.2.2', 'prop.2.4'}


@pytest.mark.parametrize('entry,fixes', [
    ({'prop': 'x', 'template': '{{ value * 3 }}'}, None),
    ({'prop': 'x', 'template': '{{ value if value > min else min }}'}, None),
    ({'prop': 'x', 'setter': True, 'set_template': '{{ [value|int] }}',
      'template': '{{ value|int(0) > 0 }}', 'unit': 'C'}, None),
    ({'prop': 'x', 'format': 'percent'}, None),
    ({'prop': 'x'}, {PARENT: {'prop.2.1': {'prop': 'x', 'dict': {'a': 1}}}}),
])
def test_what_cannot_be_translated_stops_the_generator(entry, fixes) -> None:
    _, errors = _compile({PARENT: {'miio_specs': {'prop.2.1': entry}}},
                         fixes)
    assert errors


def test_main_writes_nothing_when_something_cannot_be_translated(
    tmp_path
) -> None:
    out = tmp_path / 'miio_specs.py'
    good = _source()
    bad = {PARENT: {'miio_specs': {'prop.2.1': {'prop': 'x',
                                                 'format': 'percent'}}}}
    with patch.object(transpile, 'OUTPUT_PATH', str(out)), \
            patch.object(transpile, 'whitelist', list):
        with patch.object(transpile, 'load_source', lambda: bad), \
                patch.object(transpile, 'ERRORS', []), \
                pytest.raises(SystemExit):
            transpile.main()
        assert not out.exists()
        with patch.object(transpile, 'load_source', lambda: good), \
                patch.object(transpile, 'ERRORS', []):
            transpile.main()
    namespace = {}
    exec(out.read_text(encoding='utf-8'), namespace)  # pylint: disable=exec-used
    assert sorted(namespace['MIIO_SPECS']) == sorted(good)


def test_emit_quotes_every_string() -> None:
    """A quote in a name or a method neither breaks the table nor adds code."""
    model = 'test.synthetic."quoted\\'
    entry = {'prop': 'a"b\\c', 'setter': 'set_"x\'y'}
    table = _table({model: {'miio_specs': {'prop.2.1': entry}}})
    assert table == {model: {'miio_specs': {'prop.2.1': entry}}}
