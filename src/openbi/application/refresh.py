"""Explicit immutable targets. Execution and source verification remain execution responsibilities."""
from dataclasses import dataclass
from openbi.domain.contracts import (AccessContext, CatalogRelease, SourceSnapshot, ContractRecord,
    QueryRecipe, RefreshRequest, DashboardReadView, VersionPins)
from openbi.domain.hashing import semantic_signature
from openbi.storage import Artifacts, Recipes
from openbi.storage.errors import StateError


@dataclass(frozen=True)
class RefreshSelection:
    catalog: CatalogRelease
    snapshot: SourceSnapshot
    recipe: QueryRecipe
    pins: VersionPins
    mode: str


def selected_signature(database, connection, catalog, snapshot, proposal):
    artifacts = Artifacts(database, connection)
    contracts = [artifacts.get(catalog.workspace_id, 'contract_record', identifier, ContractRecord)
                 for identifier in catalog.contract_ids]
    selected = [c for c in contracts if c.metric_id in proposal.metric_ids]
    if len(selected) != len(proposal.metric_ids) or any(c.confirmation != 'confirmed' for c in selected):
        raise StateError('stale_catalog')
    dimensions = set(proposal.dimension_ids) | {p.dimension_id for p in proposal.filters}
    for contract in selected:
        dimensions.update(contract.grain)
        dimensions.add(contract.time.dimension_id)
    field_types = {t.table_id + '.' + c.column_id: c.logical_type for t in snapshot.tables for c in t.columns}
    declared = [d for d in catalog.dimensions if d.dimension_id in dimensions]
    if len(declared) != len(dimensions):
        raise StateError('stale_catalog')
    return semantic_signature([c.model_dump(mode='json') for c in selected],
        [d.model_dump(mode='json') for d in declared], {}, field_types)


def select_refresh(database, context: AccessContext, view: DashboardReadView,
                   request: RefreshRequest) -> RefreshSelection:
    if request.base_version_id != view.version.object_id:
        raise StateError('version_conflict')
    if request.expected_binding_revision != view.binding_revision:
        raise StateError('run_binding_conflict')
    with database.transaction(write=False) as connection:
        artifacts = Artifacts(database, connection)
        if view.binding:
            identifiers = {e.recipe_id for e in view.binding.entries}
            if len(identifiers) != 1:
                raise StateError('unsupported_query_shape')
            recipe = Recipes(database, connection).get(context.workspace_id, next(iter(identifiers)))
            initial = view.binding.entries[0].pins
        else:
            # The immutable version references its initial plans, not a global latest result.
            from openbi.storage import models
            from sqlalchemy import select
            candidates = list(connection.execute(select(models.query_recipes.c.recipe_id).where(
                models.query_recipes.c.workspace_id == context.workspace_id,
                models.query_recipes.c.document_query_id.in_(view.version.document_snapshot.query_ids))).scalars())
            recipes = [Recipes(database, connection).get(context.workspace_id, i) for i in candidates]
            recipes = [r for r in recipes if r.initial_plan_id in view.version.recipe_plan_ids]
            if len(recipes) != 1:
                raise StateError('invalid_bindings')
            recipe, initial = recipes[0], recipes[0].initial_pins
        source_id, catalog_id = initial.source_snapshot_id, initial.catalog_release_id
        mode = 'same_snapshot'
        if request.target.kind == 'new_source':
            source_id, catalog_id = request.target.source_snapshot_id, request.target.catalog_release_id
            mode = 'new_source'
        catalog = artifacts.get(context.workspace_id, 'catalog_release', catalog_id, CatalogRelease)
        snapshot = artifacts.get(context.workspace_id, 'source_snapshot', source_id, SourceSnapshot)
        if catalog.status != 'published' or catalog.source_snapshot_id != snapshot.object_id:
            raise StateError('stale_catalog')
        if mode == 'new_source':
            old_catalog = artifacts.get(context.workspace_id, 'catalog_release', recipe.initial_pins.catalog_release_id, CatalogRelease)
            old_snapshot = artifacts.get(context.workspace_id, 'source_snapshot', recipe.initial_pins.source_snapshot_id, SourceSnapshot)
            if selected_signature(database, connection, old_catalog, old_snapshot, recipe.proposal) != selected_signature(
                    database, connection, catalog, snapshot, recipe.proposal):
                raise StateError('stale_catalog')
    pins = VersionPins(source_snapshot_id=source_id, catalog_release_id=catalog_id,
        policy_version=context.policy_version, compiler_version=initial.compiler_version,
        contract_schema_version=initial.contract_schema_version, renderer_version=initial.renderer_version)
    return RefreshSelection(catalog, snapshot, recipe, pins, mode)
