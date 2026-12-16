"""Test-only sibling isolation roots; hostile entries never enter the shared root."""
from contextlib import contextmanager
from dataclasses import dataclass
import copy
import json
import os
from pathlib import Path
import secrets
import shutil
from unittest.mock import patch
from openbi.runtime import isolated
from openbi.policy.identity import PermissionGate

@dataclass(frozen=True)
class PrivateRoot:
    root: Path
    shared_root: Path
    shared_environ: dict
    environ: dict
    native_evidence: dict

@contextmanager
def private_root(run):
    shared_env=dict(os.environ)
    shared=isolated.selfcheck(shared_env);base=Path(shared['root'])
    if shared['used_bytes']+2_000_000>isolated.MAX_BYTES:
        raise isolated.IsolationError('resource_limit')
    # Sibling under the same private per-user parent, never a child of base.
    root=base.with_name('openbi-runtime-test-'+secrets.token_hex(16))
    root.mkdir(mode=0o700)
    anchor=isolated.identity(root)
    try:
        assert root.stat().st_dev==base.stat().st_dev and not root.is_relative_to(base)
        native=PermissionGate().require(root)
        policy=copy.deepcopy(isolated.read_policy(shared_env))
        policy['isolated_runtime_root']['root']=str(root)
        assert policy['isolated_runtime_root']['maximum_bytes']==isolated.MAX_BYTES
        path=Path(run)/('private-policy-'+secrets.token_hex(8)+'.json')
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(policy)+'\n')
        env=dict(shared_env,OPENBI_CONSTRUCTION_POLICY_FILE=str(path))
        env[isolated.ROOT_ENV]=str(root)
        assert isolated.selfcheck(env)['permission_evidence']['effective_isolation']
        with patch.dict(os.environ,env,clear=True):
            yield PrivateRoot(root,base,shared_env,env,native)
    finally:
        if isolated.identity(root)!=anchor:
            raise isolated.IsolationError('unsafe_data_dir')
        shutil.rmtree(root)
        assert not root.exists()
        assert isolated.selfcheck(shared_env)['permission_evidence']['effective_isolation']
