"""Frozen first-phase operator capabilities; no implicit fallback."""
SUPPORTED = {'flow': ('sum',), 'snapshot': ('period_end',), 'row_count': ('count',)}
COMPILER_VERSION = '0.1.0'
RENDERER_VERSION = '0.1.0'
AST_NODES = frozenset({'Select', 'Column', 'Identifier', 'Table', 'From', 'Where',
    'And', 'EQ', 'GTE', 'LTE', 'In', 'Placeholder', 'Literal', 'Null', 'Star',
    'Count', 'Sum', 'Case', 'If', 'NEQ', 'Or', 'Alias', 'Group', 'Order', 'Ordered',
    'Limit', 'With', 'CTE', 'TableAlias', 'Distinct', 'Subquery', 'Not', 'Exists',
    'Union', 'Is', 'Sub'})
