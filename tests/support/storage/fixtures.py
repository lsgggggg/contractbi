"""Synthetic state fixture; no real secret is persisted on an unverified volume."""
from dataclasses import dataclass
from pathlib import Path
from copy import deepcopy
import json
from pydantic import TypeAdapter
from sqlalchemy import update
from openbi.domain.contracts import *
from openbi.domain.hashing import content_hash
from openbi.storage import Database,Artifacts,Jobs,Recipes
from openbi.storage.repositories import ROOT_TYPES,auxiliary,envelope,now,new_id
from openbi.storage import models as m
from openbi.workspace import WorkspaceService,VersionService,BindingService
from openbi.policy import Authorizer,PolicyService
from openbi.policy.session import SessionService

CANDIDATE=Path(__file__).resolve().parents[3]

class SyntheticSecrets:
    """Test fixture only. Clear test credentials stay in memory, not product state files."""
    def __init__(self): self.records={}
    def put(self,ref,credentials): self.records[ref]=credentials
    def get(self,ref): return self.records[ref]

@dataclass
class PreparedRun:
    artifacts: list
    created: JobSnapshot
    running: JobSnapshot
    started: TaskEvent
    context: AccessContext
    args: tuple
    mode: str
    recipe_acl: ArtifactACL

    @property
    def operation(self):
        return 'refresh' if self.mode in {'same_snapshot','new_source'} else 'edit' if self.mode=='presentation_copy' else 'request'
    @property
    def refresh_version(self):
        return self.args[-1].version_id if self.operation=='refresh' else None
    def stage(self,transaction,*,recipe=True):
        for value in self.artifacts:transaction.stage_artifact(value,self.args[2])
        transaction.create_job(self.created,self.context.actor_id,self.args[2],operation=self.operation,
                               target_id='dash1',version_id=self.refresh_version)
        transaction.advance_job(self.running,self.started)
        if recipe:
            for value in self.args[1]:transaction.stage_recipe('w_demo',value,self.recipe_acl)

@dataclass
class State:
    db: Database
    auth: Authorizer
    sessions: SessionService
    secrets: SyntheticSecrets
    policies: PolicyService
    workspace: WorkspaceService
    versions: VersionService
    bindings: BindingService
    graph: dict
    owner_sid: str
    reader_sid: str
    context: AccessContext
    catalog: CatalogRelease
    proposal: RequestProposal
    acl: ArtifactACL

    def ctx(self,actor='owner1',action='query'):
        sid=self.owner_sid if actor=='owner1' else self.reader_sid
        result=self.auth.resolve_access(sid,'w_demo',action)
        assert result.kind=='ok',result
        return result.value
    def policy(self,grants=None,denies=None):
        ctx=self.ctx(action='admin')
        with self.db.transaction(write=False) as c: old=self.auth.policy(c,'w_demo')
        data=old.model_dump(mode='json');data['object_id']=new_id('policy');data['version']+=1
        if grants is not None:data['grants']=[g.model_dump(mode='json') if hasattr(g,'model_dump') else g for g in grants]
        if denies is not None:data['denies']=[g.model_dump(mode='json') if hasattr(g,'model_dump') else g for g in denies]
        data['content_hash']=content_hash('policy_release',data)
        return self.policies.publish_policy(PolicyPublishInput(base_policy_version=old.version,
                                                 policy=PolicyRelease.model_validate(data)),ctx)
    def prepare(self,suffix='',*,version='ver1',mode='create',revision=1,base_revision=0,actor='owner1',output_mode='both'):
        ctx=self.ctx(actor)
        scope=self.auth.authorize_query(ctx,self.proposal,self.catalog)
        assert scope.kind=='ok',scope
        fp=scope.value.fingerprint
        acl=self.acl.model_copy(update={'owner_actor_id':actor,'authorization_fingerprint':fp})
        ids={kind:base+suffix for kind,base in [('plan','plan1'),('query','query1'),('execution','exec1'),
                  ('result','result1'),('facts','facts1'),('evidence','evidence1'),('bundle','bundle1'),
                  ('request','req1'),('job','job1'),('binding','binding1')]}
        plan=deepcopy(self.graph['plan1']);plan.update(object_id=ids['plan'],request_id=ids['request'],
                              query_ids=[ids['query']],access_context_id=ctx.object_id)
        plan['pins']['policy_version']=ctx.policy_version
        query=deepcopy(self.graph['query1']);query.update(object_id=ids['query'],plan_id=ids['plan'],policy_context_id=ctx.object_id)
        bundle=deepcopy(self.graph['bundle1']);bundle.update(object_id=ids['bundle'],plan_id=ids['plan'],query_id=ids['query'],authorization_fingerprint=fp,pins=plan['pins'])
        evidence=deepcopy(self.graph['evidence1']);evidence.update(object_id=ids['evidence'],plan_id=ids['plan'],query_id=ids['query'],pins=plan['pins'])
        result=deepcopy(self.graph['result1']);result.update(object_id=ids['result'],execution_id=ids['execution'],query_id=ids['query'],pins=plan['pins'],authorization_fingerprint=fp)
        if actor=='reader_a':result['rows']=[['24.00']]
        facts=deepcopy(self.graph['facts1']);facts.update(object_id=ids['facts'],result_id=ids['result'])
        if actor=='reader_a':facts['facts'][0]['value']='24.00'
        execution=deepcopy(self.graph['exec1']['payload']);execution.update(execution_id=ids['execution'],job_id=ids['job'],query_id=ids['query'],plan_id=ids['plan'],pins=plan['pins'],result_id=ids['result'],authorization_fingerprint=fp)
        req=deepcopy(self.graph['req1']);req.update(object_id=ids['request'],output_mode=output_mode)
        running=deepcopy(self.graph['job1']);running.update(object_id=ids['job'],request_id=ids['request'],output_mode=output_mode,state='created',outcome=None,
            last_seq=0,outputs=OutputRefs(plan_id=None,result_ids=[],fact_set_id=None,document_id=None,version_id=None,run_binding_id=None).model_dump(mode='json'))
        terminal=deepcopy(self.graph['job1']);terminal.update(object_id=ids['job'],request_id=ids['request'],output_mode=output_mode,last_seq=2,
            outputs=OutputRefs(plan_id=ids['plan'],result_ids=[ids['result']],fact_set_id=ids['facts'],document_id='dash1',version_id=version,run_binding_id=ids['binding']).model_dump(mode='json'))
        artifacts=[TYPES[ROOT_TYPES[raw['schema_version'].split('/')[1]]].validate_python(raw)
                   for raw in [req,plan,query,bundle,evidence,result,facts]]
        artifacts.append(ExecutionRecord.model_validate(execution))
        created=JobSnapshot.model_validate(running)
        running.update(state='running',last_seq=1)
        running=JobSnapshot.model_validate(running)
        started=TaskEvent(**envelope('task_event',new_id('event'),'w_demo'),job_id=ids['job'],request_id=ids['request'],
            seq=1,stage='executing',kind='state_changed',state='running',artifact_ref=None,error=None,occurred_at=now())
        recipe=deepcopy(self.graph['recipe1']['payload']);recipe['initial_pins']['policy_version']=self.context.policy_version
        entry=deepcopy(self.graph['binding1']['payload']['entries'][0]);entry.update(plan_id=ids['plan'],query_id=ids['query'],execution_id=ids['execution'],result_id=ids['result'],fact_set_id=ids['facts'],evidence_id=ids['evidence'],pins=plan['pins'])
        binding=deepcopy(self.graph['binding1']['payload']);binding.update(binding_id=ids['binding'],version_id=version,actor_id=actor,
            auth_version=ctx.auth_version,authorization_fingerprint=fp,revision=revision,base_binding_revision=base_revision,
            run_id='run1'+suffix,job_id=ids['job'],mode=mode,entries=[entry])
        event=TaskEvent(**envelope('task_event',new_id('event'),'w_demo'),job_id=ids['job'],request_id=ids['request'],seq=2,
             stage='terminal',kind='state_changed',state='completed',artifact_ref=version,error=None,occurred_at=now())
        args=(DashboardDocument.model_validate(self.graph['dash1']),[QueryRecipe.model_validate(recipe)],acl,
              TerminalCommit(job_id=ids['job'],expected_job_state='running',terminal=JobSnapshot.model_validate(terminal),event=event),
              RunBinding.model_validate(binding))
        return PreparedRun(artifacts,created,running,started,ctx,args,mode,self.acl)
    def stage(self,*args,**kwargs):
        prepared=self.prepare(*args,**kwargs)
        with self.db.transaction() as c:
            a=Artifacts(self.db,c)
            for value in prepared.artifacts:
                a.put(auxiliary(value,'execution_record',value.execution_id,'w_demo') if isinstance(value,ExecutionRecord) else value,prepared.args[2])
            Jobs(self.db,c).create(prepared.created,prepared.context.actor_id,prepared.args[2],
                operation=prepared.operation,target_id='dash1',version_id=prepared.refresh_version)
            Jobs(self.db,c).advance(prepared.running,prepared.started)
            for recipe in prepared.args[1]:Recipes(self.db,c).put('w_demo',recipe,prepared.recipe_acl)
        return prepared.args
    def create(self):
        args=self.stage()
        result=self.versions.commit_version(None,*args)
        assert result.kind=='ok',result
        return args


def build_state(root):
    root=Path(root);root.mkdir(exist_ok=True)
    db=Database(root/'state',allowed_root=root)
    auth=Authorizer(db);workspace=WorkspaceService(db,'owner1');secret=SyntheticSecrets()
    sessions=SessionService(db,'owner1',secret)
    result=workspace.create_workspace(WorkspaceCreateInput(workspace_id='w_demo',label='synthetic test',kind='synthetic_demo'),'owner1')
    assert result.kind=='ok',result
    graph={o.get('object_id',o.get('record_id')):o for o in json.loads((CANDIDATE/'contracts/references/graphs/full_graph.json').read_text())}
    shell=ArtifactACL(workspace_id='w_demo',owner_actor_id='owner1',readers=['reader_a'],required_metric_ids=['m_used'],
                       required_column_ids=['f_day','f_site','f_used'],authorization_fingerprint=None)
    with db.transaction() as c:
        a=Artifacts(db,c)
        for key in ['res_energy','conn1','snap1','c_used','cat1','draft1','confirm1','ev1','definition1','connection1']:
            raw=graph[key]
            value=TYPES[ROOT_TYPES[raw['schema_version'].split('/')[1]]].validate_python(raw) if 'schema_version' in raw else TypeAdapter(ArtifactRecord).validate_python(raw)
            a.put(value,shell)
        c.execute(update(m.workspaces).where(m.workspaces.c.workspace_id=='w_demo').values(active_catalog_id='cat1'))
    receipt=sessions.create_session(SessionCreateInput(workspace_id=None,identity_mode='local_owner'),'owner1')
    assert receipt.kind=='ok',receipt
    owner_sid=receipt.value.session_file_ref
    policy=deepcopy(graph['pol1']);policy.update(object_id='pol2',version=2)
    policy['grants'].append({'actor_id':'reader_a','actions':['query','read'],'metric_ids':['m_used'],
      'column_ids':['f_day','f_site','f_used'],'row_filters':[{'dimension_id':'d_site','op':'eq','value':{'type':'string','value':'A'}}]})
    policy['content_hash']=content_hash('policy_release',policy)
    policies=PolicyService(db,auth)
    ctx=auth.resolve_access(owner_sid,'w_demo','admin')
    result=policies.publish_policy(PolicyPublishInput(base_policy_version=1,policy=PolicyRelease.model_validate(policy)),ctx.value)
    assert result.kind=='ok',result
    reader=sessions.create_session(SessionCreateInput(workspace_id='w_demo',identity_mode='synthetic',actor_id='reader_a'),'owner1')
    assert reader.kind=='ok',reader
    ctx=auth.resolve_access(owner_sid,'w_demo','query').value
    proposal=RequestProposal.model_validate(graph['prop1']);catalog=CatalogRelease.model_validate(graph['cat1'])
    fp=auth.authorize_query(ctx,proposal,catalog).value.fingerprint
    acl=shell.model_copy(update={'authorization_fingerprint':fp})
    with db.transaction() as c: Artifacts(db,c).put(proposal,acl)
    return State(db,auth,sessions,secret,policies,workspace,VersionService(db,auth),BindingService(db,auth),
                graph,owner_sid,reader.value.session_file_ref,ctx,catalog,proposal,acl)
