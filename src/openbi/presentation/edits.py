"""Pure immutable edit preparation. storage owns ACL recheck and atomic CAS commit."""
from __future__ import annotations

from typing import cast
from pydantic import ValidationError

from openbi.domain.contracts import (
    DashboardDocument, DashboardReadView, DocumentVersion, EditProposal, ID, Instant,
    ServiceResult,
)
from openbi.domain.contracts.auxiliary import Ok, Err
from openbi.domain.contracts.common import ErrorCode, Provenance
from openbi.domain.contracts.roots import Widget, Restyle
from openbi.domain.hashing import content_hash
from openbi.domain.semantics import ContractViolation, demand
from .bindings import automatic_bindings, checked, failure, json_value, validate_read_view, validate_bindings
from .layout import validate_layout


def apply_edit(view: DashboardReadView, proposal: EditProposal, *,
               current_head_id: ID, new_version_id: ID, created_by: ID,
               created_at: Instant) -> ServiceResult[DocumentVersion]:
    """Prepare a new version, preserving recipe/result anchors; execute nothing.

    current_head_id and view must originate from storage, not an untrusted client.
    This check does not replace storage's commit-time CAS and current-ACL validation.
    """
    validation = validate_read_view(view)
    if isinstance(validation, Err):
        return validation
    try:
        view, proposal = validation.value, checked(proposal)
        old = view.version
        demand(proposal.workspace_id == old.workspace_id and proposal.dashboard_id == old.dashboard_id,
               'edit target scope', 'access_denied')
        demand(proposal.base_version_id == old.object_id == current_head_id
               and new_version_id not in (old.object_id, old.parent_version_id),
               'edit base/head/new identity', 'version_conflict')
        demand(created_by == view.binding.actor_id, 'current authorized actor', 'access_denied')
        document = old.document_snapshot
        target = next((w for w in document.widgets if w.widget_id == proposal.target_widget_id), None)
        demand(target is not None, 'edit widget', 'invalid_bindings')
        values = target.model_dump(mode='json')
        entry = next(e for e in view.binding.entries if e.widget_id == target.widget_id)
        result = next(r for r in view.results if r.object_id == entry.result_id)
        if isinstance(proposal.action, Restyle):
            action = proposal.action.model_dump(mode='json')
            if 'title' in action:
                values['title'] = action['title']
            for field in ('color_token', 'show_labels'):
                if field in action:
                    values['style'][field] = action[field]
            display = action.get('display')
        else:
            display = 'table'
        if display is not None and display != target.type:
            values['type'] = display
            values['bindings'] = [binding.model_dump(mode='json')
                                  for binding in automatic_bindings(display, result)]
        replacement = Widget.model_validate(values)
        matrix = validate_bindings(replacement, result)
        if isinstance(matrix, Err):
            return matrix
        payload = document.model_dump(mode='json')
        payload['widgets'] = [(replacement if w.widget_id == target.widget_id else w).model_dump(mode='json')
                              for w in document.widgets]
        updated = DashboardDocument.model_validate(payload)
        layout = validate_layout(updated.widgets)
        if isinstance(layout, Err):
            return layout
        new = DocumentVersion(
            schema_version='openbi/document_version/v1', object_id=new_version_id,
            workspace_id=old.workspace_id,
            provenance=Provenance(origin='derived', producer='openbi.presentation',
                                  parents=[old.object_id, proposal.object_id]),
            dashboard_id=old.dashboard_id, parent_version_id=old.object_id,
            base_version_id=old.object_id, document_snapshot=updated,
            recipe_plan_ids=list(old.recipe_plan_ids), created_by=created_by,
            created_at=created_at, change_kind=proposal.action.kind,
            content_hash='sha256:' + '0' * 64)
        hashed = new.model_dump(mode='json')
        hashed['content_hash'] = content_hash('document_version', json_value(new))
        return Ok[DocumentVersion](kind='ok', value=DocumentVersion.model_validate(hashed))
    except ContractViolation as exc:
        return failure(cast(ErrorCode, exc.code))
    except (ValidationError, ValueError, TypeError, AttributeError, KeyError):
        return failure('invalid_contract')
