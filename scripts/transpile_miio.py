"""Generate miot/miio_specs.py, the MIIO table for native LAN control.

Some devices speak only miIO over the LAN (get_prop, set_<name>), while
Home Assistant, the gateway and the cloud use MIoT properties (siid,
piid). The LAN translator, miot/miot_lan.py, converts between the two
with this table.

Input: the models of MIIO_TO_MIOT_SPECS in a local hass-xiaomi-miot copy
(HASS_XIAOMI_MIOT_DIR, default: hass-xiaomi-miot-master next to the
repository) whose names start with WHITELIST_PREFIXES, and the fork's
fixes, scripts/transpile_miio_fixes.yaml.

Output: MIIO_SPECS = {model: {'miio_specs': {'prop.<siid>.<piid>': entry}}}
- prop: the miio property, read with get_prop;
- setter: the write command, True for set_<prop>; none: read only;
- template: lambda value, props, max_val: miio value -> MIoT value;
  none: as is;
- set_template: the same signature, MIoT value -> params or
  {'method': ..., 'params': [...]}; none: [value];
- read_deps, write_deps: the miio properties template and set_template
  take from props; the translator reads them from the device before it
  calls that lambda, and a write fails without them.
max_val: the range maximum on a write; None for a value list or a read.

hass-xiaomi-miot entries (dict, onoff, value_ratio, the Jinja templates of
JINJA_TO_PYTHON) become these lambdas; a child model (extend_model)
replaces its parent's entry whole; a fix replaces or removes an entry.
Anything untranslatable, or a mistake in the fixes, stops the generator
before it writes.

Run: python scripts/transpile_miio.py (needs PyYAML).
"""
import json
import sys
import os
import re
from copy import deepcopy

import yaml

# Define the absolute path to the hass-xiaomi-miot core models
HASS_XIAOMI_MIOT_DIR = os.environ.get(
    'HASS_XIAOMI_MIOT_DIR',
    os.path.abspath(
        os.path.join(os.path.dirname(__file__),
                     '../../hass-xiaomi-miot-master')))
OUTPUT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'custom_components/xiaomi_home/miot/miio_specs.py')
FIXES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          'transpile_miio_fixes.yaml')


def load_source():
    sys.path.append(os.path.join(
        HASS_XIAOMI_MIOT_DIR, 'custom_components/xiaomi_miot/core'))
    try:
        # pylint: disable=import-outside-toplevel
        from miio2miot_specs import MIIO_TO_MIOT_SPECS
    except ImportError:
        print(
            'Error importing MIIO_TO_MIOT_SPECS. '
            f'Ensure {HASS_XIAOMI_MIOT_DIR} exists.'
        )
        sys.exit(1)
    return MIIO_TO_MIOT_SPECS


# --- 1. Define the Whitelist Models ---
WHITELIST_PREFIXES = (
    'yeelink.light.lamp',
    'yeelink.light.bslamp',
    'zhimi.fan.',
    'dmaker.fan.',
    'zhimi.airfresh.',
)


def whitelist(source):
    return [model for model in source
            if model.startswith(WHITELIST_PREFIXES)]


# --- 2. Resolve `extend_model` Flattening ---
def resolve_model(model_name, spec_dict):
    model_spec = spec_dict.get(model_name)
    if not model_spec:
        return {}
    if isinstance(model_spec, str):
        return resolve_model(model_spec, spec_dict)

    resolved = deepcopy(model_spec)
    parent_model = resolved.pop('extend_model', None)
    if not parent_model:
        return resolved
    # A child entry replaces the parent's entry whole: no parent fields are
    # mixed into it
    parent_spec = resolve_model(parent_model, spec_dict)
    miio_specs = {**parent_spec.get('miio_specs', {}),
                  **resolved.get('miio_specs', {})}
    return {**parent_spec, **resolved, 'miio_specs': miio_specs}


# --- 3. Static Jinja to Python Lambda Mapping ---
# props: the device's values of the lambda's deps, the miio properties it
# reads; max_val: the property's range maximum, None for a value list
JINJA_TO_PYTHON = {
    '{{ ["on" if value else "off","smooth",500] }}':
        'lambda value, props, max_val: ["on" if value else "off", "smooth", '
        '500]',
    '{{ [value|int] }}':
        'lambda value, props, max_val: [int(value)]',
    '{{ ["auto_delay_off",props.bright|default(100)|int,value] }}':
        'lambda value, props, max_val: ["auto_delay_off", '
        'int(props.get("bright", 100)), value]',
    '{{ value|int(0) > 0 }}':
        'lambda value, props, max_val: int(value or 0) > 0',
    '{% set nlv = props.natural_level|default(0)|int(0) %}{{ {"method": '
    '"set_natural_level" if nlv else "set_speed_level","params": '
    '[value|int(0)],} }}':
        'lambda value, props, max_val: {"method": "set_natural_level" if '
        'int(props.get("natural_level") or 0) else "set_speed_level", '
        '"params": [int(value or 0)]}',
    '{% set nlb = props.nl_br|default(0)|int(0) %}{{ nlb if nlb else value }}':
        'lambda value, props, max_val: int(props.get("nl_br") or 0) if '
        'int(props.get("nl_br") or 0) else value',
    '{% set lvl = props.natural_level|default(value,true)|int(0) %}{{ lvl if '
    'max == 100 else 1 if lvl <= 25 else 2 if lvl <= 50 else 3 if lvl <= 75 '
    'else 4 }}':
        'lambda value, props, max_val: int(props.get("natural_level") or '
        'value or 0) if max_val == 100 else 1 if int(props.get('
        '"natural_level") or value or 0) <= 25 else 2 if int(props.get('
        '"natural_level") or value or 0) <= 50 else 3 if int(props.get('
        '"natural_level") or value or 0) <= 75 else 4',
    '{{ 1 if value|int(0) > 0 else 2 }}':
        'lambda value, props, max_val: 1 if int(value or 0) > 0 else 2',
    '{{ 2 if value == "complete" else 1 }}':
        'lambda value, props, max_val: 2 if value == "complete" else 1',
    '{% set nlv = props.natural_level|default(0)|int(0) %}{{ {"method": '
    '"set_natural_level" if nlv else "set_speed_level","params": '
    '[value|int(0) * (1 if max == 100 else 25)],} }}':
        'lambda value, props, max_val: {"method": "set_natural_level" if '
        'int(props.get("natural_level") or 0) else "set_speed_level", '
        '"params": [int(value or 0) * (1 if max_val == 100 else 25)]}',
    '{{ 1 if value|int(0) > 0 else 0 }}':
        'lambda value, props, max_val: 1 if int(value or 0) > 0 else 0',
    '{{ [value,"smooth",500] }}':
        'lambda value, props, max_val: [value, "smooth", 500]',
    '{{ [value|int(0) * 25] }}':
        'lambda value, props, max_val: [int(value or 0) * 25]',
    '{{ (value/25)|round }}':
        'lambda value, props, max_val: round(value/25)',
    '{{ [(value*25)|round] }}':
        'lambda value, props, max_val: [round(value*25)]',
    '{{ [1 if value else 0] }}':
        'lambda value, props, max_val: [1 if value else 0]',
    '{{ props.natural_level|default(value,true)|int(0) }}':
        'lambda value, props, max_val: int(props.get("natural_level") or '
        'value or 0)',
    '{{ ["nightlight","on" if value == 2 else "off"] }}':
        'lambda value, props, max_val: ["nightlight", "on" if value == 2 else '
        '"off"]',
    '{{ 2 if value|int else 1 }}':
        'lambda value, props, max_val: 2 if int(value) else 1',
    '{{ value|default(0,true)/10.0 }}':
        'lambda value, props, max_val: (value or 0) / 10.0',
}

ENTRY_FIELDS = {'prop', 'setter', 'format', 'dict', 'default', 'value_ratio',
                'template', 'set_template'}
FIX_FIELDS = {'prop', 'setter', 'template', 'set_template'}
FIELD_ORDER = ('prop', 'setter', 'read_deps', 'write_deps', 'template',
               'set_template')
ERRORS = []


def _lambda(body):
    return f'lambda value, props, max_val: {body}'


def _with_deps(entry):
    """The entry with read_deps and write_deps: the miio properties template
    and set_template read in props, which the translator reads from the
    device for that lambda alone."""
    deps = {}
    for field, deps_field in (('template', 'read_deps'),
                              ('set_template', 'write_deps')):
        names = sorted(set(re.findall(r'props\.get\(\s*["\'](\w+)',
                                      entry.get(field) or '')))
        if names:
            deps[deps_field] = names
    return {**entry, **deps}


# --- 4. Fork fixes by model: whole entries from transpile_miio_fixes.yaml ---
# A fix replaces the model's entry under its key, or removes it
FIX_KEYS = {'prop', 'setter', 'read', 'write'}


class _UniqueKeyLoader(yaml.SafeLoader):
    """safe_load that reports a duplicate key instead of keeping the last."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, _ in node.value:
            if key.value in seen:
                ERRORS.append(f'{key.value} twice{key.start_mark}')
            seen.add(key.value)
        return super().construct_mapping(node, deep)


def _fix_entry(where, fix):
    if fix == 'remove':
        return None
    if not isinstance(fix, dict) or 'prop' not in fix or set(fix) - FIX_KEYS:
        ERRORS.append(f'{where}: expected remove or prop with setter, read, '
                      f'write: {fix!r}')
        return None
    entry = {'prop': fix['prop']}
    if 'setter' in fix:
        entry['setter'] = fix['setter']
    for field, name in (('read', 'template'), ('write', 'set_template')):
        if field in fix:
            entry[name] = _lambda(fix[field])
            try:
                compile(entry[name], where, 'eval')
            except SyntaxError as err:
                ERRORS.append(f'{where}: {field} does not compile: {err}')
    return entry


def load_fixes(path=FIXES_PATH):
    """The fixes by model."""
    with open(path, encoding='utf-8') as file:
        data = yaml.load(file, Loader=_UniqueKeyLoader)
    fixes = {}
    for model, model_fixes in (data or {}).items():
        if not model.startswith(WHITELIST_PREFIXES):
            ERRORS.append(f'{model}: not whitelisted')
        fixes[model] = {key: _fix_entry(f'{model} {key}', fix)
                        for key, fix in model_fixes.items()}
    return fixes


FIXES = load_fixes()


def _translate(where, template):
    rest = re.sub(r'props\.\w+', '', template)
    if re.search(r'\b(min|step|dict|description|props)\b', rest):
        ERRORS.append(f'{where}: template needs what the translator lacks: '
                      f'{template}')
    if template not in JINJA_TO_PYTHON:
        ERRORS.append(f'{where}: no translation for template {template}')
    return JINJA_TO_PYTHON.get(template)


# --- 5. Each hass-xiaomi-miot entry becomes read and write lambdas ---
def compile_entry(where, cfg):
    if set(cfg) - ENTRY_FIELDS:
        ERRORS.append(f'{where}: unknown fields {set(cfg) - ENTRY_FIELDS}')
    value_format = cfg.get('format')
    if value_format not in (None, 'onoff'):
        ERRORS.append(f'{where}: format {value_format}')
    entry = {'prop': cfg['prop']}
    if cfg.get('setter'):
        entry['setter'] = cfg['setter']
    # hass-xiaomi-miot keeps the dict as {miio: MIoT}
    values = {str(k): v for k, v in (cfg.get('dict') or {}).items()}

    if 'template' in cfg:
        entry['template'] = _translate(where, cfg['template'])
    elif value_format == 'onoff':
        entry['template'] = _lambda('value in ("on", True)')
    elif values:
        default = repr(cfg['default']) if 'default' in cfg \
            else 'value'
        entry['template'] = _lambda(f'{values!r}.get(str(value), {default})')
    elif cfg.get('value_ratio'):
        ratio = float(cfg['value_ratio'])
        entry['template'] = _lambda(f'round(float(value) * {ratio!r}, 3)')

    if not entry.get('setter'):
        return entry
    if 'set_template' in cfg:
        entry['set_template'] = _translate(where, cfg['set_template'])
    elif value_format == 'onoff':
        entry['set_template'] = _lambda('["on" if value else "off"]')
    elif values:
        reverse = {}
        for miio_value, miot_value in cfg['dict'].items():
            reverse.setdefault(str(miot_value), miio_value)
        entry['set_template'] = _lambda(
            f'[{reverse!r}.get(str(value), value)]')
    return entry


def compile_model(model_name, source):
    model_spec = resolve_model(model_name, source)
    compiled = {k: model_spec[k] for k in ('chunk_properties', 'miio_commands')
                if k in model_spec}
    fixes = FIXES.get(model_name, {})
    entries = {}
    for key, cfg in model_spec.get('miio_specs', {}).items():
        # A fix owns its key; a null prop is deleted by a child
        if key in fixes or not cfg or cfg.get('prop') is None:
            continue
        entries[key] = compile_entry(f'{model_name}.{key}', cfg)
    for key, fix in fixes.items():
        # None: no entry, not even an inherited one
        if fix is None:
            continue
        if set(fix) - FIX_FIELDS:
            ERRORS.append(
                f'{model_name}.{key}: unknown fields {set(fix) - FIX_FIELDS}')
        entries[key] = fix
    compiled['miio_specs'] = {key: _with_deps(entry)
                              for key, entry in entries.items()}
    return compiled


# --- 6. Format into Python Source Code ---
def _prop_order(item):
    return tuple(int(n) for n in item[0].split('.')[1:])


def emit(table):
    lines = [
        '# This file is auto-generated by scripts/transpile_miio.py',
        '# Do not edit manually. Edit the build script instead',
        '# and scripts/transpile_miio_fixes.yaml',
        '# pylint: disable=line-too-long,inconsistent-quotes',
        '"""MIIO command specs for native local control (generated)."""',
        '',
        'MIIO_SPECS = {'
    ]
    for model in sorted(table):
        spec = table[model]
        lines.append(f'    {json.dumps(model)}: {{')
        if 'chunk_properties' in spec:
            chunk_properties = spec['chunk_properties']
            lines.append(f'        "chunk_properties": {chunk_properties!r},')
        if 'miio_commands' in spec:
            # Keep miio_commands as is but use valid python types
            miio_commands = spec['miio_commands']
            lines.append(f'        "miio_commands": {miio_commands!r},')
        lines.append('        "miio_specs": {')
        for prop_id, prop_cfg in sorted(spec['miio_specs'].items(),
                                        key=_prop_order):
            lines.append(f'            {json.dumps(prop_id)}: {{')
            for k in FIELD_ORDER:
                if k not in prop_cfg:
                    continue
                v = prop_cfg[k]
                if k in ('template', 'set_template'):
                    lines.append(f'                "{k}": {v},')
                elif isinstance(v, str):
                    lines.append(f'                "{k}": {json.dumps(v)},')
                else:
                    lines.append(f'                "{k}": {v!r},')
            lines.append('            },')
        lines.append('        }')
        lines.append('    },')
    lines.append('}')
    lines.append('')
    return '\n'.join(lines)


def main():
    source = load_source()
    table = {model: compile_model(model, source)
             for model in whitelist(source)}
    if ERRORS:
        sys.exit('\n'.join(['ERROR:'] + ERRORS))
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, 'w', encoding='utf-8') as f:
        f.write(emit(table))
    print(f"Successfully transpiled {len(table)} models to {OUTPUT_PATH}")


if __name__ == '__main__':
    main()
