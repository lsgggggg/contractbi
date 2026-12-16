"""Explicit application/runtime imports for renderer assertions; no browser substitute."""
from collections.abc import Sequence

from openbi.domain.contracts import DocumentVersion, JsonScalar, ResultEnvelope
from openbi.presentation.render_rules import RenderedWidget


def assert_renderer(rendered: RenderedWidget, *, result: ResultEnvelope,
                    field_ids: Sequence[str], display_rows: Sequence[Sequence[JsonScalar]],
                    status: str) -> None:
    """Compare literal expected values as well as the actual result provenance."""
    assert rendered.result_id == result.object_id
    assert rendered.query_id == result.query_id
    assert rendered.execution_id == result.execution_id
    assert tuple(c.field_id for c in rendered.columns) == tuple(field_ids)
    assert tuple(tuple(c.display_value for c in row) for row in rendered.rows) == tuple(map(tuple, display_rows))
    assert rendered.completeness == result.completeness
    assert rendered.completeness.status == status
    assert rendered.connect_nulls is False
    indices = [[c.field_id for c in result.columns].index(f) for f in field_ids]
    assert tuple(tuple(c.raw_value for c in row) for row in rendered.rows) == tuple(
        tuple(row[i] for i in indices) for row in result.rows)
    assert tuple(c.unit for c in rendered.columns) == tuple(result.columns[i].unit for i in indices)


def assert_presentation_edit(before: DocumentVersion, after: DocumentVersion) -> None:
    assert after.object_id != before.object_id
    assert after.parent_version_id == after.base_version_id == before.object_id
    assert after.dashboard_id == before.dashboard_id
    assert after.recipe_plan_ids == before.recipe_plan_ids
    assert after.document_snapshot.query_ids == before.document_snapshot.query_ids
    assert after.document_snapshot.catalog_release_id == before.document_snapshot.catalog_release_id
    assert after.document_snapshot.renderer_version == before.document_snapshot.renderer_version
    for old, new in zip(before.document_snapshot.widgets, after.document_snapshot.widgets, strict=True):
        assert old.widget_id == new.widget_id
        assert old.query_id == new.query_id
        assert old.grid == new.grid


def assert_chart_gaps(rendered: RenderedWidget, *, missing_rows: Sequence[int]) -> None:
    assert rendered.display in ('bar', 'line')
    y = 1
    assert [i for i, row in enumerate(rendered.rows) if row[y].display_value is None] == list(missing_rows)
    assert all(rendered.rows[i][y].text and rendered.rows[i][y].quality != 'complete' for i in missing_rows)
    assert rendered.connect_nulls is False
