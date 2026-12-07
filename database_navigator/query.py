# Copyright (C) 2026 vkocubinsky
# SPDX-License-Identifier: GPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""PostgreSQL query construction, display SQL, and table and row-key validation."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import re

from .metadata_models import Table, TableRef
from .relationships import NavigationLink
from .sql_lex import quoted_regions


__all__ = [
    "Query", "QueryGenerator", "sql_literal", "validate_limit", "parse_table", "column_values", "primary_key_values",
    "derived_reference", "base_table_for_query", "postgres_identifier", "qualified_table",
]


# PostgreSQL 18 keywords that cannot be ordinary table/column names (ColId):
# RESERVED_KEYWORD and TYPE_FUNC_NAME_KEYWORD. Keep validation offline and pure.
# https://github.com/postgres/postgres/blob/REL_18_STABLE/src/include/parser/kwlist.h


_POSTGRES_QUOTED_NAMES = frozenset('''
all analyse analyze and any array as asc asymmetric authorization binary both case cast
check collate collation column concurrently constraint create cross current_catalog
current_date current_role current_schema current_time current_timestamp current_user
default deferrable desc distinct do else end except false fetch for foreign freeze from
full grant group having ilike in initially inner intersect into is isnull join lateral
leading left like limit localtime localtimestamp natural not notnull null offset on only or
order outer overlaps placing primary references returning right select session_user similar
some symmetric system_user table tablesample then to trailing true union unique user using
variadic verbose when where window with
'''.split())


def postgres_identifier(name):
    """Generate bare identifiers only; never silently fold case or splice SQL."""
    if (not isinstance(name, str) or not re.fullmatch(r'[a-z_][a-z0-9_$]*', name)
            or name in _POSTGRES_QUOTED_NAMES):
        raise ValueError(f"Generated PostgreSQL SQL requires an unquoted lowercase identifier: {name!r}.")
    return name


def qualified_table(table, schema=None):
    return (f'{postgres_identifier(schema)}.{postgres_identifier(table)}'
            if schema is not None else postgres_identifier(table))


@dataclass(frozen=True)
class Query:
    text: str
    statement: str
    parameters: tuple = ()
    table_ref: TableRef | None = None


def validate_limit(limit):
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 10000:
        raise ValueError("Row limit must be an integer between 1 and 10000.")


_IDENTIFIER = r'(?:"(?:[^"]|"")+"|\w[\w$]*)'
_TABLE = rf'{_IDENTIFIER}(?:\s*\.\s*{_IDENTIFIER})?'


def parse_table(name):
    """Parse SQL notation; only PostgreSQL folds unquoted identifiers."""
    if not re.fullmatch(_TABLE, name):
        raise ValueError('Use table or schema.table, with double quotes for special names.')
    parts = re.findall(_IDENTIFIER, name)
    parts = [part[1:-1].replace('""', '"') if part.startswith('"')
             else part.lower() for part in parts]
    return (parts[0], parts[1]) if len(parts) == 2 else (None, parts[0])


def column_values(names, columns, row):
    values = []
    for name in names:
        matches = [i for i, column in enumerate(columns) if column == name]
        if len(matches) != 1:
            raise ValueError(f"Query must return an unambiguous column named {name!r}.")
        values.append(row[matches[0]])
    return tuple(values)


def primary_key_values(key, columns, row):
    if not key:
        raise ValueError('This table has no declared primary key.')
    try:
        values = column_values(key, columns, row)
    except ValueError as exc:
        raise ValueError(f'{exc} Include all primary-key columns through Columns.') from None
    if any(value is None for value in values):
        raise ValueError('The selected row has a NULL primary-key value.')
    return values


def _editor_table_token(query):
    """Prefer an explicit override; otherwise infer from the first FROM table.

    This deliberately simple heuristic is not a SQL parser. Complex queries can
    supply -- derived: table_name. Never insert an annotation or change the SQL.
    """
    candidates = list(re.finditer(r"(?:^|[\r\n])[ \t]*(--)[ \t]*derived:([^\r\n]*)",
                                  query, re.IGNORECASE))
    if candidates:
        comments = {start for kind, start, _ in quoted_regions(query) if kind == 'comment'}
        overrides = [m[2].strip() for m in candidates if m.start(1) in comments]
        if len(overrides) > 1 or overrides == ['']:
            raise ValueError("Use exactly one nonempty -- derived: table_name comment.")
        if overrides:
            return overrides[0]
    match = re.search(rf'\bfrom\s+({_TABLE})', query, re.IGNORECASE)
    if match is None:
        raise ValueError("Cannot determine the base table. Add a -- derived: table_name comment.")
    return match[1]


def derived_reference(query):
    return parse_table(_editor_table_token(query))


def base_table_for_query(query):
    """Choose the browsing table without opening a connection or rewriting SQL."""
    if isinstance(query, Query):
        if query.table_ref is not None:
            return qualified_table(query.table_ref.name, query.table_ref.schema)
        query = query.statement
    schema, table = derived_reference(query)
    return qualified_table(table, schema)


def sql_literal(value):
    from psycopg import Error, sql

    try:
        return sql.Literal(value).as_string().strip()
    except Error as exc:
        raise ValueError(f"Cannot display this relationship key ({type(exc).__name__}).") from None


class QueryGenerator:
    """Generate bound queries from typed row values, column names, and sort terms; no I/O."""

    def _ref(self, table):
        return table.ref if isinstance(table, Table) else table

    def _options(self, columns, order):
        if isinstance(columns, str) or isinstance(order, str):
            raise ValueError('Supply a sequence of column names and a sequence of sort terms.')

        def render(name, seen):
            sql = postgres_identifier(name)
            if name in seen:
                raise ValueError('Choose each column only once.')
            seen.add(name)
            return sql

        projected = set()
        sorted_names = set()
        projection = ', '.join(render(name, projected) for name in columns) or '*'
        terms = []
        for name, direction in order:
            if direction not in ('ASC', 'DESC'):
                raise ValueError('Sort direction must be ASC or DESC.')
            terms.append(f'{render(name, sorted_names)} {direction}')
        return projection, ' order by ' + ', '.join(terms) if terms else ''

    def query_for_relationship(
        self, table: Table | TableRef, row: Mapping[str, object], link: NavigationLink, *,
        columns: Sequence[str], order: Sequence[tuple[str, str]], limit: int,
    ) -> Query:
        source = link.relationship.child_table if link.direction == 'parent' else link.relationship.parent_table
        if self._ref(table) != source:
            raise ValueError('Selected table does not match the relationship traversal.')
        values = column_values(link.selected_columns, tuple(row), tuple(row.values()))
        return self._query(link.ref, link.columns, values, columns, order, limit)

    def query_for_table(
        self, table: Table | TableRef, *,
        columns: Sequence[str], order: Sequence[tuple[str, str]], limit: int,
    ) -> Query:
        return self._query(self._ref(table), (), (), columns, order, limit)

    def query_for_primary_key(
        self, table: Table | TableRef, row: Mapping[str, object], primary_key: tuple[str, ...], *,
        columns: Sequence[str], order: Sequence[tuple[str, str]], limit: int,
    ) -> Query:
        ref = self._ref(table)
        values = primary_key_values(primary_key, tuple(row), tuple(row.values()))
        return self._query(ref, primary_key, values, columns, order, limit)

    def _query(self, ref, names, values, columns, order, limit):
        projection, ordering = self._options(columns, order)
        validate_limit(limit)
        table = qualified_table(ref.name, ref.schema)
        statement = f'SELECT {projection} FROM {table}'
        preview = f'select {projection}\nfrom {table}'
        if names:
            keys = tuple(postgres_identifier(name) for name in names)
            statement += ' WHERE ' + ' AND '.join(f'{key} = %s' for key in keys)
            preview += '\nwhere ' + ' and '.join(
                f'{key} = {sql_literal(value)}' for key, value in zip(keys, values))
        if ordering:
            preview += '\n' + ordering.lstrip()
        return Query(f'{preview}\nlimit {limit};', f'{statement}{ordering} LIMIT %s',
                     (*values, limit), ref)
