"""Hand-written complete fixture inputs; expected numbers are literal oracles."""
from pathlib import Path
import copy
import hashlib
import json
import sys
sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(Path(__file__).resolve().parents[3] / 'src')]

H = 'sha256:' + hashlib.sha256(b'contract synthetic fixture content').hexdigest()
F = H.removeprefix('sha256:')
T0 = '2026-09-30T16:00:00Z'
P = dict(source_snapshot_id='snap1', catalog_release_id='cat1', policy_version=1, compiler_version='0.1.0', contract_schema_version='1.0.0', renderer_version='0.1.0')
TW = dict(field_dimension_id='d_day', start='2026-09-30', end='2026-09-30', timezone='Asia/Shanghai')
C = dict(status='complete', expected_entities=None, observed_entities=None, missing_cells=0, reason_code=None)
E = dict(code='invalid_contract', retryable=False, message_key='invalid_contract', safe_context={})
BUDGET = dict(attempts_reserved=0, attempts_used=0, input_tokens=None, output_tokens=None, usage_status='not_called')
OUT = dict(plan_id='plan1',result_ids=['result1'],fact_set_id='facts1',document_id='dash1',version_id='ver1',run_binding_id='binding1')


def base(schema_kind, ident, **payload):
    return dict(schema_version='openbi/' + schema_kind + '/v1', object_id=ident, workspace_id='w_demo', provenance={'origin':'synthetic','producer':'manual','parents':[]}, **payload)


def fixtures():
    f={}
    f['ConnectionSpec']=base('connection_spec','conn1',kind='duckdb',location_ref='res_energy',scope=[{'table_id':'t_energy','column_ids':['f_day','f_meter','f_site','f_used']}],read_only=True,sample_limit=0,egress='none')
    columns=[{'column_id':'f_site','physical_name':'station_code','logical_type':'string','nullable':False},{'column_id':'f_day','physical_name':'record_day','logical_type':'date','nullable':False},{'column_id':'f_used','physical_name':'used_kwh','logical_type':'decimal','nullable':True},{'column_id':'f_meter','physical_name':'meter_kwh','logical_type':'decimal','nullable':False}]
    f['SourceSnapshot']=base('source_snapshot','snap1',connection_id='conn1',data_revision='data1',captured_at=T0,content_hash=H,tables=[{'table_id':'t_energy','physical_schema':'main','physical_name':'station_day','columns':columns,'primary_key':['f_site','f_day'],'row_count':12,'uniqueness':'verified_full'}])
    ev={'evidence_id':'ev1','kind':'manual_confirmation','content_hash':H,'scope':'energy tiny definition','observed_at':T0}
    f['ContractRecord']=base('contract_record','c_used',metric_id='m_used',revision=1,source_snapshot_id='snap1',family='flow',expression={'kind':'field','field':{'table_id':'t_energy','column_id':'f_used'}},unit='kWh',grain=['d_site','d_day'],dimension_ops=[{'dimension_id':'d_site','operators':['sum']},{'dimension_id':'d_day','operators':['sum']}],time={'dimension_id':'d_day','rule':'range_sum','timezone':'Asia/Shanghai'},null_policy='propagate',empty_policy='null',confirmation='confirmed',evidence=[ev],guarantee_status='none')
    dimensions=[{'dimension_id':'d_site','field':{'table_id':'t_energy','column_id':'f_site'},'label':'站点','entity_domain':['A','B','C']},{'dimension_id':'d_day','field':{'table_id':'t_energy','column_id':'f_day'},'label':'日期','entity_domain':None}]
    metric={'metric_id':'m_used','contract_id':'c_used','label':'用电量'}
    f['CatalogMetric']=metric
    f['CatalogRelease']=base('catalog_release','cat1',release_no=1,source_snapshot_id='snap1',contract_ids=['c_used'],metrics=[metric],dimensions=dimensions,relations=[],status='published',approved_by='owner1',published_at=T0,content_hash=H)
    f['AccessContext']=base('access_context','ctx1',actor_id='owner1',groups=[],attributes=[],auth_version=1,policy_version=1,permission_fingerprint=H,identity_mode='local_owner')
    f['PolicyRelease']=base('policy_release','pol1',version=1,default='deny',grants=[{'actor_id':'owner1','actions':['admin'],'metric_ids':[],'column_ids':[],'row_filters':[]},{'actor_id':'owner1','actions':['edit','query','read'],'metric_ids':['m_used'],'column_ids':['f_day','f_meter','f_site','f_used'],'row_filters':[]}],denies=[],synthetic_only=True,content_hash=H)
    f['RequestProposal']=base('request_proposal','prop1',intent='query',metric_ids=['m_used'],dimension_ids=[],filters=[],time=TW,operator='sum',display='number',title='当日用电')
    f['RequestSubmission']=base('request_submission','req1',mode='offline_scenario',payload={'scenario_id':'energy_q04'},locale='zh-CN',output_mode='both')
    f['EditProposal']=base('edit_proposal','edit1',dashboard_id='dash1',base_version_id='ver1',target_widget_id='widget1',action={'kind':'switch_table'})
    f['ClarificationSet']=base('clarification_set','clar1',request_id='req1',catalog_release_id='cat1',auth_version=1,expires_at='2026-10-01T01:00:00Z',questions=[{'question_id':'question1','slot':'display','message_key':'choose_display','options':[{'option_id':'table','label':'表格','value':'table'}]}],answered=[])
    f['GovernedPlan']=base('governed_plan','plan1',request_id='req1',proposal_id='prop1',pins=P,query_ids=['query1'],dependencies=[],contract_ids=['c_used'],access_context_id='ctx1',permit_id=None,guarantee_status='none')
    f['QueryIR']=base('query_ir','query1',plan_id='plan1',source_snapshot_id='snap1',metric_id='m_used',operator='sum',dimension_ids=[],filters=[],time=TW,order_by=[],limit=1000,policy_context_id='ctx1',coverage=None)
    sql='SELECT CASE WHEN COUNT(*) = 0 OR COUNT(used_kwh) <> COUNT(*) THEN NULL ELSE SUM(used_kwh) END AS value FROM main.station_day WHERE record_day >= ? AND record_day <= ?'
    f['ExecutionBundle']=base('execution_bundle','bundle1',plan_id='plan1',query_id='query1',connection_id='conn1',dialect='duckdb',sql_template=sql,parameters=[{'name':'start','value':{'type':'date','value':'2026-09-30'},'origin':'user'},{'name':'end','value':{'type':'date','value':'2026-09-30'},'origin':'user'}],pins=P,authorization_fingerprint=H,ast_hash='sha256:'+hashlib.sha256(sql.encode()).hexdigest(),timeout_ms=10000,max_rows=1000,probe_max_rows=1001,max_bytes=2097152)
    f['QueryEvidence']=base('query_evidence','evidence1',query_id='query1',plan_id='plan1',metric_ids=['m_used'],contract_ids=['c_used'],pins=P,dialect='duckdb',sql_template=None,parameter_names=['start','end'],explanation_codes=['sum_confirmed_flow'],ast_hash=f['ExecutionBundle']['ast_hash'],redacted=True)
    f['ResultEnvelope']=base('result_envelope','result1',execution_id='exec1',query_id='query1',data_revision='data1',pins=P,as_of=T0,columns=[{'field_id':'value','label':'用电量','logical_type':'decimal','nullable':True,'unit':'kWh'}],rows=[['72.00']],row_count=1,completeness=C,cell_quality=[{'row_index':0,'field_id':'value','status':'complete'}],authorization_fingerprint=H)
    f['FactSet']=base('fact_set','facts1',result_id='result1',completeness=C,facts=[{'fact_id':'fact1','kind':'scalar','row_index':0,'field_id':'value','value':'72.00','unit':'kWh'}])
    doc=base('dashboard_document','dash1',title='用电总量',catalog_release_id='cat1',renderer_version='0.1.0',query_ids=['query1'],widgets=[{'widget_id':'widget1','type':'number','title':'当日用电','query_id':'query1','bindings':[{'role':'value','field_id':'value'}],'grid':{'x':0,'y':0,'w':12,'h':2},'style':{'color_token':'ink','show_labels':True}}],locale='zh-CN')
    f['DashboardDocument']=doc
    f['DocumentVersion']=base('document_version','ver1',dashboard_id='dash1',parent_version_id=None,base_version_id=None,document_snapshot=doc,recipe_plan_ids=['plan1'],created_by='owner1',created_at=T0,change_kind='create',content_hash=H)
    f['JobSnapshot']=base('job_snapshot','job1',request_id='req1',state='completed',outcome='answered',mode='offline_scenario',output_mode='both',outputs=OUT,clarification_id=None,error=None,budget=BUDGET,last_seq=8)
    f['TaskEvent']=base('task_event','event8',job_id='job1',request_id='req1',seq=8,stage='terminal',kind='state_changed',state='completed',artifact_ref='ver1',error=None,occurred_at=T0)
    f.update(VersionPins=P,FieldRef={'table_id':'t_energy','column_id':'f_used'},EvidenceRef=ev,ParamValue={'type':'decimal','value':'72.00'},Predicate={'dimension_id':'d_site','op':'eq','value':{'type':'string','value':'A'}},TimeWindow=TW,ColumnSpec=f['ResultEnvelope']['columns'][0],Completeness=C,OutputRefs=OUT,ErrorInfo=E,BudgetReceipt=BUDGET)
    f['WorkspaceCreateInput']={'workspace_id':'w_demo','label':'合成演示','kind':'synthetic_demo'}
    f['WorkspaceReceipt']={'workspace_id':'w_demo','kind':'synthetic_demo','owner_actor_id':'owner1','policy_version':1,'reused':False}
    f['ResourceRegisterInput']={'resource_id':'res_energy','workspace_id':'w_demo','kind':'duckdb','absolute_path':'/approved/energy.duckdb','expected_file_hash':H}
    f['ResourceRecord']={'resource_id':'res_energy','workspace_id':'w_demo','kind':'duckdb','canonical_path':'/approved/energy.duckdb','device_id':'device1','file_id':'file1','content_hash':H,'registered_by':'owner1','registered_at':T0,'read_only':True}
    f['PublicResource']={k:f['ResourceRecord'][k] for k in ['resource_id','workspace_id','kind','content_hash']}
    f['CatalogDraft']={'draft_id':'draft1','source_snapshot_id':'snap1','contract_ids':['c_used'],'dimensions':dimensions,'content_hash':H,'state':'confirmed'}
    f['CatalogApproval']={'draft_id':'draft1','draft_hash':H,'contract_ids':['c_used'],'evidence_ids':['ev1'],'decision':'confirm','note':'人工核对合成定义'}
    f['ConfirmationRecord']={'approval':f['CatalogApproval'],'approved_by':'owner1','approved_at':T0}
    f['PublishReceipt']={'draft_id':'draft1','catalog_release_id':'cat1','source_snapshot_id':'snap1','policy_version':1,'active':True}
    f['EvidenceRecord']={**ev,'content_artifact_id':'definition1','visibility':'authorized_metadata'}
    f['ConnectionRecord']={'connection':f['ConnectionSpec'],'resource_id':'res_energy','content_hash':H}
    f['ArtifactACL']={'workspace_id':'w_demo','owner_actor_id':'owner1','readers':[],'required_metric_ids':['m_used'],'required_column_ids':['f_day','f_site','f_used'],'authorization_fingerprint':H}
    f['QueryRecipe']={'recipe_id':'recipe1','document_query_id':'query1','proposal':f['RequestProposal'],'initial_plan_id':'plan1','initial_pins':P,'contract_ids':['c_used'],'semantic_signature':H}
    f['ExecutionRecord']={'execution_id':'exec1','job_id':'job1','query_id':'query1','plan_id':'plan1','pins':P,'data_revision':'data1','authorization_fingerprint':H,'state':'completed','started_at':T0,'ended_at':T0,'result_id':'result1','error':None,'observed_rows':1,'materialized_rows':1,'observed_bytes':9}
    f['ModelAttempt']={'attempt_id':'attempt1','job_id':'job1','ordinal':1,'purpose':'initial','provider_id':'provider1','request_hash':H,'started_at':T0,'ended_at':T0,'outcome':'failed','input_tokens':None,'output_tokens':None,'usage_status':'unknown','error':E}
    f['PublicAttempt']={k:v for k,v in f['ModelAttempt'].items() if k!='request_hash'}
    f['LocalSessionInput']={'bootstrap_token':'synthetic_fixture_token'}
    f['SyntheticSessionInput']={'actor_id':'reader_a','workspace_id':'w_demo'}
    f['SessionView']={'actor_id':'owner1','workspace_id':'w_demo','identity_mode':'local_owner','auth_version':1,'csrf_token':'synthetic_csrf_fixture','expires_at':T0}
    f['ClarificationAnswer']={'clarification_id':'clar1','answers':[{'question_id':'question1','option_id':'table'}]}
    f['CancelInput']={}
    f['PolicyPublishInput']={'base_policy_version':1,'policy':f['PolicyRelease']}
    f['PolicyReceipt']={'policy_release_id':'pol1','policy_version':1,'affected_actor_ids':['owner1']}
    f['TerminalCommit']={'job_id':'job1','expected_job_state':'running','terminal':f['JobSnapshot'],'event':f['TaskEvent']}
    f['CommitReceipt']={'job_id':'job1','version_id':'ver1','run_binding_id':'binding1','committed_seq':8}
    f['ServiceResult']={'kind':'ok','value':f['CommitReceipt']}
    f['QuerySettings']={'timeout_ms':10000,'max_rows':1000,'max_bytes':2097152,'threads':2,'memory_mib':256,'temp_mib':256,'concurrency':1,'queue_capacity':8}
    f['ImportLimits']={'bytes':5242880,'rows':10000,'columns':64}
    f['ProviderSetting']={'provider_id':'provider1','base_url':'https://example.invalid/v1','model':'fixture_model','auth':'bearer','secret_ref':'secret1'}
    f['ModelSettings']={'max_attempts':2,'max_output_tokens':2048,'timeout_seconds':60,'providers':[]}
    f['RuntimeSettings']={'mode':'offline','host':'127.0.0.1','port':18080,'data_dir':'/approved/state','allowed_resource_roots':['/approved/inputs'],'query':f['QuerySettings'],'import_limits':f['ImportLimits'],'model':f['ModelSettings']}
    f['BuildSettings']={'toolchain_file':'/approved/toolchain.json','tool_root':'/approved/tools','run_dir':'/approved/run','evidence_dir':'/approved/evidence','node_heap_mib':1024,'test_workers':1}
    f['ProviderConfig']={'provider_id':'provider1','configured':False,'auth_present':False,'capabilities':[]}
    f['PublicSettings']={'mode':'offline','query':f['QuerySettings'],'import_limits':f['ImportLimits'],'providers':[f['ProviderConfig']]}
    f['ErrorResponse']={'error':E,'request_id':None}
    f['ImportReceipt']={'source_snapshot_id':'snap1','catalog_draft_id':'draft1','data_revision':'data1','manifest_hash':H,'reused':False}
    f['VersionSummary']={'version_id':'ver1','parent_version_id':None,'created_at':T0,'change_kind':'create'}
    f['CursorPage']={'items':[f['VersionSummary']],'next_cursor':None}
    f['CursorPageInput']={'limit':100}
    f['HealthReport']={'status':'ready','mode':'offline','checks':[{'code':'storage','status':'pass'}]}
    f['PresentationSpec']={'display':'number','title':None,'locale':'zh-CN'}
    f['ConnectionReceipt']={'connection_id':'conn1','location_ref':'res_energy','source_snapshot_id':'snap1','read_only':True}
    f['ImportInput']={'resource_ref':'res_energy','manifest_ref':'res_manifest'}
    f['CatalogPublishInput']={'draft_id':'draft1','confirmation_id':'confirm1','base_catalog_release_id':None}
    f['SessionCreateInput']={'workspace_id':'w_demo','identity_mode':'synthetic','actor_id':'reader_a'}
    f['SafeSessionReceipt']={'session_file_ref':'session1','actor_id':'owner1','workspace_id':'w_demo','expires_at':T0}
    f['AuthorizedCatalog']={**f['CatalogRelease'],'allowed_metric_ids':['m_used'],'allowed_dimension_ids':['d_day','d_site'],'allowed_column_ids':['f_day','f_site','f_used']}
    f['AuthorizedScope']={'context':f['AccessContext'],'action':'query','metric_id':'m_used','dependency_columns':['f_day','f_site','f_used'],'row_predicates':[],'fingerprint':H}
    f['PlanningOutput']={'plan':f['GovernedPlan'],'queries':[f['QueryIR']],'recipes':[f['QueryRecipe']]}
    f['CompilationOutput']={'bundle':f['ExecutionBundle'],'evidence':f['QueryEvidence']}
    f['ExecutionOutput']={'record':f['ExecutionRecord'],'result':f['ResultEnvelope']}
    f['PlanResult']={'kind':'ok','value':f['PlanningOutput']}
    f['CatalogInspectInput']={'draft_id':'draft1'}
    f['CatalogInspectReceipt']={'draft':f['CatalogDraft'],'contracts':[f['ContractRecord']],'diagnostics':[],'draft_hash':H}
    f['CatalogConfirmationReceipt']={'confirmation_id':'confirm1','draft_id':'draft1','draft_hash':H}
    entry={'widget_id':'widget1','document_query_id':'query1','recipe_id':'recipe1','plan_id':'plan1','query_id':'query1','execution_id':'exec1','result_id':'result1','fact_set_id':'facts1','evidence_id':'evidence1','pins':P,'data_revision':'data1'}
    f['RunBindingEntry']=entry
    f['RunBinding']={'binding_id':'binding1','workspace_id':'w_demo','dashboard_id':'dash1','version_id':'ver1','actor_id':'owner1','auth_version':1,'authorization_fingerprint':H,'revision':1,'base_binding_revision':0,'run_id':'run1','job_id':'job1','mode':'create','created_at':T0,'entries':[entry]}
    f['RefreshRequest']={'base_version_id':'ver1','expected_binding_revision':1,'target':{'kind':'same_snapshot'}}
    f['RefreshStatus']={'state':'ready','job_id':'job1','error':None}
    f['DashboardReadView']={'version':f['DocumentVersion'],'binding':f['RunBinding'],'binding_revision':1,'refresh':f['RefreshStatus'],'results':[f['ResultEnvelope']],'facts':[f['FactSet']],'evidence':[f['QueryEvidence']]}
    f['UpReceipt']={'instance_id':'instance1','pid':123,'url':'http://127.0.0.1:18080','mode':'offline','bootstrap_file_ref':'bootstrap1'}
    f['StopReceipt']={'instance_id':'instance1','stopped':True,'state_preserved':True}
    f['PreparedInputFile']={'ref':'input1','path':'/approved/inputs/data.csv','sha256':F}
    fault={'name':'commit_failure','at':'before_sqlite_commit','action':'raise_storage_error'}
    er={'path':'raw/command.json','size':1,'sha256':F,'type':'command'}
    cr={'case_id':'contract.U01','owner':'contract','phase':'g0','profiles':['contract-local'],'required_platforms':['macos-arm64-native'],'expected_outcome':'ID边界拒绝','oracle_ref':None,'required_evidence':['raw_report'],'test_entrypoint':'tests/contract/contracts/g0.py','covers':[]}
    platform={'os':'macos','arch':'arm64','native':True}
    tool={'version':'0.1.0','executable':'/approved/tool','sha256':F,'source':'https://example.invalid/tool','artifact_sha256':F}
    f['ContentArtifact']={'content_hash':H,'media_type':'text/plain'}
    f['ArtifactRecord']={'record_id':'exec1','workspace_id':'w_demo','record_type':'execution_record','content_hash':H,'payload':f['ExecutionRecord']}
    f['SamplePackFile']={'relative_path':'data-spec/station_day.csv','sha256':F,'table_id':'t_energy','encoding':'utf-8','format':'csv'}
    f['SamplePackColumn']={**columns[2],'table_id':'t_energy','unit':'kWh'}
    f['SamplePackPrimaryKey']={'table_id':'t_energy','column_ids':['f_site','f_day']}
    f['SamplePackProvenance']={'origin':'synthetic','generator_id':None,'attribution_ref':'attribution/source.json'}
    f['SamplePackManifest']={
        'schema_version':'openbi/sample_pack/v1','pack_id':'energy-demo','pack_version':'0.1.0',
        'profile':'tiny','seed':20261001,'reference_clock':'2026-10-01T00:00:00+08:00','timezone':'Asia/Shanghai',
        'files':[f['SamplePackFile']],
        'columns':[{**column,'table_id':'t_energy','unit':'kWh' if column['logical_type']=='decimal' else None} for column in columns],
        'primary_keys':[f['SamplePackPrimaryKey']],'contracts':[f['ContractRecord']],
        'dimensions':dimensions,'policy_template':f['PolicyRelease'],
        'scenario_refs':['scenarios/Q04.json'],'provenance':f['SamplePackProvenance'],
    }
    return copy.deepcopy(f)


def write_all(candidate):
    from contracts.models.registry import ROOT_NAMES, AUX_NAMES
    data=fixtures()
    assert set(data)==set(ROOT_NAMES+AUX_NAMES), (set(ROOT_NAMES+AUX_NAMES)-set(data),set(data)-set(ROOT_NAMES+AUX_NAMES))
    from openbi.domain.hashing import content_hash
    for name in ('CatalogRelease','PolicyRelease','DocumentVersion'):
        data[name]['content_hash']=content_hash({'CatalogRelease':'catalog_release','PolicyRelease':'policy_release','DocumentVersion':'document_version'}[name],data[name])
    data['DashboardReadView']['version']=data['DocumentVersion']
    data['PolicyPublishInput']['policy']=data['PolicyRelease']
    data['AuthorizedCatalog'].update({k:data['CatalogRelease'][k] for k in data['CatalogRelease']})
    index=[]
    for name,value in data.items():
        kind=value['schema_version'].split('/')[1] if name in ROOT_NAMES else name
        directory=candidate/'contracts/examples'/kind if name in ROOT_NAMES else candidate/'contracts/auxiliary/examples'/name
        schema='contracts/schemas/'+kind+'.json' if name in ROOT_NAMES else 'contracts/auxiliary/'+name+'.schema.json'
        index.append({'name':name,'kind':kind,'valid':str((directory/'valid.json').relative_to(candidate)),'invalid':str((directory/'invalid.json').relative_to(candidate)),'schema':schema})
        directory.mkdir(parents=True,exist_ok=True)
        (directory/'valid.json').write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
        invalid=copy.deepcopy(value); invalid['unexpected_field']='must_reject'
        (directory/'invalid.json').write_text(json.dumps(invalid,ensure_ascii=False,indent=2)+'\n')
    (candidate/'tests/fixtures/contracts/index.json').write_text(json.dumps(index,ensure_ascii=False,indent=2)+'\n')
    return data


if __name__=='__main__':
    print(json.dumps({'written':len(write_all(Path(__file__).resolve().parents[3]))}))
