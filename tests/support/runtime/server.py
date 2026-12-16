"""Public context-managed server fixture. Service substitutes remain in tests."""
from contextlib import contextmanager
from pathlib import Path
import os
import signal
import sys
import threading
import time
from openbi.runtime.lifecycle import start,stop
from openbi.runtime import lifecycle
STARTUP_TIMEOUT_SECONDS=getattr(lifecycle,"STARTUP_TIMEOUT_SECONDS",120)
from openbi.config.settings import RuntimeSettings

ROOT=Path(__file__).resolve().parents[3]

def synthetic_permission(path):
    # Test-only proof adapter for synthetic data. Never claim real ACL isolation.
    if not Path(path).resolve().is_relative_to(Path(os.environ['OPENBI_RUN_DIR']).resolve()):
        raise AssertionError('synthetic fixture escaped current run')
    return {'effective_isolation':True,'evidence_scope':'synthetic_test_adapter'}

def worker_argv(config,nonce,iid,ref):
    return [sys.executable,str(ROOT/'tests/support/runtime/typed_server.py'),'--config',str(config),
            '--instance-nonce',nonce,'--instance-id',iid,'--bootstrap-file-ref',ref]

@contextmanager
def server(settings,*,argv_factory=worker_argv,permission_gate=synthetic_permission,timeout=STARTUP_TIMEOUT_SECONDS):
    began=time.monotonic()
    try:
        result=start(settings,detach=True,timeout=timeout,grace=2,argv_factory=argv_factory,
                     permission_gate=permission_gate)
    except BaseException as error:
        # Preserve diagnostics before the caller's ephemeral lease is removed.
        import secrets,shutil,json
        # Best-effort persistence cannot mask the original startup failure.
        try:
            evidence=Path(os.environ['OPENBI_EVIDENCE_DIR'])/'startup-failures'/secrets.token_hex(12)
            evidence.mkdir(parents=True,exist_ok=False)
            source=Path(settings.data_dir)/'server.log'
            if source.is_file() and not source.is_symlink(): shutil.copyfile(source,evidence/'server.log')
            detail={'event':'fixture_startup_failed','timeout_seconds':timeout,
                'elapsed_seconds':round(time.monotonic()-began,6),
                'error_code':getattr(error,'code','startup_exception'),
                'exception_type':type(error).__name__,
                'server_log_present':source.is_file(),'fixture':'browser_server',
                'diagnostic_scope':'fixture observation; original child bytes retained'}
            (evidence/'diagnostic.json').write_text(json.dumps(detail)+'\n')
            # Older immutable assemblies may exit without a child log. This
            # observed fixture failure remains diagnostic evidence in that case.
            target=evidence/'server.log'
            with target.open('ab') as stream:stream.write((json.dumps(detail)+'\n').encode())
        except OSError: pass
        raise
    previous={}
    def interrupted(signum,frame): raise KeyboardInterrupt()
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGINT,signal.SIGTERM): previous[signum]=signal.signal(signum,interrupted)
    try: yield result
    finally:
        try: stop(settings.data_dir,grace=2,permission_gate=permission_gate)
        finally:
            for signum,handler in previous.items(): signal.signal(signum,handler)

@contextmanager
def browser_server(settings, *, argv_factory=worker_argv,permission_gate=synthetic_permission,timeout=STARTUP_TIMEOUT_SECONDS):
    """Same fixture used by application/workbench; no reuse of an existing server."""
    with server(settings,argv_factory=argv_factory,permission_gate=permission_gate,timeout=timeout) as result:
        yield {'base_url':result.url,'instance':result}

def browser_session(context,credentials,base_url):
    """storage session-file consumer; secret file/values never enter trace/stdout."""
    from openbi.config.settings import read_json
    from urllib.parse import urlparse
    url=urlparse(base_url)
    if url.scheme!='http' or url.hostname!='127.0.0.1' or not url.port or url.path or url.query or url.fragment:
        raise ValueError('unsafe_data_dir')
    file=Path(credentials)
    if (not file.is_file() or file.resolve()!=file or file.is_symlink()
            or file.stat().st_mode & 0o077 or file.stat().st_uid!=os.geteuid()):
        raise ValueError('unsafe_data_dir')
    data=read_json(file)
    if set(data)!={'session_id','cookie_token','csrf_token','expires_at'}: raise ValueError('invalid_contract')
    context.add_cookies([{'name':'openbi_session','value':data['cookie_token'],'url':base_url,
                         'httpOnly':True,'sameSite':'Strict','secure':False}])
    context.set_extra_http_headers({'X-CSRF-Token':data['csrf_token']})
    return {'session_id':data['session_id'],'expires_at':data['expires_at']}
