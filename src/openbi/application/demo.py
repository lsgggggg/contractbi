"""The offline energy showcase and its fixed, non-administrative personas."""
from dataclasses import asdict, dataclass

from openbi.domain.contracts import PolicyRelease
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
