"""Private child entry. application supplies the real app and its storage initialization."""
import argparse
import importlib
import threading
import time
import uvicorn
from openbi.config.settings import load_settings
from .preflight import check_paths, listen_host
from .errors import RuntimeFailure

def main():
    p=argparse.ArgumentParser();p.add_argument('--config',required=True)
    p.add_argument('--instance-nonce',required=True);p.add_argument('--instance-id',required=True)
    p.add_argument('--bootstrap-file-ref',required=True)
    p.add_argument('--demo', action='store_true');args=p.parse_args()
    settings=load_settings(config=args.config,require_config=True,environ={} if args.demo else None)
    guard,_=check_paths(settings)
    # Only this fixed composition root is importable; no arbitrary module CLI.
    app=importlib.import_module('openbi.api.app').create_app(
        settings=settings,root_guard=guard,instance_nonce=args.instance_nonce,
        instance_id=args.instance_id,bootstrap_file_ref=None if args.demo else args.bootstrap_file_ref,
        demo_mode=args.demo)
    from .web_assets import mount_static
    mount_static(app)
    server=uvicorn.Server(uvicorn.Config(app,host=listen_host(settings),port=settings.port,
                                        workers=1,access_log=False,log_level='warning'))
    def monitor():
        while not server.should_exit:
            try: guard.verify(minimum_free_bytes=settings.query.max_bytes)
            except RuntimeFailure:
                app.state.health.accepting=False;app.state.health.storage_available=False
                server.should_exit=True;return
            time.sleep(5)
    thread=threading.Thread(target=monitor,daemon=True);thread.start()
    server.run();server.should_exit=True;thread.join(timeout=6)

if __name__=='__main__': main()
