"""Deterministic E8 errors/races; real ACL regressions are separate environment cases."""
import ctypes
import errno
import os
from pathlib import Path
import pytest
from openbi.policy.identity import PermissionGate
from openbi.storage.errors import StateError
import openbi.policy.identity as identity


class Function:
    def __init__(self,call):self.call=call
    def __call__(self,*args):return self.call(*args)


def native(monkeypatch,code,callback=None):
    calls=[]
    def get_file(*args):
        calls.append(args)
        if callback:callback()
        ctypes.set_errno(code)
        return None
    class Lib:
        acl_get_file=Function(get_file)
        acl_get_entry=Function(lambda *args:None)
        acl_free=Function(lambda *args:None)
    monkeypatch.setattr(identity.sys,'platform','darwin')
    monkeypatch.setattr(ctypes,'CDLL',lambda *args,**kwargs:Lib())
    return calls


def test_enoent_existing_unchanged_object_is_empty(tmp_path,monkeypatch):
    path=tmp_path/'private';path.mkdir(mode=0o700)
    calls=native(monkeypatch,errno.ENOENT)
    assert PermissionGate.acl_state(path)=={'status':'empty','entries':0} and len(calls)==1


def test_null_other_errors_stay_unknown(tmp_path,monkeypatch):
    path=tmp_path/'private';path.write_bytes(b'nonsecret')
    for code in (0,errno.EACCES,errno.ENOTSUP):
        with monkeypatch.context() as patch:
            calls=native(patch,code)
            assert PermissionGate.acl_state(path)['status']=='unknown' and len(calls)==1


def test_missing_path_never_calls_acl(tmp_path,monkeypatch):
    calls=native(monkeypatch,errno.ENOENT)
    assert PermissionGate.acl_state(tmp_path/'absent')['status']=='unknown' and not calls


def test_replaced_inode_stays_unknown(tmp_path,monkeypatch):
    path=tmp_path/'private';path.write_bytes(b'original')
    def replace():
        path.rename(tmp_path/'retained');path.write_bytes(b'replacement')
    calls=native(monkeypatch,errno.ENOENT,replace)
    assert PermissionGate.acl_state(path)['status']=='unknown' and len(calls)==1
    assert path.lstat().st_ino!=(tmp_path/'retained').lstat().st_ino


def test_symlink_never_calls_acl(tmp_path,monkeypatch):
    original=tmp_path/'original';original.write_bytes(b'nonsecret')
    path=tmp_path/'alias';path.symlink_to(original)
    calls=native(monkeypatch,errno.ENOENT)
    assert PermissionGate.acl_state(path)['status']=='unknown' and not calls


def test_non_darwin_acl_behavior_preserved(tmp_path,monkeypatch):
    monkeypatch.setattr(identity.sys,'platform','linux')
    monkeypatch.setattr(os,'listxattr',lambda path:[],raising=False)
    assert PermissionGate.acl_state(tmp_path)['status']=='empty'
    monkeypatch.setattr(os,'listxattr',lambda path:['system.posix_acl_access'])
    assert PermissionGate.acl_state(tmp_path)['status']=='extended'
    def failed(path):raise OSError('unavailable')
    monkeypatch.setattr(os,'listxattr',failed)
    assert PermissionGate.acl_state(tmp_path)['status']=='unknown'


def test_inspect_permission_change_during_acl_is_refused(tmp_path,monkeypatch):
    path=tmp_path/'private';path.mkdir(mode=0o700)
    monkeypatch.setattr(PermissionGate,'mount_flags',staticmethod(lambda path:0))
    def changed(path):
        path.chmod(0o755)
        return {'status':'empty','entries':0}
    monkeypatch.setattr(PermissionGate,'acl_state',staticmethod(changed))
    proof=PermissionGate().inspect(path)
    assert not proof['identity_consistent'] and not proof['effective_isolation']
    with pytest.raises(StateError,match='unsafe_data_dir'):PermissionGate().require(path)
