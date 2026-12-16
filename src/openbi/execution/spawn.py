"""Verified instance-private spawn preparation without parent main reload.

Keep native Process/Popen serialization, descriptors and cleanup. A private
namespace changes only the spawn preparation binding; global spawn functions
and other processes never receive our preparation wrapper.
"""
from contextlib import contextmanager
import dis
from multiprocessing import spawn
from multiprocessing.context import SpawnProcess
import os
import sys
from threading import RLock
from time import monotonic
from types import FunctionType
from .worker import QUERY_STARTUP_BUDGET_MS


if os.name == 'posix':
    from multiprocessing.popen_spawn_posix import Popen as _NativePopen
    _METHOD = '_launch'
elif os.name == 'nt':
    from multiprocessing.popen_spawn_win32 import Popen as _NativePopen
    _METHOD = '__init__'
else:
    raise ValueError('unsupported query spawn platform')

_NATIVE_METHOD = getattr(_NativePopen, _METHOD)
_NATIVE_CODE = _NATIVE_METHOD.__code__
_NATIVE_INIT = _NativePopen.__init__
_INIT_CODE = _NATIVE_INIT.__code__
_POPEN_MODULE = sys.modules[_NativePopen.__module__]
_PROCESS_POPEN = SpawnProcess._Popen
_PROCESS_CODE = _PROCESS_POPEN.__code__
_PREPARATION = spawn.get_preparation_data
_PREPARATION_CODE = _PREPARATION.__code__
_LOCK = RLock()
_ABSENT = object()


def _compatible(process, original):
    # Verify the actual binding before Popen can allocate handles or start its
    # resource tracker. Also reject in-place code changes after module load.
    method = getattr(_NativePopen, _METHOD)
    if (type(process) is not SpawnProcess or
            original is not _PROCESS_POPEN or SpawnProcess._Popen is not _PROCESS_POPEN or
            _POPEN_MODULE.Popen is not _NativePopen or
            _NativePopen.__init__ is not _NATIVE_INIT or _NATIVE_INIT.__code__ is not _INIT_CODE or
            _PROCESS_POPEN.__code__ is not _PROCESS_CODE or
            method is not _NATIVE_METHOD or method.__code__ is not _NATIVE_CODE or
            method.__globals__.get('spawn') is not spawn or
            spawn.get_preparation_data is not _PREPARATION or
            _PREPARATION.__code__ is not _PREPARATION_CODE or
            method.__code__.co_argcount != 2 or
            method.__code__.co_varnames[:2] != ('self', 'process_obj')):
        raise ValueError('unsupported query spawn preparation')
    # A name in co_names alone does not prove the direct preparation binding.
    instructions = list(dis.get_instructions(method))
    sites = [index for index, item in enumerate(instructions)
             if item.opname == 'LOAD_ATTR' and item.argval == 'get_preparation_data']
    if len(sites) != 1:
        raise ValueError('unsupported query spawn preparation')
    index = sites[0]
    # CPython 3.12 pushes the call sentinel via LOAD_GLOBAL. CPython 3.13
    # uses a separate PUSH_NULL after resolving the attribute.
    version = sys.version_info[:2]
    expected = [('LOAD_GLOBAL', 'spawn'), ('LOAD_ATTR', 'get_preparation_data')]
    if version == (3, 13):
        expected.append(('PUSH_NULL', None))
    elif version != (3, 12) or index == 0 or instructions[index - 1].argrepr != 'NULL + spawn':
        raise ValueError('unsupported query spawn preparation')
    expected.extend([('LOAD_FAST', 'process_obj'), ('LOAD_ATTR', '_name'), ('CALL', 1)])
    start = max(0, index - 1)
    observed = [(item.opname, item.argval) for item in instructions[start:start + len(expected)]]
    if observed != expected:
        raise ValueError('unsupported query spawn preparation')
    return method


class _Preparation:
    def __init__(self, name):
        self.name, self.consumed = name, False

    def __getattr__(self, name):
        return getattr(spawn, name)

    def get_preparation_data(self, name):
        if name != self.name or self.consumed:
            raise ValueError('unsupported query spawn preparation')
        data = dict(_PREPARATION(name))
        self.consumed = True
        data.pop('init_main_from_name', None)
        data.pop('init_main_from_path', None)
        return data


def _private_popen(method, name):
    namespace = dict(method.__globals__, spawn=_Preparation(name))
    isolated = FunctionType(method.__code__, namespace, method.__name__,
                            method.__defaults__, method.__closure__)
    isolated.__kwdefaults__ = method.__kwdefaults__
    return type('_QueryPopen', (_NativePopen,), {_METHOD: isolated})


@contextmanager
def _preparation(check=None):
    # Retain interruptible serialization of starts and the caller's absolute
    # startup/ACL/cancellation checkpoint while waiting for the lock.
    bound = monotonic() + QUERY_STARTUP_BUDGET_MS / 1000

    def checkpoint():
        if check is not None:
            check()
        elif monotonic() >= bound:
            raise TimeoutError('query startup preparation expired')

    checkpoint()
    while not _LOCK.acquire(timeout=0.02):
        checkpoint()
    try:
        checkpoint()
        yield checkpoint
    finally:
        _LOCK.release()


def start_query_process(process, *, check=None):
    """Reject incompatible preparation before this instance's native launch."""
    previous = process.__dict__.get('_Popen', _ABSENT)
    original = process._Popen
    _compatible(process, original)

    def restore():
        if previous is _ABSENT:
            process.__dict__.pop('_Popen', None)
        else:
            process.__dict__['_Popen'] = previous

    with _preparation(check) as checkpoint:
        method = _compatible(process, original)
        private_popen = _private_popen(method, process.name)

        def popen(item):
            # A local closure must never enter the serialized Process dict.
            restore()
            if item is not process:
                raise ValueError('unsupported query spawn preparation')
            _compatible(process, original)
            checkpoint()
            return private_popen(item)

        process.__dict__['_Popen'] = popen
        try:
            checkpoint()
            process.start()
        finally:
            # Preserve the original exception; no cleanup assertion replaces it.
            restore()
