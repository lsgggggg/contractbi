"""Resolve contract's frozen object edges in a transaction and a version-local snapshot."""
from sqlalchemy import select
from openbi.domain.references import EDGES, _walk
from openbi.domain.hashing import content_hash
from openbi.domain.contracts import DocumentVersion
from .repositories import Artifacts, Jobs
from . import models as m
from .errors import StateError

class ReferenceResolver:
    def __init__(self,database,connection):
        self.db,self.c=database,connection
        self.artifacts=Artifacts(database,connection)
    def resolve(self,workspace,kind,identifier,*,version=None):
        if kind=='job_snapshot':return Jobs(self.db,self.c).get(workspace,identifier)
        if kind=='dashboard_document':
            if version is not None and version.workspace_id==workspace and version.dashboard_id==identifier:
                return version.document_snapshot
            row=self.c.execute(select(m.dashboards.c.head_version_id).where(m.dashboards.c.workspace_id==workspace,
                        m.dashboards.c.dashboard_id==identifier)).first()
            if row is None:raise StateError('invalid_bindings')
            return self.artifacts.get(workspace,'document_version',row[0],DocumentVersion).document_snapshot
        if kind=='*':
            rows=list(self.c.execute(select(m.artifacts.c.kind).where(m.artifacts.c.workspace_id==workspace,
                             m.artifacts.c.artifact_id==identifier,m.artifacts.c.available==1)).scalars())
            if len(rows)!=1:raise StateError('invalid_bindings')
            kind=rows[0]
        try:return self.artifacts.get(workspace,kind,identifier)
        except StateError as error:
            if error.code=='access_denied':raise StateError('invalid_bindings') from error
            raise
    def check(self,value,*,workspace=None,version=None):
        data=value.model_dump(mode='json',by_alias=True)
        workspace=workspace or data.get('workspace_id')
        if workspace is None:raise StateError('invalid_bindings')
        seen=set()
        def walk(full,kind,identifier):
            key=(kind,identifier)
            if key in seen:return
            seen.add(key)
            payload=full.get('payload',full) if 'record_type' in full else full
            for edge in EDGES:
                if edge.source_type not in {kind,'*'} or edge.reference_class not in {'object','embedded'}:continue
                for target,container in _walk(payload,edge.source_field):
                    if target is None:
                        if not edge.nullable:raise StateError('invalid_bindings')
                        continue
                    if edge.reference_class=='embedded':
                        if not isinstance(target,dict):raise StateError('invalid_bindings')
                        walk(target,edge.target_type,'embedded:'+identifier+':'+edge.source_field)
                        continue
                    if not isinstance(target,str):raise StateError('invalid_bindings')
                    obj=self.resolve(workspace,edge.target_type,target,version=version)
                    raw=obj.model_dump(mode='json',by_alias=True)
                    if raw.get('workspace_id')!=workspace:raise StateError('invalid_bindings')
                    if edge.hash_field:
                        expected=_walk(raw,edge.target_hash_field or 'content_hash')
                        if len(expected)!=1 or expected[0][0]!=container.get(edge.hash_field):raise StateError('invalid_bindings')
                    target_kind=raw.get('record_type') or raw['schema_version'].split('/')[1]
                    walk(raw,target_kind,target)
        kind=data.get('record_type') or (data['schema_version'].split('/')[1] if 'schema_version' in data else None)
        if kind is None:raise StateError('invalid_bindings')
        walk(data,kind,data.get('object_id',data.get('record_id','input')))
        return True
