"""Hash-only sessions plus a protected secret-file boundary and one-time bootstrap."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol
import hashlib
import hmac
import json
import os
import secrets
from sqlalchemy import insert, select, update
from openbi.domain.contracts import (SessionView, SessionCreateInput, SafeSessionReceipt,
                                    ArtifactACL, Ok)
from openbi.domain.semantics import validate_domain
from openbi.storage import models as m
from openbi.storage.repositories import new_id, now, Workspaces
from openbi.storage.errors import StateError, service
from .identity import PermissionGate

def token_hash(value): return hashlib.sha256(value.encode('utf-8')).hexdigest()

@dataclass(frozen=True)
class SessionCredentials:
    session_id: str
    cookie_token: str
    csrf_token: str
    expires_at: str

@dataclass(frozen=True)
class IssuedSession:
    credentials: SessionCredentials
    view: SessionView
    file_ref: str

class SecretStore(Protocol):
    def put(self,ref: str,credentials: SessionCredentials) -> None: ...
    def get(self,ref: str) -> SessionCredentials: ...

class FileSecretStore:
    def __init__(self,database):
        self.db=database
        self.gate=PermissionGate()
        # Check state isolation BEFORE creating a directory or any credential.
        self.gate.require(database.data_dir)
        self.directory=database.data_dir/'secrets'
        database.guard.inside(self.directory)
        self.directory.mkdir(mode=0o700,exist_ok=True)
        self.gate.require(self.directory)
    def read_bootstrap(self):
        self.db.check();self.gate.require(self.directory)
        path=self.db.guard.inside(self.directory/'bootstrap.json')
        if not path.exists():return None
        st=path.stat()
        if st.st_mode & 0o077 or st.st_uid!=os.geteuid() or self.gate.acl_state(path)['status']!='empty':raise StateError('unsafe_data_dir')
        value=json.loads(path.read_text())
        if set(value)!={'bootstrap_token','issued_session_id'} or not isinstance(value['bootstrap_token'],str):raise StateError('invalid_contract')
        return value
    def mark_bootstrap(self,session_id):
        value=self.read_bootstrap()
        if value is None:raise StateError('invalid_contract')
        value['issued_session_id']=session_id
        path=self.db.guard.inside(self.directory/'bootstrap.json')
        staging=self.db.guard.inside(self.directory/(new_id('bootstrap')+'.staging'))
        fd=os.open(staging,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as output:
            json.dump(value,output);output.flush();os.fsync(output.fileno())
        self.db.check();self.gate.require(self.directory);os.replace(staging,path)
        fd=os.open(self.directory,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    def write_bootstrap(self,value):
        self.db.check();self.gate.require(self.directory)
        path=self.db.guard.inside(self.directory/'bootstrap.json')
        # Created once per installation lifecycle; never print this file's contents.
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as output:
            json.dump({'bootstrap_token':value,'issued_session_id':None},output);output.flush();os.fsync(output.fileno())
    def put(self,ref,credentials):
        self.db.check(); self.gate.require(self.directory)
        if not ref.startswith('session_') or not ref.replace('_','').isalnum(): raise StateError('invalid_contract')
        path=self.db.guard.inside(self.directory/(ref+'.json'))
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as output:
            json.dump(credentials.__dict__,output);output.flush();os.fsync(output.fileno())
    def get(self,ref):
        self.db.check();self.gate.require(self.directory)
        if not ref.startswith('session_') or not ref.replace('_','').isalnum(): raise StateError('invalid_contract')
        path=self.db.guard.inside(self.directory/(ref+'.json'))
        stat=path.stat()
        if stat.st_mode & 0o077 or stat.st_uid!=os.geteuid() or self.gate.acl_state(path)['status']!='empty': raise StateError('unsafe_data_dir')
        return SessionCredentials(**json.loads(path.read_text()))

class SessionService:
    def __init__(self,database,installation_actor_id,secret_store: SecretStore):
        self.db,self.owner,self.secrets=database,installation_actor_id,secret_store
        self._bootstrap_hash=None
        self._bootstrap_session_id=None
    def provision_bootstrap(self) -> str:
        # Production provision requires FileSecretStore construction to have passed.
        value=secrets.token_urlsafe(32)
        with self.db.lock:
            if self._bootstrap_hash is not None:raise StateError('version_conflict')
            if isinstance(self.secrets,FileSecretStore):
                stored=self.secrets.read_bootstrap()
                if stored is None:self.secrets.write_bootstrap(value)
                else:
                    value=stored['bootstrap_token'];self._bootstrap_session_id=stored['issued_session_id']
                if self._bootstrap_session_id is not None:
                    with self.db.transaction(write=False) as c:
                        if c.execute(select(m.sessions.c.session_id).where(m.sessions.c.session_id==self._bootstrap_session_id)).first():raise StateError('access_denied')
            self._bootstrap_hash=token_hash(value)
        return value
    def _issue(self,c,workspace,actor,mode,*,persist=True):
        expiry=(datetime.now(timezone.utc)+timedelta(hours=12)).isoformat(timespec='seconds').replace('+00:00','Z')
        credentials=SessionCredentials(new_id('session'),secrets.token_urlsafe(32),secrets.token_urlsafe(32),expiry)
        c.execute(insert(m.sessions).values(session_id=credentials.session_id,actor_id=actor,workspace_id=workspace,
             identity_mode=mode,auth_version=1,token_hash=token_hash(credentials.cookie_token),
             csrf_hash=token_hash(credentials.csrf_token),expires_at=expiry,revoked=0))
        if persist:
            self.secrets.put(credentials.session_id,credentials)
        view=SessionView(actor_id=actor,workspace_id=workspace,identity_mode=mode,auth_version=1,
                         csrf_token=credentials.csrf_token,expires_at=expiry)
        return IssuedSession(credentials,view,credentials.session_id)
    def exchange_bootstrap(self,token):
        with self.db.lock:
            with self.db.transaction() as c:
                if self._bootstrap_hash is None or not hmac.compare_digest(token_hash(token),self._bootstrap_hash):
                    raise StateError('access_denied')
                if self._bootstrap_session_id is not None and c.execute(select(m.sessions.c.session_id).where(m.sessions.c.session_id==self._bootstrap_session_id)).first():raise StateError('access_denied')
                issued=self._issue(c,None,self.owner,'local_owner')
                self._bootstrap_session_id=issued.file_ref
                if isinstance(self.secrets,FileSecretStore):self.secrets.mark_bootstrap(issued.file_ref)
            self._bootstrap_hash=None
            return issued
    def authenticate(self,cookie,*,csrf=None):
        with self.db.transaction(write=False) as c:
            r=c.execute(select(m.sessions).where(m.sessions.c.token_hash==token_hash(cookie))).mappings().first()
            if (not r or r['revoked'] or datetime.fromisoformat(r['expires_at'].replace('Z','+00:00'))<=datetime.now(timezone.utc)
                or (csrf is not None and not hmac.compare_digest(r['csrf_hash'],token_hash(csrf)))):
                raise StateError('access_denied')
            return r['session_id']
    def switch_synthetic(self,owner_session_id,request):
        with self.db.transaction() as c:
            owner=c.execute(select(m.sessions).where(m.sessions.c.session_id==owner_session_id)).mappings().first()
            if (not owner or owner['revoked'] or owner['identity_mode']!='local_owner' or owner['actor_id']!=self.owner or
                datetime.fromisoformat(owner['expires_at'].replace('Z','+00:00'))<=datetime.now(timezone.utc)):
                raise StateError('access_denied')
            try:workspace=Workspaces(c).get(request.workspace_id)
            except StateError as error:
                if error.code=='access_denied':raise StateError('access_denied',object_lookup=True) from error
                raise
            if workspace.kind!='synthetic_demo': raise StateError('access_denied')
            from .authorize import Authorizer
            p=Authorizer(self.db).policy(c,request.workspace_id)
            if not p.synthetic_only or not any(g.actor_id==request.actor_id for g in p.grants): raise StateError('access_denied')
            return self._issue(c,request.workspace_id,request.actor_id,'synthetic')
    def exchange_demo(self, expected_policy, allowed_actors, actor_id, previous_cookie):
        """Atomically replace a showcase session without delivering an owner credential."""
        from .authorize import Authorizer
        if actor_id not in allowed_actors:
            raise StateError('access_denied')
        workspace_id = expected_policy.workspace_id
        with self.db.transaction() as c:
            workspace = Workspaces(c).get(workspace_id)
            policy = Authorizer(self.db).policy(c, workspace_id)
            grants = [grant for grant in policy.grants if grant.actor_id == actor_id]
            if (workspace.kind != 'synthetic_demo' or workspace.active_catalog_id is None
                    or policy != expected_policy or not policy.synthetic_only or not grants
                    or any('admin' in grant.actions for grant in grants)):
                raise StateError('access_denied')
            if previous_cookie:
                c.execute(update(m.sessions).where(
                    m.sessions.c.token_hash == token_hash(previous_cookie),
                    m.sessions.c.identity_mode == 'synthetic',
                    m.sessions.c.workspace_id == workspace_id,
                    m.sessions.c.actor_id.in_(allowed_actors),
                    m.sessions.c.revoked == 0,
                ).values(revoked=1, auth_version=m.sessions.c.auth_version + 1))
            # The frozen access-context protocol uses synthetic. Only hashes
            # need to persist for these browser-only credentials.
            return self._issue(c, workspace_id, actor_id, 'synthetic', persist=False)
    @service
    def create_session(self,request: SessionCreateInput,operator_actor_id):
        validate_domain('SessionCreateInput',request.model_dump(mode='json'))
        if operator_actor_id!=self.owner: raise StateError('access_denied')
        with self.db.transaction() as c:
            if request.workspace_id is not None:
                workspace=Workspaces(c).get(request.workspace_id)
                if workspace.owner_actor_id!=operator_actor_id: raise StateError('access_denied')
                if request.identity_mode=='synthetic' and workspace.kind!='synthetic_demo': raise StateError('access_denied')
            actor=request.actor_id if request.identity_mode=='synthetic' else operator_actor_id
            if request.identity_mode=='synthetic':
                from .authorize import Authorizer
                p=Authorizer(self.db).policy(c,request.workspace_id)
                if not p.synthetic_only or not any(g.actor_id==actor for g in p.grants): raise StateError('access_denied')
            issued=self._issue(c,request.workspace_id,actor,request.identity_mode)
            return Ok(kind='ok',value=SafeSessionReceipt(session_file_ref=issued.file_ref,actor_id=actor,
                         workspace_id=request.workspace_id,expires_at=issued.view.expires_at))
    def revoke(self,session_id):
        with self.db.transaction() as c:
            c.execute(update(m.sessions).where(m.sessions.c.session_id==session_id).values(
                revoked=1,auth_version=m.sessions.c.auth_version+1))
