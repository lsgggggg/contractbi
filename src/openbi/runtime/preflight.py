"""Platform-neutral path safety with a fail-closed effective permission gate."""
from dataclasses import dataclass
from pathlib import Path
import os
import shutil
import socket
from .errors import RuntimeFailure

@dataclass(frozen=True)
class RootIdentity:
    path: Path
    device: int
    inode: int
    @classmethod
    def capture(cls, path):
        p=Path(path)
        if not p.is_absolute() or not p.is_dir() or p.resolve()!=p:
            raise RuntimeFailure('unsafe_data_dir',2)
        s=p.stat()
        return cls(p,s.st_dev,s.st_ino)
    def verify(self):
        try:
            s=self.path.stat()
            if self.path.resolve()!=self.path or (s.st_dev,s.st_ino)!=(self.device,self.inode):
                raise OSError()
        except OSError: raise RuntimeFailure('unsafe_data_dir',2) from None

class RootGuard:
    def __init__(self, paths): self.roots=tuple(RootIdentity.capture(p) for p in paths)
    def add(self, path):
        root=RootIdentity.capture(path)
        if root.path not in {item.path for item in self.roots}: self.roots=(*self.roots,root)
    def verify(self, minimum_free_bytes=0):
        if getattr(self, "isolated_environ", None) is not None:
            isolated_runtime_evidence(self.isolated_environ)
        for root in self.roots:
            root.verify()
            if shutil.disk_usage(root.path).free < minimum_free_bytes: raise RuntimeFailure('resource_limit',2)

def permission_evidence(path):
    """Delegate filesystem ownership and ACL checks to the native gate."""
    from openbi.policy.identity import PermissionGate
    try: return PermissionGate().require(Path(path))
    except Exception:
        raise RuntimeFailure('unsafe_data_dir',2) from None

def isolated_runtime_evidence(environ=None):
    from .isolated import selfcheck, IsolationError
    try: return selfcheck(environ, permission_evidence)
    except (IsolationError, OSError) as error:
        failure = RuntimeFailure(getattr(error, 'code', 'unsafe_data_dir'), 2)
        failure.isolation_diagnostic = getattr(error, 'diagnostic', {
            'classification': 'permanent_unsafe', 'reason': 'isolation_io_error',
            'errno': getattr(error, 'errno', None)})
        raise failure from None


def check_container_configuration(config, env_file):
    if os.environ.get('OPENBI_CONTAINER_LISTEN') == '1':
        from .container_security import CONFIGURATION, verify_config_mount
        if Path(config) != CONFIGURATION or env_file is not None:
            raise RuntimeFailure('unsafe_data_dir', 2)
        verify_config_mount()


def check_paths(settings, permission_gate=permission_evidence):
    if os.environ.get('OPENBI_CONTAINER_LISTEN') == '1':
        from .container_security import verify_config_mount
        verify_config_mount()
    data=Path(settings.data_dir)
    anchor=data if data.exists() else data.parent
    guard=RootGuard([anchor,*settings.allowed_resource_roots])
    from .isolated import inspect, IsolationError
    try: isolated = inspect()
    except (IsolationError, OSError) as error:
        failure = RuntimeFailure(getattr(error, 'code', 'unsafe_data_dir'), 2)
        failure.isolation_diagnostic = getattr(error, 'diagnostic', {
            'classification': 'permanent_unsafe', 'reason': 'isolation_io_error',
            'errno': getattr(error, 'errno', None)})
        raise failure from None
    if isolated is not None and data.is_relative_to(Path(isolated['root'])):
        # Explicit Settings.data_dir still selects the directory; no automatic move.
        isolated_runtime_evidence()
        guard.add(isolated['root'])
        guard.isolated_environ = dict(os.environ)
    guard.verify()
    if data.resolve()!=data or not os.access(anchor,os.W_OK): raise RuntimeFailure('unsafe_data_dir',2)
    evidence=permission_gate(anchor)
    if not evidence.get('effective_isolation'): raise RuntimeFailure('unsafe_data_dir',2)
    return guard,evidence

def listen_host(settings, environ=None):
    """Separate the public local origin from the explicitly requested container bind."""
    if settings.host != '127.0.0.1':
        raise RuntimeFailure('invalid_contract', 3)
    env = os.environ if environ is None else environ
    requested = env.get('OPENBI_CONTAINER_LISTEN')
    if requested is None:
        return settings.host
    import platform
    marker = Path('/.dockerenv')
    if (requested != '1' or platform.system() != 'Linux' or not marker.is_file()
            or marker.is_symlink()):
        raise RuntimeFailure('invalid_contract', 3)
    return '0.0.0.0'


def check_port(settings):
    if settings.host!='127.0.0.1': raise RuntimeFailure('invalid_contract',3)
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        try: probe.bind((listen_host(settings),settings.port))
        except OSError: raise RuntimeFailure('port_in_use') from None

def preflight(settings, permission_gate=permission_evidence):
    if settings.host!='127.0.0.1': raise RuntimeFailure('invalid_contract',3)
    guard,evidence=check_paths(settings,permission_gate)
    check_port(settings)
    return guard,evidence
