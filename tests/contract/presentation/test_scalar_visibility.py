"""Scalar quality contract shared by the server and browser renderers."""
import pytest

from openbi.presentation.render_rules import render_widget
from tests.fixtures.workbench.scenarios import document_fixture, success


@pytest.mark.parametrize('status', ['incomplete', 'coverage_unknown', 'truncated'])
@pytest.mark.parametrize('locale', ['zh-CN', 'en'])
def test_untrusted_scalar_retains_audit_value_but_never_displays_it(status, locale):
    document, result = document_fixture(status=status, rows=[['9007199254740993.000001']])
    rendered = success(render_widget(document.widgets[0], result, locale))
    cell = rendered.rows[0][0]
    assert cell.raw_value == '9007199254740993.000001'
    assert cell.display_value is None
    assert cell.state == status
    assert cell.text and '9007199254740993' not in cell.text


@pytest.mark.parametrize('status', ['complete', 'empty'])
def test_authorized_zero_count_is_not_confused_with_missing(status):
    document, result = document_fixture(status=status, logical_type='integer', rows=[[0]])
    rendered = success(render_widget(document.widgets[0], result, 'en'))
    assert rendered.rows[0][0].display_value == 0
    assert rendered.rows[0][0].text == '0'
