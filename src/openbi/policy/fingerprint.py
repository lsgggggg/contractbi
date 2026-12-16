"""Fingerprints bind current identity, action, complete dependencies and row scope."""
from openbi.domain.hashing import canonical_json, digest

def permission_fingerprint(workspace, actor, auth_version, policy_version, policy_hash):
    return digest('openbi-permission-v1',[canonical_json(dict(workspace_id=workspace,actor_id=actor,
        auth_version=auth_version,policy_version=policy_version,policy_hash=policy_hash))])

def query_fingerprint(context, metric_id, dependencies, predicates, action='query'):
    return digest('openbi-authorization-v1',[canonical_json(dict(workspace_id=context.workspace_id,
        actor_id=context.actor_id,auth_version=context.auth_version,policy_version=context.policy_version,
        action=action,metric_id=metric_id,dependency_columns=sorted(set(dependencies)),
        row_predicates=[p.model_dump(mode='json') for p in predicates]))])
