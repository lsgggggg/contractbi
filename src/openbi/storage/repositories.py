"""Typed repositories. No ORM object or unrestricted JSON payload leaves storage."""
from dataclasses import dataclass
from datetime import datetime, timezone
import re
import secrets
from pydantic import BaseModel, TypeAdapter
from sqlalchemy import select, insert, update, func
from openbi.domain.contracts import (ArtifactACL, ArtifactRecord, JobSnapshot, TaskEvent,
    QueryRecipe, CatalogRelease, SourceSnapshot, PolicyRelease, DocumentVersion, OutputRefs,
    ContentArtifactRecord, ContentArtifact)
from openbi.domain.contracts.registry import TYPES, ROOT_NAMES
from openbi.domain.hashing import canonical_json, parse_json, content_hash, bytes_hash
from openbi.domain.semantics import validate_domain
from openbi.domain.state_machine import validate_transition
from . import models as m
from .errors import StateError, info

ROOT_TYPES = {re.sub(r'([a-z0-9])([A-Z])',r'\1_\2',name).lower(): name for name in ROOT_NAMES}

def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00','Z')
def new_id(prefix):
    return prefix + '_' + secrets.token_hex(12)
def json_bytes(value: BaseModel):
    return canonical_json(value.model_dump(mode='json',by_alias=True))
def encode(value):
    return canonical_json(value).decode('utf-8')
def envelope(kind, identifier, workspace):
    return dict(schema_version='openbi/' + kind + '/v1',object_id=identifier,workspace_id=workspace,
                provenance={'origin':'derived','producer':'openbi','parents':[]})

def auxiliary(payload: BaseModel, kind: str, identifier: str, workspace: str):
    record = dict(record_id=identifier, workspace_id=workspace, record_type=kind,
                  content_hash='sha256:' + '0'*64, payload=payload.model_dump(mode='json'))
    record['content_hash'] = content_hash(kind, record)
    return TypeAdapter(ArtifactRecord).validate_python(record)

class Artifacts:
    def __init__(self, database, connection):
        self.db,self.c = database,connection
    def row(self, workspace, kind, identifier):
        return self.c.execute(select(m.artifacts).where(
            m.artifacts.c.workspace_id==workspace,m.artifacts.c.kind==kind,
            m.artifacts.c.artifact_id==identifier,m.artifacts.c.available==1)).mappings().first()
    def put(self, value: BaseModel, acl: ArtifactACL):
        data = value.model_dump(mode='json',by_alias=True)
        if 'schema_version' in data:
            kind, identifier, workspace = data['schema_version'].split('/')[1],data['object_id'],data['workspace_id']
            TYPES[ROOT_TYPES[kind]].validate_python(data)
            validate_domain(ROOT_TYPES[kind],data)
            schema_version = data['schema_version']
            h = data.get('content_hash') or bytes_hash(canonical_json(data))
        else:
            value = TypeAdapter(ArtifactRecord).validate_python(data)
            kind,identifier,workspace = value.record_type,value.record_id,value.workspace_id
            h = content_hash(kind,data)
            if h != value.content_hash:
                raise StateError('invalid_contract')
            schema_version = 'openbi/' + kind + '/v1'
            validate_domain(type(value.payload).__name__, value.payload.model_dump(mode='json'))
        if acl.workspace_id != workspace:
            raise StateError('access_denied')
        file_ref,file_hash = self.db.store.prepare(canonical_json(data))
        old = self.row(workspace,kind,identifier)
        acl_json = json_bytes(acl).decode()
        if old:
            if old['file_hash'] != file_hash or old['acl'] != acl_json:
                raise StateError('version_conflict')
            return value
        self.c.execute(insert(m.artifacts).values(workspace_id=workspace,kind=kind,artifact_id=identifier,
            schema_version=schema_version,content_hash=h,file_hash=file_hash,storage_ref=file_ref,
            acl=acl_json,available=1))
        table = {'policy_release':m.policy_releases,'catalog_release':m.catalog_releases,
                 'source_snapshot':m.source_snapshots}.get(kind)
        if table is not None:
            values = dict(workspace_id=workspace,object_id=identifier,kind=kind)
            if kind in ('policy_release','catalog_release'):
                values['version'] = data['version' if kind=='policy_release' else 'release_no']
            self.c.execute(insert(table).values(**values))
        return value
    def get(self, workspace: str, kind: str, identifier: str, expected_type=None):
        row = self.row(workspace,kind,identifier)
        if row is None:
            raise StateError('access_denied')
        raw = self.db.store.read(row['storage_ref'],row['file_hash'])
        data = parse_json(raw)
        value = TYPES[ROOT_TYPES[kind]].validate_python(data) if kind in ROOT_TYPES else TypeAdapter(ArtifactRecord).validate_python(data)
        if expected_type is not None:
            payload = value if kind in ROOT_TYPES else value.payload
            if not isinstance(payload,expected_type):
                raise StateError('invalid_contract')
            return payload
        return value
    def put_content(self, record: ContentArtifactRecord, data: bytes, acl: ArtifactACL):
        if bytes_hash(data) != record.payload.content_hash:
            raise StateError('invalid_contract')
        # The raw file is reachable only through committed typed metadata.
        self.db.store.prepare(data)
        return self.put(record,acl)
    def content(self,workspace: str,identifier: str) -> bytes:
        metadata=self.get(workspace,'content_artifact',identifier,ContentArtifact)
        return self.db.store.read(metadata.content_hash[7:]+'.json',metadata.content_hash)
    def acl(self, workspace,kind,identifier):
        row = self.row(workspace,kind,identifier)
        if row is None:
            raise StateError('access_denied')
        return ArtifactACL.model_validate_json(row['acl'])
    def graph(self,workspace):
        return [self.get(workspace,row.kind,row.artifact_id).model_dump(mode='json',by_alias=True)
                for row in self.c.execute(select(m.artifacts.c.kind,m.artifacts.c.artifact_id).where(
                    m.artifacts.c.workspace_id==workspace,m.artifacts.c.available==1))]
    def references(self):
        references=set(self.c.execute(select(m.artifacts.c.storage_ref)).scalars())
        for workspace,identifier in self.c.execute(select(m.artifacts.c.workspace_id,m.artifacts.c.artifact_id)
                .where(m.artifacts.c.kind=='content_artifact',m.artifacts.c.available==1)):
            metadata=self.get(workspace,'content_artifact',identifier,ContentArtifact)
            references.add(metadata.content_hash[7:]+'.json')
        return references

@dataclass(frozen=True)
class WorkspaceState:
    workspace_id: str
    label: str
    kind: str
    owner_actor_id: str
    policy_version: int
    active_catalog_id: str | None

class Workspaces:
    def __init__(self,c): self.c=c
    def get(self, workspace):
        row = self.c.execute(select(m.workspaces).where(m.workspaces.c.workspace_id==workspace)).mappings().first()
        if row is None: raise StateError('access_denied')
        return WorkspaceState(**row)

class Recipes:
    def __init__(self,db,c): self.a,self.c=Artifacts(db,c),c
    def put(self,workspace,recipe: QueryRecipe,acl):
        self.a.put(auxiliary(recipe,'query_recipe',recipe.recipe_id,workspace),acl)
        existing=self.c.execute(select(m.query_recipes).where(m.query_recipes.c.workspace_id==workspace,
                                                   m.query_recipes.c.recipe_id==recipe.recipe_id)).first()
        if not existing:
            self.c.execute(insert(m.query_recipes).values(workspace_id=workspace,recipe_id=recipe.recipe_id,
                         kind='query_recipe',document_query_id=recipe.document_query_id))
    def get(self,workspace,recipe_id) -> QueryRecipe:
        return self.a.get(workspace,'query_recipe',recipe_id,QueryRecipe)

class Jobs:
    def __init__(self,db,c): self.db,self.c=db,c
    def row(self,workspace,job):
        r=self.c.execute(select(m.jobs).where(m.jobs.c.workspace_id==workspace,m.jobs.c.job_id==job)).mappings().first()
        if r is None: raise StateError('access_denied')
        return r
    def get(self,workspace,job) -> JobSnapshot:
        return JobSnapshot.model_validate_json(self.row(workspace,job)['snapshot'])
    def create(self,snapshot: JobSnapshot,actor,acl,*,operation='request',target_id='',version_id=None):
        validate_domain('JobSnapshot',snapshot.model_dump(mode='json'))
        if snapshot.state!='created' or snapshot.last_seq!=0 or snapshot.workspace_id!=acl.workspace_id:
            raise StateError('invalid_contract')
        n=self.c.execute(select(func.coalesce(func.max(m.jobs.c.accepted_no),0)).where(
            m.jobs.c.workspace_id==snapshot.workspace_id)).scalar_one()+1
        self.c.execute(insert(m.jobs).values(workspace_id=snapshot.workspace_id,job_id=snapshot.object_id,
             actor_id=actor,operation=operation,target_id=target_id,version_id=version_id,accepted_no=n,
             snapshot=json_bytes(snapshot).decode(),acl=json_bytes(acl).decode()))
        return snapshot
    def advance(self,snapshot: JobSnapshot,event: TaskEvent):
        old=self.get(snapshot.workspace_id,snapshot.object_id)
        if old.state!=snapshot.state or old.state not in {'created','running','waiting_clarification'}:
            validate_transition(old.state,snapshot.state)
        validate_domain('JobSnapshot',snapshot.model_dump(mode='json'))
        validate_domain('TaskEvent',event.model_dump(mode='json'),{'JobSnapshot':snapshot.model_dump(mode='json')})
        if old.request_id!=snapshot.request_id or old.output_mode!=snapshot.output_mode:raise StateError('invalid_bindings')
        if (event.workspace_id!=snapshot.workspace_id or event.job_id!=snapshot.object_id or
            event.seq!=old.last_seq+1 or snapshot.last_seq!=event.seq or event.request_id!=snapshot.request_id):
            raise StateError('version_conflict')
        self.c.execute(insert(m.job_events).values(workspace_id=snapshot.workspace_id,job_id=snapshot.object_id,
                         seq=event.seq,snapshot=json_bytes(event).decode()))
        self.c.execute(update(m.jobs).where(m.jobs.c.workspace_id==snapshot.workspace_id,
                        m.jobs.c.job_id==snapshot.object_id).values(snapshot=json_bytes(snapshot).decode()))
    def events(self,workspace,job,after=0) -> list[TaskEvent]:
        self.row(workspace,job)
        return [TaskEvent.model_validate_json(r) for r in self.c.execute(select(m.job_events.c.snapshot).where(
            m.job_events.c.workspace_id==workspace,m.job_events.c.job_id==job,m.job_events.c.seq>after
            ).order_by(m.job_events.c.seq)).scalars()]
    def claim(self,workspace,actor,operation,target,key,body_hash,snapshot,acl,version_id=None):
        # Exact operation/target scope, not a request-only shortcut.
        clause=(m.idempotency_keys.c.workspace_id==workspace,m.idempotency_keys.c.actor_id==actor,
                m.idempotency_keys.c.operation==operation,m.idempotency_keys.c.target_id==target,
                m.idempotency_keys.c.key==key)
        old=self.c.execute(select(m.idempotency_keys).where(*clause)).mappings().first()
        if old:
            if old['body_hash']!=body_hash: raise StateError('idempotency_conflict')
            return self.get(workspace,old['job_id']),True
        if snapshot.workspace_id!=workspace: raise StateError('invalid_contract')
        self.create(snapshot,actor,acl,operation=operation,target_id=target,version_id=version_id)
        self.c.execute(insert(m.idempotency_keys).values(workspace_id=workspace,actor_id=actor,operation=operation,
                        target_id=target,key=key,body_hash=body_hash,job_id=snapshot.object_id))
        return snapshot,False
    def recover_interrupted(self):
        count=0
        for row in self.c.execute(select(m.jobs)).mappings():
            old=JobSnapshot.model_validate_json(row['snapshot'])
            if old.state not in {'created','running'}: continue
            terminal=JobSnapshot.model_validate({**old.model_dump(mode='json'), 'state':'interrupted',
              'outcome':'interrupted','outputs':OutputRefs(plan_id=None,result_ids=[],fact_set_id=None,
                   document_id=None,version_id=None,run_binding_id=None).model_dump(mode='json'),
              'error':info('interrupted').model_dump(mode='json'),'last_seq':old.last_seq+1})
            event=TaskEvent(**envelope('task_event',new_id('event'),old.workspace_id),job_id=old.object_id,
              request_id=old.request_id,seq=terminal.last_seq,stage='terminal',kind='error',state='interrupted',
              artifact_ref=None,error=info('interrupted'),occurred_at=now())
            self.advance(terminal,event); count+=1
        return count
