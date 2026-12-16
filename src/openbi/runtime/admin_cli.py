"""Typed fixed contract management commands -> storage protected socket, never SQLite."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys
from pydantic import TypeAdapter, ValidationError
from openbi.domain import contracts as dto
from openbi.domain.hashing import parse_json, canonical_json
from openbi.config.settings import read_json
from .errors import RuntimeFailure
from .ipc_peer import peer_uid
from .ipc_deadline import bounded_timeout, DEFAULT_TIMEOUT_SECONDS, PARENT_GRACE_SECONDS
from .lifecycle import instance, write_private
from .preflight import permission_evidence

@dataclass(frozen=True)
class Operation:
    input_type: type
    output_type: type

REGISTRY={
 'workspace.create':Operation(dto.WorkspaceCreateInput,dto.WorkspaceReceipt),
 'resource.register':Operation(dto.ResourceRegisterInput,dto.PublicResource),
 'session.create':Operation(dto.SessionCreateInput,dto.SafeSessionReceipt),
 'data.import':Operation(dto.ImportInput,dto.ImportReceipt),
 'catalog.inspect':Operation(dto.CatalogInspectInput,dto.CatalogInspectReceipt),
 'catalog.confirm':Operation(dto.CatalogApproval,dto.CatalogConfirmationReceipt),
 'catalog.publish':Operation(dto.CatalogPublishInput,dto.PublishReceipt),
 'policy.publish':Operation(dto.PolicyPublishInput,dto.PolicyReceipt)}

def validate_input(operation,payload):
    if operation not in REGISTRY: raise RuntimeFailure('invalid_contract',3)
    try:
        obj=REGISTRY[operation].input_type.model_validate(payload)
        if operation=='session.create':
            has_actor='actor_id' in obj.model_fields_set
            if (obj.identity_mode=='synthetic')!=has_actor: raise ValueError()
        return obj
    except ValueError: raise RuntimeFailure('invalid_contract',3) from None

def validate_reply(operation,reply):
    try:
        if not isinstance(reply,dict) or type(reply.get('ok')) is not bool: raise ValueError()
        if reply['ok']:
            if set(reply)!={'ok','data'}: raise ValueError()
            value=REGISTRY[operation].output_type.model_validate(reply['data'])
            return {'ok':True,'data':value.model_dump(mode='json')}
        if set(reply)!={'ok','error'}: raise ValueError()
        error=dto.ErrorInfo.model_validate(reply['error'])
        return {'ok':False,'error':error.model_dump(mode='json')}
    except (ValueError,KeyError): raise RuntimeFailure('invalid_contract') from None

def call(operation,payload,*,data_dir,workspace=None,session_id=None,timeout=DEFAULT_TIMEOUT_SECONDS,
         permission_gate=permission_evidence):
    timeout=bounded_timeout(timeout)
    request=validate_input(operation,payload)
    if workspace is not None:
        try: TypeAdapter(dto.ID).validate_python(workspace)
        except ValueError: raise RuntimeFailure('invalid_contract',3) from None
    if operation not in ('workspace.create','session.create') and (not workspace or not session_id):
        raise RuntimeFailure('access_denied')
    if session_id is not None:
        try: TypeAdapter(dto.ID).validate_python(session_id)
        except ValueError: raise RuntimeFailure('invalid_contract',3) from None
    doc,_=instance(data_dir)
    if not permission_gate(Path(data_dir)).get('effective_isolation'): raise RuntimeFailure('unsafe_data_dir',2)
    sockpath=Path(data_dir)/'admin.sock'
    if sockpath.is_symlink() or sockpath.parent.resolve()!=sockpath.parent or not sockpath.exists():
        raise RuntimeFailure('not_ready')
    if sockpath.stat().st_uid!=os.geteuid() or sockpath.stat().st_mode & 0o077:
        raise RuntimeFailure('unsafe_data_dir',2)
    message={'operation':operation,'input':request.model_dump(mode='json'),
             'instance_nonce':doc['nonce'],'session_id':session_id,'workspace_id':workspace}
    import subprocess
    # A short relative socket path in a dedicated child avoids process-global chdir
    # and AF_UNIX path-length limits. stdin carries only the fixed typed registry.
    try:
        result=subprocess.run([sys.executable,'-m','openbi.runtime.ipc_client','--timeout-seconds',str(timeout)],cwd=str(data_dir),
                              input=canonical_json(message).decode()+'\n',capture_output=True,
                              text=True,timeout=timeout+PARENT_GRACE_SECONDS)
    except (OSError,subprocess.TimeoutExpired):
        raise RuntimeFailure('not_ready') from None
    try: reply=parse_json(result.stdout)
    except ValueError: raise RuntimeFailure('not_ready') from None
    return validate_reply(operation,reply)

def credentials_output(source, target, *, permission_gate=permission_evidence):
    """Copy only a protected storage-produced file; never transport tokens in stdout."""
    source,target=Path(source),Path(target)
    if not permission_gate(target.parent).get('effective_isolation'): raise RuntimeFailure('unsafe_data_dir',2)
    if (not source.is_file() or source.is_symlink() or source.stat().st_mode & 0o077
            or source.stat().st_uid!=os.geteuid()): raise RuntimeFailure('unsafe_data_dir',2)
    write_private(target,read_json(source))
