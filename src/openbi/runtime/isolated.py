"""Opt-in construction data isolation; no change to product Settings or OS policy.

Standard library only so the host launcher can inspect the private policy.
The effective permission proof is always supplied by storage's native gate.
"""
from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import secrets
import shutil
import stat

MAX_BYTES = 200_000_000
MIN_FREE_BYTES = 512 * 1024**2
ROOT_ENV = 'OPENBI_ISOLATED_RUNTIME_ROOT'


class IsolationError(Exception):
    def __init__(self, code, *, reason=None, err_no=None, vanished_entries=0):
        self.code = code
        self.diagnostic = {
            'classification': 'permanent_unsafe' if code == 'unsafe_data_dir' else
                              ('budget_exceeded' if code == 'resource_limit' else 'policy_rejection'),
            'reason': reason or code, 'vanished_entries': vanished_entries,
            'approximate': True,
        }
        if err_no is not None: self.diagnostic['errno'] = err_no
        super().__init__(code)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise IsolationError('invalid_policy')
        result[key] = value
    return result


def read_policy(environ=None):
    env = os.environ if environ is None else environ
    filename = env.get('OPENBI_CONSTRUCTION_POLICY_FILE')
    if not filename:
        tool = env.get('OPENBI_TOOL_ROOT')
        if not tool: return {}
        filename = str(Path(tool) / 'construction-policy.json')
    file = Path(filename)
    if not file.exists() and not file.is_symlink(): return {}
    if not file.is_absolute() or file.is_symlink() or file.resolve() != file:
        raise IsolationError('unsafe_data_dir')
    try: doc = json.loads(file.read_text(), object_pairs_hook=_unique)
    except (OSError, ValueError): raise IsolationError('invalid_policy') from None
    required = {'format_version', 'enabled', 'expected_device', 'data_volume',
                'minimum_data_free_bytes', 'minimum_work_free_bytes'}
    if (not isinstance(doc, dict) or not required <= set(doc)
            or set(doc) - required - {'isolated_runtime_root', 'require_separate_data_device'}
            or type(doc['format_version']) is not int or doc['format_version'] != 1
            or type(doc['enabled']) is not bool
            or 'require_separate_data_device' in doc and type(doc['require_separate_data_device']) is not bool):
        raise IsolationError('invalid_policy')
    for key in ('expected_device', 'minimum_data_free_bytes', 'minimum_work_free_bytes'):
        if type(doc[key]) is not int or doc[key] < 0: raise IsolationError('invalid_policy')
    if not isinstance(doc['data_volume'], str) or not Path(doc['data_volume']).is_absolute():
        raise IsolationError('invalid_policy')
    settings(doc)  # Validate the optional block even if disabled.
    return doc if doc['enabled'] else {}


def settings(policy):
    if 'isolated_runtime_root' not in policy: return None
    option = policy['isolated_runtime_root']
    if (not isinstance(option, dict) or set(option) != {'enabled', 'root', 'maximum_bytes', 'minimum_free_bytes'}
            or type(option['enabled']) is not bool
            or not isinstance(option['root'], str) or not Path(option['root']).is_absolute()
            or type(option['maximum_bytes']) is not int or not 0 < option['maximum_bytes'] <= MAX_BYTES
            or type(option['minimum_free_bytes']) is not int or option['minimum_free_bytes'] < MIN_FREE_BYTES):
        raise IsolationError('invalid_policy')
    return option if policy.get('enabled') is True and option['enabled'] else None


def identity(path):
    p = Path(path)
    if not p.is_absolute() or p.resolve() != p or p.is_symlink() or not p.is_dir():
        raise IsolationError('unsafe_data_dir')
    s = p.stat()
    if not hasattr(os, 'geteuid') or s.st_uid != os.geteuid() or stat.S_IMODE(s.st_mode) != 0o700:
        raise IsolationError('unsafe_data_dir')
    return s.st_dev, s.st_ino


def footprint(root, *, diagnostics=None, expected_identity=None):
    """Approximate allocated/logical bytes, with ENOENT-only disappearance tolerance.

    Deleted entries are omitted; concurrent new entries can be missed. This is
    not a filesystem snapshot or a reservation. The existing budget is unchanged.
    The integer API is preserved; callers can request sanitized diagnostics.
    """
    base = Path(root)
    vanished = set()
    allocations = {}

    def fail(reason, error=None):
        raise IsolationError('unsafe_data_dir', reason=reason,
                             err_no=getattr(error, 'errno', None),
                             vanished_entries=len(vanished)) from None

    def root_stat():
        try: value = base.lstat()
        except OSError as error: fail('root_missing' if error.errno == errno.ENOENT else 'root_io_error', error)
        if not stat.S_ISDIR(value.st_mode): fail('root_type_or_link')
        if not base.is_absolute() or base.resolve() != base: fail('root_escape_or_link')
        return value

    initial = root_stat()
    anchor = initial.st_dev, initial.st_ino
    if expected_identity is not None and anchor != tuple(expected_identity): fail('root_replaced')
    security = initial.st_mode, initial.st_uid, initial.st_gid

    def verify_root():
        current = root_stat()
        if (current.st_dev, current.st_ino) != anchor: fail('root_replaced')
        if (current.st_mode, current.st_uid, current.st_gid) != security: fail('root_permissions_changed')
        if not os.access(base, os.R_OK | os.X_OK): fail('root_permission_denied')

    def missing(path, error):
        verify_root()  # ENOENT for the root is never a benign vanished entry.
        if error.errno != errno.ENOENT: fail('entry_io_error', error)
        try: relative = Path(path).relative_to(base)
        except (ValueError, TypeError): fail('entry_escape', error)
        if not relative.parts or '..' in relative.parts: fail('entry_escape', error)
        vanished.add(relative.as_posix())
        for known in tuple(allocations):
            if known == Path(path) or Path(path) in known.parents: allocations.pop(known)

    def onerror(error):
        missing(error.filename, error)

    def entry_stat(path):
        try: value = path.lstat()
        except OSError as error:
            missing(path, error)
            return None
        if value.st_dev != initial.st_dev: fail('entry_cross_device')
        if not (stat.S_ISDIR(value.st_mode) or stat.S_ISREG(value.st_mode) or stat.S_ISSOCK(value.st_mode)):
            fail('entry_type_or_link')
        return value

    # Holding the original root open prevents delete/recreate inode reuse from
    # defeating the before/after pathname identity checks.
    flags = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    try: descriptor = os.open(base, flags)
    except OSError as error: fail('root_io_error', error)
    try:
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino) != anchor: fail('root_replaced')
        verify_root()
        directories = {base: anchor}
        for folder, dirs, files in os.walk(base, topdown=True, followlinks=False, onerror=onerror):
            verify_root()
            parent = Path(folder)
            try: relative = parent.relative_to(base)
            except ValueError: fail('entry_escape')
            if '..' in relative.parts: fail('entry_escape')
            # Check every ancestor before looking at entries: never inspect
            # children through a replaced or linked directory after descent.
            for item in (base, *(base.joinpath(*relative.parts[:n]) for n in range(1, len(relative.parts)+1))):
                value = entry_stat(item)
                if value is None:
                    dirs[:] = []
                    break
                if not stat.S_ISDIR(value.st_mode): fail('directory_type_or_link')
                known = directories.get(item)
                if known is not None and (value.st_dev, value.st_ino) != known: fail('directory_replaced')
                if not os.access(item, os.R_OK | os.X_OK): fail('directory_permission_denied')
            else:
                surviving = []
                for name in dirs + files:
                    path = parent / name
                    value = entry_stat(path)
                    if value is None: continue
                    allocations[path] = max(value.st_size, getattr(value, 'st_blocks', 0) * 512)
                    if name in dirs:
                        if not stat.S_ISDIR(value.st_mode): fail('directory_type_or_link')
                        directories[path] = value.st_dev, value.st_ino
                        surviving.append(name)
                dirs[:] = surviving
        # os.walk can silently skip a directory changed to a link before
        # descent. Recheck every observed directory and allocated entry.
        for path, known in directories.items():
            value = entry_stat(path)
            if value is None: continue
            if not stat.S_ISDIR(value.st_mode): fail('directory_type_or_link')
            if (value.st_dev, value.st_ino) != known: fail('directory_replaced')
            if not os.access(path, os.R_OK | os.X_OK): fail('directory_permission_denied')
        for path in tuple(allocations): entry_stat(path)
        verify_root()
    except OSError as error:
        # Only named subordinate ENOENT is tolerated by the two handlers above.
        fail('scan_io_error', error)
    finally:
        os.close(descriptor)
    if diagnostics is not None:
        diagnostics.update(classification='transient_disappearance' if vanished else 'stable_scan',
                           vanished_entries=len(vanished), approximate=True,
                           approximation='deleted_entries_omitted_new_entries_may_be_missed')
    return sum(allocations.values())


def inspect(environ=None, *, policy=None):
    env = os.environ if environ is None else environ
    policy = read_policy(env) if policy is None else policy
    option = settings(policy)
    if option is None: return None
    root = Path(option['root'])
    # The declared base must be a dedicated child of a private per-user parent.
    identity(root.parent)
    device, inode = identity(root)
    if device != Path(policy['data_volume']).stat().st_dev:
        raise IsolationError('unsafe_data_dir')
    if root == root.parent or root.is_relative_to(Path(env.get('OPENBI_CANDIDATE_DIR', root/'absent'))):
        raise IsolationError('unsafe_data_dir')
    exported = env.get(ROOT_ENV)
    if exported and exported != str(root): raise IsolationError('unsafe_data_dir')
    free = shutil.disk_usage(policy['data_volume']).free
    if free < option['minimum_free_bytes']: raise IsolationError('resource_limit')
    scan = {}
    used = footprint(root, diagnostics=scan, expected_identity=(device, inode))
    if identity(root) != (device, inode):
        raise IsolationError('unsafe_data_dir', reason='root_replaced', vanished_entries=scan['vanished_entries'])
    if used > option['maximum_bytes']:
        raise IsolationError('resource_limit', reason='isolated_runtime_quota', vanished_entries=scan['vanished_entries'])
    return {'root': str(root), 'device_id': device, 'inode': inode, 'owner_uid': root.stat().st_uid,
            'mode': oct(stat.S_IMODE(root.stat().st_mode)), 'used_bytes': used,
            'maximum_bytes': option['maximum_bytes'], 'data_free_bytes': free,
            'minimum_free_bytes': option['minimum_free_bytes'], **scan}


def diagnostic(environ=None):
    result = inspect(environ)
    if result is None: return {'status': 'DISABLED'}
    from openbi.policy.identity import PermissionGate
    proof = PermissionGate().inspect(Path(result['root']))
    return dict(result, status='PASS' if proof.get('effective_isolation') else 'PENDING_ENV',
                root_identity_status='PASS', permission_evidence=proof, second_user_read='NOT_EXECUTED')


def selfcheck(environ=None, permission_gate=None):
    if permission_gate is None:
        result = diagnostic(environ)
        if result['status'] == 'PENDING_ENV': raise IsolationError('unsafe_data_dir')
        return result
    result = inspect(environ)
    if result is None: return {'status': 'DISABLED'}
    proof = permission_gate(Path(result['root']))
    if not proof.get('effective_isolation'): raise IsolationError('unsafe_data_dir')
    return dict(result, status='PASS', permission_evidence=proof, second_user_read='NOT_EXECUTED')


@contextmanager
def _locked(root):
    flags = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    import fcntl
    descriptor = os.open(root, flags)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


class Lease:
    def __init__(self, path, root, root_identity, own_identity, environ):
        self.path, self.root = path, root
        self.root_identity, self.own_identity = root_identity, own_identity
        self.environ = dict(environ)
    def capability(self):
        return {'format_version': 1, 'owner': 'state',
                'root': str(self.root), 'path': str(self.path), 'uid': os.geteuid(),
                'root_identity': list(self.root_identity), 'own_identity': list(self.own_identity)}
    def check(self):
        if identity(self.root) != self.root_identity or identity(self.path) != self.own_identity:
            raise IsolationError('unsafe_data_dir')
        return selfcheck(self.environ)
    def write_bytes(self, relative, content):
        """Bounded selfcheck/fixture writer. Database writers also use RootGuard."""
        rel = Path(relative)
        if rel.is_absolute() or '..' in rel.parts or not rel.parts:
            raise IsolationError('unsafe_data_dir')
        target = self.path / rel
        if target.resolve() != target or not target.parent.is_dir() or target.exists():
            raise IsolationError('unsafe_data_dir')
        with _locked(self.root):
            check = self.check()
            # Reserve allocation rounding and directory-entry space before writing.
            allocation = ((len(content)+4095)//4096)*4096 + 8192
            if check['used_bytes'] + allocation > check['maximum_bytes']:
                raise IsolationError('resource_limit')
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
            try:
                with os.fdopen(fd, 'wb') as out: out.write(content)
                self.check()
            except BaseException:
                target.unlink(missing_ok=True)
                raise
        return target
    def cleanup(self):
        # Do not delete a replaced directory, another package's lease, or follow links.
        with _locked(self.root):
            if identity(self.root) != self.root_identity or identity(self.path) != self.own_identity:
                raise IsolationError('unsafe_data_dir')
            shutil.rmtree(self.path)


def restore_lease(capability, environ=None):
    """Recover only a caller-saved capability, without sweeping the shared root."""
    import re
    env = dict(os.environ if environ is None else environ)
    option = settings(read_policy(env))
    keys = {'format_version', 'owner', 'root', 'path', 'uid', 'root_identity', 'own_identity'}
    if (option is None or not isinstance(capability, dict) or set(capability) != keys
            or capability['format_version'] != 1 or capability['owner'] != 'state'
            or capability['uid'] != os.geteuid() or capability['root'] != option['root']):
        raise IsolationError('unsafe_data_dir')
    root = Path(option['root']); path = Path(capability['path'])
    if path.parent != root or not re.fullmatch(re.escape(capability['owner']) + r'-[0-9a-f]{32}', path.name):
        raise IsolationError('unsafe_data_dir')
    for key in ('root_identity', 'own_identity'):
        if not isinstance(capability[key], list) or len(capability[key]) != 2 or any(type(i) is not int for i in capability[key]):
            raise IsolationError('unsafe_data_dir')
    value = Lease(path, root, tuple(capability['root_identity']), tuple(capability['own_identity']), env)
    if identity(root) != value.root_identity or identity(path) != value.own_identity:
        raise IsolationError('unsafe_data_dir')
    return value


@contextmanager
def lease(environ=None):
    env = dict(os.environ if environ is None else environ)
    proof = selfcheck(env)
    if proof['status'] == 'DISABLED': raise IsolationError('isolated_runtime_disabled')
    root = Path(proof['root']); root_identity = identity(root)
    with _locked(root):
        selfcheck(env)
        path = root / ('state-' + secrets.token_hex(16))
        path.mkdir(mode=0o700)
        value = Lease(path, root, root_identity, identity(path), env)
    try:
        value.check()
        yield value
    finally:
        value.cleanup()
