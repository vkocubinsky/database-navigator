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

"""Read-only PostgreSQL data access and catalog discovery."""

from contextlib import contextmanager
import re
from typing import Literal

from .connection_settings import profile_conninfo
from .metadata_models import (Column, ConstraintDefinition, DescribedColumn, IndexDefinition, Relationship,
                              Table, TableDescription, TableDetails, TableRef, TableSummary)
from .query import sql_literal, validate_limit


__all__ = ["PostgreSQLDataAccess", "PostgreSQLError", "TableNotFoundError",
           "read_operation", "test_profile_connection", "postgres_primary_key", "postgres_foreign_keys", "sql_literal"]


def without_query_terminator(sql):
    """Remove one final SQL semicolon, preserving trailing comments and literals.

    This is a lexical scan, not statement validation. Stacked statements retain
    their internal separators and remain subject to the prepared-query wrapper.
    Leave unterminated quotes/comments untouched for PostgreSQL to diagnose.
    """
    sql = sql.rstrip()
    index = 0
    terminator = None
    while index < len(sql):
        if sql[index].isspace():
            index += 1
            continue
        if sql.startswith('--', index):
            end = re.search(r'[\r\n]', sql[index + 2:])
            index = len(sql) if end is None else index + 2 + end.end()
            continue
        if sql.startswith('/*', index):
            depth = 1
            index += 2
            while index < len(sql) and depth:
                if sql.startswith('/*', index):
                    depth += 1
                    index += 2
                elif sql.startswith('*/', index):
                    depth -= 1
                    index += 2
                else:
                    index += 1
            if depth:
                return sql
            continue
        terminator = index if sql[index] == ';' else None
        escaped = sql[index] in 'eE' and sql[index:index + 2].lower() == "e'"
        if sql[index] in "\"'" or escaped:
            if escaped:
                index += 1
            quote_char = sql[index]
            index += 1
            while index < len(sql):
                if escaped and sql[index] == '\\':
                    index += 2
                elif sql[index] == quote_char:
                    index += 1
                    if index < len(sql) and sql[index] == quote_char:
                        index += 1
                    else:
                        break
                else:
                    index += 1
            else:
                return sql
            continue
        dollar = re.match(r'\$(?:[^\W\d]\w*)?\$', sql[index:]) if sql[index] == '$' else None
        if dollar:
            delimiter = dollar[0]
            end = sql.find(delimiter, index + len(delimiter))
            if end < 0:
                return sql
            index = end + len(delimiter)
            continue
        # Consume identifiers as a whole: embedded $ is not a dollar quote,
        # and an identifier ending in E is not an escape-string prefix.
        identifier = re.match(r'[^\W\d][\w$]*', sql[index:])
        index += len(identifier[0]) if identifier else 1
    if terminator is not None:
        return sql[:terminator] + sql[terminator + 1:]
    return sql


class TableNotFoundError(LookupError):
    """The requested table does not exist in the schema or search path."""


class PostgreSQLError(RuntimeError):
    """A PostgreSQL error safe to display without connection credentials."""

    def __init__(self, *args, sqlstate=None):
        super().__init__(*args)
        self.sqlstate = sqlstate


_READ_OPTIONS = "-c default_transaction_read_only=on -c statement_timeout=5000 -c lock_timeout=2000"


def _read_connection_options(password):
    options = dict(autocommit=True, connect_timeout=5, options=_READ_OPTIONS)
    if password:
        if '\0' in password:
            raise ValueError('The password cannot contain NUL.')
        options['password'] = password
    return options


def test_profile_connection(conninfo, password=None):
    """Probe the proposed profile with a single short-lived read-only connection."""
    import psycopg

    conninfo = profile_conninfo(conninfo)
    with read_operation(), psycopg.connect(conninfo, **_read_connection_options(password)) as connection:
        connection.read_only = True
        connection.execute('SELECT 1').fetchone()


def _connection_pool(conninfo, password=None):
    try:
        import psycopg
        from psycopg_pool import ConnectionPool
    except ImportError:
        raise ValueError("Install the project requirements to enable PostgreSQL connection pooling.") from None

    class ReadOnlyConnection(psycopg.Connection):
        @classmethod
        def connect(cls, *args, **kwargs):
            # Pool maintenance logs connection failures. Keep credentials and
            # connection details out of those errors as well as the UI.
            try:
                connection = super().connect(*args, **kwargs)
                try:
                    connection.read_only = True
                except Exception:
                    connection.close()
                    raise
                return connection
            except psycopg.Error as exc:
                raise psycopg.OperationalError(f"Connection failed ({type(exc).__name__}).") from None

    return ConnectionPool(
        conninfo, connection_class=ReadOnlyConnection,
        kwargs=_read_connection_options(password),
        min_size=0, max_size=4, open=False, timeout=5,
        check=ConnectionPool.check_connection,
    )


@contextmanager
def read_operation():
    """Translate driver errors; autocommit ends each read's implicit transaction."""
    import psycopg
    from psycopg_pool import PoolTimeout

    try:
        yield
    except PoolTimeout:
        raise PostgreSQLError("Timed out waiting for a PostgreSQL connection. "
                              "Check connectivity, credentials, and database access.") from None
    except psycopg.Error as exc:
        raise PostgreSQLError(f"PostgreSQL query failed ({type(exc).__name__}).") from None


def postgres_primary_key(connection, table: str, schema: str | None = None) -> tuple[str, ...]:
    """Return declared primary-key columns; omitted schema follows search_path."""
    from psycopg.rows import tuple_row

    with connection.cursor(row_factory=tuple_row) as cursor:
        cursor.execute(
            """
            SELECT ARRAY(
                SELECT a.attname
                FROM pg_catalog.pg_constraint pk
                CROSS JOIN LATERAL unnest(pk.conkey) WITH ORDINALITY AS k(num, position)
                JOIN pg_catalog.pg_attribute a
                  ON a.attrelid = pk.conrelid AND a.attnum = k.num
                WHERE pk.conrelid = c.oid AND pk.contype = 'p'
                ORDER BY k.position)
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relname = %s AND c.relkind IN ('r', 'p', 'f', 'v', 'm')
              AND ((%s::text IS NULL AND pg_catalog.pg_table_is_visible(c.oid))
                   OR n.nspname = %s)
            """, (table, schema, schema),
        )
        found = cursor.fetchone()
        if found is None:
            raise TableNotFoundError(f"Table not found: {schema + '.' if schema else ''}{table}")
        return tuple(found[0])


def postgres_foreign_keys(connection, table: str, schema: str | None = None,
                          *, direction: Literal['parent', 'child'] = 'parent') -> list[Relationship]:
    """Read relationships leading to the selected table’s parents or children."""
    from psycopg.rows import tuple_row

    if direction not in ('parent', 'child'):
        raise ValueError('Unknown navigation direction.')
    with connection.cursor(row_factory=tuple_row) as cursor:
        cursor.execute(
            """
            SELECT c.oid
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relname = %s AND c.relkind IN ('r', 'p', 'f', 'v', 'm')
              AND ((%s::text IS NULL AND pg_catalog.pg_table_is_visible(c.oid))
                   OR n.nspname = %s)
            """, (table, schema, schema),
        )
        found = cursor.fetchone()
        if found is None:
            raise TableNotFoundError(f"Table not found: {schema + '.' if schema else ''}{table}")
        return _foreign_keys_by_oid(cursor, found[0], direction=direction)


def _foreign_keys_by_oid(cursor, oid: int, *, direction: Literal['parent', 'child']) -> list[Relationship]:
    # This fragment is selected internally, never supplied by the caller.
    relation_column = "confrelid" if direction == "child" else "conrelid"
    cursor.execute(
        f"""
        SELECT fk.conname, child_ns.nspname, child.relname,
               parent_ns.nspname, parent.relname,
               ARRAY(SELECT a.attname
                     FROM unnest(fk.conkey) WITH ORDINALITY AS k(num, position)
                     JOIN pg_catalog.pg_attribute a
                       ON a.attrelid = fk.conrelid AND a.attnum = k.num
                     ORDER BY k.position),
               ARRAY(SELECT a.attname
                     FROM unnest(fk.confkey) WITH ORDINALITY AS k(num, position)
                     JOIN pg_catalog.pg_attribute a
                       ON a.attrelid = fk.confrelid AND a.attnum = k.num
                     ORDER BY k.position)
        FROM pg_catalog.pg_constraint fk
        JOIN pg_catalog.pg_class child ON child.oid = fk.conrelid
        JOIN pg_catalog.pg_namespace child_ns ON child_ns.oid = child.relnamespace
        JOIN pg_catalog.pg_class parent ON parent.oid = fk.confrelid
        JOIN pg_catalog.pg_namespace parent_ns ON parent_ns.oid = parent.relnamespace
        WHERE fk.{relation_column} = %s AND fk.contype = 'f'
        ORDER BY fk.conname, fk.oid
        """, (oid,),
    )
    return [Relationship(
        parent_table=TableRef(parent_schema, parent_table),
        child_table=TableRef(child_schema, child_table),
        parent_key=tuple(parent_key),
        child_key=tuple(child_key),
        origin='database',
        name=name,
    ) for name, child_schema, child_table, parent_schema, parent_table, child_key, parent_key
        in cursor.fetchall()]


class PostgreSQLDataAccess:
    label = "PostgreSQL"

    def __init__(self, connection_string, *, password=None):
        self.pool = _connection_pool(connection_string, password)

    def close(self):
        self.pool.close()

    @contextmanager
    def connection(self):
        """Borrow a checked read-only connection for one operation."""
        with read_operation():
            self.pool.open()
            with self.pool.connection() as connection:
                yield connection

    def check_connection(self) -> str:
        """Verify the pool and return the database name reported by PostgreSQL."""
        with self.connection() as connection:
            return connection.execute('SELECT pg_catalog.current_database()').fetchone()[0]

    def list_tables(self) -> tuple[TableSummary, ...]:
        with self.connection() as connection, connection.cursor() as cursor:
            cursor.execute('''
                SELECT n.nspname, c.relname, c.relkind
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                WHERE c.relkind IN ('r', 'p', 'f', 'v', 'm')
                  AND n.nspname NOT LIKE 'pg!_%' ESCAPE '!'
                  AND n.nspname <> 'information_schema'
                ORDER BY n.nspname, c.relname
            ''')
            rows = cursor.fetchall()
        return tuple(TableSummary(TableRef(schema, name),
                                  {'v': 'view', 'm': 'materialized_view'}.get(kind, 'table'))
                     for schema, name, kind in rows)

    def resolve(self, name: str) -> TableRef:
        # to_regclass follows search_path for unqualified names.
        with self.connection() as connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT n.nspname, c.relname FROM pg_catalog.pg_class c "
                "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.oid = pg_catalog.to_regclass(%s) "
                "AND c.relkind IN ('r', 'p', 'f', 'v', 'm')", (name,))
            row = cursor.fetchone()
        if row is None:
            raise TableNotFoundError(f"Table not found: {name}")
        return TableRef(*row)

    def table(self, ref):
        with self.connection() as connection:
            table, _ = self._table_with_oid(connection, ref)
            return table

    @staticmethod
    def _table_with_oid(connection, ref: TableRef) -> tuple[Table, int]:
        with connection.cursor() as cursor:
            oid, kind = PostgreSQLDataAccess._relation(cursor, ref)
            cursor.execute('''
                SELECT a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod),
                       NOT a.attnotnull
                FROM pg_catalog.pg_attribute a
                WHERE a.attrelid = %s AND a.attnum > 0 AND NOT a.attisdropped
                ORDER BY a.attnum
            ''', (oid,))
            columns = tuple(Column(*row) for row in cursor.fetchall())
            primary = postgres_primary_key(connection, ref.name, ref.schema)
        table_kind = {'v': 'view', 'm': 'materialized_view'}.get(kind, 'table')
        return Table(ref, columns, primary, table_kind), oid

    @staticmethod
    def _relation(cursor, ref):
        cursor.execute('''
            SELECT c.oid, c.relkind
            FROM pg_catalog.pg_class c
            JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = %s AND c.relname = %s
              AND c.relkind IN ('r', 'p', 'f', 'v', 'm')
        ''', (ref.schema, ref.name))
        found = cursor.fetchone()
        if found is None:
            raise TableNotFoundError(f'Table not found: {ref.schema}.{ref.name}')
        return found

    def describe(self, table: Table) -> TableDescription:
        """Read the additional definitions for an already resolved table snapshot."""
        ref = table.ref
        with self.connection() as connection, connection.cursor() as cursor:
            oid, _ = self._relation(cursor, ref)
            cursor.execute('''
                SELECT a.attname,
                       pg_catalog.quote_ident(ns.nspname) || '.' || pg_catalog.quote_ident(coll.collname),
                       pg_catalog.pg_get_expr(d.adbin, d.adrelid),
                       pg_catalog.to_jsonb(a)->>'attidentity', pg_catalog.to_jsonb(a)->>'attgenerated'
                FROM pg_catalog.pg_attribute a
                LEFT JOIN pg_catalog.pg_collation coll ON coll.oid = a.attcollation
                LEFT JOIN pg_catalog.pg_namespace ns ON ns.oid = coll.collnamespace
                LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
                WHERE a.attrelid = %s AND a.attnum > 0 AND NOT a.attisdropped
                ORDER BY a.attnum
            ''', (oid,))
            attributes = cursor.fetchall()
            if tuple(row[0] for row in attributes) != tuple(column.name for column in table.columns):
                raise PostgreSQLError('Table columns changed. Reset cache to reload the description.')
            columns = tuple(DescribedColumn(column, collation, default, identity or '', generated or '')
                            for column, (_, collation, default, identity, generated)
                            in zip(table.columns, attributes, strict=True))

            cursor.execute('''
                SELECT idx.relname, am.amname, i.indisunique, con.conname, con.contype, i.indisvalid,
                       pg_catalog.pg_get_indexdef(i.indexrelid)
                FROM pg_catalog.pg_index i
                JOIN pg_catalog.pg_class idx ON idx.oid = i.indexrelid
                JOIN pg_catalog.pg_am am ON am.oid = idx.relam
                LEFT JOIN pg_catalog.pg_constraint con
                  ON con.conindid = i.indexrelid AND con.conrelid = i.indrelid
                 AND con.contype IN ('p', 'u', 'x')
                WHERE i.indrelid = %s
                ORDER BY i.indisprimary DESC, idx.relname
            ''', (oid,))
            indexes = tuple(IndexDefinition(*row) for row in cursor.fetchall())
            cursor.execute('''
                SELECT con.conname, con.contype, ns.nspname, rel.relname,
                       parent_ns.nspname, parent.relname, pg_catalog.pg_get_constraintdef(con.oid)
                FROM pg_catalog.pg_constraint con
                JOIN pg_catalog.pg_class rel ON rel.oid = con.conrelid
                JOIN pg_catalog.pg_namespace ns ON ns.oid = rel.relnamespace
                LEFT JOIN pg_catalog.pg_class parent ON parent.oid = con.confrelid
                LEFT JOIN pg_catalog.pg_namespace parent_ns ON parent_ns.oid = parent.relnamespace
                WHERE con.conrelid = %s OR (con.contype = 'f' AND con.confrelid = %s)
                ORDER BY ns.nspname, rel.relname, con.conname, con.oid
            ''', (oid, oid))
            constraints = tuple(
                ConstraintDefinition(name, kind, TableRef(schema, name_of_table),
                                     TableRef(parent_schema, parent) if parent is not None else None, definition)
                for name, kind, schema, name_of_table, parent_schema, parent, definition in cursor.fetchall())
        return TableDescription(table, columns, indexes, constraints)

    def details(self, ref: TableRef) -> TableDetails:
        with self.connection() as connection:
            table, oid = self._table_with_oid(connection, ref)
            with connection.cursor() as cursor:
                parents = _foreign_keys_by_oid(cursor, oid, direction='parent')
                children = _foreign_keys_by_oid(cursor, oid, direction='child')
            return TableDetails(table, tuple(parents), tuple(children))

    def source_attributes(self, oid):
        """Resolve the column numbers reported by libpq, including system columns."""
        with self.connection() as connection, connection.cursor() as cursor:
            cursor.execute("""
                SELECT n.nspname, c.relname, a.attnum, a.attname
                FROM pg_catalog.pg_class c
                JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
                WHERE c.oid = %s AND NOT a.attisdropped
                """, (oid,))
            rows = cursor.fetchall()
        if not rows:
            raise TableNotFoundError('The source table is no longer available.')
        schema, table, _, _ = rows[0]
        return TableRef(schema, table), {number: name for _, _, number, name in rows}

    def query(self, sql, limit, parameters=()):
        columns, rows, _ = self._read_query(sql, limit, parameters, origins=False)
        return columns, rows

    def query_with_origins(self, sql, limit, parameters=()):
        return self._read_query(sql, limit, parameters, origins=True)

    def _read_query(self, sql, limit, parameters, *, origins):
        from psycopg.errors import SyntaxError as PostgreSQLSyntaxError, UndefinedColumn

        validate_limit(limit)
        # A subquery accepts only row-producing SELECT/WITH/VALUES syntax, excludes
        # transaction/session commands and DML, and applies a server-side row cap.
        # Extended protocol (prepare=True) rejects stacked statements even without
        # bind parameters. READ ONLY is additionally enforced by PostgreSQL.
        sql = without_query_terminator(sql)
        bounded = f"SELECT * FROM (\n{sql}\n) AS navigator_result LIMIT {limit}"
        with self.connection() as connection, connection.cursor() as cursor:
            try:
                cursor.execute(bounded, parameters or None, prepare=True)
            except (PostgreSQLSyntaxError, UndefinedColumn) as exc:
                diag = exc.diag
                lines = [diag.message_primary or f"PostgreSQL query failed ({type(exc).__name__})."]
                if diag.message_detail:
                    lines.append(f"DETAIL: {diag.message_detail}")
                if diag.message_hint:
                    lines.append(f"HINT: {diag.message_hint}")
                raise PostgreSQLError('\n'.join(lines), sqlstate=exc.sqlstate) from None
            columns = tuple(item.name for item in cursor.description)
            result = cursor.pgresult
            sources = tuple((result.ftable(i), result.ftablecol(i)) for i in range(len(columns))) if origins else ()
            return columns, cursor.fetchmany(limit), sources
