"""Job transitions are explicit; a committed terminal state is immutable."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from .hashing import JSONValue

JobState = Literal['created', 'running', 'waiting_clarification', 'completed', 'failed', 'cancelled', 'interrupted']
TERMINAL_STATES = frozenset({'completed', 'failed', 'cancelled', 'interrupted'})
TRANSITIONS: dict[JobState, frozenset[str]] = {
    'created': frozenset({'running', 'cancelled', 'interrupted'}),
    'running': frozenset({'waiting_clarification', 'completed', 'failed', 'cancelled', 'interrupted'}),
    'waiting_clarification': frozenset({'running', 'cancelled', 'interrupted'}),
    'completed': frozenset(), 'failed': frozenset(),
    'cancelled': frozenset(), 'interrupted': frozenset(),
}


def validate_transition(before: JobState, after: JobState) -> None:
    if before not in TRANSITIONS or after not in TRANSITIONS:
        raise ValueError('invalid_contract: unknown job state')
    if after not in TRANSITIONS[before]:
        raise ValueError('version_conflict: illegal job transition or immutable terminal')


def transition(before: JobState, after: JobState) -> JobState:
    validate_transition(before, after)
    return after


def validate_job(snapshot: Mapping[str, JSONValue]) -> None:
    state = snapshot.get('state')
    outcome = snapshot.get('outcome')
    output_mode = snapshot.get('output_mode')
    if type(state) is not str or state not in TRANSITIONS:
        raise ValueError('invalid_contract: unknown job state')
    outputs = snapshot.get('outputs')
    if not isinstance(outputs, dict):
        raise ValueError('invalid_contract: job output references required')
    fields = {'plan_id', 'result_ids', 'fact_set_id', 'document_id', 'version_id', 'run_binding_id'}
    if set(outputs) != fields:
        raise ValueError('invalid_contract: strict OutputRefs fields')
    empty = all(value is None or value == [] for value in outputs.values())
    if state == 'completed':
        if outcome not in ('answered', 'denied', 'unsupported'):
            raise ValueError('invalid_contract: completed job outcome')
        if outcome != 'answered':
            if not empty:
                raise ValueError('invalid_contract: refused job has outputs')
            return
        if not outputs['plan_id'] or not outputs['result_ids'] or not outputs['fact_set_id']:
            raise ValueError('invalid_contract: answered job missing query evidence')
        if output_mode in ('dashboard', 'both'):
            if any(not outputs[key] for key in ('document_id', 'version_id', 'run_binding_id')):
                raise ValueError('invalid_contract: answered dashboard missing version/binding')
        elif output_mode == 'number':
            if any(outputs[key] is not None for key in ('document_id', 'version_id', 'run_binding_id')):
                raise ValueError('invalid_contract: number answer must not carry document')
        else:
            raise ValueError('invalid_contract: unknown output mode')
    elif state in ('cancelled', 'interrupted'):
        if outcome != state or not empty:
            raise ValueError('invalid_contract: interrupted/cancelled job outcome')
    elif state == 'failed':
        if outcome not in ('invalid', 'timeout') or not empty:
            raise ValueError('invalid_contract: failed job outcome/outputs')
    elif state == 'waiting_clarification':
        if outcome != 'clarification' or snapshot.get('clarification_id') is None or not empty:
            raise ValueError('invalid_contract: waiting clarification requires question reference')
    elif outcome is not None or not empty:
        raise ValueError('invalid_contract: active job must not publish outputs')


def validate_dag(nodes: Sequence[str], edges: Sequence[tuple[str, str]]) -> None:
    if len(set(nodes)) != len(nodes):
        raise ValueError('invalid_contract: duplicate DAG nodes')
    adjacency = {node: set() for node in nodes}
    indegrees = {node: 0 for node in nodes}
    for source, target in edges:
        if source not in adjacency or target not in adjacency:
            raise ValueError('invalid_contract: dangling DAG edge')
        if target in adjacency[source]:
            raise ValueError('invalid_contract: duplicate DAG edge')
        adjacency[source].add(target)
        indegrees[target] += 1
    ready = [node for node in nodes if indegrees[node] == 0]
    visited = 0
    while ready:
        source = ready.pop()
        visited += 1
        for target in adjacency[source]:
            indegrees[target] -= 1
            if indegrees[target] == 0:
                ready.append(target)
    if visited != len(nodes):
        raise ValueError('invalid_contract: cyclic query dependency graph')
