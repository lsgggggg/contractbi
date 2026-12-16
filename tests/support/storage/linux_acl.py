"""Real Linux access-ACL lifecycle and identity-race probes for storage.

The kernel validates the native xattr; no setfacl dependency or synthetic ACL
result is used. The race hook forwards the actual native read unchanged.
"""
import errno
import os
import stat
import struct
from unittest.mock import patch

from openbi.policy.identity import PermissionGate
from openbi.storage.errors import StateError

ACCESS_ACL = 'system.posix_acl_access'
UNDEFINED_ID = 0xffffffff


def extended_acl(owner_permissions, named_uid):
    # Linux POSIX ACL xattr v2: little-endian header and tag/perm/id entries.
    entries = ((0x01, owner_permissions, UNDEFINED_ID),
               (0x02, 4, named_uid), (0x04, 0, UNDEFINED_ID),
               (0x10, 4, UNDEFINED_ID), (0x20, 0, UNDEFINED_ID))
    return struct.pack('<I', 2) + b''.join(struct.pack('<HHI', *e) for e in entries)


def lifecycle(runtime, object_proof):
    directory = runtime.path / 'acl-directory'
    directory.mkdir(mode=0o700)
    file = runtime.write_bytes('acl-file', b'nonsecret Linux ACL lifecycle')
    # A numeric named-user ACL entry need not correspond to a login account.
    # This is an ACL principal, not a second-identity execution claim.
    named_uid = os.geteuid() + 1
    observed = []
    for subject, mode in ((directory, 0o700), (file, 0o600)):
        initial = subject.lstat()
        assert PermissionGate.acl_state(subject)['status'] == 'empty'
        value = extended_acl(7 if subject.is_dir() else 6, named_uid)
        try:
            os.setxattr(subject, ACCESS_ACL, value, flags=os.XATTR_CREATE,
                        follow_symlinks=False)
            assert os.getxattr(subject, ACCESS_ACL, follow_symlinks=False) == value
            # Preserve private mode so an extended ACL alone rejects the gate.
            # chmod changes the native mask, retaining the named-user entry.
            subject.chmod(mode)
            stored = os.getxattr(subject, ACCESS_ACL, follow_symlinks=False)
            assert len(stored) == len(value) and struct.unpack_from('<I', stored)[0] == 2
            assert struct.unpack_from('<HHI', stored, 12) == (0x02, 4, named_uid)
            added = PermissionGate.acl_state(subject)
            assert added['status'] == 'extended'
            assert stat.S_IMODE(subject.lstat().st_mode) == mode
            if subject.is_dir():
                evidence = PermissionGate().inspect(subject)
                assert evidence['identity_consistent'] and evidence['private_mode']
                assert evidence['acl']['status'] == 'extended' and not evidence['effective_isolation']
                try:
                    PermissionGate().require(subject)
                except StateError as error:
                    assert error.code == 'unsafe_data_dir'
                else:
                    raise AssertionError('extended directory accepted')
            else:
                try:
                    object_proof(subject, 'runtime/acl-file', mode)
                except AssertionError:
                    pass
                else:
                    raise AssertionError('extended file accepted')
        finally:
            # Clear only the access ACL on our own fixture; default ACLs are
            # neither created nor removed and no external object is touched.
            if ACCESS_ACL in os.listxattr(subject, follow_symlinks=False):
                os.removexattr(subject, ACCESS_ACL, follow_symlinks=False)
            subject.chmod(mode)
        cleared = PermissionGate.acl_state(subject)
        assert cleared['status'] == 'empty'
        try:
            os.getxattr(subject, ACCESS_ACL, follow_symlinks=False)
        except OSError as error:
            assert error.errno == errno.ENODATA
        else:
            raise AssertionError('access ACL retained after clear')
        object_proof(subject, 'runtime/cleared-object', mode)
        if subject.is_dir():
            assert PermissionGate().require(subject)['effective_isolation']
        final = subject.lstat()
        assert (initial.st_dev, initial.st_ino) == (final.st_dev, final.st_ino)
        observed.append({'object_ref': 'runtime/directory' if subject.is_dir() else 'runtime/file',
                         'device_id': final.st_dev, 'inode': final.st_ino,
                         'mode': oct(mode), 'named_uid': named_uid,
                         'native_xattr_roundtrip': True, 'named_entry_retained_after_chmod': True,
                         'added_acl': added, 'extended_acl_refused': True,
                         'cleared_acl': cleared, 'recovered': True, 'inode_unchanged': True})
    return {'native_posix_acl_lifecycle': observed}


def replaced(runtime):
    path = runtime.path / 'subject'
    path.mkdir(mode=0o700)
    before = path.lstat()
    native_read = os.listxattr
    calls = []

    def read_then_replace(subject, *args, **kwargs):
        result = native_read(subject, *args, **kwargs)
        if os.fspath(subject) == os.fspath(path):
            assert ACCESS_ACL not in result
            previous = path.lstat()
            path.rename(runtime.path / ('retained-' + str(len(calls))))
            path.mkdir(mode=0o700)
            following = path.lstat()
            assert (previous.st_dev, previous.st_ino) != (following.st_dev, following.st_ino)
            calls.append({'before_inode': previous.st_ino, 'after_inode': following.st_ino,
                          'native_acl_names': result})
        return result

    # Only synchronize after a real kernel read, before inspect's final lstat.
    # Real PermissionGate.inspect/require and their actual ACL result execute.
    with patch.object(os, 'listxattr', side_effect=read_then_replace):
        proof = PermissionGate().inspect(path)
        assert not proof['identity_consistent'] and not proof['effective_isolation']
        try:
            PermissionGate().require(path)
        except StateError as error:
            assert error.code == 'unsafe_data_dir'
        else:
            raise AssertionError('replaced object accepted by gate')
    after = path.lstat()
    assert len(calls) == 2 and (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)
    return {'native_acl_reads': calls, 'before_inode': before.st_ino, 'after_inode': after.st_ino,
            'replaced_object_refused': True, 'identity_consistent': proof['identity_consistent'],
            'acl': proof['acl'], 'effective_isolation': proof['effective_isolation'],
            'synchronization': 'after real listxattr and before PermissionGate final lstat'}
