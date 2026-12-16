"""Test-only foreground launcher; production CLI has no permission bypass."""
import argparse
import os
import sys
from pathlib import Path
ROOT=Path(os.environ.get('OPENBI_CANDIDATE_DIR',Path(__file__).resolve().parents[3]))
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'tests/support/runtime'))
from openbi.config.settings import load_settings
from openbi.runtime.lifecycle import start
from openbi.runtime.errors import RuntimeFailure
from server import worker_argv,synthetic_permission
p=argparse.ArgumentParser();p.add_argument('--config',required=True);args=p.parse_args()
s=load_settings(config=args.config,environ={})
try:
    start(s,detach=False,argv_factory=worker_argv,permission_gate=synthetic_permission,grace=2,timeout=120)
except RuntimeFailure as error:
    import json
    print(json.dumps(error.envelope()));sys.exit(error.exit_code)
