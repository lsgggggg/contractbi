"""Typed, frozen object-reference registry and synthetic graph validation.

This checker verifies referential/semantic closure, never grants permission.
Actor IDs, revisions, semantic IDs and output-column IDs are not object IDs.
Structure must first pass the generated contract validators.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Callable, Literal, cast

from .hashing import JSONObject, JSONValue, canonical_json, content_hash, normalize_kind
from .state_machine import validate_dag, validate_job
from .versions import validate_pins, validate_schema_version

ReferenceClass = Literal['object', 'semantic', 'identity', 'content_revision', 'embedded', 'local']


@dataclass(frozen=True)
class ReferenceEdge:
    source_type: str
    source_field: str
    target_type: str
    nullable: bool = False
    public: bool = True
    reference_class: ReferenceClass = 'object'
    hash_field: str | None = None
    target_hash_field: str | None = None


def _edge(source: str, field: str, target: str, nullable: bool = False,
          public: bool = True, reference_class: ReferenceClass = 'object',
          hash_field: str | None = None, target_hash_field: str | None = None) -> ReferenceEdge:
    return ReferenceEdge(source, field, target, nullable, public, reference_class,
                         hash_field, target_hash_field)


EDGES: tuple[ReferenceEdge, ...] = (
    _edge('*', 'provenance.parents[]', '*'),
    _edge('connection_spec', 'location_ref', 'resource_record', public=False),
    _edge('connection_spec', 'secret_ref', 'secret', public=False, reference_class='identity'),
    _edge('connection_spec', 'scope[].table_id', 'table', reference_class='semantic'),
    _edge('connection_spec', 'scope[].column_ids[]', 'column', reference_class='semantic'),
    _edge('source_snapshot', 'connection_id', 'connection_spec', public=False),
    _edge('source_snapshot', 'data_revision', 'data_revision', reference_class='content_revision'),
    _edge('source_snapshot', 'tables[].primary_key[]', 'column', reference_class='local'),
    _edge('contract_record', 'source_snapshot_id', 'source_snapshot'),
    _edge('contract_record', 'expression.field', 'field_ref', reference_class='semantic'),
    _edge('contract_record', 'expression.table_id', 'table', reference_class='semantic'),
    _edge('contract_record', 'grain[]', 'dimension', reference_class='semantic'),
    _edge('contract_record', 'dimension_ops[].dimension_id', 'dimension', reference_class='semantic'),
    _edge('contract_record', 'time.dimension_id', 'dimension', reference_class='semantic'),
    _edge('contract_record', 'evidence[].evidence_id', 'evidence_record',
          hash_field='content_hash', target_hash_field='payload.content_hash'),
    _edge('catalog_release', 'source_snapshot_id', 'source_snapshot'),
    _edge('catalog_release', 'contract_ids[]', 'contract_record'),
    _edge('catalog_release', 'metrics[].contract_id', 'contract_record'),
    _edge('catalog_release', 'metrics[].metric_id', 'metric', reference_class='semantic'),
    _edge('catalog_release', 'dimensions[].field', 'field_ref', reference_class='semantic'),
    _edge('catalog_release', 'approved_by', 'actor', True, reference_class='identity'),
    _edge('access_context', 'actor_id', 'actor', public=False, reference_class='identity'),
    _edge('access_context', 'groups[]', 'group', public=False, reference_class='identity'),
    _edge('policy_release', 'grants[].actor_id', 'actor', reference_class='identity'),
    _edge('policy_release', 'denies[].actor_id', 'actor', reference_class='identity'),
    *tuple(_edge('policy_release', f'{part}[].{field}[]', target, reference_class='semantic')
           for part in ('grants', 'denies') for field, target in
           (('metric_ids', 'metric'), ('column_ids', 'column'))),
    *tuple(_edge('policy_release', f'{part}[].row_filters[].dimension_id', 'dimension',
                 reference_class='semantic') for part in ('grants', 'denies')),
    _edge('request_submission', 'payload.proposal', 'request_proposal', reference_class='embedded'),
    _edge('request_submission', 'payload.scenario_id', 'pack_scenario_registry', reference_class='identity'),
    _edge('request_submission', 'payload.provider_id', 'provider', reference_class='identity'),
    _edge('request_proposal', 'metric_ids[]', 'metric', reference_class='semantic'),
    _edge('request_proposal', 'dimension_ids[]', 'dimension', reference_class='semantic'),
    _edge('request_proposal', 'filters[].dimension_id', 'dimension', reference_class='semantic'),
    _edge('request_proposal', 'time.field_dimension_id', 'dimension', reference_class='semantic'),
    _edge('edit_proposal', 'dashboard_id', 'dashboard_document'),
    _edge('edit_proposal', 'base_version_id', 'document_version'),
    _edge('edit_proposal', 'target_widget_id', 'widget', reference_class='local'),
    _edge('clarification_set', 'request_id', 'request_submission'),
    _edge('clarification_set', 'catalog_release_id', 'catalog_release'),
    _edge('clarification_set', 'answered[].question_id', 'question', reference_class='local'),
    _edge('clarification_set', 'answered[].option_id', 'option', reference_class='local'),
    _edge('clarification_set', 'questions[].options[].value', 'clarification_slot', reference_class='local'),
    _edge('governed_plan', 'request_id', 'request_submission', public=False),
    _edge('governed_plan', 'proposal_id', 'request_proposal', public=False),
    _edge('governed_plan', 'query_ids[]', 'query_ir', public=False),
    _edge('governed_plan', 'contract_ids[]', 'contract_record', public=False),
    _edge('governed_plan', 'access_context_id', 'access_context', public=False),
    _edge('governed_plan', 'permit_id', 'permit', True, False, 'identity'),
    _edge('governed_plan', 'dependencies[].from', 'query_ir', public=False),
    _edge('governed_plan', 'dependencies[].to', 'query_ir', public=False),
    _edge('query_ir', 'plan_id', 'governed_plan', public=False),
    _edge('query_ir', 'source_snapshot_id', 'source_snapshot', public=False),
    _edge('query_ir', 'policy_context_id', 'access_context', public=False),
    _edge('query_ir', 'metric_id', 'metric', public=False, reference_class='semantic'),
    _edge('query_ir', 'dimension_ids[]', 'dimension', public=False, reference_class='semantic'),
    _edge('query_ir', 'filters[].dimension_id', 'dimension', public=False, reference_class='semantic'),
    _edge('query_ir', 'time.field_dimension_id', 'dimension', public=False, reference_class='semantic'),
    _edge('query_ir', 'coverage.dimension_id', 'dimension', public=False, reference_class='semantic'),
    _edge('query_ir', 'order_by[].field_id', 'result_field', public=False, reference_class='local'),
    _edge('execution_bundle', 'plan_id', 'governed_plan', public=False),
    _edge('execution_bundle', 'query_id', 'query_ir', public=False),
    _edge('execution_bundle', 'connection_id', 'connection_spec', public=False),
    _edge('query_evidence', 'query_id', 'query_ir'),
    _edge('query_evidence', 'plan_id', 'governed_plan'),
    _edge('query_evidence', 'contract_ids[]', 'contract_record'),
    _edge('query_evidence', 'metric_ids[]', 'metric', reference_class='semantic'),
    _edge('query_evidence', 'parameter_names[]', 'parameter', reference_class='local'),
    _edge('result_envelope', 'execution_id', 'execution_record'),
    _edge('result_envelope', 'query_id', 'query_ir'),
    _edge('result_envelope', 'data_revision', 'data_revision', reference_class='content_revision'),
    _edge('result_envelope', 'cell_quality[].field_id', 'result_field', reference_class='local'),
    _edge('fact_set', 'result_id', 'result_envelope'),
    _edge('fact_set', 'facts[].field_id', 'result_field', reference_class='local'),
    _edge('dashboard_document', 'catalog_release_id', 'catalog_release'),
    _edge('dashboard_document', 'query_ids[]', 'query_ir'),
    _edge('dashboard_document', 'widgets[].query_id', 'query_ir'),
    _edge('dashboard_document', 'widgets[].bindings[].field_id', 'result_field', reference_class='local'),
    _edge('document_version', 'dashboard_id', 'dashboard_document'),
    _edge('document_version', 'parent_version_id', 'document_version', True),
    _edge('document_version', 'base_version_id', 'document_version', True),
    _edge('document_version', 'document_snapshot', 'dashboard_document', reference_class='embedded'),
    _edge('document_version', 'recipe_plan_ids[]', 'governed_plan'),
    _edge('document_version', 'created_by', 'actor', reference_class='identity'),
    _edge('job_snapshot', 'request_id', 'request_submission'),
    _edge('job_snapshot', 'clarification_id', 'clarification_set', True),
    _edge('job_snapshot', 'outputs.plan_id', 'governed_plan', True),
    _edge('job_snapshot', 'outputs.result_ids[]', 'result_envelope'),
    _edge('job_snapshot', 'outputs.fact_set_id', 'fact_set', True),
    _edge('job_snapshot', 'outputs.document_id', 'dashboard_document', True),
    _edge('job_snapshot', 'outputs.version_id', 'document_version', True),
    _edge('job_snapshot', 'outputs.run_binding_id', 'run_binding', True),
    _edge('task_event', 'job_id', 'job_snapshot'),
    _edge('task_event', 'request_id', 'request_submission'),
    _edge('task_event', 'artifact_ref', '*', True),
    _edge('catalog_draft', 'source_snapshot_id', 'source_snapshot', public=False),
    _edge('catalog_draft', 'contract_ids[]', 'contract_record', public=False),
    _edge('catalog_draft', 'dimensions[].field', 'field_ref', public=False, reference_class='semantic'),
    _edge('confirmation_record', 'approval.draft_id', 'catalog_draft', public=False,
          hash_field='draft_hash', target_hash_field='payload.content_hash'),
    _edge('confirmation_record', 'approval.contract_ids[]', 'contract_record', public=False),
    _edge('confirmation_record', 'approval.evidence_ids[]', 'evidence_record', public=False),
    _edge('confirmation_record', 'approved_by', 'actor', public=False, reference_class='identity'),
    _edge('evidence_record', 'content_artifact_id', 'content_artifact', public=False,
          hash_field='content_hash', target_hash_field='payload.content_hash'),
    _edge('connection_record', 'connection', 'connection_spec', public=False, reference_class='embedded'),
    _edge('connection_record', 'resource_id', 'resource_record', public=False),
    _edge('resource_record', 'registered_by', 'actor', public=False, reference_class='identity'),
    _edge('query_recipe', 'document_query_id', 'query_ir'),
    _edge('query_recipe', 'proposal', 'request_proposal', reference_class='embedded'),
    _edge('query_recipe', 'initial_plan_id', 'governed_plan'),
    _edge('query_recipe', 'contract_ids[]', 'contract_record'),
    _edge('execution_record', 'job_id', 'job_snapshot', public=False),
    _edge('execution_record', 'query_id', 'query_ir', public=False),
    _edge('execution_record', 'plan_id', 'governed_plan', public=False),
    _edge('execution_record', 'result_id', 'result_envelope', True, False),
    _edge('execution_record', 'data_revision', 'data_revision', public=False, reference_class='content_revision'),
    _edge('model_attempt', 'job_id', 'job_snapshot', public=False),
    _edge('model_attempt', 'provider_id', 'provider', public=False, reference_class='identity'),
    _edge('artifact_acl', 'owner_actor_id', 'actor', public=False, reference_class='identity'),
    _edge('artifact_acl', 'readers[]', 'actor', public=False, reference_class='identity'),
    _edge('artifact_acl', 'required_metric_ids[]', 'metric', public=False, reference_class='semantic'),
    _edge('artifact_acl', 'required_column_ids[]', 'column', public=False, reference_class='semantic'),
    _edge('run_binding', 'dashboard_id', 'dashboard_document'),
    _edge('run_binding', 'version_id', 'document_version'),
    _edge('run_binding', 'actor_id', 'actor', reference_class='identity'),
    _edge('run_binding', 'run_id', 'run_id', reference_class='content_revision'),
    _edge('run_binding', 'job_id', 'job_snapshot'),
    *tuple(_edge('run_binding', 'entries[].' + field, target) for field, target in (
        ('document_query_id', 'query_ir'), ('recipe_id', 'query_recipe'),
        ('plan_id', 'governed_plan'), ('query_id', 'query_ir'),
        ('execution_id', 'execution_record'), ('result_id', 'result_envelope'),
        ('fact_set_id', 'fact_set'), ('evidence_id', 'query_evidence'))),
    _edge('run_binding', 'entries[].widget_id', 'widget', reference_class='local'),
    _edge('run_binding', 'entries[].data_revision', 'data_revision', reference_class='content_revision'),
    *tuple(_edge(kind, prefix + 'source_snapshot_id', 'source_snapshot', public=kind not in (
        'execution_bundle', 'governed_plan', 'execution_record'))
        for kind, prefix in (('governed_plan', 'pins.'), ('execution_bundle', 'pins.'),
                             ('query_evidence', 'pins.'), ('result_envelope', 'pins.'),
                             ('query_recipe', 'initial_pins.'), ('execution_record', 'pins.'),
                             ('run_binding', 'entries[].pins.'))),
    *tuple(_edge(kind, prefix + 'catalog_release_id', 'catalog_release', public=kind not in (
        'execution_bundle', 'governed_plan', 'execution_record'))
        for kind, prefix in (('governed_plan', 'pins.'), ('execution_bundle', 'pins.'),
                             ('query_evidence', 'pins.'), ('result_envelope', 'pins.'),
                             ('query_recipe', 'initial_pins.'), ('execution_record', 'pins.'),
                             ('run_binding', 'entries[].pins.'))),
    # Transient input/output DTO edges are registered for storage/application consumers.
    *tuple(_edge(source, field, target, nullable, public) for source, field, target, nullable, public in (
        ('catalog_approval', 'draft_id', 'catalog_draft', False, False),
        ('catalog_approval', 'contract_ids[]', 'contract_record', False, False),
        ('catalog_approval', 'evidence_ids[]', 'evidence_record', False, False),
        ('publish_receipt', 'draft_id', 'catalog_draft', False, False),
        ('publish_receipt', 'catalog_release_id', 'catalog_release', False, True),
        ('publish_receipt', 'source_snapshot_id', 'source_snapshot', False, True),
        ('import_input', 'resource_ref', 'resource_record', False, False),
        ('import_input', 'manifest_ref', 'resource_record', False, False),
        ('import_receipt', 'source_snapshot_id', 'source_snapshot', False, True),
        ('import_receipt', 'catalog_draft_id', 'catalog_draft', False, False),
        ('catalog_publish_input', 'draft_id', 'catalog_draft', False, False),
        ('catalog_publish_input', 'confirmation_id', 'confirmation_record', False, False),
        ('catalog_publish_input', 'base_catalog_release_id', 'catalog_release', True, False),
        ('policy_receipt', 'policy_release_id', 'policy_release', False, False),
        ('clarification_answer', 'clarification_id', 'clarification_set', False, True),
        ('refresh_request', 'base_version_id', 'document_version', False, True),
        ('refresh_request', 'target.source_snapshot_id', 'source_snapshot', False, True),
        ('refresh_request', 'target.catalog_release_id', 'catalog_release', False, True),
        ('version_summary', 'version_id', 'document_version', False, True),
        ('version_summary', 'parent_version_id', 'document_version', True, True),
        ('terminal_commit', 'job_id', 'job_snapshot', False, False),
        ('commit_receipt', 'job_id', 'job_snapshot', False, False),
        ('commit_receipt', 'version_id', 'document_version', True, False),
        ('commit_receipt', 'run_binding_id', 'run_binding', True, False),
    )),
    _edge('policy_publish_input', 'policy', 'policy_release', public=False, reference_class='embedded'),
    _edge('workspace_receipt', 'owner_actor_id', 'actor', reference_class='identity'),
    _edge('public_resource', 'resource_id', 'resource_record'),
    _edge('policy_receipt', 'affected_actor_ids[]', 'actor', public=False, reference_class='identity'),
    _edge('synthetic_session_input', 'actor_id', 'actor', public=False, reference_class='identity'),
    _edge('session_view', 'actor_id', 'actor', reference_class='identity'),
    _edge('session_create_input', 'actor_id', 'actor', public=False, reference_class='identity'),
    _edge('safe_session_receipt', 'actor_id', 'actor', public=False, reference_class='identity'),
    _edge('safe_session_receipt', 'session_file_ref', 'private_credential_file', public=False, reference_class='identity'),
    _edge('public_attempt', 'job_id', 'job_snapshot'),
    _edge('public_attempt', 'provider_id', 'provider', reference_class='identity'),
    _edge('authorized_catalog', 'allowed_metric_ids[]', 'metric', reference_class='semantic'),
    _edge('authorized_catalog', 'metrics[].contract_id', 'contract_record'),
    _edge('authorized_catalog', 'metrics[].metric_id', 'metric', reference_class='semantic'),
    _edge('authorized_catalog', 'allowed_dimension_ids[]', 'dimension', reference_class='semantic'),
    _edge('authorized_catalog', 'allowed_column_ids[]', 'column', reference_class='semantic'),
    _edge('authorized_scope', 'context', 'access_context', public=False, reference_class='embedded'),
    _edge('authorized_scope', 'metric_id', 'metric', public=False, reference_class='semantic'),
    _edge('authorized_scope', 'dependency_columns[]', 'column', public=False, reference_class='semantic'),
    _edge('authorized_scope', 'row_predicates[].dimension_id', 'dimension', public=False, reference_class='semantic'),
    _edge('provider_setting', 'secret_ref', 'secret', public=False, reference_class='identity'),
    _edge('catalog_inspect_input', 'draft_id', 'catalog_draft', public=False),
    _edge('catalog_confirmation_receipt', 'confirmation_id', 'confirmation_record', public=False),
    _edge('catalog_confirmation_receipt', 'draft_id', 'catalog_draft', public=False,
          hash_field='draft_hash', target_hash_field='payload.content_hash'),
    _edge('connection_receipt', 'connection_id', 'connection_spec'),
    _edge('connection_receipt', 'location_ref', 'resource_record', public=False),
    _edge('connection_receipt', 'source_snapshot_id', 'source_snapshot', True),
    _edge('import_receipt', 'data_revision', 'data_revision', reference_class='content_revision'),
    *tuple(_edge(source, field, target, nullable, public, 'embedded')
           for source, field, target, nullable, public in (
               ('planning_output', 'plan', 'governed_plan', False, False),
               ('planning_output', 'queries[]', 'query_ir', False, False),
               ('planning_output', 'recipes[]', 'query_recipe', False, False),
               ('compilation_output', 'bundle', 'execution_bundle', False, False),
               ('compilation_output', 'evidence', 'query_evidence', False, False),
               ('execution_output', 'record', 'execution_record', False, False),
               ('execution_output', 'result', 'result_envelope', False, False),
               ('catalog_inspect_receipt', 'draft', 'catalog_draft', False, False),
               ('catalog_inspect_receipt', 'contracts[]', 'contract_record', False, False),
               ('terminal_commit', 'terminal', 'job_snapshot', False, False),
               ('terminal_commit', 'event', 'task_event', False, False),
               ('dashboard_read_view', 'version', 'document_version', False, True),
               ('dashboard_read_view', 'binding', 'run_binding', True, True),
               ('dashboard_read_view', 'results[]', 'result_envelope', False, True),
               ('dashboard_read_view', 'facts[]', 'fact_set', False, True),
               ('dashboard_read_view', 'evidence[]', 'query_evidence', False, True),
           )),
    _edge('dashboard_read_view', 'refresh.job_id', 'job_snapshot', True),
    *tuple(_edge(kind, prefix + 'policy_version', 'policy_release.version', public=False,
                 reference_class='content_revision')
           for kind, prefix in (('access_context', ''), ('governed_plan', 'pins.'),
                                ('execution_bundle', 'pins.'), ('query_evidence', 'pins.'),
                                ('result_envelope', 'pins.'), ('query_recipe', 'initial_pins.'),
                                ('execution_record', 'pins.'), ('run_binding', 'entries[].pins.'))),
)


def registry() -> JSONObject:
    items: list[JSONValue] = []
    for edge in EDGES:
        items.append({'source_type': edge.source_type, 'source_field': edge.source_field,
                      'target_type': edge.target_type, 'nullable': edge.nullable,
                      'public': edge.public, 'reference_class': edge.reference_class,
                      'same_workspace': True, 'hash_field': edge.hash_field,
                      'target_hash_field': edge.target_hash_field})
    return {'registry_version': 'openbi-references-v1', 'canonical_version': 'openbi-canon-v1',
            'edges': items, 'notes': [
                'Actor/provider IDs are trusted identity references, not public object lookups.',
                'data_revision and run_id are immutable content/run labels, not object IDs.',
                'Semantic IDs resolve against approved snapshot/catalog definitions.',
                'A public edge does not grant access; consumers must reauthorize current ACL.',
                'SourceSnapshot and raw content hashes require source/raw bytes, not envelope rehash.',
            ]}


@dataclass(frozen=True)
class _Node:
    kind: str
    identifier: str
    workspace: str
    data: Mapping[str, JSONValue]
    full: Mapping[str, JSONValue]


def _mapping(value: JSONValue) -> Mapping[str, JSONValue]:
    if not isinstance(value, dict):
        raise ValueError('invalid_contract: reference requires object')
    return value


def _string(value: JSONValue) -> str:
    if type(value) is not str:
        raise ValueError('invalid_contract: reference requires ID string')
    return cast(str, value)


def _array(value: JSONValue) -> list[JSONValue]:
    if not isinstance(value, list):
        raise ValueError('invalid_contract: reference requires array')
    return value


def _walk(data: Mapping[str, JSONValue], path: str) -> list[tuple[JSONValue, Mapping[str, JSONValue]]]:
    segments = path.split('.')
    current: list[tuple[JSONValue, Mapping[str, JSONValue]]] = [(dict(data), data)]
    for index, segment in enumerate(segments):
        many = segment.endswith('[]')
        name = segment[:-2] if many else segment
        following: list[tuple[JSONValue, Mapping[str, JSONValue]]] = []
        for value, parent in current:
            if value is None:
                continue  # nullable containing union branch
            container = _mapping(value)
            if name not in container:
                continue  # optional/union source fields; Schema owns requiredness
            child = container[name]
            if many:
                following.extend((item, container if index == len(segments) - 1 else _mapping(item))
                                 for item in _array(child))
            else:
                following.append((child, container))
        current = following
    return current


def validate_graph(objects: list[JSONObject]) -> None:
    """Reject dangling, wrong kind/workspace/hash and inconsistent execution graphs."""
    if not objects:
        raise ValueError('invalid_contract: empty object graph')
    nodes: dict[tuple[str, str, str], _Node] = {}

    def add(value: Mapping[str, JSONValue]) -> None:
        if 'schema_version' in value:
            kind = validate_schema_version(_string(value['schema_version']))
            identifier = _string(value.get('object_id'))
            workspace = _string(value.get('workspace_id'))
            data = value
        else:
            kind = normalize_kind(_string(value.get('record_type')))
            identifier = _string(value.get('record_id'))
            workspace = _string(value.get('workspace_id'))
            data = _mapping(value.get('payload'))
        key = workspace, kind, identifier
        if key in nodes:
            if canonical_json(dict(nodes[key].full)) != canonical_json(dict(value)):
                raise ValueError('invalid_contract: conflicting immutable object identity')
            return
        node = _Node(kind, identifier, workspace, data, value)
        nodes[key] = node
        if 'record_type' in value:
            if value.get('content_hash') != content_hash(kind, value):
                raise ValueError('invalid_contract: auxiliary record hash mismatch')
            own_id = {'resource_record': 'resource_id', 'catalog_draft': 'draft_id',
                      'evidence_record': 'evidence_id', 'query_recipe': 'recipe_id',
                      'execution_record': 'execution_id', 'model_attempt': 'attempt_id',
                      'run_binding': 'binding_id'}.get(kind)
            if own_id and data.get(own_id) != identifier:
                raise ValueError('invalid_contract: auxiliary header/payload identity mismatch')
            if 'workspace_id' in data and data['workspace_id'] != workspace:
                raise ValueError('invalid_contract: auxiliary payload workspace mismatch')
        elif kind in ('catalog_release', 'policy_release', 'document_version'):
            if value.get('content_hash') != content_hash(kind, value):
                raise ValueError('invalid_contract: object content hash mismatch')
        # All embedded envelopes participate in the same typed identity registry.
        for edge in EDGES:
            if edge.source_type == kind and edge.reference_class == 'embedded':
                for embedded, _ in _walk(data, edge.source_field):
                    embedded_value = _mapping(embedded)
                    if embedded_value.get('workspace_id') != workspace:
                        raise ValueError('invalid_contract: embedded object crosses workspace')
                    if 'schema_version' in embedded_value:
                        validate_schema_version(_string(embedded_value['schema_version']), expected_kind=edge.target_type)
                    add(embedded_value)

    for item in objects:
        canonical_json(item)
        add(item)

    def resolve(source: _Node, kind: str, identifier: str) -> _Node:
        key = source.workspace, kind, identifier
        if kind == '*':
            matches = [node for node in nodes.values()
                       if node.workspace == source.workspace and node.identifier == identifier]
            if len(matches) != 1:
                raise ValueError('invalid_contract: ambiguous/dangling artifact reference')
            return matches[0]
        if key in nodes:
            return nodes[key]
        if any(node.identifier == identifier and node.kind == kind for node in nodes.values()):
            raise ValueError('invalid_contract: cross-workspace reference')
        if any(node.identifier == identifier and node.workspace == source.workspace for node in nodes.values()):
            raise ValueError('invalid_contract: wrong reference kind')
        raise ValueError('invalid_contract: dangling reference')

    semantic: dict[tuple[str, str], set[str]] = {}
    for node in nodes.values():
        if node.kind == 'source_snapshot':
            tables = _array(node.data.get('tables'))
            table_ids = semantic.setdefault((node.workspace, 'table'), set())
            column_ids = semantic.setdefault((node.workspace, 'column'), set())
            for raw in tables:
                table = _mapping(raw)
                table_ids.add(_string(table.get('table_id')))
                columns = {_string(_mapping(col).get('column_id')) for col in _array(table.get('columns'))}
                column_ids.update(columns)
                keys = [_string(key) for key in _array(table.get('primary_key'))]
                if len(set(keys)) != len(keys) or not set(keys) <= columns:
                    raise ValueError('invalid_contract: dangling source primary key')
        elif node.kind == 'contract_record':
            semantic.setdefault((node.workspace, 'metric'), set()).add(_string(node.data.get('metric_id')))
        elif node.kind in ('catalog_release', 'catalog_draft'):
            semantic.setdefault((node.workspace, 'dimension'), set()).update(
                _string(_mapping(dim).get('dimension_id')) for dim in _array(node.data.get('dimensions')))

    def check_field(source: _Node, value: JSONValue) -> None:
        field = _mapping(value)
        table_id = _string(field.get('table_id'))
        column_id = _string(field.get('column_id'))
        snapshot_id = source.data.get('source_snapshot_id')
        pins = source.data.get('pins') or source.data.get('initial_pins')
        if snapshot_id is None and isinstance(pins, dict):
            snapshot_id = pins.get('source_snapshot_id')
        snapshots = ([resolve(source, 'source_snapshot', _string(snapshot_id))]
                     if snapshot_id is not None else
                     [node for node in nodes.values() if node.workspace == source.workspace and node.kind == 'source_snapshot'])
        if not any(_mapping(table).get('table_id') == table_id and
                   any(_mapping(col).get('column_id') == column_id for col in _array(_mapping(table).get('columns')))
                   for snapshot in snapshots for table in _array(snapshot.data.get('tables'))):
            raise ValueError('invalid_contract: field not in approved source snapshot')

    for source in nodes.values():
        for edge in EDGES:
            if edge.source_type not in ('*', source.kind):
                continue
            for value, container in _walk(source.data, edge.source_field):
                if value is None:
                    if not edge.nullable:
                        raise ValueError('invalid_contract: non-nullable reference')
                    continue
                if edge.reference_class == 'object':
                    target = resolve(source, edge.target_type, _string(value))
                    if edge.hash_field:
                        observed = container.get(edge.hash_field)
                        expected_values = _walk(target.full, edge.target_hash_field or 'content_hash')
                        if len(expected_values) != 1 or observed != expected_values[0][0]:
                            raise ValueError('invalid_contract: reference content hash mismatch')
                        if edge.target_type == 'evidence_record' and 'kind' in container and container['kind'] != target.data.get('kind'):
                            raise ValueError('invalid_contract: reference evidence kind mismatch')
                elif edge.reference_class == 'semantic':
                    if edge.target_type == 'field_ref':
                        check_field(source, value)
                    elif _string(value) not in semantic.get((source.workspace, edge.target_type), set()):
                        raise ValueError('invalid_contract: dangling semantic reference')
        for prefix in ('pins', 'initial_pins'):
            if prefix in source.data:
                validate_pins(_mapping(source.data[prefix]))
        if source.kind == 'governed_plan':
            query_ids = [_string(v) for v in _array(source.data.get('query_ids'))]
            edges = [(_string(_mapping(v).get('from')), _string(_mapping(v).get('to')))
                     for v in _array(source.data.get('dependencies'))]
            validate_dag(query_ids, edges)
            for query_id in query_ids:
                query = resolve(source, 'query_ir', query_id)
                if query.data.get('plan_id') != source.identifier:
                    raise ValueError('invalid_contract: plan/query reciprocal reference mismatch')
        elif source.kind == 'connection_spec':
            if 'secret_ref' in source.data:
                raise ValueError('unsupported_profile: connection secrets are not accepted in phase one')
        elif source.kind == 'source_snapshot':
            connection = resolve(source, 'connection_spec', _string(source.data.get('connection_id')))
            scopes: dict[str, set[str]] = {}
            for scope in _array(connection.data.get('scope')):
                item = _mapping(scope)
                table = _string(item.get('table_id'))
                if table in scopes:
                    raise ValueError('invalid_contract: duplicate connection scope table')
                scopes[table] = {_string(column) for column in _array(item.get('column_ids'))}
            for raw in _array(source.data.get('tables')):
                table = _mapping(raw)
                identifier = _string(table.get('table_id'))
                columns = {_string(_mapping(col).get('column_id')) for col in _array(table.get('columns'))}
                if identifier not in scopes or not columns <= scopes[identifier]:
                    raise ValueError('invalid_contract: snapshot escapes approved connection scope')
        elif source.kind == 'catalog_release':
            snapshot = source.data.get('source_snapshot_id')
            entries = [_mapping(entry) for entry in _array(source.data.get('metrics'))]
            contract_ids = [_string(entry.get('contract_id')) for entry in entries]
            metric_ids = [_string(entry.get('metric_id')) for entry in entries]
            if (set(contract_ids) != set(_array(source.data.get('contract_ids')))
                    or len(set(contract_ids)) != len(contract_ids)
                    or len(set(metric_ids)) != len(metric_ids)):
                raise ValueError('invalid_contract: catalog metrics are not one-to-one')
            for entry in entries:
                contract = resolve(source, 'contract_record', _string(entry.get('contract_id')))
                if contract.data.get('metric_id') != entry.get('metric_id'):
                    raise ValueError('invalid_contract: catalog metric/contract identity mismatch')
            for identifier in _array(source.data.get('contract_ids')):
                contract = resolve(source, 'contract_record', _string(identifier))
                if contract.data.get('source_snapshot_id') != snapshot:
                    raise ValueError('invalid_contract: catalog contract source mismatch')
                if source.data.get('status') == 'published' and contract.data.get('confirmation') != 'confirmed':
                    raise ValueError('invalid_contract: published catalog has unconfirmed contract')
        elif source.kind == 'job_snapshot':
            validate_job(source.data)
        elif source.kind == 'clarification_set':
            options: dict[str, set[str]] = {}
            for raw in _array(source.data.get('questions')):
                question = _mapping(raw)
                identifier = _string(question.get('question_id'))
                if identifier in options:
                    raise ValueError('invalid_contract: duplicate clarification question')
                offered = [_mapping(option) for option in _array(question.get('options'))]
                option_ids = [_string(option.get('option_id')) for option in offered]
                if len(set(option_ids)) != len(option_ids):
                    raise ValueError('invalid_contract: duplicate clarification option')
                options[identifier] = set(option_ids)
                for option in offered:
                    if question.get('slot') == 'metric':
                        if _string(option.get('value')) not in semantic.get((source.workspace, 'metric'), set()):
                            raise ValueError('invalid_contract: clarification metric absent')
                    elif question.get('slot') == 'time':
                        value = _mapping(option.get('value'))
                        if _string(value.get('field_dimension_id')) not in semantic.get((source.workspace, 'dimension'), set()):
                            raise ValueError('invalid_contract: clarification time dimension absent')
                    elif question.get('slot') == 'display' and option.get('value') not in ('number', 'table', 'bar', 'line'):
                        raise ValueError('invalid_contract: clarification display unsupported')
            consumed: set[str] = set()
            for raw in _array(source.data.get('answered')):
                answer = _mapping(raw)
                question = _string(answer.get('question_id'))
                if question in consumed or answer.get('option_id') not in options.get(question, set()):
                    raise ValueError('invalid_contract: clarification answer was not offered')
                consumed.add(question)
        elif source.kind == 'query_ir':
            fields = {'value', *(_string(v) for v in _array(source.data.get('dimension_ids')))}
            if any(_mapping(order).get('field_id') not in fields for order in _array(source.data.get('order_by'))):
                raise ValueError('invalid_bindings: query order field not projected')
            plan = resolve(source, 'governed_plan', _string(source.data.get('plan_id')))
            if (_mapping(plan.data.get('pins')).get('source_snapshot_id') != source.data.get('source_snapshot_id')
                    or source.identifier not in _array(plan.data.get('query_ids'))):
                raise ValueError('invalid_contract: query pinned source/plan mismatch')
        elif source.kind == 'query_evidence':
            query = resolve(source, 'query_ir', _string(source.data.get('query_id')))
            plan = resolve(source, 'governed_plan', _string(source.data.get('plan_id')))
            if query.data.get('plan_id') != source.data.get('plan_id') or plan.data.get('pins') != source.data.get('pins'):
                raise ValueError('invalid_bindings: evidence plan/pins mismatch')
            bundles = [node for node in nodes.values() if node.workspace == source.workspace and
                       node.kind == 'execution_bundle' and node.data.get('query_id') == source.data.get('query_id')]
            parameter_names = [_string(v) for v in _array(source.data.get('parameter_names'))]
            if len(set(parameter_names)) != len(parameter_names):
                raise ValueError('invalid_bindings: duplicate evidence parameter name')
            if bundles:
                expected = [_string(_mapping(parameter).get('name'))
                            for parameter in _array(bundles[0].data.get('parameters'))]
                if parameter_names != expected or source.data.get('ast_hash') != bundles[0].data.get('ast_hash'):
                    raise ValueError('invalid_bindings: evidence parameter/AST provenance mismatch')
        elif source.kind == 'result_envelope':
            execution = resolve(source, 'execution_record', _string(source.data.get('execution_id')))
            if (execution.data.get('state') != 'completed' or execution.data.get('result_id') != source.identifier
                    or any(execution.data.get(key) != source.data.get(key) for key in
                           ('query_id', 'pins', 'data_revision', 'authorization_fingerprint'))):
                raise ValueError('invalid_bindings: result/execution provenance mismatch')
            pins = _mapping(source.data.get('pins'))
            snapshot = resolve(source, 'source_snapshot', _string(pins.get('source_snapshot_id')))
            if snapshot.data.get('data_revision') != source.data.get('data_revision'):
                raise ValueError('invalid_bindings: result data revision mismatch')
            columns = [_mapping(col) for col in _array(source.data.get('columns'))]
            field_ids = [_string(column.get('field_id')) for column in columns]
            rows = _array(source.data.get('rows'))
            if len(set(field_ids)) != len(field_ids) or source.data.get('row_count') != len(rows):
                raise ValueError('invalid_bindings: result columns/row count mismatch')
            if any(len(_array(row)) != len(columns) for row in rows):
                raise ValueError('invalid_bindings: result row width mismatch')
            quality: set[tuple[int, str]] = set()
            for raw in _array(source.data.get('cell_quality')):
                cell = _mapping(raw)
                row = cell.get('row_index')
                field = _string(cell.get('field_id'))
                if type(row) is not int or row < 0 or row >= len(rows) or field not in field_ids:
                    raise ValueError('invalid_bindings: quality cell does not exist')
                key = row, field
                if key in quality:
                    raise ValueError('invalid_bindings: duplicate cell quality reference')
                quality.add(key)
            if any((index, 'value') not in quality for index in range(len(rows)) if 'value' in field_ids):
                raise ValueError('invalid_bindings: metric cell quality missing')
        elif source.kind == 'fact_set':
            result = resolve(source, 'result_envelope', _string(source.data.get('result_id')))
            columns = [_string(_mapping(col).get('field_id')) for col in _array(result.data.get('columns'))]
            rows = _array(result.data.get('rows'))
            if source.data.get('completeness') != result.data.get('completeness'):
                raise ValueError('invalid_bindings: fact/result completeness mismatch')
            for raw in _array(source.data.get('facts')):
                fact = _mapping(raw)
                row = fact.get('row_index')
                field = _string(fact.get('field_id'))
                if type(row) is not int or row < 0 or row >= len(rows) or field not in columns:
                    raise ValueError('invalid_bindings: fact cell missing')
                value = _array(rows[row])[columns.index(field)]
                complete = any(_mapping(cell).get('row_index') == row and _mapping(cell).get('field_id') == field
                               and _mapping(cell).get('status') == 'complete'
                               for cell in _array(result.data.get('cell_quality')))
                unit = _mapping(_array(result.data.get('columns'))[columns.index(field)]).get('unit')
                if (not complete or canonical_json(value) != canonical_json(fact.get('value'))
                        or fact.get('unit') != unit):
                    raise ValueError('invalid_bindings: fact cell value/quality mismatch')
        elif source.kind == 'run_binding':
            _validate_binding(source, resolve)
        elif source.kind == 'dashboard_document':
            anchors = [_string(v) for v in _array(source.data.get('query_ids'))]
            widgets = [_mapping(widget) for widget in _array(source.data.get('widgets'))]
            identifiers = [_string(widget.get('widget_id')) for widget in widgets]
            if len(set(identifiers)) != len(identifiers) or len(set(anchors)) != len(anchors):
                raise ValueError('invalid_bindings: duplicate document query/widget')
            for widget in widgets:
                anchor = _string(widget.get('query_id'))
                if anchor not in anchors:
                    raise ValueError('invalid_bindings: widget query anchor not in document')
                results = [node for node in nodes.values() if node.workspace == source.workspace
                           and node.kind == 'result_envelope' and node.data.get('query_id') == anchor]
                for result in results:
                    _validate_widget(widget, result.data)
        elif source.kind == 'edit_proposal':
            version = resolve(source, 'document_version', _string(source.data.get('base_version_id')))
            if version.data.get('dashboard_id') != source.data.get('dashboard_id'):
                raise ValueError('invalid_bindings: edit version belongs to different dashboard')
            document = _mapping(version.data.get('document_snapshot'))
            if not any(_mapping(widget).get('widget_id') == source.data.get('target_widget_id')
                       for widget in _array(document.get('widgets'))):
                raise ValueError('invalid_bindings: edit widget not present')
        elif source.kind == 'task_event':
            job = resolve(source, 'job_snapshot', _string(source.data.get('job_id')))
            seq, last_seq = source.data.get('seq'), job.data.get('last_seq')
            if (source.data.get('request_id') != job.data.get('request_id')
                    or type(seq) is not int or type(last_seq) is not int or seq > last_seq):
                raise ValueError('invalid_contract: event job/request/sequence mismatch')
            if seq == last_seq and source.data.get('state') != job.data.get('state'):
                raise ValueError('invalid_contract: last event disagrees with job state')


def _validate_binding(source: _Node, resolve: 'Resolver') -> None:
    version = resolve(source, 'document_version', _string(source.data.get('version_id')))
    if version.data.get('dashboard_id') != source.data.get('dashboard_id'):
        raise ValueError('invalid_bindings: binding document version mismatch')
    document = _mapping(version.data.get('document_snapshot'))
    widgets = {_string(_mapping(widget).get('widget_id')): _mapping(widget)
               for widget in _array(document.get('widgets'))}
    entries = [_mapping(value) for value in _array(source.data.get('entries'))]
    identifiers = [_string(entry.get('widget_id')) for entry in entries]
    if len(set(identifiers)) != len(identifiers) or set(identifiers) != set(widgets):
        raise ValueError('invalid_bindings: binding must cover each widget exactly once')
    revision = source.data.get('revision')
    base = source.data.get('base_binding_revision')
    if type(revision) is not int or type(base) is not int or revision != base + 1:
        raise ValueError('run_binding_conflict: binding revision sequence mismatch')
    for entry in entries:
        widget = widgets[_string(entry.get('widget_id'))]
        if entry.get('document_query_id') != widget.get('query_id'):
            raise ValueError('invalid_bindings: document query anchor mismatch')
        recipe = resolve(source, 'query_recipe', _string(entry.get('recipe_id')))
        result = resolve(source, 'result_envelope', _string(entry.get('result_id')))
        facts = resolve(source, 'fact_set', _string(entry.get('fact_set_id')))
        evidence = resolve(source, 'query_evidence', _string(entry.get('evidence_id')))
        query = resolve(source, 'query_ir', _string(entry.get('query_id')))
        if (recipe.data.get('document_query_id') != entry.get('document_query_id')
                or facts.data.get('result_id') != entry.get('result_id')
                or query.data.get('plan_id') != entry.get('plan_id')):
            raise ValueError('invalid_bindings: recipe/query/fact binding mismatch')
        for key in ('query_id', 'execution_id', 'pins', 'data_revision'):
            if result.data.get(key) != entry.get(key):
                raise ValueError('invalid_bindings: result binding mismatch')
        if (evidence.data.get('query_id') != entry.get('query_id')
                or evidence.data.get('plan_id') != entry.get('plan_id')
                or evidence.data.get('pins') != entry.get('pins')
                or result.data.get('authorization_fingerprint') != source.data.get('authorization_fingerprint')):
            raise ValueError('invalid_bindings: evidence/authorization binding mismatch')
        validate_pins(_mapping(entry.get('pins')))
        _validate_widget(widget, result.data)


def _validate_widget(widget: Mapping[str, JSONValue], result: Mapping[str, JSONValue]) -> None:
    columns = [_mapping(raw) for raw in _array(result.get('columns'))]
    fields = {_string(col.get('field_id')): col for col in columns}
    bindings = [_mapping(raw) for raw in _array(widget.get('bindings'))]
    pairs = [(_string(binding.get('role')), _string(binding.get('field_id'))) for binding in bindings]
    if len(set(pairs)) != len(pairs) or any(field not in fields for _, field in pairs):
        raise ValueError('invalid_bindings: duplicate/missing widget result field')
    kind = widget.get('type')
    if kind == 'number':
        if pairs != [('value', 'value')] or len(_array(result.get('rows'))) != 1:
            raise ValueError('invalid_bindings: scalar number requires one value cell')
        if fields['value'].get('logical_type') not in ('integer', 'decimal'):
            raise ValueError('invalid_bindings: number requires numeric result')
    elif kind == 'table':
        if pairs != [('detail', _string(column.get('field_id'))) for column in columns]:
            raise ValueError('invalid_bindings: table details must follow result column order')
    elif kind in ('bar', 'line'):
        by_role = {role: field for role, field in pairs}
        if len(pairs) != 2 or set(by_role) != {'x', 'y'} or by_role['y'] != 'value':
            raise ValueError('invalid_bindings: chart requires unique x/y value binding')
        allowed = ('date', 'datetime') if kind == 'line' else ('string', 'date')
        if (fields[by_role['x']].get('logical_type') not in allowed
                or fields['value'].get('logical_type') not in ('integer', 'decimal')):
            raise ValueError('invalid_bindings: chart column types incompatible')
        if kind == 'line':
            index = [_string(col.get('field_id')) for col in columns].index(by_role['x'])
            values = [_string(_array(row)[index]) for row in _array(result.get('rows'))]
            ordered: list[tuple[date, Decimal]]
            try:
                if fields[by_role['x']].get('logical_type') == 'datetime':
                    # Shared exact Instant order; local import avoids a module cycle.
                    from .semantics import instant_order_key
                    ordered = [instant_order_key(value) for value in values]
                else:
                    ordered = [(date.fromisoformat(value), Decimal(0)) for value in values]
            except ValueError as error:
                raise ValueError('invalid_bindings: invalid line x temporal value') from error
            if any(left >= right for left, right in zip(ordered, ordered[1:])):
                raise ValueError('invalid_bindings: line x must strictly increase')
    else:
        raise ValueError('unsupported_display: unknown widget type')


# Callable describes the one explicit graph lookup, never an untyped payload.
Resolver = Callable[[_Node, str, str], _Node]


def check(objects: list[JSONObject]) -> None:
    """Explicit consumer alias for the frozen graph check operation."""
    validate_graph(objects)
