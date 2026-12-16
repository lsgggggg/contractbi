import { expect, test } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { SourceDrawer } from '../../features/sources/SourceDrawer';
import { catalog, view } from './fixtures';

test('source drawer shows only authorized contract, quality, and provenance fields', () => {
  const current = view();
  current.evidence = [{ ...current.evidence[0], explanation_codes: ['exact_period_end'],
    sql_template: 'SELECT private_table', metric_ids: ['m_meter_end'] }];
  current.results[0].columns[0].label = 'Closing Meter';
  current.results[0].columns[0].unit = 'kWh';
  Object.assign(current.results[0].completeness,
    { status: 'incomplete', missing_cells: 1, observed_entities: 5, expected_entities: 6 });
  current.version.parent_version_id = 'previous_version';
  const html = renderToStaticMarkup(<SourceDrawer view={current} catalog={catalog} locale="zh-CN" close={() => {}}/>);
  for (const value of ['期末电表读数', '只取指定期末日', 'DuckDB', '5 / 6', 'previous_version', 'redacted: true',
    current.evidence[0].ast_hash, current.results[0].data_revision]) expect(html).toContain(value);
  expect(html).not.toMatch(/private_table|Delivered parcels/);
});
