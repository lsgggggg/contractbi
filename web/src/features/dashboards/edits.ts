import type { DashboardReadView, EditProposal, Widget, RefreshRequest } from '../../api/types';
import { localError } from '../../api/client';
export function editProposal(view: DashboardReadView, widget: Widget, action: EditProposal['action'], objectId: string): EditProposal {
  if (!view.binding || view.refresh.state === 'denied') throw localError('stale_authorization');
  return { schema_version: 'openbi/edit_proposal/v1', object_id: objectId,
    workspace_id: view.version.workspace_id, provenance: { origin: 'user', producer: 'openbi_web', parents: [view.version.object_id] },
    dashboard_id: view.version.dashboard_id, base_version_id: view.version.object_id, target_widget_id: widget.widget_id, action: { ...action } };
}
export function refreshProposal(view: DashboardReadView, target: RefreshRequest['target']): RefreshRequest {
  return { base_version_id: view.version.object_id, expected_binding_revision: view.binding_revision, target };
}
