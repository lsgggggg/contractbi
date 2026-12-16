"""Bounded startup identity and signal handling with owned processes."""
import json
import os
from pathlib import Path
import signal
import socket
import sys
import time
from unittest.mock import patch

from openbi.runtime import lifecycle, isolated
from openbi.runtime.processes import identity, OwnedProcess
from openbi.runtime.errors import RuntimeFailure
from openbi.config.settings import RuntimeSettings, default_mapping
from tests.support.runtime.server import worker_argv


def settings(owned):
    inputs=owned.path/'inputs';inputs.mkdir(mode=0o700)
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    value=default_mapping(str(owned.path/'data'),[str(inputs)]);value['port']=port
    return RuntimeSettings.from_mapping(value)

def options():return dict(detach=True,timeout=120,grace=.2,argv_factory=worker_argv,environment=dict(os.environ))

def positive_start(settings):
    return lifecycle.start(settings, **options())


def rejects(call):
    try:call()
    except RuntimeFailure as error:assert error.code=='init_failed'
    else:raise AssertionError('startup unexpectedly succeeded')

def observe(delay,events):
    start=time.monotonic()
    def delayed(pid):
        events.append((pid, time.monotonic() - start))
        return None if events[-1][1] < delay else identity(pid)
    return delayed

def test_slow_identity():
    events=[]
    with isolated.lease() as owned:
        s=settings(owned)
        with patch.object(lifecycle,'identity',side_effect=observe(.8,events)):
            receipt=positive_start(s)
        try:
            assert events[-1][1]>=.8 and lifecycle.ready(receipt.url)
            doc,capability=lifecycle.instance(s.data_dir)
            assert doc['started']==identity(receipt.pid) and capability.matches()
            # Production capability rejects a nonce mismatch; no identity gate is relaxed.
            assert not OwnedProcess(receipt.pid,doc['started'],'wrong_nonce').matches()
        finally:lifecycle.stop(s.data_dir,grace=.2)
        assert identity(receipt.pid) is None

def test_identity_timeout_cleanup():
    seen=[]
    with isolated.lease() as owned:
        s=settings(owned);start=time.monotonic()
        def absent(pid):seen.append(pid);return None
        with patch.object(lifecycle,'identity',side_effect=absent):
            rejects(lambda:lifecycle.start(s,**dict(options(),timeout=.7)))
        assert seen and all(identity(pid) is None for pid in set(seen))
        assert not (Path(s.data_dir)/lifecycle.INSTANCE_FILE).exists()

def test_early_exit():
    events=[]
    with isolated.lease() as owned:
        s=settings(owned);start=time.monotonic()
        def exiting(*args):return [sys.executable,'-c','raise SystemExit(7)',args[1]]
        with patch.object(lifecycle,'identity',side_effect=observe(10,events)):
            rejects(lambda:lifecycle.start(s,**dict(options(),timeout=120,argv_factory=exiting)))
        diagnostic=[json.loads(line) for line in (Path(s.data_dir)/'server.log').read_text().splitlines() if line.startswith('{')]
        failure=next(item for item in diagnostic if item.get('event')=='startup_failed')
        assert failure['child_exit']==7 and not failure['deadline_expired']
        assert not (Path(s.data_dir)/lifecycle.INSTANCE_FILE).exists()
        assert all(identity(pid) is None for pid in {child for child, _ in events})

def test_shared_deadline():
    events=[];polls=[]
    with isolated.lease() as owned:
        s=settings(owned);start=time.monotonic()
        def unready(url):polls.append(time.monotonic()-start);return False
        with patch.object(lifecycle,'identity',side_effect=observe(.8,events)),patch.object(lifecycle,'ready',side_effect=unready):
            rejects(lambda:lifecycle.start(s,**dict(options(),timeout=1.2)))
        assert events[-1][1]>=.8 and polls
        # Readiness has the remaining ~0.4s, not another full 1.2s.
        assert polls[-1]<1.8,polls
        assert all(identity(pid) is None for pid, _ in events)

def test_interrupt_before_identity():
    seen=[]
    with isolated.lease() as owned:
        s=settings(owned)
        def interrupted(pid):
            seen.append(pid);os.kill(os.getpid(),signal.SIGTERM);return None
        with patch.object(lifecycle,'identity',side_effect=interrupted):
            rejects(lambda:lifecycle.start(s,**options()))
        assert len(seen)==1 and identity(seen[0]) is None
        assert not (Path(s.data_dir)/lifecycle.INSTANCE_FILE).exists()

def test_identity_replacement_rejected():
    with isolated.lease() as owned:
        s=settings(owned);receipt=positive_start(s);
        try:
            doc,capability=lifecycle.instance(s.data_dir)
            bad=OwnedProcess(receipt.pid,'different_start_stamp',doc['nonce'])
            assert not bad.matches() and not bad.stop(.1)
            assert lifecycle.ready(receipt.url) and capability.matches()
        finally:lifecycle.stop(s.data_dir,grace=.2)
        assert identity(receipt.pid) is None

def test_foreground_ready_interrupt():
    original_ready=lifecycle.ready
    for detach,stale in ((False,False),(True,False),(False,True),(True,True)):
        with isolated.lease() as owned:
            s=settings(owned);observed=[]
            def at_ready(url):
                result=original_ready(url)
                if result and not observed:
                    observed.append(True);os.kill(os.getpid(),signal.SIGTERM)
                    if stale:return False
                return result
            with patch.object(lifecycle,'ready',side_effect=at_ready):
                if detach:
                    rejects(lambda:lifecycle.start(s,**options()))
                    doc=json.loads((Path(s.data_dir)/lifecycle.INSTANCE_FILE).read_text());pid=doc['pid']
                else:
                    receipt=lifecycle.start(s,**dict(options(),detach=False));pid=receipt.pid
            assert observed and identity(pid) is None and not original_ready('http://127.0.0.1:'+str(s.port))
            assert not json.loads((Path(s.data_dir)/lifecycle.INSTANCE_FILE).read_text())['active']

