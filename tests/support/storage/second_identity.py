"""Explicit, irreversible OS identity drop; stdlib probe, no account creation.

The caller must supply the unchanged native storage permission gate. A stdout
claim, a chmod observation, or an externally supplied receipt is never PASS.
"""
from dataclasses import dataclass
import errno
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import stat
import subprocess
import sys

UID_ENV = 'OPENBI_storage_SECOND_UID'
TIMEOUT_SECONDS = 30


class SecondIdentityUnavailable(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class SecondIdentity:
    uid: int
    gid: int


@dataclass(frozen=True)
class PrivateObject:
    path: Path
    reference: str
    kind: str
    modes: tuple[int, ...]


def selected_identity(environ=None):
    env = os.environ if environ is None else environ
    value = env.get(UID_ENV)
    if value is None:
        raise SecondIdentityUnavailable('second_uid_not_configured')
    if not isinstance(value, str) or not re.fullmatch(r'[1-9][0-9]{0,9}', value):
        raise ValueError('invalid_second_uid')
    uid = int(value)
    if uid == os.geteuid() or uid > 2**32 - 2:
        raise ValueError('second_uid_must_differ')
    try:
        account = pwd.getpwuid(uid)
    except KeyError:
        raise SecondIdentityUnavailable('second_uid_account_missing') from None
    if account.pw_gid <= 0:
        raise ValueError('second_identity_requires_nonprivileged_primary_group')
    if os.geteuid() != 0 or not all(hasattr(os, name) for name in ('setuid', 'setgid', 'setgroups', 'chown')):
        raise SecondIdentityUnavailable('second_identity_privilege_drop_unavailable')
    return SecondIdentity(uid, account.pw_gid)


# This source runs in an isolated interpreter. All imports happen before the
# identity drop; it cannot import candidate code or read credentials afterward.
CHILD_SOURCE = r'''
import errno, json, os, socket, sys
request = json.loads(sys.stdin.read())
assert os.getuid() == os.geteuid() == request['owner_uid'] == 0
assert os.getppid() == request['parent_pid']
os.setgroups([])
if hasattr(os, 'setresgid'):
    os.setresgid(request['gid'], request['gid'], request['gid'])
else:
    os.setgid(request['gid'])
if hasattr(os, 'setresuid'):
    os.setresuid(request['uid'], request['uid'], request['uid'])
else:
    os.setuid(request['uid'])
assert os.getuid() == os.geteuid() == request['uid'] != request['owner_uid']
assert os.getgid() == os.getegid() == request['gid'] and os.getgroups() == []
try:
    os.setuid(0)
except OSError as error:
    assert error.errno == errno.EPERM
else:
    raise AssertionError('identity drop reversible')
assert os.getuid() == os.geteuid() == request['uid']
cap_eff = None
if sys.platform.startswith('linux'):
    # Read bytes: a frozen interpreter may live below a private ancestor, so
    # dropping UID must not trigger a lazy codec import from that location.
    with open('/proc/self/status', 'rb') as stream:
        fields = dict(line.strip().split(b':', 1) for line in stream if b':' in line)
    cap_eff = int(fields[b'CapEff'].strip(), 16)
    assert cap_eff == 0
control = request['control']
descriptor = os.open('readable', os.O_RDONLY | os.O_NOFOLLOW, dir_fd=control['fd'])
try:
    actual = os.fstat(descriptor)
    assert (actual.st_dev, actual.st_ino, actual.st_uid) == (control['device'], control['inode'], request['uid'])
    assert os.read(descriptor, 128) == b'storage nonsecret second-identity control\n'
finally:
    os.close(descriptor)
assert os.listdir(control['fd']) == ['readable']
attempts = []
for target in request['objects']:
    operations = ['list_directory'] if target['kind'] == 'directory' else ['read_file'] if target['kind'] == 'file' else ['connect_socket']
    for operation in operations:
        try:
            if operation == 'list_directory':
                os.listdir(target['path'])
            elif operation == 'read_file':
                descriptor = os.open(target['path'], os.O_RDONLY | os.O_NOFOLLOW)
                try:
                    os.read(descriptor, 1)
                finally:
                    os.close(descriptor)
            else:
                # Traverse as the actual second UID, then use a short socket
                # address. A long absolute Unix address must never be mistaken
                # for permission denial. Only this child's cwd can change.
                directory = os.open(os.path.dirname(target['path']), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fchdir(directory)
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                        connection.settimeout(5)
                        connection.connect(os.path.basename(target['path']))
                finally:
                    os.close(directory)
        except OSError as error:
            assert error.errno in (errno.EACCES, errno.EPERM)
            attempts.append({'object_ref': target['object_ref'], 'operation': operation, 'errno': error.errno})
        else:
            raise AssertionError('private object accessible by second identity')
print(json.dumps({'nonce': request['nonce'], 'pid': os.getpid(), 'parent_pid': os.getppid(),
    'uid': os.getuid(), 'euid': os.geteuid(), 'gid': os.getgid(), 'egid': os.getegid(),
    'supplementary_groups': os.getgroups(), 'effective_capabilities': cap_eff,
    'root_reacquisition_errno': errno.EPERM, 'control_read': True, 'control_list': True,
    'attempts': attempts}))
'''


def identity_key(value):
    return (value.st_dev, value.st_ino, value.st_uid, value.st_gid, value.st_mode,
            value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)


def snapshot(objects, owner_uid, device, acl_state):
    proofs = []
    for target in objects:
        path = Path(target.path)
        assert path.is_absolute() and path.resolve(strict=True) == path
        assert target.kind in ('directory', 'file', 'socket')
        assert re.fullmatch(r'[a-z][a-z0-9_/-]*', target.reference)
        before = path.lstat()
        acl = acl_state(path)
        after = path.lstat()
        assert identity_key(before) == identity_key(after)
        assert after.st_uid == owner_uid and after.st_dev == device
        assert not stat.S_ISLNK(after.st_mode) and stat.S_IMODE(after.st_mode) in target.modes
        assert {'directory': stat.S_ISDIR, 'file': stat.S_ISREG, 'socket': stat.S_ISSOCK}[target.kind](after.st_mode)
        assert acl['status'] == 'empty'
        proofs.append({'object_ref': target.reference, 'kind': target.kind, 'device_id': after.st_dev,
            'inode': after.st_ino, 'owner_uid': after.st_uid, 'owner_gid': after.st_gid,
            'mode': oct(stat.S_IMODE(after.st_mode)), 'acl': acl, 'identity': identity_key(after)})
    return proofs


def validate_child(result, request, identity):
    assert result['nonce'] == request['nonce'] and result['parent_pid'] == os.getpid()
    assert type(result['pid']) is int and result['pid'] > 0 and result['pid'] != os.getpid()
    assert result['uid'] == result['euid'] == identity.uid != request['owner_uid']
    assert result['gid'] == result['egid'] == identity.gid and result['supplementary_groups'] == []
    assert result['root_reacquisition_errno'] == errno.EPERM
    assert result['control_read'] is True and result['control_list'] is True
    if sys.platform.startswith('linux'):
        assert result['effective_capabilities'] == 0
    expected = [(item['object_ref'], {'directory': 'list_directory', 'file': 'read_file', 'socket': 'connect_socket'}[item['kind']]) for item in request['objects']]
    assert [(item['object_ref'], item['operation']) for item in result['attempts']] == expected
    assert all(type(item['errno']) is int and item['errno'] in (errno.EACCES, errno.EPERM) for item in result['attempts'])


def probe(state, objects, identity, *, gate, acl_state, control_parent):
    """Only called after an explicit account and the native permission gate pass."""
    assert isinstance(identity, SecondIdentity) and identity.uid != os.geteuid() and identity.uid > 0
    assert os.getuid() == os.geteuid() == 0 and identity.gid > 0
    objects = tuple(objects)
    assert objects and len({item.reference for item in objects}) == len(objects)
    state = Path(state)
    permission = gate.require(state)
    assert permission['effective_isolation'] is True and permission['ignores_ownership'] is False
    assert permission['owner_matches'] is True and permission['identity_consistent'] is True
    assert state in [item.path for item in objects if item.kind == 'directory']
    assert all(item.path == state or item.path.is_relative_to(state) for item in objects)
    before = snapshot(objects, os.geteuid(), permission['device_id'], acl_state)
    parent_cwd = Path.cwd()
    # No private object FD is inherited. This explicitly nonsecret control FD
    # bypasses private ancestors only for the positive read/list demonstration.
    control = Path(control_parent) / 'second-identity-control'
    control.mkdir(mode=0o755)
    control.chmod(0o755)
    readable = control / 'readable'
    with os.fdopen(os.open(readable, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644), 'wb') as stream:
        stream.write(b'storage nonsecret second-identity control\n')
    readable.chmod(0o644)
    descriptor = None
    try:
        # Confirm a real ownership transition as well as native gate evidence.
        os.chown(readable, identity.uid, identity.gid, follow_symlinks=False)
        value = readable.lstat()
        assert value.st_uid == identity.uid and value.st_gid == identity.gid
        assert value.st_dev == permission['device_id'] and stat.S_IMODE(value.st_mode) == 0o644
        descriptor = os.open(control, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        request = {'nonce': secrets.token_hex(32), 'parent_pid': os.getpid(), 'owner_uid': os.geteuid(),
            'uid': identity.uid, 'gid': identity.gid,
            'control': {'fd': descriptor, 'device': value.st_dev, 'inode': value.st_ino},
            'objects': [{'path': str(item.path), 'object_ref': item.reference, 'kind': item.kind} for item in objects]}
        result = subprocess.run([sys.executable, '-I', '-B', '-c', CHILD_SOURCE],
            input=json.dumps(request), text=True, capture_output=True, cwd=control,
            env={'LC_ALL': 'C', 'PYTHONDONTWRITEBYTECODE': '1'}, pass_fds=(descriptor,), timeout=TIMEOUT_SECONDS)
        assert result.returncode == 0
        child = json.loads(result.stdout)
        validate_child(child, request, identity)
        after = snapshot(objects, os.geteuid(), permission['device_id'], acl_state)
        assert before == after and gate.require(state) == permission
        assert Path.cwd() == parent_cwd
        return {'second_user_read': 'EXECUTED', 'effective_isolation': True,
            'owner_uid': os.geteuid(), 'second_uid': identity.uid, 'second_gid': identity.gid,
            'child_pid': child['pid'], 'child_euid': child['euid'], 'child_groups': child['supplementary_groups'],
            'child_effective_capabilities': child['effective_capabilities'], 'nonce_matched': True,
            'root_reacquisition_errno': child['root_reacquisition_errno'], 'attempts': child['attempts'],
            'positive_control_read': True, 'positive_control_list': True, 'ownership_transition_verified': True,
            'parent_cwd_unchanged': True, 'socket_addressing': 'second UID traverses parent before relative connect',
            'objects': [{key: value for key, value in item.items() if key != 'identity'} for item in after],
            'identity_consistent': True, 'raw_exit': result.returncode,
            'child_source_sha256': hashlib.sha256(CHILD_SOURCE.encode()).hexdigest(),
            'child_stdout_sha256': hashlib.sha256(result.stdout.encode()).hexdigest(),
            'timeout_seconds': TIMEOUT_SECONDS}
    finally:
        if descriptor is not None:
            os.close(descriptor)
        os.chown(readable, os.geteuid(), os.getegid(), follow_symlinks=False)
        readable.unlink()
        control.rmdir()
