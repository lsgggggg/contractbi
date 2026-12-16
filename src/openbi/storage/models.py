"""storage owns the complete twelve-table SQLite metadata registry."""
from sqlalchemy import (MetaData, Table, Column, String, Integer, Text,
                        ForeignKeyConstraint, UniqueConstraint, CheckConstraint)

metadata = MetaData()
workspaces = Table('workspaces', metadata,
    Column('workspace_id', String, primary_key=True), Column('label', Text, nullable=False),
    Column('kind', String, nullable=False), Column('owner_actor_id', String, nullable=False),
    Column('policy_version', Integer, nullable=False), Column('active_catalog_id', String),
    CheckConstraint("kind IN ('private','synthetic_demo')"), CheckConstraint('policy_version >= 1'))
sessions = Table('sessions', metadata,
    Column('session_id', String, primary_key=True), Column('actor_id', String, nullable=False),
    Column('workspace_id', String), Column('identity_mode', String, nullable=False),
    Column('auth_version', Integer, nullable=False), Column('token_hash', String, nullable=False, unique=True),
    Column('csrf_hash', String, nullable=False), Column('expires_at', String, nullable=False),
    Column('revoked', Integer, nullable=False, default=0),
    CheckConstraint("identity_mode IN ('local_owner','synthetic')"), CheckConstraint('auth_version >= 1'))
artifacts = Table('artifacts', metadata,
    Column('workspace_id', String, primary_key=True), Column('kind', String, primary_key=True),
    Column('artifact_id', String, primary_key=True), Column('schema_version', String, nullable=False),
    Column('content_hash', String, nullable=False), Column('file_hash', String, nullable=False),
    Column('storage_ref', String, nullable=False), Column('acl', Text, nullable=False),
    Column('available', Integer, nullable=False, default=1))

def index_table(name, number=False):
    fields = [Column('workspace_id', String, primary_key=True), Column('object_id', String, primary_key=True),
              Column('kind', String, nullable=False)]
    if number:
        fields.append(Column('version', Integer, nullable=False))
    constraints = [ForeignKeyConstraint(['workspace_id','kind','object_id'],
                    ['artifacts.workspace_id','artifacts.kind','artifacts.artifact_id'])]
    if number:
        constraints.append(UniqueConstraint('workspace_id','version'))
    return Table(name, metadata, *fields, *constraints)

policy_releases = index_table('policy_releases', True)
source_snapshots = index_table('source_snapshots')
catalog_releases = index_table('catalog_releases', True)
jobs = Table('jobs', metadata,
    Column('workspace_id', String, primary_key=True), Column('job_id', String, primary_key=True),
    Column('actor_id', String, nullable=False), Column('operation', String, nullable=False),
    Column('target_id', String, nullable=False), Column('version_id', String),
    Column('accepted_no', Integer, nullable=False), Column('snapshot', Text, nullable=False),
    Column('acl', Text, nullable=False), UniqueConstraint('workspace_id','accepted_no'))
job_events = Table('job_events', metadata,
    Column('workspace_id', String, primary_key=True), Column('job_id', String, primary_key=True),
    Column('seq', Integer, primary_key=True), Column('snapshot', Text, nullable=False),
    ForeignKeyConstraint(['workspace_id','job_id'], ['jobs.workspace_id','jobs.job_id']),
    CheckConstraint('seq >= 1'))
dashboards = Table('dashboards', metadata,
    Column('workspace_id', String, primary_key=True), Column('dashboard_id', String, primary_key=True),
    Column('head_version_id', String, nullable=False), Column('acl', Text, nullable=False),
    Column('binding_heads', Text, nullable=False))
document_versions = Table('document_versions', metadata,
    Column('workspace_id', String, primary_key=True), Column('version_id', String, primary_key=True),
    Column('dashboard_id', String, nullable=False), Column('kind', String, nullable=False),
    Column('ordinal', Integer, nullable=False), Column('acl', Text, nullable=False),
    ForeignKeyConstraint(['workspace_id','kind','version_id'],
                        ['artifacts.workspace_id','artifacts.kind','artifacts.artifact_id']),
    UniqueConstraint('workspace_id','dashboard_id','ordinal'))
query_recipes = Table('query_recipes', metadata,
    Column('workspace_id', String, primary_key=True), Column('recipe_id', String, primary_key=True),
    Column('kind', String, nullable=False), Column('document_query_id', String, nullable=False),
    ForeignKeyConstraint(['workspace_id','kind','recipe_id'],
                        ['artifacts.workspace_id','artifacts.kind','artifacts.artifact_id']))
idempotency_keys = Table('idempotency_keys', metadata,
    Column('workspace_id', String, primary_key=True), Column('actor_id', String, primary_key=True),
    Column('operation', String, primary_key=True), Column('target_id', String, primary_key=True),
    Column('key', String, primary_key=True), Column('body_hash', String, nullable=False),
    Column('job_id', String, nullable=False),
    ForeignKeyConstraint(['workspace_id','job_id'], ['jobs.workspace_id','jobs.job_id']))
SCHEMA_VERSION = 1
