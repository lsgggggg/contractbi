"""DuckDB reparse with an explicit closed node set and stable AST digest."""
import sqlglot
from openbi.domain.hashing import bytes_hash
from openbi.storage.errors import StateError
from .capabilities import AST_NODES


def parse(sql):
    try:
        statements = sqlglot.parse(sql, read='duckdb')
        if len(statements) != 1 or statements[0] is None:
            raise ValueError('one statement')
        tree = statements[0]
        if type(tree).__name__ not in {'Select', 'Union'}:
            raise ValueError('read query')
        for node in tree.walk():
            if type(node).__name__ not in AST_NODES or node.comments:
                raise ValueError('closed AST')
        return tree
    except (ValueError, sqlglot.errors.ParseError, sqlglot.errors.TokenError):
        raise StateError('unsafe_sql') from None


def ast_hash(sql):
    return bytes_hash(parse(sql).sql(dialect='duckdb', normalize=True).encode('utf-8'))


def equivalent(actual, expected):
    if parse(actual) != parse(expected):
        raise StateError('unsafe_sql')
