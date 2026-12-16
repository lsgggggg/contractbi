"""The offline energy showcase and its fixed, non-administrative personas."""
from dataclasses import asdict, dataclass

from openbi.domain.contracts import PolicyRelease, RequestProposal
from openbi.domain.hashing import content_hash

SHOWCASE = 'w_showcase'
DEFAULT_ACTOR = 'demo_editor'
RESTRICTED_ACTOR = 'demo_analyst'


@dataclass(frozen=True)
class Persona:
    actor_id: str
    name: dict[str, str]
    description: dict[str, str]
    actions: tuple[str, ...]
    metric_ids: tuple[str, ...]
    column_ids: tuple[str, ...]
    sites: tuple[str, ...]

    def grant(self):
        filters = [] if not self.sites else [
            {'dimension_id': 'd_site', 'op': 'in',
             'values': [{'type': 'string', 'value': site} for site in self.sites]}
        ]
        return {'actor_id': self.actor_id, 'actions': list(self.actions),
                'metric_ids': list(self.metric_ids), 'column_ids': list(self.column_ids),
                'row_filters': filters}

    def public(self):
        return {key: value for key, value in asdict(self).items() if key != 'column_ids'}


PERSONAS = (
    Persona(DEFAULT_ACTOR, {'zh-CN': '全量演示者', 'en': 'Full Demo'},
            {'zh-CN': '查询所有站点并编辑自己的看板。', 'en': 'Query all sites and edit your dashboards.'},
            ('edit', 'query', 'read'), ('m_meter_end', 'm_rows', 'm_used'),
            ('f_day', 'f_meter', 'f_meter_day', 'f_meter_site', 'f_report', 'f_site', 'f_used'), ()),
    Persona(RESTRICTED_ACTOR, {'zh-CN': '受限分析师', 'en': 'Restricted Analyst'},
            {'zh-CN': '只能查询北区两座站点的用电量，看板只读。', 'en': 'Query energy use for North-A and North-B with read-only dashboard access.'},
            ('query', 'read'), ('m_used',), ('f_day', 'f_report', 'f_site', 'f_used'), ('North-A', 'North-B')),
)
ACTORS = tuple(persona.actor_id for persona in PERSONAS)

PRESETS = [
    {'scenario_id': 'showcase_stations', 'mode': 'offline_scenario', 'metric_id': 'm_used',
     'title': {'zh-CN': '各站用电量', 'en': 'Energy use by station'},
     'description': {'zh-CN': '9 月已报用电量 · 切换角色比较站点范围',
                     'en': 'September’s reported usage · Compare roles'}},
    {'scenario_id': 'showcase_trend', 'mode': 'offline_scenario', 'metric_id': 'm_used',
     'title': {'zh-CN': '30 天用电趋势', 'en': '30-day energy trend'},
     'description': {'zh-CN': '日用电量 · 观察 9 月 15 日的缺测',
                     'en': 'Daily energy use · Look for the September 15 gap'}},
    {'scenario_id': 'showcase_closing', 'mode': 'offline_scenario', 'metric_id': 'm_meter_end',
     'title': {'zh-CN': '各站月末电表读数', 'en': 'Closing meter by station'},
     'description': {'zh-CN': '读取 9 月 30 日存量 · 核对站点覆盖',
                     'en': 'September 30 register · Check station coverage'}},
    {'scenario_id': 'showcase_total', 'mode': 'offline_scenario', 'metric_id': 'm_used',
     'title': {'zh-CN': '9 月已报用电合计', 'en': 'September total (reported usage)'},
     'description': {'zh-CN': '只汇总已报用电量 · 不补缺测值',
                     'en': 'Sum reported readings only · No imputation'}},
    {'scenario_id': 'showcase_matrix', 'mode': 'offline_scenario', 'metric_id': 'm_used',
     'title': {'zh-CN': '站点 × 日期用电矩阵', 'en': 'Station-day energy matrix'},
     'description': {'zh-CN': '保留缺测格 · 只显示当前角色获准站点',
                     'en': 'Keep missing cells · Authorized sites only'}},
    {'scenario_id': 'showcase_records', 'mode': 'offline_scenario', 'metric_id': 'm_rows',
     'title': {'zh-CN': '站点-日期总记录数', 'en': 'Station-day records'},
     'description': {'zh-CN': '包含用电缺测记录 · 不代表有效报送数',
                     'en': 'Includes missing energy readings · Not a count of valid reports'}},
]


def showcase_proposals():
    """Additional trusted inputs; the immutable sample pack stays upgrade-compatible."""
    return {scenario: RequestProposal.model_validate({
        'schema_version': 'openbi/request_proposal/v1', 'object_id': 'prop_' + scenario,
        'workspace_id': SHOWCASE,
        'provenance': {'origin': 'synthetic', 'producer': 'energy_showcase', 'parents': []},
        'intent': 'query', 'metric_ids': [metric], 'dimension_ids': dimensions, 'filters': [],
        'time': {'field_dimension_id': 'd_day', 'start': '2026-09-01', 'end': '2026-09-30',
                 'timezone': 'Asia/Shanghai'},
        'operator': operator, 'display': display, 'title': title,
    }) for scenario, metric, dimensions, operator, display, title in (
        ('showcase_matrix', 'm_used', ['d_site', 'd_day'], 'sum', 'table', 'Station-day energy matrix'),
        ('showcase_records', 'm_rows', [], 'count', 'number', 'Station-day records'),
    )}


DEFAULT_BOARD = [
    {'card_id': 'reported_total', 'scenario_id': 'showcase_total', 'metric_id': 'm_used',
     'span': {'w': 4}, 'default_variant': 'kpi',
     'title': {'zh-CN': '全月已报用电合计', 'en': 'Monthly reported energy use'},
     'subtitle': {'zh-CN': '9 月 · 仅汇总已报读数', 'en': 'September · Reported readings only'}},
    {'card_id': 'station_day_records', 'scenario_id': 'showcase_records', 'metric_id': 'm_rows',
     'span': {'w': 4}, 'default_variant': 'kpi',
     'title': {'zh-CN': '站点-日期总记录数', 'en': 'Station-day records'},
     'subtitle': {'zh-CN': '包含用电缺测记录', 'en': 'Includes missing energy readings'}},
    {'card_id': 'closing_coverage', 'scenario_id': 'showcase_closing', 'metric_id': 'm_meter_end',
     'span': {'w': 4}, 'default_variant': 'coverage_kpi',
     'title': {'zh-CN': '存量期末覆盖概览', 'en': 'Period-end coverage'},
     'subtitle': {'zh-CN': '9 月 30 日 · 已报 / 应报站点', 'en': 'September 30 · Observed / expected sites'}},
    {'card_id': 'station_usage', 'scenario_id': 'showcase_stations', 'metric_id': 'm_used',
     'span': {'w': 6}, 'default_variant': 'bar',
     'title': {'zh-CN': '各站用电量排行', 'en': 'Reported usage by station'},
     'subtitle': {'zh-CN': '仅已报用电量 · kWh', 'en': 'Reported readings only · kWh'}},
    {'card_id': 'daily_usage', 'scenario_id': 'showcase_trend', 'metric_id': 'm_used',
     'span': {'w': 6}, 'default_variant': 'area',
     'title': {'zh-CN': '30 天日用电趋势', 'en': '30-day energy trend'},
     'subtitle': {'zh-CN': '缺测保留断线', 'en': 'Missing observations remain gaps'}},
    {'card_id': 'station_day_matrix', 'scenario_id': 'showcase_matrix', 'metric_id': 'm_used',
     'span': {'w': 7}, 'default_variant': 'heatmap',
     'title': {'zh-CN': '站点 × 日期用电热力矩阵', 'en': 'Station-day energy matrix'},
     'subtitle': {'zh-CN': '缺测格独立标记 · 当前授权站点', 'en': 'Missing cells marked separately · Authorized sites'}},
    {'card_id': 'closing_registers', 'scenario_id': 'showcase_closing', 'metric_id': 'm_meter_end',
     'span': {'w': 5}, 'default_variant': 'hbar',
     'title': {'zh-CN': '各站月末电表读数（存量）', 'en': 'Closing meter registers (stock)'},
     'subtitle': {'zh-CN': '9 月 30 日 · 不作占比', 'en': 'September 30 · Not additive shares'}},
]


def showcase_policy(template, owner):
    owner_grants = []
    for grant in template['grants']:
        if grant['actor_id'] != owner:
            continue
        # The ordinary catalog approval chain requires query scope over the
        # contract dependencies in addition to private administrative access.
        actions = grant['actions']
        if actions == ['admin'] or 'query' in actions:
            owner_grants.append({**grant, 'actions': ['admin'] if actions == ['admin'] else ['query']})
    raw = {**template, 'workspace_id': SHOWCASE, 'object_id': 'policy_energy_showcase',
           'version': 2, 'grants': owner_grants + [persona.grant() for persona in PERSONAS]}
    raw['content_hash'] = content_hash('policy_release', raw)
    return PolicyRelease.model_validate(raw)
