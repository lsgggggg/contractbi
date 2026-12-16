"""Public artifact reads share the authorization barrier with revocation and commits."""
from openbi.domain.contracts import (ResultEnvelope, FactSet, QueryEvidence, ExecutionRecord,
                                    QueryIR, CatalogRelease, Ok)
from openbi.workspace.run_bindings import proposal_for, public_evidence
from .repositories import Artifacts, Jobs
from .errors import StateError, service

class AuthorizedReads:
    def __init__(self,database,authorizer): self.db,self.auth=database,authorizer
    @service
    def read(self,kind,identifier,context):
        if kind not in {'result_envelope','fact_set','query_evidence'}: raise StateError('access_denied')
        with self.db.transaction(write=False) as c:
            a=Artifacts(self.db,c)
            value=a.get(context.workspace_id,kind,identifier)
            self.auth.assert_acl(c,context,a.acl(context.workspace_id,kind,identifier))
            if kind=='result_envelope': result=value
            elif kind=='fact_set': result=a.get(context.workspace_id,'result_envelope',value.result_id,ResultEnvelope)
            else:
                execution=next((v for v in a.graph(context.workspace_id) if v.get('record_type')=='execution_record'
                                and v['payload']['query_id']==value.query_id and v['payload']['state']=='completed'),None)
                if execution is None: raise StateError('access_denied')
                result=a.get(context.workspace_id,'result_envelope',execution['payload']['result_id'],ResultEnvelope)
            record=a.get(context.workspace_id,'execution_record',result.execution_id,ExecutionRecord)
            if Jobs(self.db,c).get(context.workspace_id,record.job_id).state!='completed': raise StateError('access_denied')
            query=a.get(context.workspace_id,'query_ir',result.query_id,QueryIR)
            cat=a.get(context.workspace_id,'catalog_release',result.pins.catalog_release_id,CatalogRelease)
            scope=self.auth.scope(c,context,proposal_for(query),cat)
            self.auth.scope(c,context,proposal_for(query),cat,action='read')
            if scope.fingerprint!=result.authorization_fingerprint: raise StateError('stale_authorization')
            return Ok(kind='ok',value=public_evidence(value) if kind=='query_evidence' else value)
