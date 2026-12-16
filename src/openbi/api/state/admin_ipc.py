"""Fixed, typed admin dispatcher and protected Unix socket transport for runtime CLI."""
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Generic, TypeVar
import json
import os
import socket
import subprocess
import sys
from pydantic import BaseModel, TypeAdapter
from openbi.domain.contracts import (WorkspaceCreateInput, SessionCreateInput, PolicyPublishInput,
    ResourceRegisterInput, ImportInput, CatalogInspectInput, CatalogApproval, CatalogPublishInput,
    ErrorResponse)
from openbi.domain.hashing import parse_json, canonical_json
from openbi.storage.errors import StateError, info
from openbi.policy.identity import PermissionGate

T=TypeVar('T',bound=BaseModel)
@dataclass(frozen=True)
class Operation(Generic[T]):
    adapter: TypeAdapter
    handler: Callable

REGISTRY={'workspace.create':WorkspaceCreateInput,'session.create':SessionCreateInput,
          'policy.publish':PolicyPublishInput,'resource.register':ResourceRegisterInput,
          'data.import':ImportInput,'catalog.inspect':CatalogInspectInput,
          'catalog.confirm':CatalogApproval,'catalog.publish':CatalogPublishInput}

# Only this isolated child changes its cwd. The socket's open file description
# is shared with the parent; neither the full path nor a temporary alias is bound.
_BIND_IN_DIRECTORY='''import os, socket, sys
os.fchdir(int(sys.argv[1]))
os.umask(0o077)
channel = socket.socket(fileno=int(sys.argv[2]))
channel.bind('admin.sock')
os.chmod('admin.sock', 0o600)
'''

def _bind_in_directory(channel, directory, guard):
    guard.inside(directory)
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        opened=os.fstat(fd)
        current=directory.stat(follow_symlinks=False)
        if (opened.st_dev,opened.st_ino)!=(current.st_dev,current.st_ino):
            raise StateError('unsafe_data_dir')
        try:
            subprocess.run([sys.executable,'-I','-c',_BIND_IN_DIRECTORY,str(fd),str(channel.fileno())],
                           pass_fds=(fd,channel.fileno()),stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=30)
        except (subprocess.SubprocessError,OSError):
            raise StateError('storage_unavailable') from None
        guard.inside(directory)
        current=directory.stat(follow_symlinks=False)
        if (opened.st_dev,opened.st_ino)!=(current.st_dev,current.st_ino):
            raise StateError('unsafe_data_dir')
        PermissionGate().require(directory)
    finally:
        os.close(fd)

class AdminDispatcher:
    def __init__(self,identity,workspaces,sessions,policy,authorizer,*,handlers=None):
        self.identity,self.auth=identity,authorizer
        self.operations={
            'workspace.create':Operation(TypeAdapter(WorkspaceCreateInput),workspaces.create_workspace),
            'session.create':Operation(TypeAdapter(SessionCreateInput),sessions.create_session),
            'policy.publish':Operation(TypeAdapter(PolicyPublishInput),policy.publish_policy)}
        for key,handler in (handlers or {}).items():
            if key not in REGISTRY or key in self.operations: raise StateError('invalid_contract')
            self.operations[key]=Operation(TypeAdapter(REGISTRY[key]),handler)
    def dispatch(self,operation,payload,peer,*,session_id=None,workspace_id=None):
        try:
            actor=self.identity.verify(peer)
            if operation not in REGISTRY: raise StateError('invalid_contract')
            if operation not in self.operations: raise StateError('not_ready')
            op=self.operations[operation]
            request=op.adapter.validate_python(payload)
            if operation in {'workspace.create','session.create'}: result=op.handler(request,actor)
            else:
                if not session_id or not workspace_id: raise StateError('access_denied')
                ctx=self.auth.resolve_access(session_id,workspace_id,'admin')
                if ctx.kind=='error': return {'ok':False,'error':ctx.error.model_dump(mode='json')}
                result=op.handler(request,ctx.value)
            if result.kind=='error': return {'ok':False,'error':result.error.model_dump(mode='json')}
            return {'ok':True,'data':result.value.model_dump(mode='json')}
        except StateError as error:
            return {'ok':False,'error':info(error.code).model_dump(mode='json')}
        except ValueError:
            return {'ok':False,'error':info('invalid_contract').model_dump(mode='json')}

class AdminSocket:
    """runtime lifecycle owns the loop/thread. Never exposes a TCP administration port."""
    def __init__(self,database,dispatcher):
        self.db,self.dispatcher=database,dispatcher
        PermissionGate().require(database.data_dir)
        self.path=database.guard.inside(database.data_dir/'admin.sock')
        if self.path.exists(): raise StateError('not_ready')
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:
            _bind_in_directory(self.socket,database.data_dir,database.guard)
            database.guard.inside(self.path)
            self.socket.listen(4)
        except BaseException:
            self.socket.close();raise
    def handle_once(self):
        connection,_=self.socket.accept()
        with connection:
            connection.settimeout(5)
            try:
                data=bytearray()
                while b'\n' not in data:
                    block=connection.recv(4096)
                    if not block: raise StateError('invalid_contract')
                    data.extend(block)
                    if len(data)>64*1024: raise StateError('resource_limit')
                message=parse_json(bytes(data).split(b'\n',1)[0])
                keys={'operation','input','instance_nonce','session_id','workspace_id'}
                if not isinstance(message,dict) or set(message)!=keys: raise StateError('invalid_contract')
                if (not isinstance(message['operation'],str) or not isinstance(message['instance_nonce'],str) or
                    not isinstance(message['input'],dict) or any(message[k] is not None and not isinstance(message[k],str) for k in ('session_id','workspace_id'))):raise StateError('invalid_contract')
                peer=self.dispatcher.identity.from_socket(connection,message['instance_nonce'])
                reply=self.dispatcher.dispatch(message['operation'],message['input'],peer,
                           session_id=message['session_id'],workspace_id=message['workspace_id'])
            except (ValueError,StateError,OSError) as error:
                code=error.code if isinstance(error,StateError) else 'invalid_contract'
                reply={'ok':False,'error':info(code).model_dump(mode='json')}
            try:connection.sendall(canonical_json(reply)+b'\n')
            except OSError:pass  # A disconnected peer must not stop the runtime accept loop.
    def close(self):
        self.socket.close()
        # Lifecycle may remove this known socket after independently verifying its instance identity.
