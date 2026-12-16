"""Typed C1 service substitute; no migrations, production secrets or BI answers."""
import argparse
import hmac
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import uvicorn
from fastapi import FastAPI
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'src'))
from openbi.config.settings import load_settings
from openbi.api.health.routes import HealthState,create_router
from openbi.runtime.admin_cli import REGISTRY,validate_input,peer_uid
from openbi.runtime.errors import RuntimeFailure
from openbi.runtime.lifecycle import write_private

ROOT=Path(__file__).resolve().parents[3]

def main():
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--instance-nonce',required=True)
    p.add_argument('--instance-id',required=True);p.add_argument('--bootstrap-file-ref',required=True)
    p.add_argument('--behavior',choices=('normal','fail','never-ready','child'),default='normal');args=p.parse_args()
    settings=load_settings(config=args.config,environ={},require_config=True)
    if args.behavior=='fail': return 7
    state=HealthState(settings.mode,initialized=True,accepting=args.behavior!='never-ready')
    app=FastAPI();app.include_router(create_router(state))
    server=uvicorn.Server(uvicorn.Config(app,host=settings.host,port=settings.port,access_log=False,log_level='error'))
    sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
    sock.bind('admin.sock');os.chmod('admin.sock',0o600);sock.listen(2);sock.settimeout(0.1)
    def ipc():
        while not server.should_exit:
            try: channel,_=sock.accept()
            except socket.timeout: continue
            with channel:
                try:
                    raw=bytearray()
                    while b'\n' not in raw:
                        block=channel.recv(4096)
                        if not block or len(raw)>65536: raise ValueError()
                        raw.extend(block)
                    request=json.loads(raw.split(b'\n',1)[0])
                    if peer_uid(channel)!=os.geteuid() or not hmac.compare_digest(request['instance_nonce'],args.instance_nonce):
                        raise RuntimeFailure('access_denied')
                    obj=validate_input(request['operation'],request['input'])
                    typ=REGISTRY[request['operation']].output_type
                    payload=json.loads((ROOT/'contracts/auxiliary/examples'/typ.__name__/'valid.json').read_text())
                    if request['operation']=='workspace.create': payload['workspace_id']=obj.workspace_id
                    if request['operation']=='session.create':
                        payload['session_file_ref']='session_synthetic_fixture'
                        secret=Path(settings.data_dir)/'secrets';secret.mkdir(mode=0o700,exist_ok=True)
                        write_private(secret/'session_synthetic_fixture.json',{'session_id':'session_synthetic_fixture',
                            'cookie_token':'synthetic_fixture_cookie','csrf_token':'synthetic_fixture_csrf','expires_at':payload['expires_at']})
                    reply={'ok':True,'data':typ.model_validate(payload).model_dump(mode='json')}
                except RuntimeFailure as error: reply=error.envelope()
                except Exception: reply=RuntimeFailure('invalid_contract').envelope()
                channel.sendall(json.dumps(reply).encode()+b'\n')
    t=threading.Thread(target=ipc,daemon=True);t.start()
    child=None
    if args.behavior=='child':
        child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)',args.instance_nonce])
        Path('fixture-child.json').write_text(json.dumps({'pid':child.pid}))
    try: server.run()
    finally:
        server.should_exit=True;t.join(timeout=1);sock.close()
        # Warm fixture restart removes only its own synthetic socket, never state.
        Path('admin.sock').unlink(missing_ok=True)
        if child: child.terminate();child.wait(timeout=2)
    return 0

if __name__=='__main__': sys.exit(main())
