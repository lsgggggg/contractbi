"""Private installation declarations; HTTP never selects configuration paths."""
import os
from pathlib import Path
import stat
import secrets
from pydantic import BaseModel, ConfigDict, TypeAdapter
from openbi.domain.contracts import ID
from openbi.domain.hashing import canonical_json, parse_json
from openbi.policy.identity import PermissionGate
from openbi.storage.errors import StateError

FILENAME = 'configuration-bindings.json'


class ConfigurationBinding(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    workspace_id: ID
    manifest_ref: ID
    configuration_ref: ID


def validated_bindings(rows):
    declarations = TypeAdapter(list[ConfigurationBinding]).validate_python(rows)
    mapping = {}
    for row in declarations:
        key = (row.workspace_id, row.manifest_ref)
        if key in mapping or row.manifest_ref == row.configuration_ref:
            raise StateError('invalid_contract')
        mapping[key] = row.configuration_ref
    return declarations, mapping


def read_configuration_bindings(directory):
    """Read only the explicit private file, preserving an immutable startup map."""
    directory = Path(directory)
    PermissionGate().require(directory)
    target = directory / FILENAME
    try:
        descriptor = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    except OSError:
        raise StateError('unsafe_data_dir') from None
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.geteuid()
                or before.st_mode & 0o077 or before.st_dev != directory.stat().st_dev
                or before.st_size > 64 * 1024 or PermissionGate.acl_state(target)['status'] != 'empty'):
            raise StateError('unsafe_data_dir')
        raw = stream.read(64 * 1024 + 1)
        after = os.fstat(stream.fileno())
    live = target.lstat()
    if ((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
            or (live.st_dev, live.st_ino) != (after.st_dev, after.st_ino)):
        raise StateError('unsafe_data_dir')
    try:
        value = parse_json(raw)
        if (type(value) is not dict or set(value) != {'format_version', 'bindings'}
                or type(value['format_version']) is not int or value['format_version'] != 1):
            raise ValueError()
        return validated_bindings(value['bindings'])[1]
    except ValueError:
        raise StateError('invalid_contract') from None


def register_configuration_bindings(settings, rows):
    """Trusted installer entry before startup; resources are verified at import.

    Declarations contain contract IDs only. Register the referenced manifest and onboarding
    catalog configuration through resource.register before explicit data.import.
    Changing a running app's map requires a new installation/startup, never HTTP.
    """
    declarations, mapping = validated_bindings(rows)
    directory = Path(settings.data_dir)
    if not directory.is_absolute() or directory.resolve() != directory:
        raise StateError('unsafe_data_dir')
    directory.mkdir(mode=0o700, exist_ok=True)
    PermissionGate().require(directory)
    raw = canonical_json({'format_version': 1,
        'bindings': [row.model_dump(mode='json') for row in declarations]})
    if len(raw) > 64 * 1024:
        raise StateError('resource_limit')
    target = directory / FILENAME
    staging = directory / (FILENAME + '.' + secrets.token_hex(8) + '.staging')
    descriptor = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, 'wb') as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
        try:
            # Same-directory no-overwrite publication, with no partially written
            # declaration ever visible to a concurrent startup.
            os.link(staging, target, follow_symlinks=False)
        except FileExistsError:
            if read_configuration_bindings(directory) != mapping:
                raise StateError('config_conflict') from None
    finally:
        staging.unlink()
    if read_configuration_bindings(directory) != mapping:
        raise StateError('invalid_contract')
    return mapping
