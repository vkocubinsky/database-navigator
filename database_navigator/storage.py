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

"""Local preferences and relationships, separate from read-only browsed databases."""

from collections import defaultdict
from contextlib import closing
from dataclasses import replace
from itertools import groupby
import os
import sqlite3

from .connection_settings import profile_conninfo
from .metadata_models import Relationship, TableRef
from .query import postgres_identifier
from .storage_models import NavigationDefault, StoredColumn, StoredOrder, StoredRelationship, TableSettings


__all__ = [
    "ApplicationStore",
    "DEFAULT_DATABASE",
    "validate_relationship",
    "validate_application_database",
]


DEFAULT_DATABASE = "database-navigator.sqlite"


# These existing tables identify their model by name. Relationship columns
# are owned by their relationship and already cascade on deletion.
_MODEL_TABLES = ('table_property', 'model_property', 'table_column', 'table_order',
                 'table_relationship_selection', 'model_relationship')


MODEL_RELATIONSHIP_INDEX = """
    CREATE UNIQUE INDEX IF NOT EXISTS model_relationship_model_id
    ON model_relationship (model, relationship_id)
"""

RELATIONSHIP_SELECTION_SCHEMA = """
    CREATE TABLE IF NOT EXISTS table_relationship_selection (
        model TEXT NOT NULL,
        schema_name TEXT NOT NULL,
        table_name TEXT NOT NULL,
        direction TEXT NOT NULL CHECK (direction IN ('parent', 'child')),
        relationship_type TEXT NOT NULL CHECK (relationship_type IN ('custom', 'pg')),
        relationship_id INTEGER,
        constraint_name TEXT,
        declaring_schema TEXT,
        declaring_table TEXT,
        PRIMARY KEY (model, schema_name, table_name, direction),
        FOREIGN KEY (model, relationship_id)
            REFERENCES model_relationship (model, relationship_id) ON DELETE CASCADE,
        CHECK (
            (relationship_type = 'custom' AND relationship_id IS NOT NULL AND constraint_name IS NULL)
            OR (relationship_type = 'pg' AND relationship_id IS NULL
                AND constraint_name IS NOT NULL AND constraint_name <> '')
        ),
        CHECK (
            (relationship_type = 'pg' AND direction = 'child'
                AND declaring_schema IS NOT NULL AND declaring_schema <> ''
                AND declaring_table IS NOT NULL AND declaring_table <> '')
            OR ((relationship_type = 'custom' OR direction = 'parent')
                AND declaring_schema IS NULL AND declaring_table IS NULL)
        )
    )
"""


_SELECTION_ROWS = """
SELECT s.schema_name, s.table_name, s.direction, s.relationship_type, s.relationship_id, s.constraint_name,
       coalesce(s.declaring_schema, r.child_schema), coalesce(s.declaring_table, r.child_table)
FROM table_relationship_selection s
LEFT JOIN model_relationship r USING (model, relationship_id)
WHERE s.model = ?
"""


def validate_relationship(key: Relationship) -> None:
    """Check PostgreSQL identifier rules for a typed mapping; intrinsic validation lives in metadata."""
    for ref, columns in ((key.child_table, key.child_key), (key.parent_table, key.parent_key)):
        for name in (ref.schema, ref.name, *columns):
            postgres_identifier(name)
        if len(set(columns)) != len(columns):
            raise ValueError('Relationship has duplicate columns.')


def _relationship_signature(key):
    return key.child_table, key.parent_table, key.child_key, key.parent_key


def validate_application_database(path):
    """Model settings must persist when the browser closes."""
    path = os.fsdecode(path)
    if not path or path == ':memory:' or '\0' in path:
        raise ValueError('The application database must be a persistent file path without NUL.')
    return path


class ApplicationStore:
    """Application storage for table/model properties and model relationships.

    Pass a local application database path, never a browsed database path.
    The default is database-navigator.sqlite in the current working directory.
    Each instance owns its connection and must be used on its creating thread.
    Use as a context manager or call close() explicitly.
    """

    def __init__(self, path=DEFAULT_DATABASE):
        self._connection = sqlite3.connect(validate_application_database(path))
        try:
            self._connection.execute('PRAGMA foreign_keys = ON')
            with self._connection:
                # Create the local storage schema atomically across connections.
                self._connection.execute('BEGIN IMMEDIATE')
                if self._connection.execute("""
                    SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name IN (
                        'table_properties', 'model_properties', 'table_columns', 'model_relationships',
                        'model_relationship_columns', 'table_navigation_defaults')
                """).fetchone():
                    raise ValueError('This application database uses the old relationship schema. '
                                     'Choose a fresh application database.')
                self._connection.execute("""
                    CREATE TABLE IF NOT EXISTS table_property (
                        model TEXT NOT NULL,
                        schema_name TEXT NOT NULL,
                        table_name TEXT NOT NULL,
                        property_name TEXT NOT NULL,
                        property_value TEXT NOT NULL,
                        PRIMARY KEY (model, schema_name, table_name, property_name)
                    )
                """)
                self._connection.execute("""
                    CREATE TABLE IF NOT EXISTS model_property (
                        model TEXT NOT NULL,
                        property_name TEXT NOT NULL,
                        property_value TEXT NOT NULL,
                        PRIMARY KEY (model, property_name)
                    )
                """)
                self._connection.execute("""
                    CREATE TABLE IF NOT EXISTS model_relationship (
                        model TEXT NOT NULL,
                        relationship_id INTEGER PRIMARY KEY AUTOINCREMENT CHECK (relationship_id > 0),
                        parent_schema TEXT NOT NULL,
                        parent_table TEXT NOT NULL,
                        child_schema TEXT NOT NULL,
                        child_table TEXT NOT NULL
                    )
                """)
                self._connection.execute("""
                    CREATE TABLE IF NOT EXISTS model_relationship_column (
                        relationship_id INTEGER NOT NULL
                            REFERENCES model_relationship(relationship_id) ON DELETE CASCADE,
                        position INTEGER NOT NULL CHECK (typeof(position) = 'integer' AND position >= 0),
                        parent_column TEXT NOT NULL,
                        child_column TEXT NOT NULL,
                        PRIMARY KEY (relationship_id, position),
                        UNIQUE (relationship_id, child_column),
                        UNIQUE (relationship_id, parent_column)
                    )
                """)
                if self._connection.execute("""
                    SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'table_navigation_default'
                """).fetchone():
                    raise ValueError('Run migration.py on the settings database to upgrade its remembered relationships.')
                self._connection.execute(MODEL_RELATIONSHIP_INDEX)
                self._connection.execute(RELATIONSHIP_SELECTION_SCHEMA)
                self._connection.execute("""
                    CREATE TABLE IF NOT EXISTS table_column (
                        model TEXT NOT NULL,
                        schema_name TEXT NOT NULL,
                        table_name TEXT NOT NULL,
                        column_name TEXT NOT NULL,
                        position INTEGER NOT NULL CHECK (typeof(position) = 'integer' AND position >= 0),
                        PRIMARY KEY (model, schema_name, table_name, column_name),
                        UNIQUE (model, schema_name, table_name, position)
                    )
                """)
                self._connection.execute("""
                    CREATE TABLE IF NOT EXISTS table_order (
                        model TEXT NOT NULL,
                        schema_name TEXT NOT NULL,
                        table_name TEXT NOT NULL,
                        column_name TEXT NOT NULL,
                        direction TEXT NOT NULL CHECK (direction IN ('ASC', 'DESC')),
                        position INTEGER NOT NULL CHECK (typeof(position) = 'integer' AND position >= 0),
                        PRIMARY KEY (model, schema_name, table_name, column_name),
                        UNIQUE (model, schema_name, table_name, position)
                    )
                """)
                self._initialize_models()
        except Exception:
            self._connection.close()
            raise

    def _initialize_models(self):
        db = self._connection
        first_install = db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='model'").fetchone() is None
        db.execute('CREATE TABLE IF NOT EXISTS model (model TEXT NOT NULL PRIMARY KEY)')
        db.execute("""CREATE TABLE IF NOT EXISTS application_property (
            property_name TEXT NOT NULL PRIMARY KEY, property_value TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS model_connection (
            model TEXT NOT NULL REFERENCES model(model) ON DELETE CASCADE,
            connection_name TEXT NOT NULL, conninfo TEXT NOT NULL,
            PRIMARY KEY (model, connection_name))""")
        if first_install:
            for table in _MODEL_TABLES:
                db.execute(f'INSERT OR IGNORE INTO model SELECT DISTINCT model FROM {table}')
                # Existing settings APIs also accept model names supplied directly.
                db.execute(f"""CREATE TRIGGER register_{table}_model AFTER INSERT ON {table}
                    BEGIN INSERT INTO model VALUES (NEW.model) ON CONFLICT DO NOTHING; END""")

    def remember_open_model(self, model):
        self._key(model)
        with self._connection as db:
            db.execute('INSERT OR IGNORE INTO model VALUES (?)', (model,))
            if self.last_model() != model:
                db.execute("DELETE FROM application_property WHERE property_name='last_connection'")
            db.execute("""INSERT INTO application_property VALUES ('last_model', ?)
                          ON CONFLICT(property_name) DO UPDATE SET property_value=excluded.property_value""", (model,))

    def last_model(self):
        row = self._connection.execute("SELECT property_value FROM application_property WHERE property_name='last_model'").fetchone()
        return row[0] if row else None

    def startup_connection(self):
        """Return the initial model and its last successfully opened profile."""
        with self._connection as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute("INSERT INTO model SELECT 'default' WHERE NOT EXISTS (SELECT 1 FROM model)")
            model = self.last_model()
            if not db.execute('SELECT 1 FROM model WHERE model=?', (model,)).fetchone():
                model, = db.execute('SELECT model FROM model ORDER BY model LIMIT 1').fetchone()
                return model, None, None
            row = db.execute("""SELECT connection_name, conninfo FROM model_connection
                                WHERE model=? AND connection_name=(
                                    SELECT property_value FROM application_property WHERE property_name='last_connection'
                                )""", (model,)).fetchone()
            return (model, *row) if row else (model, None, None)

    def connection_catalog(self):
        catalog = {}
        for model, name, conninfo in self._connection.execute("""
                SELECT model, connection_name, conninfo FROM model LEFT JOIN model_connection USING (model)
                ORDER BY model, connection_name"""):
            profiles = catalog.setdefault(model, {})
            if name is not None:
                profiles[name] = conninfo
        return catalog

    def create_model(self, model):
        self._key(model)
        if not model.strip():
            raise ValueError('Enter a model name.')
        with self._connection as db:
            if not db.execute('INSERT OR IGNORE INTO model VALUES (?)', (model,)).rowcount:
                raise ValueError('A model with this name already exists.')

    def remove_model(self, model):
        self._key(model)
        with self._connection as db:
            if not db.execute('DELETE FROM model WHERE model=?', (model,)).rowcount:
                raise ValueError('This model has already been deleted.')
            for table in _MODEL_TABLES:
                db.execute(f'DELETE FROM {table} WHERE model=?', (model,))
            if self.last_model() == model:
                db.execute("DELETE FROM application_property WHERE property_name IN ('last_model', 'last_connection')")
            db.execute("INSERT INTO model SELECT 'default' WHERE NOT EXISTS (SELECT 1 FROM model)")

    def save_connection(self, model, name, conninfo, previous=None, *, remember=False):
        """Insert a profile, or replace the exact profile originally selected."""
        self._key(model, name)
        if not name.strip():
            raise ValueError('Enter a connection name.')
        conninfo = profile_conninfo(conninfo)
        with self._connection as db:
            try:
                if previous is None:
                    db.execute('INSERT INTO model_connection VALUES (?, ?, ?)', (model, name, conninfo))
                else:
                    old_name, old_info = previous
                    changed = db.execute("""UPDATE model_connection SET connection_name=?, conninfo=?
                                            WHERE model=? AND connection_name=? AND conninfo=?""",
                                         (name, conninfo, model, old_name, old_info))
                    if not changed.rowcount:
                        raise ValueError('This connection has changed or was deleted. Refresh the list.')
                    if old_name != name and self.last_model() == model:
                        db.execute("""UPDATE application_property SET property_value=?
                                      WHERE property_name='last_connection' AND property_value=?""", (name, old_name))
            except sqlite3.IntegrityError:
                raise ValueError('The connection name already exists or the model was deleted. Refresh the list.') from None
            if remember:
                db.executemany("""INSERT INTO application_property VALUES (?, ?)
                                  ON CONFLICT(property_name) DO UPDATE SET property_value=excluded.property_value""",
                               (('last_model', model), ('last_connection', name)))

    def remove_connection(self, model, previous):
        name, conninfo = previous
        with self._connection as db:
            if not db.execute('DELETE FROM model_connection WHERE model=? AND connection_name=? AND conninfo=?',
                              (model, name, conninfo)).rowcount:
                raise ValueError('This connection has changed or was deleted. Refresh the list.')
            if self.last_model() == model:
                db.execute("DELETE FROM application_property WHERE property_name='last_connection' AND property_value=?",
                           (name,))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._connection.close()

    @staticmethod
    def _key(*parts):
        if any(not isinstance(part, str) or not part or '\0' in part for part in parts):
            raise ValueError("Property keys must be nonempty strings without NUL.")
        return parts

    @staticmethod
    def _text_property(name):
        if name == 'columns':
            raise ValueError('Use columns() or replace_columns() for selected columns.')
        if name == 'order_by':
            raise ValueError('Use order() or replace_order() for sort keys.')
        if name in ('default_parent_link', 'default_child_link'):
            raise ValueError('Use save_navigation_default() for remembered relationships.')

    @staticmethod
    def _selection_rows(key, rows, row_type):
        rows = tuple(rows)
        for position, row in enumerate(rows):
            if not isinstance(row, row_type):
                raise ValueError(f'Supply {row_type.__name__} records.')
            if (row.model, row.schema_name, row.table_name) != key:
                raise ValueError('Every record must belong to the selected model and table.')
            if row.position != position:
                raise ValueError('Positions must be contiguous starting at zero, in supplied order.')
        return rows

    def _column_rows(self, key):
        return self._connection.execute("""
            SELECT column_name, position FROM table_column
            WHERE model = ? AND schema_name = ? AND table_name = ? ORDER BY position
        """, key).fetchall()

    def _order_rows(self, key):
        return self._connection.execute("""
            SELECT column_name, direction, position FROM table_order
            WHERE model = ? AND schema_name = ? AND table_name = ? ORDER BY position
        """, key).fetchall()

    @staticmethod
    def _check_positions(rows):
        if any(row[-1] != index for index, row in enumerate(rows)):
            raise ValueError('Positions must be contiguous starting at zero, in supplied order.')

    def _check_names(self, names):
        self._key(*names)
        if len(set(names)) != len(names):
            raise ValueError('Choose each column only once.')

    def columns(self, model: str, table: TableRef) -> tuple[StoredColumn, ...]:
        key = self._key(model, table.schema, table.name)
        return tuple(StoredColumn(*key, *row) for row in self._column_rows(key))

    def replace_columns(self, model: str, table: TableRef, rows: tuple[StoredColumn, ...]) -> None:
        key = self._key(model, table.schema, table.name)
        rows = self._selection_rows(key, rows, StoredColumn)
        self.set_selected_columns(model, table, (row.column_name for row in rows))

    def order(self, model: str, table: TableRef) -> tuple[StoredOrder, ...]:
        key = self._key(model, table.schema, table.name)
        return tuple(StoredOrder(*key, *row) for row in self._order_rows(key))

    def replace_order(self, model: str, table: TableRef, rows: tuple[StoredOrder, ...]) -> None:
        key = self._key(model, table.schema, table.name)
        rows = self._selection_rows(key, rows, StoredOrder)
        self.set_sort_order(model, table, ((row.column_name, row.direction) for row in rows))

    def selected_columns(self, model: str, table: TableRef) -> tuple[str, ...]:
        return self._selected_names(self._column_rows(self._key(model, table.schema, table.name)))

    def _selected_names(self, rows):
        self._check_positions(rows)
        names = tuple(name for name, position in rows)
        self._check_names(names)
        return names

    def set_selected_columns(self, model, table, names):
        if isinstance(names, str):
            raise ValueError('Supply a sequence of column names.')
        key = self._key(model, table.schema, table.name)
        names = tuple(names)
        self._check_names(names)
        with self._connection:
            self._connection.execute("""
                DELETE FROM table_column WHERE model = ? AND schema_name = ? AND table_name = ?
            """, key)
            self._connection.executemany("""
                INSERT INTO table_column (model, schema_name, table_name, column_name, position)
                VALUES (?, ?, ?, ?, ?)
            """, ((*key, name, i) for i, name in enumerate(names)))

    def _check_sort_terms(self, terms):
        self._check_names(tuple(name for name, direction in terms))
        if any(direction not in ('ASC', 'DESC') for name, direction in terms):
            raise ValueError('Sort direction must be ASC or DESC.')

    def sort_order(self, model: str, table: TableRef) -> tuple[tuple[str, str], ...]:
        return self._sort_terms(self._order_rows(self._key(model, table.schema, table.name)))

    def _sort_terms(self, rows):
        self._check_positions(rows)
        terms = tuple((name, direction) for name, direction, position in rows)
        self._check_sort_terms(terms)
        return terms

    def set_sort_order(self, model, table, terms):
        if isinstance(terms, str):
            raise ValueError('Supply a sequence of sort terms.')
        key = self._key(model, table.schema, table.name)
        terms = tuple((name, direction) for name, direction in terms)
        self._check_sort_terms(terms)
        with self._connection:
            self._connection.execute("""
                DELETE FROM table_order WHERE model = ? AND schema_name = ? AND table_name = ?
            """, key)
            self._connection.executemany("""
                INSERT INTO table_order (model, schema_name, table_name, column_name, direction, position)
                VALUES (?, ?, ?, ?, ?, ?)
            """, ((*key, name, direction, i) for i, (name, direction) in enumerate(terms)))

    def model_settings(self, model):
        with self._connection:
            self._connection.execute('BEGIN')
            return self._read_model_settings(model)

    def model_overview(self, model):
        """Read settings and profile names from the same SQLite snapshot."""
        with self._connection:
            self._connection.execute('BEGIN')
            settings = self._read_model_settings(model)
            profiles = tuple(name for name, in self._connection.execute("""
                SELECT connection_name FROM model_connection WHERE model=? ORDER BY connection_name
            """, (model,)))
        return settings, profiles

    def _read_model_settings(self, model):
        def grouped(sql):
            rows = self._connection.execute(sql, (model,)).fetchall()
            groups = defaultdict(list)
            for schema, name, *values in rows:
                groups[TableRef(schema, name)].append(values)
            return groups

        def validated(parse, rows):
            try:
                return parse(rows), ''
            except ValueError as exc:
                return (), str(exc)

        startup = self.startup_sql(model)
        records = self.relationships(model)
        columns = grouped("""SELECT schema_name, table_name, column_name, position FROM table_column
                             WHERE model = ? ORDER BY schema_name, table_name, position""")
        order = grouped("""SELECT schema_name, table_name, column_name, direction, position FROM table_order
                           WHERE model = ? ORDER BY schema_name, table_name, position""")
        directions = {TableRef(schema, name): value for schema, name, value in self._connection.execute("""
            SELECT schema_name, table_name, property_value FROM table_property
            WHERE model = ? AND property_name = 'default_direction'
        """, (model,)).fetchall()}
        links = grouped(_SELECTION_ROWS + ' ORDER BY s.schema_name, s.table_name, s.direction')

        tables = columns.keys() | order.keys() | directions.keys() | links.keys()
        for record in records:
            tables.update((record.relationship.child_table, record.relationship.parent_table))
        settings = []
        for table in sorted(tables, key=lambda ref: (ref.schema, ref.name)):
            selected, column_error = validated(self._selected_names, columns.get(table, ()))
            terms, order_error = validated(self._sort_terms, order.get(table, ()))
            settings.append(TableSettings(table, selected, terms, directions.get(table),
                                          self._saved_links(links.get(table, ())), column_error, order_error))
        return startup, tuple(settings), records

    def startup_sql(self, model):
        return self.get_model(model, 'start_sql') or ''

    def set_startup_sql(self, model, text):
        if not isinstance(text, str):
            raise ValueError('Startup SQL must be text.')
        if text.strip():
            self.set_model(model, 'start_sql', text)
        else:
            self.delete_model(model, 'start_sql')

    def default_direction(self, model, table):
        return self.get(model, table.schema, table.name, 'default_direction')

    def set_default_direction(self, model, table, direction):
        if direction not in ('parent', 'child'):
            raise ValueError('Unknown navigation direction.')
        self.set(model, table.schema, table.name, 'default_direction', direction)

    def get(self, model, schema_name, table_name, property_name):
        """Return the stored text, or None when the property is absent."""
        self._text_property(property_name)
        key = self._key(model, schema_name, table_name, property_name)
        row = self._connection.execute("""
            SELECT property_value FROM table_property
            WHERE model = ? AND schema_name = ? AND table_name = ? AND property_name = ?
        """, key).fetchone()
        return row[0] if row is not None else None

    def get_all(self, model, schema_name, table_name):
        """Return text preferences only; columns and sort keys have their own APIs."""
        key = self._key(model, schema_name, table_name)
        return dict(self._connection.execute("""
            SELECT property_name, property_value FROM table_property
            WHERE model = ? AND schema_name = ? AND table_name = ?
                AND property_name NOT IN ('columns', 'order_by', 'default_parent_link',
                                         'default_child_link')
            ORDER BY property_name
        """, key))

    def set(self, model, schema_name, table_name, property_name, property_value):
        """Insert or replace one property, committing it immediately.

        Values are opaque text: this layer neither parses nor executes SQL.
        Property-specific validation belongs to the consuming code.
        """
        self._text_property(property_name)
        key = self._key(model, schema_name, table_name, property_name)
        if not isinstance(property_value, str):
            raise ValueError("Property values must be strings; delete a property to reset it.")
        with self._connection:
            self._write_table_property((*key, property_value))

    def _write_table_property(self, values):
        self._connection.execute("""
            INSERT INTO table_property (model, schema_name, table_name, property_name, property_value)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (model, schema_name, table_name, property_name)
            DO UPDATE SET property_value = excluded.property_value
        """, values)

    def delete(self, model, schema_name, table_name, property_name):
        """Reset a property by deleting its record; absent properties are harmless."""
        self._text_property(property_name)
        key = self._key(model, schema_name, table_name, property_name)
        with self._connection:
            self._connection.execute("""
                DELETE FROM table_property
                WHERE model = ? AND schema_name = ? AND table_name = ? AND property_name = ?
            """, key)

    def get_model(self, model, property_name):
        key = self._key(model, property_name)
        row = self._connection.execute("""
            SELECT property_value FROM model_property
            WHERE model = ? AND property_name = ?
        """, key).fetchone()
        return row[0] if row is not None else None

    def set_model(self, model, property_name, property_value):
        key = self._key(model, property_name)
        if not isinstance(property_value, str):
            raise ValueError('Model property values must be strings.')
        with self._connection:
            self._connection.execute("""
                INSERT INTO model_property (model, property_name, property_value)
                VALUES (?, ?, ?)
                ON CONFLICT (model, property_name)
                DO UPDATE SET property_value = excluded.property_value
            """, (*key, property_value))

    def delete_model(self, model, property_name):
        key = self._key(model, property_name)
        with self._connection:
            self._connection.execute("""
                DELETE FROM model_property WHERE model = ? AND property_name = ?
            """, key)

    def relationships(self, model) -> tuple[StoredRelationship, ...]:
        """Read custom declarations only, for discovery and the relationship editor."""
        self._key(model)
        with closing(self._connection.execute("""
            SELECT relationship_id, parent_schema, parent_table, child_schema, child_table,
                   parent_column, child_column, position
            FROM model_relationship
            LEFT JOIN model_relationship_column USING (relationship_id)
            WHERE model = ?
            ORDER BY relationship_id, position
        """, (model,))) as cursor:
            rows = cursor.fetchall()
        # Validation errors may retain their traceback; never retain a read lock with it.
        items = []
        for identifier, group in groupby(rows, key=lambda row: row[0]):
            pairs = list(group)
            try:
                parent_schema, parent_table, child_schema, child_table = pairs[0][1:5]
                if [row[7] for row in pairs] != list(range(len(pairs))):
                    raise ValueError('Each relationship needs column pairs with contiguous positions starting at zero.')
                key = Relationship(
                    parent_table=TableRef(parent_schema, parent_table),
                    child_table=TableRef(child_schema, child_table),
                    parent_key=tuple(row[5] for row in pairs),
                    child_key=tuple(row[6] for row in pairs),
                    origin='user_defined',
                )
                validate_relationship(key)
                items.append(StoredRelationship(identifier, key))
            except (TypeError, ValueError) as exc:
                raise ValueError(f'Invalid stored relationship {identifier} for model {model!r}: {exc}') from None
        return tuple(items)

    @staticmethod
    def _relationship_id(identifier):
        if type(identifier) is not int or identifier <= 0:
            raise ValueError('Relationship ID must be a positive integer.')

    def default_relationships(self, model, owner: TableRef) -> tuple[NavigationDefault, ...]:
        rows = self._connection.execute(
            _SELECTION_ROWS + ' AND s.schema_name = ? AND s.table_name = ? ORDER BY s.direction',
            self._key(model, owner.schema, owner.name)).fetchall()
        return self._saved_links(row[2:] for row in rows)

    @staticmethod
    def _saved_links(rows):
        return tuple(NavigationDefault(direction, f'custom:{identifier}' if kind == 'custom' else f'pg:{name}',
                                       TableRef(schema, table) if direction == 'child' else None)
                     for direction, kind, identifier, name, schema, table in rows)

    def save_navigation_default(self, model, owner: TableRef, selection: NavigationDefault):
        key = self._key(model, owner.schema, owner.name)
        child = selection.child_table
        kind, _, value = selection.relationship_name.partition(':')
        identifier = None
        constraint_name = None
        declaring = None
        with self._connection:
            self._connection.execute('BEGIN IMMEDIATE')
            if kind == 'custom':
                row = self._connection.execute("""
                    SELECT relationship_id, parent_schema, parent_table, child_schema, child_table
                    FROM model_relationship
                    WHERE model = ? AND relationship_id = ?
                """, (model, value)).fetchone()
                owner_key = (owner.schema, owner.name)
                if (row is None
                        or (child is None and row[3:] != owner_key)
                        or (child is not None and row[1:] != (*owner_key, child.schema, child.name))):
                    raise ValueError('The custom relationship no longer belongs to this table.')
                identifier = row[0]
            else:
                constraint_name = value
                declaring = child
            self._connection.execute("""
                INSERT INTO table_relationship_selection
                    (model, schema_name, table_name, direction, relationship_type, relationship_id,
                     constraint_name, declaring_schema, declaring_table)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (model, schema_name, table_name, direction) DO UPDATE SET
                    relationship_type = excluded.relationship_type, relationship_id = excluded.relationship_id,
                    constraint_name = excluded.constraint_name, declaring_schema = excluded.declaring_schema,
                    declaring_table = excluded.declaring_table
            """, (*key, selection.direction, kind, identifier, constraint_name,
                  declaring.schema if declaring else None, declaring.name if declaring else None))
            self._write_table_property((*key, 'default_direction', selection.direction))

    def save_relationship(self, model: str, record: StoredRelationship) -> StoredRelationship:
        """Save a custom declaration and return its assigned ID."""
        self._key(model)
        validate_relationship(record.relationship)
        with self._connection:
            # Serialize identity checks and the complete mutation across workers.
            self._connection.execute('BEGIN IMMEDIATE')
            record = replace(record, relationship=replace(record.relationship, origin='user_defined', name=None, relationship_id=None))
            records = self.relationships(model)
            previous = next((item.relationship for item in records if item.id == record.id), None)
            if record.id is not None and previous is None:
                raise ValueError('This relationship no longer exists in the current model. Reload the list.')
            signature = _relationship_signature(record.relationship)
            if any(existing.id != record.id and _relationship_signature(existing.relationship) == signature
                   for existing in records):
                raise ValueError('That custom relationship already exists in this model.')
            key = record.relationship
            endpoints = (key.parent_table.schema, key.parent_table.name, key.child_table.schema, key.child_table.name)
            if record.id is None:
                cursor = self._connection.execute("""
                    INSERT INTO model_relationship (parent_schema, parent_table, child_schema, child_table, model)
                    VALUES (?, ?, ?, ?, ?)
                """, (*endpoints, model))
                record = replace(record, id=cursor.lastrowid)
            else:
                self._connection.execute("""
                    UPDATE model_relationship SET parent_schema = ?, parent_table = ?, child_schema = ?, child_table = ?
                    WHERE model = ? AND relationship_id = ?
                """, (*endpoints, model, record.id))
                for direction, old_owner, new_owner in (
                    ('parent', previous.child_table, key.child_table),
                    ('child', previous.parent_table, key.parent_table),
                ):
                    if old_owner != new_owner:
                        self._connection.execute("""
                            DELETE FROM table_relationship_selection
                            WHERE model = ? AND relationship_id = ? AND direction = ?
                        """, (model, record.id, direction))
                self._connection.execute('DELETE FROM model_relationship_column WHERE relationship_id = ?', (record.id,))
            pairs = zip(key.parent_key, key.child_key, strict=True)
            self._connection.executemany("""
                INSERT INTO model_relationship_column (relationship_id, position, parent_column, child_column)
                VALUES (?, ?, ?, ?)
            """, ((record.id, position, parent, child) for position, (parent, child) in enumerate(pairs)))
            return record

    def delete_relationship(self, model, identifier):
        self._key(model)
        self._relationship_id(identifier)
        with self._connection:
            self._connection.execute("DELETE FROM model_relationship WHERE model = ? AND relationship_id = ?",
                                     (model, identifier))
