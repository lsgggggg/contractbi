"""Per-data-process CPython spawn preparation, with no global spawn mutation.

Use the native Popen implementation with a private globals dictionary for the
single method that prepares spawn data. Only its spawn proxy drops main reload
keys. Serialization, descriptor tracking and native cleanup remain CPython's.
"""
import os
from multiprocessing import spawn
from types import FunctionType


class _Preparation:
    def __getattr__(self, name):
        return getattr(spawn, name)

    def get_preparation_data(self, name):
        data = spawn.get_preparation_data(name)
        data.pop('init_main_from_name', None)
        data.pop('init_main_from_path', None)
        return data


def _isolated(method):
    # Fail closed if the supported interpreter changes this internal seam.
    if method.__globals__.get('spawn') is not spawn or 'get_preparation_data' not in method.__code__.co_names:
        raise RuntimeError('unsupported data spawn preparation')
    namespace = dict(method.__globals__, spawn=_Preparation())
    return FunctionType(method.__code__, namespace, method.__name__,
                        method.__defaults__, method.__closure__)


if os.name == 'posix':
    from multiprocessing.popen_spawn_posix import Popen as _NativePopen

    class _DataPopen(_NativePopen):
        _launch = _isolated(_NativePopen._launch)
elif os.name == 'nt':
    from multiprocessing.popen_spawn_win32 import Popen as _NativePopen

    class _DataPopen(_NativePopen):
        __init__ = _isolated(_NativePopen.__init__)
else:
    raise RuntimeError('unsupported data spawn platform')

_ABSENT = object()


def start_data_process(process):
    """Start only this ordinary spawn Process without importing parent main."""
    previous = process.__dict__.get('_Popen', _ABSENT)

    def restore():
        if previous is _ABSENT:
            process.__dict__.pop('_Popen', None)
        else:
            process.__dict__['_Popen'] = previous

    def popen(item):
        restore()  # The local closure must never enter the pickled Process.
        return _DataPopen(item)

    process.__dict__['_Popen'] = popen
    try:
        process.start()
    finally:
        restore()
