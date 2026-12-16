"""Relative links to registered, authorized surfaces only."""
from dataclasses import dataclass
from urllib.parse import quote
from pydantic import TypeAdapter
from openbi.domain.contracts import ID, JobSnapshot


@dataclass(frozen=True)
class TraceLinks:
    job: str
    events: str
    results: tuple[str, ...]
    facts: str | None
    dashboard: str | None


def trace_links(snapshot: JobSnapshot) -> TraceLinks:
    validate = TypeAdapter(ID).validate_python
    root = '/api/v1/workspaces/' + quote(validate(snapshot.workspace_id), safe='')
    job = root + '/jobs/' + quote(validate(snapshot.object_id), safe='')
    outputs = snapshot.outputs
    return TraceLinks(job, job + '/events', tuple(root + '/results/' + validate(i)
        for i in outputs.result_ids), root + '/facts/' + validate(outputs.fact_set_id)
        if outputs.fact_set_id else None, root + '/dashboards/' + validate(outputs.document_id)
        if outputs.document_id else None)
