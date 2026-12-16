"""Private, mode-bound settings and startup locking for the explicit showcase."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import shlex
import stat
import sys
import webbrowser

from openbi.config.settings import load_settings
from .container_security import CONFIGURATION
from .errors import RuntimeFailure
from .preflight import check_container_configuration, permission_evidence

LOCK_NAME = 'demo-energy-showcase-v1.lock'
LEGACY_LOCK_NAME = 'demo-runtime.lock'


def check_data_mode(data, demo_mode):
    marker = data / LOCK_NAME
    legacy = data / LEGACY_LOCK_NAME
    if legacy.exists() or legacy.is_symlink():
        raise RuntimeFailure('config_conflict', 3)
    if marker.is_symlink() or (marker.exists() and not marker.is_file()):
        raise RuntimeFailure('unsafe_data_dir', 2)
    if (marker.exists() and not demo_mode or
            demo_mode and not marker.exists() and (data / 'state.sqlite3').exists()):
        raise RuntimeFailure('config_conflict', 3)


@contextmanager
def runtime_lock(data):
    marker = data / LOCK_NAME
    fd = os.open(marker, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise RuntimeFailure('unsafe_data_dir', 2)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeFailure('port_in_use') from None
        # The server inherits this lock. An interrupted launcher cannot start
        # a second server over a child that already owns the data directory.
        yield fd
    finally:
        os.close(fd)


def demo_settings(data_dir=None, port=None):
    container = os.environ.get('OPENBI_CONTAINER_LISTEN') == '1'
    if container:
        check_container_configuration(CONFIGURATION, None)
        settings = load_settings(config=CONFIGURATION, environ={}, require_config=True,
                                 cli={key: value for key, value in (
                                     ('port', port), ('data_dir', data_dir)) if value is not None})
        if settings.mode != 'offline' or settings.model.providers:
            raise RuntimeFailure('invalid_contract', 3)
        return settings
    data = Path(data_dir).expanduser().absolute() if data_dir else Path.home() / '.local/share/contractbi/demo-energy-showcase-v1'
    if data.resolve() != data:
        raise RuntimeFailure('unsafe_data_dir', 2)
    if not data.exists():
        if data_dir is None:
            data.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        data.mkdir(mode=0o700, exist_ok=True)
    permission_evidence(data)
    return load_settings(data_dir=data, allowed_resource_roots=(str(data),),
                         cli={} if port is None else {'port': port}, environ={})


def announce(receipt, data, *, browser, detach, quiet):
    if not quiet:
        print(f'ContractBI · Offline Synthetic Demo / 离线合成演示\n{receipt.url}\n'
              'Full Demo / 全量演示者 · all sites, dashboard editing\n'
              'Restricted Analyst / 受限分析师 · North-A and North-B, energy use, read-only', flush=True)
        stop = 'contractbi stop --data-dir ' + shlex.quote(data)
        print(f'Stop / 停止 · {stop}' if detach else f'Stop / 停止 · Ctrl+C or {stop}', flush=True)
    graphical = (sys.platform == 'darwin' and (sys.stdin.isatty() or sys.stdout.isatty())
                 or bool(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')))
    if browser and graphical and os.environ.get('OPENBI_CONTAINER_LISTEN') != '1':
        try:
            webbrowser.open(receipt.url)
        except (OSError, webbrowser.Error):
            pass
