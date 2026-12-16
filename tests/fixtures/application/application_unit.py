"""Small typed catalog fixture for layer-local tests; no database or query substitute."""
import json
from openbi.domain.contracts.roots import TimeQuestion, TimeOption, DisplayQuestion, DisplayOption, Answer
from pathlib import Path
from openbi.domain.contracts import *
from openbi.models.gateway import ModelGateway
from openbi.models.compatible_http import CompatibleHTTP
from openbi.understanding.proposal import ProposalService
from openbi.storage.repositories import envelope

CANDIDATE=Path(__file__).resolve().parents[3]


def inputs():
    graph={o.get('object_id',o.get('record_id')):o for o in json.loads(
        (CANDIDATE/'contracts/references/graphs/full_graph.json').read_text())}
    catalog=graph['cat1']
    projected=AuthorizedCatalog.model_validate({**catalog,'allowed_metric_ids':[m['metric_id'] for m in catalog['metrics']],
        'allowed_dimension_ids':[d['dimension_id'] for d in catalog['dimensions']],
        'allowed_column_ids':['f_day','f_site','f_used']})
    return RequestProposal.model_validate(graph['prop1']),projected,AccessContext.model_validate(graph['ctx1'])


def gateway(spy, *, key='synthetic-key', attempts=2, timeout=5):
    settings=ModelSettings(max_attempts=attempts,max_output_tokens=2048,timeout_seconds=timeout,
        providers=[ProviderSetting(provider_id='provider',base_url='https://model.invalid/v1',
                                   model='frozen-model',auth='bearer',secret_ref='key')])
    return ModelGateway(settings,lambda ref:key,adapter=CompatibleHTTP(transport=spy.transport))


class Token:
    cancelled=False
    def is_cancelled(self):return self.cancelled


def generate(spy, *, key='synthetic-key', attempts=2, timeout=5):
    proposal,catalog,context=inputs()
    records=[]
    value=gateway(spy,key=key,attempts=attempts,timeout=timeout).generate('Synthetic text','provider',catalog,
        'job_test',Token(),lambda a,b:records.append((a,b)),lambda text:ProposalService.decode(text,catalog,context))
    return value,records


def clarification(proposal, catalog, context, *, expired=False):
    return ClarificationSet(**envelope('clarification_set','clar_test',context.workspace_id),
        request_id='req_test',catalog_release_id=catalog.object_id,auth_version=context.auth_version,
        expires_at='1900-01-01T00:00:00Z' if expired else '2099-01-01T00:00:00Z',answered=[],questions=[
        TimeQuestion(question_id='time_q',slot='time',message_key='choose_time',options=[
            TimeOption(option_id='time_one',label='Synthetic day',value=proposal.time)]),
        DisplayQuestion(question_id='display_q',slot='display',message_key='choose_display',options=[
            DisplayOption(option_id='table_option',label='Table',value='table')])])
