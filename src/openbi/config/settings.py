"""Single configuration parser over contract generated DTOs; no secret values."""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
from pydantic import ValidationError
from openbi.domain.contracts import (RuntimeSettings as RuntimeDTO, BuildSettings as BuildDTO,
                                    QuerySettings, ImportLimits, ModelSettings, ProviderSetting)

class SettingsError(ValueError):
    def __init__(self, code='invalid_contract'):
        self.code = code
        super().__init__(code)

def read_json(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj: raise SettingsError()
            obj[key] = value
        return obj
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(SettingsError()))
    except (OSError, ValueError): raise SettingsError() from None

def default_mapping(data_dir, allowed_resource_roots):
    return dict(mode='offline', host='127.0.0.1', port=18080, data_dir=str(data_dir),
                allowed_resource_roots=list(allowed_resource_roots),
                query=dict(timeout_ms=10000, max_rows=1000, max_bytes=2097152, threads=2,
                           memory_mib=256, temp_mib=256, concurrency=1, queue_capacity=8),
                import_limits=dict(bytes=5242880, rows=10000, columns=64),
                model=dict(max_attempts=2, max_output_tokens=2048, timeout_seconds=60, providers=[]))

class RuntimeSettings(RuntimeDTO):
    # Behavior only; do not add a Schema description or any new ABI field.
    @classmethod
    def defaults(cls, data_dir, allowed_resource_roots):
        return cls.from_mapping(default_mapping(data_dir, allowed_resource_roots))
    @classmethod
    def from_mapping(cls, value):
        try:
            obj = cls.model_validate(value)
            if len({p.provider_id for p in obj.model.providers}) != len(obj.model.providers): raise SettingsError()
            return obj
        except ValidationError: raise SettingsError() from None
    def to_mapping(self): return self.model_dump(mode='json')
    def public_view(self, auth_present=None, capabilities=None):
        from openbi.config.public_view import public_settings
        return public_settings(self, auth_present, capabilities).model_dump(mode='json')
    def authorize_resource(self, path):
        candidate = Path(path)
        if not candidate.is_absolute() or '\x00' in str(path): raise SettingsError('unsafe_data_dir')
        resolved = candidate.resolve()
        if not any(resolved.is_relative_to(Path(root).resolve()) for root in self.allowed_resource_roots):
            raise SettingsError('unsafe_data_dir')
        return str(resolved)
    def check_cli(self, mode=None, data_dir=None):
        if ((mode is not None and mode != self.mode) or
                (data_dir is not None and Path(data_dir).resolve() != Path(self.data_dir).resolve())):
            raise SettingsError('config_conflict')

class BuildSettings(BuildDTO):
    @classmethod
    def from_mapping(cls, value):
        try: return cls.model_validate(value)
        except ValidationError: raise SettingsError() from None

def merge(base, overlay):
    if not isinstance(overlay, dict): raise SettingsError()
    result = copy.deepcopy(base)
    for key, value in overlay.items():
        result[key] = merge(result[key], value) if isinstance(result.get(key), dict) and isinstance(value, dict) else value
    return result

def environment_layer(environ):
    """Only OPENBI_SETTINGS__ belongs to RuntimeSettings; numbers/arrays use JSON."""
    result = {}
    for key in sorted(k for k in environ if k.startswith('OPENBI_SETTINGS__')):
        parts = key[len('OPENBI_SETTINGS__'):].lower().split('__')
        if not all(parts): raise SettingsError()
        raw = environ[key]
        try: value = json.loads(raw)
        except ValueError: value = raw
        node = result
        for part in parts[:-1]:
            if part in node and not isinstance(node[part], dict): raise SettingsError()
            node = node.setdefault(part, {})
        if parts[-1] in node: raise SettingsError()
        node[parts[-1]] = value
    return result

def env_file_layer(path):
    """Explicit new product env file only; no discovery or shell interpolation."""
    env = {}
    try: lines = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError: raise SettingsError() from None
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#'): continue
        key, sep, value = line.partition('=')
        if not sep or not key.startswith('OPENBI_SETTINGS__') or key in env: raise SettingsError()
        value = value.strip()
        if value.startswith("'") and value.endswith("'"): value = value[1:-1]
        env[key] = value
    return environment_layer(env)

def load_settings(*, data_dir=None, allowed_resource_roots=(), config=None,
                  env_file=None, environ=None, cli=None, require_config=False):
    """defaults < config < explicit env file < real environment < CLI.

    Each layer is validated before override. With --config, mode/data_dir assert
    equality against the complete file. They never silently override it.
    """
    if require_config and config is None: raise SettingsError('invalid_contract')
    if config is not None:
        base = read_json(config)
    elif data_dir is not None:
        base = default_mapping(data_dir, allowed_resource_roots)
    else: raise SettingsError('invalid_contract')
    baseline = RuntimeSettings.from_mapping(base)
    cli = {} if cli is None else cli
    if config is not None: baseline.check_cli(cli.get('mode'), cli.get('data_dir'))
    layers = ([env_file_layer(env_file)] if env_file is not None else [])
    layers += [environment_layer(os.environ if environ is None else environ), cli]
    for layer in layers:
        base = merge(base, layer)
        RuntimeSettings.from_mapping(base)
    obj = RuntimeSettings.from_mapping(base)
    if config is not None: obj.check_cli(baseline.mode, baseline.data_dir)
    return obj
