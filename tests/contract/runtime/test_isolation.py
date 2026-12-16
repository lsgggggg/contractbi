"""Native filesystem isolation, bounded leases and scan-race regressions."""
from contextlib import contextmanager
import copy
import errno
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import subprocess
import sys
import traceback
from types import SimpleNamespace
from unittest.mock import patch

from openbi.runtime import isolated, preflight
from openbi.runtime.errors import RuntimeFailure
from tests.support.runtime.private_isolation import private_root

ROOT = Path(__file__).resolve().parents[3]
ORIGINAL_SELFCHECK = isolated.selfcheck


def rejects(function, code):
    try: function()
    except Exception as error:
        assert getattr(error, 'code', None) == code, traceback.format_exc()
        return
    raise AssertionError('expected '+code)


def policy_env(tmp_path, doc):
    file=tmp_path/('policy-'+secrets.token_hex(8)+'.json')
    file.write_text(json.dumps(doc))
    env=dict(os.environ, OPENBI_CONSTRUCTION_POLICY_FILE=str(file))
    env.pop(isolated.ROOT_ENV,None)  # The fixture's private policy selects its own root.
    return env


def option(**updates):
    doc=copy.deepcopy(isolated.read_policy())
    doc['isolated_runtime_root'].update(updates)
    return doc


@contextmanager
def enumeration_hook(root, action, *, after_yield=False):
    native = isolated.os.walk
    triggered = []
    def walk(*args, **kwargs):
        for row in native(*args, **kwargs):
            chosen = Path(row[0]) == root and not triggered
            if chosen and not after_yield:
                triggered.append(True);action()
            yield row
            if chosen and after_yield:
                triggered.append(True);action()
    with patch.object(isolated.os, 'walk', side_effect=walk): yield triggered
    assert triggered, 'real enumeration synchronization was not reached'


def scan(root):
    diagnostic = {};used = isolated.footprint(root, diagnostics=diagnostic)
    assert type(used) is int and used >= 0 and diagnostic['approximate'] is True
    return used, diagnostic


def reject(action, reason=None, error_class=isolated.IsolationError):
    try: action()
    except error_class as error:
        assert error.code == 'unsafe_data_dir'
        diagnostic = getattr(error, 'diagnostic', getattr(error, 'isolation_diagnostic', {}))
        assert diagnostic['classification'] == 'permanent_unsafe'
        if reason is not None: assert diagnostic['reason'] == reason, diagnostic
        return diagnostic
    raise AssertionError('unsafe path was accepted')


@contextmanager
def scan_directory(tmp_path):
    # Hostile entries stay in a native sibling test root selected by a private
    # per-process policy. The shared producer root never sees these entries.
    with private_root(tmp_path) as dedicated:
        with isolated.lease() as owned:
            owned.test_root=dedicated
            root=owned.path/'scan';root.mkdir(mode=0o700)
            try: yield root,owned
            finally:
                if root.exists() and not root.is_symlink():root.chmod(0o700)


def shared_native_check(owned, tmp_path):
    import subprocess
    dedicated=owned.test_root
    assert not dedicated.root.is_relative_to(dedicated.shared_root)
    assert dedicated.root.stat().st_dev==dedicated.shared_root.stat().st_dev
    argv=[sys.executable,'-B','-c',"import json;from openbi.runtime.isolated import selfcheck;print(json.dumps(selfcheck()))"]
    env=dict(dedicated.shared_environ,PYTHONPATH=str(ROOT/'src'))
    result=subprocess.run(argv,env=env,cwd=tmp_path,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
    proof=json.loads(result.stdout)
    assert proof['permission_evidence']['effective_isolation'] and Path(proof['root'])==dedicated.shared_root
    return proof


@contextmanager
def selfcheck_lease():
    # Typed gate lives only in the test directory, never in product code.
    # This verifies the lease utility with non-secret selfcheck files. Actual
    # effective-permission evidence is recorded independently, including gaps.
    original = ORIGINAL_SELFCHECK
    def typed_check(env=None):
        return original(env, permission_gate=lambda path: {'effective_isolation': True,
                                                          'evidence_kind': 'TYPED_TEST_ONLY'})
    with patch.object(isolated, 'selfcheck', side_effect=typed_check):
        with isolated.lease() as value:
            yield value


def test_policy_absent_unchanged(tmp_path):
    env = dict(os.environ, OPENBI_CONSTRUCTION_POLICY_FILE=str(tmp_path / "missing.json"))
    env[isolated.ROOT_ENV] = "inherited-untrusted"
    assert isolated.inspect(env) is None


def test_policy_explicit_disable(tmp_path):
    env=policy_env(tmp_path, option(enabled=False));assert isolated.inspect(env) is None


def test_policy_unknown_and_duplicate(tmp_path):
    doc=option();doc['isolated_runtime_root']['unknown']=True
    rejects(lambda:isolated.read_policy(policy_env(tmp_path, doc)),'invalid_policy')
    f=tmp_path/'duplicate-policy.json';f.write_text('{"enabled":true,"enabled":false}')
    rejects(lambda:isolated.read_policy(dict(os.environ,OPENBI_CONSTRUCTION_POLICY_FILE=str(f))),'invalid_policy')


def test_policy_relative_root(tmp_path):
    rejects(lambda:isolated.read_policy(policy_env(tmp_path, option(root='relative/root'))),'invalid_policy')


def test_policy_budget_ceiling(tmp_path):
    for value in (200_000_001,0,True):
        rejects(lambda:isolated.read_policy(policy_env(tmp_path, option(maximum_bytes=value))),'invalid_policy')


def test_policy_space_floor(tmp_path):
    rejects(lambda:isolated.read_policy(policy_env(tmp_path, option(minimum_free_bytes=isolated.MIN_FREE_BYTES-1))),'invalid_policy')


def test_native_readonly_proof():
    proof=isolated.diagnostic()
    assert proof['root_identity_status']=='PASS' and proof['mode']=='0o700' and proof['owner_uid']==os.geteuid()
    native=proof['permission_evidence']
    assert native['owner_matches'] and native['private_mode']
    assert native['ignores_ownership'] is False
    assert proof['second_user_read']=='NOT_EXECUTED'


def test_root_mode_owner_identity(tmp_path):
    path=tmp_path/'private-mode';path.mkdir(mode=0o700)
    isolated.identity(path)
    path.chmod(0o755);rejects(lambda:isolated.identity(path),'unsafe_data_dir')
    path.chmod(0o700)
    with patch.object(isolated.os,'geteuid',return_value=os.geteuid()+1):
        rejects(lambda:isolated.identity(path),'unsafe_data_dir')


def test_root_symlink_rejected(tmp_path):
    link=tmp_path/'linked-root';link.symlink_to(Path(isolated.read_policy()['isolated_runtime_root']['root']))
    rejects(lambda:isolated.inspect(policy_env(tmp_path, option(root=str(link)))),'unsafe_data_dir')


def test_aggregate_sparse_size(tmp_path):
    # Small external fixture, not a real over-limit write on the isolated volume.
    root=tmp_path/'sparse-footprint';root.mkdir()
    for name in ('first','second'):
        with (root/name).open('wb') as f:f.truncate(12_345)
    assert isolated.footprint(root)>=24_690


def test_aggregate_budget_rejects(tmp_path):
    parent=tmp_path/'budget-parent';parent.mkdir(mode=0o700)
    root=parent/'dedicated';root.mkdir(mode=0o700)
    doc=option(root=str(root),maximum_bytes=1024)
    doc['data_volume']=str(parent)
    env=policy_env(tmp_path, doc)
    assert isolated.inspect(env)['used_bytes']==0
    (root/'small-fixture').write_bytes(b'a'*1025)
    rejects(lambda:isolated.inspect(env),'resource_limit')


def test_lease_normal_cleanup():
    with selfcheck_lease() as value:
        path=value.path;file=value.write_bytes('selfcheck',b'C1c selfcheck\n')
        assert file.read_bytes()==b'C1c selfcheck\n' and file.stat().st_mode & 0o077==0
        assert value.check()['used_bytes']<=isolated.MAX_BYTES
    assert not path.exists()


def test_lease_exception_cleanup():
    try:
        with selfcheck_lease() as value:
            path=value.path;value.write_bytes('selfcheck',b'owned only')
            raise ValueError('test fault')
    except ValueError:pass
    assert not path.exists()


def test_lease_peer_preserved():
    with selfcheck_lease() as peer:
        peer.write_bytes('peer-selfcheck',b'peer')
        with selfcheck_lease() as mine:
            mine_path=mine.path;mine.write_bytes('selfcheck',b'mine')
            assert mine.check()['used_bytes']>=peer.check()['used_bytes']
        assert not mine_path.exists() and (peer.path/'peer-selfcheck').read_bytes()==b'peer'
    assert not peer.path.exists()


def test_lease_budget_before_write(tmp_path):
    with selfcheck_lease() as value:
        used=value.check()['used_bytes']
        doc=option(maximum_bytes=used+1)
        value.environ=policy_env(tmp_path, doc)
        rejects(lambda:value.write_bytes('must-not-exist',b'small'),'resource_limit')
        assert not (value.path/'must-not-exist').exists()


def test_lease_escape_and_identity(tmp_path):
    # This case intentionally creates a symlink: native sibling root only.
    with private_root(tmp_path):
        with selfcheck_lease() as value:
            rejects(lambda:value.write_bytes('../escaped',b'a'),'unsafe_data_dir')
            saved=value.capability(); restored=isolated.restore_lease(saved)
            assert restored.path==value.path and restored.check()['status']=='PASS'
            wrong=dict(saved,owner='different')
            rejects(lambda:isolated.restore_lease(wrong),'unsafe_data_dir')
            wrong=dict(saved,own_identity=[0,0])
            rejects(lambda:isolated.restore_lease(wrong),'unsafe_data_dir')
            before=value.own_identity;value.own_identity=(0,0)
            rejects(value.check,'unsafe_data_dir')
            rejects(value.cleanup,'unsafe_data_dir')
            assert value.path.exists();value.own_identity=before
            link=value.path/'outside';link.symlink_to(tmp_path)
            rejects(value.check,'unsafe_data_dir');link.unlink()


def test_preflight_explicit_data_dir(tmp_path):
    with isolated.lease() as value:
        settings=SimpleNamespace(data_dir=str(value.path),allowed_resource_roots=[tmp_path])
        guard,proof=preflight.check_paths(settings)
        assert proof['effective_isolation']
        assert Path(isolated.read_policy()['isolated_runtime_root']['root']) in {x.path for x in guard.roots}
        guard.verify()
        with patch.object(isolated.shutil,'disk_usage',return_value=SimpleNamespace(free=isolated.MIN_FREE_BYTES-1)):
            rejects(guard.verify,'resource_limit')


def test_external_native_gate_unchanged(tmp_path):
    path=tmp_path/'external-native';path.mkdir(mode=0o755)
    settings=SimpleNamespace(data_dir=str(path),allowed_resource_roots=[tmp_path])
    rejects(lambda:preflight.check_paths(settings),'unsafe_data_dir')


def test_file_vanish(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        marker = root / 'transient';marker.write_bytes(b'x'*4096)
        with enumeration_hook(root, marker.unlink): used, proof = scan(root)
        assert used == 0 and proof['vanished_entries'] == 1
        assert proof['classification'] == 'transient_disappearance'


def test_socket_vanish(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        marker = root/'s'
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            previous = Path.cwd()
            try:os.chdir(root);sock.bind('s')
            finally:os.chdir(previous)
            with enumeration_hook(root, marker.unlink): used, proof = scan(root)
        assert used == 0 and proof['vanished_entries'] == 1


def test_directory_lstat_vanish(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        child=root/'transient';child.mkdir()
        with enumeration_hook(root, child.rmdir): used, proof=scan(root)
        assert used == 0 and proof['vanished_entries'] == 1


def test_directory_descent_vanish(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        child=root/'transient';child.mkdir()
        with enumeration_hook(root, child.rmdir, after_yield=True): used, proof=scan(root)
        assert used == 0 and proof['vanished_entries'] == 1


def test_root_delete(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        with enumeration_hook(root, root.rmdir): proof=reject(lambda:scan(root), 'root_missing')
        assert proof['vanished_entries']==0
        root.mkdir(mode=0o700)


def test_root_replace(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        anchor=root.stat().st_ino
        def replace(): root.rename(root.with_name('old'));root.mkdir(mode=0o700)
        with enumeration_hook(root, replace): proof=reject(lambda:scan(root), 'root_replaced')
        assert root.stat().st_ino!=anchor


def test_symlink_appears(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        marker=root/'transient';marker.write_bytes(b'x')
        def replace(): marker.unlink();marker.symlink_to(owned.path)
        with enumeration_hook(root, replace): reject(lambda:scan(root), 'entry_type_or_link')
        marker.unlink()


def test_directory_symlink_before_descent(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        child=root/'transient';child.mkdir()
        def replace():child.rmdir();child.symlink_to(owned.path)
        try:
            with enumeration_hook(root, replace, after_yield=True):reject(lambda:scan(root), 'entry_type_or_link')
        finally:child.unlink()


def test_unreadable_root(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        def deny():
            root.chmod(0)
            try:
                with os.scandir(root): pass
            except PermissionError as error: assert error.errno in (errno.EACCES, errno.EPERM)
            else: raise AssertionError('fixture did not establish real unreadability')
        try:
            with enumeration_hook(root, deny): reject(lambda:scan(root), 'root_permissions_changed')
        finally:root.chmod(0o700)


def test_permission_errors(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        marker=root/'transient';marker.write_bytes(b'x');native=Path.lstat
        for number in (errno.EACCES, errno.EPERM, errno.EIO):
            def lstat(path, *args, **kwargs):
                if path==marker: raise OSError(number, 'controlled test I/O failure', str(path))
                return native(path, *args, **kwargs)
            with patch.object(Path, 'lstat', lstat): proof=reject(lambda:scan(root), 'entry_io_error')
            assert proof['errno']==number and proof['vanished_entries']==0


def test_cross_device(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        marker=root/'transient';marker.write_bytes(b'x');native=Path.lstat
        def lstat(path, *args, **kwargs):
            value=native(path,*args,**kwargs)
            return SimpleNamespace(st_dev=value.st_dev+1) if path==marker else value
        with patch.object(Path, 'lstat', lstat): reject(lambda:scan(root), 'entry_cross_device')


def test_unsupported_type(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        os.mkfifo(root/'fifo',0o600);reject(lambda:scan(root), 'entry_type_or_link')


def test_root_missing_initially(tmp_path):
    with scan_directory(tmp_path) as (root, owned): reject(lambda:scan(root/'absent'), 'root_missing')


def test_root_symlink(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        link=owned.path/'linked';link.symlink_to(root)
        reject(lambda:scan(link), 'root_type_or_link');link.unlink()


def test_approximation(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        marker=root/'new'
        with enumeration_hook(root, lambda:marker.write_bytes(b'x')):used,proof=scan(root)
        assert used==0 and proof['vanished_entries']==0
        assert proof['approximation']=='deleted_entries_omitted_new_entries_may_be_missed'
        assert isolated.footprint(root)>=1


def test_native_preflight_vanish(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        shared=owned.root;before=owned.check();marker=root/'transient';marker.write_bytes(b'x')
        with enumeration_hook(root, marker.unlink): proof=preflight.isolated_runtime_evidence()
        assert proof['permission_evidence']['effective_isolation'] is True
        assert proof['vanished_entries']==1 and proof['classification']=='transient_disappearance'
        assert (proof['device_id'],proof['inode'])==(before['device_id'],before['inode'])
        assert proof['maximum_bytes']==200_000_000


def test_preflight_unsafe_diagnostic(tmp_path):
    with scan_directory(tmp_path) as (root, owned):
        link=root/'linked';link.symlink_to(owned.path)
        try:reject(lambda:preflight.isolated_runtime_evidence(), 'entry_type_or_link', RuntimeFailure)
        finally:link.unlink()


def test_quota_unchanged(tmp_path):
    assert isolated.MAX_BYTES==200_000_000
    with scan_directory(tmp_path) as (root, owned):
        marker=root/'oversized'
        try:
            with marker.open('wb') as out:out.truncate(isolated.MAX_BYTES+1)
            try:owned.check()
            except isolated.IsolationError as error:
                assert error.code=='resource_limit' and error.diagnostic['reason']=='isolated_runtime_quota'
                assert error.diagnostic['classification']=='budget_exceeded'
            else:raise AssertionError('quota exceeded without rejection')
        finally:marker.unlink(missing_ok=True)


def test_shared_scan_hostile(tmp_path):
    with scan_directory(tmp_path) as (root,owned):
        checks=[]
        blocked=root/'unreadable';blocked.mkdir();blocked.chmod(0)
        try:
            reject(lambda:owned.check())
            checks.append(shared_native_check(owned, tmp_path))
        finally:blocked.chmod(0o700);blocked.rmdir()
        link=root/'linked';link.symlink_to(owned.path)
        try:
            reject(lambda:owned.check(),'entry_type_or_link')
            checks.append(shared_native_check(owned, tmp_path))
        finally:link.unlink()


def test_private_root_native_cleanup(tmp_path):
    with scan_directory(tmp_path) as (root,owned):
        dedicated=owned.test_root;private=dedicated.root
        assert dedicated.native_evidence['effective_isolation'] and owned.check()['maximum_bytes']==200_000_000
        shared_native_check(owned, tmp_path)
    assert not private.exists()


def test_shared_scan_quota(tmp_path):
    with scan_directory(tmp_path) as (root,owned):
        file=root/'sparse-quota'
        try:
            with file.open('wb') as out:out.truncate(isolated.MAX_BYTES+1)
            assert file.stat().st_blocks*512<1_000_000
            try:owned.check()
            except isolated.IsolationError as error:assert error.code=='resource_limit'
            else:raise AssertionError('private quota violation accepted')
            proof=shared_native_check(owned, tmp_path)
            assert proof['used_bytes']<=proof['maximum_bytes']==200_000_000
        finally:file.unlink(missing_ok=True)
