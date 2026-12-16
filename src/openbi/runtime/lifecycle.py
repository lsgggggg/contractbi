"""Foreground/detached lifecycle. Initialization belongs to application/storage services."""
from __future__ import annotations
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import signal
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from openbi.domain.contracts import HealthReport, UpReceipt, StopReceipt
from openbi.config.settings import read_json
from .errors import RuntimeFailure
from .preflight import preflight, permission_evidence
from .processes import OwnedProcess, identity

INSTANCE_FILE='instance.json'
STARTUP_TIMEOUT_SECONDS=120

def socket_identity(data_dir):
    path=Path(data_dir)/'admin.sock'
    if not path.exists() and not path.is_symlink(): return None
    if path.resolve()!=path or path.is_symlink(): raise RuntimeFailure('unsafe_data_dir',2)
    value=path.stat()
    if not stat.S_ISSOCK(value.st_mode) or value.st_uid!=os.geteuid():
        raise RuntimeFailure('unsafe_data_dir',2)
    return (value.st_dev,value.st_ino,value.st_uid)

def remove_owned_socket(data_dir, expected):
    # storage leaves unlinking to the lifecycle owner. Do not remove a replacement.
    if expected is not None and socket_identity(data_dir)==expected:
        (Path(data_dir)/'admin.sock').unlink()

def write_private(path, obj, *, replace=True):
    path=Path(path)
    if path.resolve()!=path or path.is_symlink(): raise RuntimeFailure('unsafe_data_dir',2)
    if path.exists() and (not path.is_file() or path.stat().st_uid != os.geteuid()):
        raise RuntimeFailure('unsafe_data_dir',2)
    temp=path.with_name(path.name+'.'+secrets.token_hex(8)+'.staging')
    fd=os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as f:
        json.dump(obj,f);f.write('\n');f.flush();os.fsync(f.fileno())
    if replace:
        os.replace(temp, path)
    else:
        try:
            os.link(temp, path)
        except FileExistsError:
            raise RuntimeFailure('config_conflict', 3) from None
        finally:
            temp.unlink()

def instance(data_dir):
    file=Path(data_dir)/INSTANCE_FILE
    if not file.is_file() or file.is_symlink() or file.resolve()!=file: raise RuntimeFailure('not_ready')
    try:
        doc=read_json(file)
        if set(doc)!={'instance_id','pid','started','nonce','url','mode','bootstrap_file_ref','active'}:
            raise ValueError()
        owned=OwnedProcess(doc['pid'],doc['started'],doc['nonce'])
        if not doc['active'] or not owned.matches(): raise RuntimeFailure('not_ready')
        return doc,owned
    except (ValueError,KeyError,TypeError): raise RuntimeFailure('not_ready') from None

def ready(url):
    # Explicit ProxyHandler prevents using a user's proxy for loopback health.
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with client.open(url+'/health/ready',timeout=0.5) as response:
            value=HealthReport.model_validate(json.loads(response.read(65536)))
            return response.status==200 and value.status=='ready'
    except (OSError,ValueError): return False

def default_argv(config, nonce, instance_id, bootstrap_ref):
    return [sys.executable,'-m','openbi.runtime.server','--config',str(config),
            '--instance-nonce',nonce,'--instance-id',instance_id,'--bootstrap-file-ref',bootstrap_ref]

def start(settings, *, detach=False, wait_ready=True, timeout=STARTUP_TIMEOUT_SECONDS, grace=10,
          argv_factory=default_argv, permission_gate=permission_evidence, environment=None,
          demo_mode=False, on_ready=None):
    """Trusted dependency injection is a library API, never a CLI testing switch."""
    guard,proof=preflight(settings,permission_gate)
    data=Path(settings.data_dir)
    data.mkdir(mode=0o700,exist_ok=True)
    guard.verify()
    guard.add(data)
    if not permission_gate(data).get('effective_isolation'): raise RuntimeFailure('unsafe_data_dir',2)
    from .demo import check_data_mode, runtime_lock
    check_data_mode(data, demo_mode)
    with ExitStack() as stack:
        demo_lock = stack.enter_context(runtime_lock(data)) if demo_mode else None
        return _start(settings, data, guard, detach, timeout, grace, argv_factory, environment, demo_lock, on_ready)

def _start(settings, data, guard, detach, timeout, grace, argv_factory, environment, demo_lock, on_ready):
    meta=data/INSTANCE_FILE
    if meta.exists():
        try: instance(data)
        except RuntimeFailure: pass
        else: raise RuntimeFailure('port_in_use')
    if demo_lock is not None:
        # A crash may leave the socket path. The inherited exclusive lock
        # guarantees that an earlier showcase server no longer owns it.
        remove_owned_socket(data, socket_identity(data))
    config=data/'runtime-settings.json'
    write_private(config,settings.to_mapping())
    nonce=secrets.token_hex(24);iid='instance_'+secrets.token_hex(8);ref='bootstrap_'+secrets.token_hex(8)
    url='http://127.0.0.1:'+str(settings.port)
    log=open(data/'server.log','ab',buffering=0)
    env=dict(os.environ if environment is None else environment)
    # Production server imports installed package; developer wrapper supplies an explicit source path.
    env.pop('OPENBI_TEST_FACTORY',None)
    argv=argv_factory(config,nonce,iid,ref)
    child_options={}
    if demo_lock is not None:
        argv=[*argv, '--demo']
        child_options['pass_fds']=(demo_lock,)
        env={key: value for key, value in env.items()
             if not key.startswith(('OPENBI_MODEL_KEY_', 'OPENBI_SETTINGS__'))}
    child=None;owned=None;doc=None;previous={};interrupted=False
    began=time.monotonic();stage='launch'
    def diagnostic(event, **details):
        # Parent events exist even when the child exits before writing stderr.
        item={'source':'openbi_lifecycle','event':event,'stage':stage,
              'elapsed_seconds':round(time.monotonic()-began,6),
              'timeout_seconds':timeout,**details}
        try: log.write((json.dumps(item,sort_keys=True)+'\n').encode())
        except OSError: pass  # Diagnostic failure must not bypass owned-process cleanup.
    diagnostic('startup_begin')
    def request_stop(signum, frame):
        nonlocal interrupted
        interrupted=True
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT,signal.SIGTERM):
            previous[signum]=signal.signal(signum,request_stop)
    try:
        child=subprocess.Popen(argv,env=env,cwd=str(data),
                               stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True,
                               **child_options)
        diagnostic('child_spawned',pid=child.pid)
        stage='identity'
        # Identity observation may lag under load. Identity and readiness share
        # one bounded startup budget; obtaining a stamp never resets it.
        deadline=time.monotonic()+timeout
        while True:
            guard.verify()
            if interrupted or child.poll() is not None or time.monotonic()>=deadline:
                raise RuntimeFailure('init_failed')
            stamp=identity(child.pid)
            if stamp: break
            time.sleep(min(0.05,max(0,deadline-time.monotonic())))
        if interrupted or child.poll() is not None or time.monotonic()>=deadline:
            raise RuntimeFailure('init_failed')
        owned=OwnedProcess(child.pid,stamp,nonce)
        doc=dict(instance_id=iid,pid=child.pid,started=stamp,nonce=nonce,url=url,mode=settings.mode,
                 bootstrap_file_ref=ref,active=True)
        write_private(meta,doc)
        diagnostic('identity_observed',pid=child.pid)
        stage='readiness'
        # wait-ready is always enforced for detached startup; it cannot report a half-init success.
        while not ready(url):
            guard.verify()
            if interrupted:
                # A previous health response can be stale when the signal
                # arrives. Confirm ready once before a normal foreground stop;
                # never do this for detached or expired/dead startup.
                if not detach and child.poll() is None and time.monotonic()<deadline and ready(url):
                    break
                raise RuntimeFailure('init_failed')
            if child.poll() is not None or time.monotonic()>=deadline:
                raise RuntimeFailure('init_failed')
            time.sleep(0.05)
        # After readiness, foreground interrupt is a normal stop even if the
        # signal arrived while the health response was being received. Detached
        # startup still requires an uninterrupted receipt before it succeeds.
        if interrupted and detach: raise RuntimeFailure('init_failed')
        diagnostic('ready',pid=child.pid)
        receipt=UpReceipt(instance_id=iid,pid=child.pid,url=url,mode=settings.mode,bootstrap_file_ref=ref)
        if on_ready is not None:
            on_ready(receipt)
        if detach: return receipt
        socket_stamp=socket_identity(data)
        try:
            while child.poll() is None and not interrupted:
                guard.verify();time.sleep(0.1)
        except KeyboardInterrupt: pass
        finally:
            owned.stop(grace);child.wait(timeout=grace+3)
            remove_owned_socket(data,socket_stamp)
            write_private(meta,dict(doc,active=False))
        return receipt
    except BaseException as error:
        diagnostic('startup_failed',error_code=getattr(error,'code','startup_exception'),
                   child_exit=None if child is None else child.poll(),interrupted=interrupted,
                   deadline_expired=time.monotonic()-began>=timeout)
        if owned: owned.stop(grace)
        elif child and child.poll() is None:
            # Popen is still our own unreused handle; no recorded arbitrary PID is targeted.
            child.terminate()
        if child:
            try: child.wait(timeout=grace+3)
            except subprocess.TimeoutExpired: child.kill();child.wait()
        if doc: write_private(meta,dict(doc,active=False))
        raise
    finally:
        for signum,handler in previous.items(): signal.signal(signum,handler)
        log.close()

def stop(data_dir, *, grace=10, permission_gate=permission_evidence):
    if not permission_gate(Path(data_dir)).get('effective_isolation'): raise RuntimeFailure('unsafe_data_dir',2)
    doc,owned=instance(data_dir)
    socket_stamp=socket_identity(data_dir)
    if not owned.stop(grace): raise RuntimeFailure('not_ready')
    remove_owned_socket(data_dir,socket_stamp)
    write_private(Path(data_dir)/INSTANCE_FILE,dict(doc,active=False))
    return StopReceipt(instance_id=doc['instance_id'],stopped=True,state_preserved=True)
