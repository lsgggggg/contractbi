"""Fail-closed input/proof validation; real identity drop is an environment case."""
import errno
import json
import os
from pathlib import Path
import types

import pytest
from storage import second_identity as identity
from storage.privacy import run


def test_absent_input_remains_pending(monkeypatch):
    monkeypatch.delenv(identity.UID_ENV,raising=False)
    result=run(['storage-ENV-SECOND-IDENTITY'])
    assert result==[{'case_id':'storage-ENV-SECOND-IDENTITY','status':'PENDING_ENV',
        'details':{'second_user_read':'NOT_EXECUTED','reason':'second_uid_not_configured'}}]


@pytest.mark.parametrize('value',['','0','-1','+10','01',' 10','10 ','1.0','nobody','4294967295'])
def test_invalid_uid_never_selects_account(value):
    with pytest.raises(ValueError):identity.selected_identity({identity.UID_ENV:value})


def test_current_uid_cannot_be_second_identity(monkeypatch):
    monkeypatch.setattr(identity.os,'geteuid',lambda:101)
    with pytest.raises(ValueError):identity.selected_identity({identity.UID_ENV:'101'})


def test_explicit_but_missing_account_is_pending(monkeypatch):
    def absent(uid):raise KeyError(uid)
    monkeypatch.setattr(identity.pwd,'getpwuid',absent)
    with pytest.raises(identity.SecondIdentityUnavailable,match='second_uid_account_missing'):
        identity.selected_identity({identity.UID_ENV:'101'})


def test_unprivileged_runner_cannot_claim_uid_drop(monkeypatch):
    monkeypatch.setattr(identity.os,'geteuid',lambda:100)
    monkeypatch.setattr(identity.pwd,'getpwuid',lambda uid:types.SimpleNamespace(pw_gid=102))
    with pytest.raises(identity.SecondIdentityUnavailable,match='privilege_drop_unavailable'):
        identity.selected_identity({identity.UID_ENV:'101'})


def test_ownership_ignoring_gate_cannot_reach_child(tmp_path,monkeypatch):
    monkeypatch.setattr(identity.os,'getuid',lambda:0)
    monkeypatch.setattr(identity.os,'geteuid',lambda:0)
    class Gate:
        def require(self,path):return {'effective_isolation':True,'ignores_ownership':True}
    with pytest.raises(AssertionError):
        identity.probe(tmp_path, [identity.PrivateObject(tmp_path,'data/state','directory',(0o700,))],
            identity.SecondIdentity(101,102),gate=Gate(),acl_state=lambda path:{'status':'empty'},control_parent=tmp_path)
    assert not (tmp_path/'second-identity-control').exists()


def test_replaced_object_rejected_between_acl_observations(tmp_path):
    path=tmp_path/'subject';path.write_bytes(b'original');path.chmod(0o600)
    def replace(file):
        file.rename(tmp_path/'retained');file.write_bytes(b'replacement');file.chmod(0o600)
        return {'status':'empty'}
    target=identity.PrivateObject(path,'data/subject','file',(0o600,))
    with pytest.raises(AssertionError):identity.snapshot([target],os.geteuid(),path.stat().st_dev,replace)


def test_symlink_and_missing_objects_rejected(tmp_path):
    original=tmp_path/'original';original.write_bytes(b'nonsecret');original.chmod(0o600)
    link=tmp_path/'alias';link.symlink_to(original)
    acl=lambda path:{'status':'empty'}
    with pytest.raises(AssertionError):
        identity.snapshot([identity.PrivateObject(link,'data/alias','file',(0o600,))],os.geteuid(),original.stat().st_dev,acl)
    with pytest.raises(FileNotFoundError):
        identity.snapshot([identity.PrivateObject(tmp_path/'absent','data/absent','file',(0o600,))],os.geteuid(),original.stat().st_dev,acl)


def test_wrong_mode_owner_device_and_acl_rejected(tmp_path):
    path=tmp_path/'subject';path.write_bytes(b'nonsecret');path.chmod(0o644)
    target=identity.PrivateObject(path,'data/subject','file',(0o600,))
    acl=lambda path:{'status':'empty'}
    with pytest.raises(AssertionError):identity.snapshot([target],os.geteuid(),path.stat().st_dev,acl)
    path.chmod(0o600)
    with pytest.raises(AssertionError):identity.snapshot([target],os.geteuid()+1,path.stat().st_dev,acl)
    with pytest.raises(AssertionError):identity.snapshot([target],os.geteuid(),path.stat().st_dev+1,acl)
    with pytest.raises(AssertionError):identity.snapshot([target],os.geteuid(),path.stat().st_dev,lambda path:{'status':'extended'})


def proof():
    request={'nonce':'challenge','parent_pid':os.getpid(),'owner_uid':0,
        'objects':[{'object_ref':'data/state','kind':'directory'}]}
    result={'nonce':'challenge','pid':os.getpid()+1,'parent_pid':os.getpid(),'uid':101,'euid':101,
        'gid':102,'egid':102,'supplementary_groups':[],'root_reacquisition_errno':errno.EPERM,
        'control_read':True,'control_list':True,'effective_capabilities':0,
        'attempts':[{'object_ref':'data/state','operation':'list_directory','errno':errno.EACCES}]}
    return request,result


@pytest.mark.parametrize('mutation',[
    {'nonce':'replayed'},{'uid':0},{'euid':0},{'gid':0},{'supplementary_groups':[0]},
    {'parent_pid':0},{'root_reacquisition_errno':0},{'control_read':False},
    {'attempts':[]},{'attempts':[{'object_ref':'data/state','operation':'list_directory','errno':errno.ENOENT}]},
])
def test_incomplete_or_replayed_child_proof_rejected(mutation):
    request,result=proof();result.update(mutation)
    with pytest.raises(AssertionError):identity.validate_child(result,request,identity.SecondIdentity(101,102))


def test_child_with_expected_denials_validates():
    request,result=proof()
    identity.validate_child(result,request,identity.SecondIdentity(101,102))


def test_privileged_linux_child_cannot_validate(monkeypatch):
    request,result=proof();result['effective_capabilities']=1
    monkeypatch.setattr(identity.sys,'platform','linux')
    with pytest.raises(AssertionError):identity.validate_child(result,request,identity.SecondIdentity(101,102))


def test_fixed_child_source_compiles_without_candidate_imports():
    compile(identity.CHILD_SOURCE,'second_identity_child','exec')
    assert 'openbi' not in identity.CHILD_SOURCE and 'subprocess' not in identity.CHILD_SOURCE
