"""Native container configuration must have no effective writable bind alias."""
import errno
import os
from pathlib import Path, PurePosixPath
import re
import stat

CONFIGURATION = Path('/config/settings.json')


def mount_rows(text):
    rows = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 10 or '-' not in fields or len(fields[:fields.index('-')]) < 6:
            raise ValueError('invalid_container_mount_inventory')
        unescape = lambda v: re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), v)
        root, destination = map(unescape, fields[3:5])
        if not root.startswith('/') or not destination.startswith('/'):
            raise ValueError('invalid_container_mount_inventory')
        rows.append({'device': fields[2], 'root': PurePosixPath(root),
            'destination': PurePosixPath(destination), 'writable': 'rw' in fields[5].split(',')})
    if not rows:
        raise ValueError('invalid_container_mount_inventory')
    return rows


def config_aliases(rows, configuration=PurePosixPath('/config')):
    def covering(path):
        matches = [row for row in rows if path.is_relative_to(row['destination'])]
        if not matches:
            raise ValueError('missing_container_config_mount')
        return max(matches, key=lambda row: len(row['destination'].parts))
    config = covering(configuration)
    if config['writable']:
        raise ValueError('writable_container_config_mount')
    original = config['root'] / configuration.relative_to(config['destination'])
    aliases = {str(configuration)}
    for row in rows:
        if not row['writable'] or row['device'] != config['device']:
            continue
        source = row['root']
        if original.is_relative_to(source): exposed = original
        elif source.is_relative_to(original): exposed = source
        else: continue
        alias = row['destination'] / exposed.relative_to(source)
        effective = covering(alias)
        if (effective['writable'] or effective['device'] != config['device'] or
            effective['root'] / alias.relative_to(effective['destination']) != exposed):
            raise ValueError('writable_container_config_alias')
        aliases.add(str(alias))
    return sorted(aliases)


def verify_config_mount(configuration=CONFIGURATION):
    from .errors import RuntimeFailure
    try:
        configuration = Path(configuration)
        info = configuration.lstat()
        if (not configuration.is_absolute() or configuration.resolve() != configuration
                or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ValueError('container_configuration_file_alias')
        rows = mount_rows(Path('/proc/self/mountinfo').read_text())
        aliases = config_aliases(rows, PurePosixPath(configuration.parent))
        # File bind mounts can override the permission of a read-only parent.
        config_aliases(rows, PurePosixPath(configuration))
        for alias in aliases:
            file = Path(alias) / configuration.name
            try:
                descriptor = os.open(file, os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0))
            except OSError as error:
                if error.errno not in (errno.EROFS, errno.EACCES, errno.EPERM): raise
            else:
                os.close(descriptor)  # Nontruncating; a writable alias fails startup.
                raise ValueError('container_configuration_write_open_allowed')
        return {'readonly_aliases': aliases, 'existing_write_open_refused': True}
    except (OSError, ValueError):
        raise RuntimeFailure('unsafe_data_dir', 2) from None
