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

"""Asynchronous navigation and worker-owned data access workflows, independent of UI browsing state."""

from contextlib import closing, nullcontext
from dataclasses import replace
from fnmatch import fnmatchcase
from concurrent.futures import Future
from itertools import count
from threading import Lock

from .metadata_models import Relationship, Table, TableDetails, TableRef, TableSummary
from .metadata_cache import MetadataCache
from .query import (Query, QueryGenerator,
                    parse_table, postgres_identifier, primary_key_values, qualified_table, validate_limit)
from .relationships import NavigationLink, default_link_index, merge_relationships, navigation_links
from .storage import ApplicationStore, DEFAULT_DATABASE, validate_relationship, validate_application_database
from .storage_models import StoredRelationship
from .worker import DatabaseWorkers, worker_steps
from .connection_settings import profile_conninfo
from .database import PostgreSQLDataAccess, TableNotFoundError, test_profile_connection


__all__ = [
    "Navigation",
    "NavigationSession",
    "NavigationLink",
    "Query",
    "QueryGenerator",
    "DEFAULT_DATABASE",
    "open_navigation",
    "validate_application_database",
    "filter_tables",
    "navigation_links",
    "default_link_index",
    "merge_relationships",
    "validate_limit",
    "parse_table",
    "primary_key_values",
]


def filter_tables(tables, search):
    """Filter catalog summaries by name or schema.name without database I/O."""
    pattern = search.casefold()
    wildcard = any(char in pattern for char in '*?[')
    def matches(table):
        ref = table.ref
        name = f'{ref.schema}.{ref.name}' if '.' in pattern else ref.name
        name = name.casefold()
        return fnmatchcase(name, pattern) if wildcard else pattern in name
    return tuple(table for table in tables if matches(table))


class Navigation:
    """Asynchronous navigation with independent PostgreSQL and application settings workers."""

    def __init__(self, data_access: PostgreSQLDataAccess | None, *, model=None, model_id=None, application_database=DEFAULT_DATABASE):
        validate_configuration(model, application_database)
        self.model = model
        self.application_database = application_database
        self.profile_name = None
        self.database_name = None
        self._next_connection = None
        self._switch_lock = Lock()
        self.label = data_access.label if data_access is not None else 'Disconnected'
        self._metadata = MetadataCache()
        self._send_numbers = count(1)

        def postgres_session():
            return nullcontext(_PostgresSession(data_access, self._metadata))

        def settings_session():
            return closing(_SettingsSession(model, application_database, model_id=model_id))

        self._postgres = DatabaseWorkers(postgres_session, on_closed=data_access.close if data_access else None, name='postgres')
        self._sqlite = DatabaseWorkers(settings_session, max_workers=1, name='sqlite')

    def close(self, *, wait=False):
        """Cancel queued work. Wait for cleanup only after the Tk event loop exits."""
        self._sqlite.close()
        self._postgres.close()
        if wait:
            for thread in (*self._postgres.threads, *self._sqlite.threads):
                thread.join()
            if self._next_connection is not None:
                self._next_connection[0].close()
                self._next_connection = None

    def workers_stopped(self):
        return not any(thread.is_alive() for thread in (*self._postgres.threads, *self._sqlite.threads))

    def next_browser(self):
        """Transfer the verified pool after this browser's workers have stopped."""
        reader, model, model_id, name, database_name = self._next_connection
        browser = Navigation(reader, model=model, model_id=model_id, application_database=self.application_database)
        browser.profile_name = name
        browser.database_name = database_name
        browser.label = f'{model} / {name}'
        self._next_connection = None
        return browser

    @worker_steps(finish_started=True)
    def connect_profile(self, model, name, text, previous, password=None):
        if not name.strip():
            raise ValueError('Enter a connection name.')
        conninfo = profile_conninfo(text)
        if not self._switch_lock.acquire(blocking=False):
            raise ValueError('A connection is already opening.')
        try:
            if self._next_connection is not None:
                raise ValueError('A connection is already opening.')
            reader = PostgreSQLDataAccess(conninfo, password=password)
            try:
                database_name = yield self._postgres.submit(lambda _: reader.check_connection())
                model_id, model_name = yield self._sqlite.submit(lambda s: s.catalog_store.save_connection(
                    model, name, conninfo, previous, remember=True))
            except BaseException:
                reader.close()
                raise
            self._next_connection = reader, model_name, model_id, name, database_name
        finally:
            self._switch_lock.release()

    def startup_connection(self, *, with_id=False):
        return self._sqlite.submit(lambda session: session.catalog_store.startup_connection(with_id=with_id))

    def reset_metadata(self):
        self._metadata.reset()

    def validate_row_key(self, key, row):
        return primary_key_values(key, tuple(row), tuple(row.values()))

    def query(self, sql, limit, parameters=()) -> Future:
        return self._postgres.submit('query', sql, limit, parameters)

    def query_with_origins(self, sql, limit, parameters=()) -> Future:
        return self._postgres.submit(lambda session: session.data_access.query_with_origins(sql, limit, parameters))

    def source_attributes(self, oid) -> Future:
        return self._read_metadata('source_attributes', oid)

    def send_editor_query(self, query: Query, limit) -> Future:
        """Once a Send starts, remember its successful SQL even if the view changes."""
        _, completion = self.start_editor_query(query, limit)
        return completion

    def start_editor_query(self, query: Query, limit):
        """Return the row future and the completion future for the same Send."""
        number = next(self._send_numbers)
        rows = self.query_with_origins(query.statement, limit, query.parameters)
        return rows, self._finish_send(rows, number, query.text)

    @worker_steps(finish_started=True)
    def _finish_send(self, read, number, text):
        columns, rows, _ = yield read
        if self.model is not None:
            try:
                yield self._sqlite.submit('remember_send', number, text)
            except Exception as exc:
                return (columns, rows), exc
        return (columns, rows), None

    def _read_metadata(self, operation, *args):
        # A request queued before reset may finish, but cannot refill the new cache.
        return self._postgres.submit(operation, *args, self._metadata.generation)

    def list_tables(self) -> Future:
        """Return cached catalog summaries, discovered lazily on a worker."""
        return self._read_metadata(self._metadata.list_tables)

    def table_completions(self) -> Future:
        return self._read_metadata('table_completions')

    def column_completions(self, table: str) -> Future:
        return self._read_metadata('column_completions', table)

    @worker_steps
    def _prepare_query(self, operation, ref, *args):
        options = ((), ())
        if self.model is not None:
            options = yield self._sqlite.submit('query_options', ref)
        return (yield self._postgres.submit(operation, *args, options))

    def table_query(self, ref: TableRef, limit: int) -> Future:
        return self._prepare_query('table_query', ref, ref, limit)

    @worker_steps
    def _relationship_metadata(self, table, *, diagram):
        generation = self._metadata.generation
        declared = self._postgres.submit('table_details', table, generation)
        if self.model is not None:
            declarations = self._sqlite.submit(self._metadata.declarations, generation)
            try:
                details = yield declared
                keys = yield declarations
            finally:
                declarations.cancel()
            details = merge_relationships(details, keys)
        else:
            details = yield declared
        if diagram:
            return (yield self._postgres.submit('diagram_for_details', details, generation))
        return navigation_links(details)

    def navigation_links(self, table) -> Future:
        return self._relationship_metadata(table, diagram=False)

    def relationship_diagram(self, table) -> Future:
        return self._relationship_metadata(table, diagram=True)

    def describe(self, target: TableRef | int) -> Future:
        """Describe a resolved table or a result column's source OID."""
        return self._read_metadata('describe', target)

    def primary_key(self, table, schema=None) -> Future:
        return self._read_metadata('primary_key', table, schema)

    def navigation_query(self, link, row, limit) -> Future:
        return self._prepare_query('navigation_query', link.ref, link, row, limit)

    def row_navigation_query(self, link, row, limit) -> Future:
        return self._prepare_query('row_navigation_query', link.ref, link, row, limit)

    def execute_related_query(self, query, limit) -> Future:
        return self.query(query.statement, limit, query.parameters)

    def model_settings(self) -> Future:
        return self._sqlite.submit('model_settings')

    def model_overview(self, *, include_row_limit=False) -> Future:
        return self._sqlite.submit(lambda session: session.store.model_overview(
            session.model_id, include_row_limit=include_row_limit))

    def open_model(self) -> Future:
        return self._sqlite.submit('startup_sql' if self.profile_name is not None else 'open_model')

    def connection_catalog(self) -> Future:
        return self._sqlite.submit(lambda session: session.catalog_store.connection_catalog())

    def dialog_catalog(self) -> Future:
        return self._sqlite.submit('dialog_catalog')

    def rename_model(self, model_id, previous, name) -> Future:
        return self._sqlite.submit('rename_model', model_id, previous, name)

    def create_model(self, name) -> Future:
        return self._sqlite.submit(lambda session: session.catalog_store.create_model(name))

    def remove_model(self, name) -> Future:
        return self._sqlite.submit('remove_model', name)

    def save_connection(self, model, name, conninfo, previous) -> Future:
        return self._sqlite.submit(lambda session: session.catalog_store.save_connection(model, name, conninfo, previous))

    def remove_connection(self, model, previous) -> Future:
        return self._sqlite.submit(lambda session: session.catalog_store.remove_connection(model, previous))

    def test_connection(self, conninfo, password=None) -> Future:
        return self._postgres.submit(lambda session: test_profile_connection(conninfo, password))

    def startup_sql(self) -> Future:
        return self._sqlite.submit('startup_sql')

    def row_limit(self) -> Future:
        return self._sqlite.submit(lambda session: session.store.row_limit(session.model_id))

    def save_row_limit(self, limit) -> Future:
        return self._sqlite.submit(lambda session: session.store.set_row_limit(session.model_id, limit))

    def _settings_table(self, table):
        if isinstance(table, TableRef):
            return table
        ref = self._metadata.cached_ref(table)
        if ref is None:
            ref = yield self._read_metadata('resolve_ref', table)
        return ref

    @worker_steps
    def navigation_defaults(self, table) -> Future:
        ref = yield from self._settings_table(table)
        return (yield self._sqlite.submit('defaults_for', ref))

    @worker_steps
    def save_navigation_default(self, table, direction, link=None) -> Future:
        ref = yield from self._settings_table(table)
        return (yield self._sqlite.submit('save_default_for', ref, direction, link))

    @worker_steps
    def table_preferences(self, link) -> Future:
        ref = link if isinstance(link, TableRef) else link.ref
        columns = self._read_metadata('_columns', ref)
        settings = self._sqlite.submit('editable_preferences', ref)
        try:
            return (yield columns), (yield settings)
        finally:
            settings.cancel()

    @worker_steps
    def save_preference(self, link, name, choices) -> Future:
        ref = link if isinstance(link, TableRef) else link.ref
        if choices is None:
            choices = ()
        else:
            choices = yield self._postgres.submit('validate_preference', ref, name, choices)
        return (yield self._sqlite.submit('write_preference', ref, name, choices))

    def custom_relationships(self) -> Future:
        return self._sqlite.submit('custom_relationships')

    def relationship_endpoints(self, child, parent) -> Future:
        """Load fresh column choices for both sides of a relationship on one worker."""
        return self._postgres.submit('relationship_endpoints', child, parent)

    @worker_steps
    def save_custom_relationship(self, identifier, key: Relationship) -> Future:
        key = yield self._postgres.submit('validated_relationship', key)
        return (yield self._sqlite.submit('write_relationship', identifier, key))

    def delete_custom_relationship(self, identifier) -> Future:
        return self._sqlite.submit('delete_custom_relationship', identifier)


def open_navigation(connection, *, model=None, application_database=DEFAULT_DATABASE):
    """Validate configuration before starting any workers or opening the window."""
    try:
        from psycopg import ProgrammingError
        from psycopg.conninfo import make_conninfo
    except ImportError:
        raise ValueError("PostgreSQL requires psycopg; run ./setup-env.sh") from None
    try:
        connection = make_conninfo(connection)
    except ProgrammingError:
        raise ValueError('Invalid PostgreSQL connection string. Use a PostgreSQL URL or libpq key=value options.') from None
    return Navigation(PostgreSQLDataAccess(connection), model=model,
                      application_database=application_database)


def validate_configuration(model, path):
    if model is None:
        return
    if not isinstance(model, str) or not model.strip() or '\0' in model:
        raise ValueError('Model must be a nonempty name without NUL.')
    validate_application_database(path)


class _SettingsSession:
    """Model-scoped SQLite operations on the thread that owns the store."""

    def __init__(self, model, path, *, model_id=None):
        self._model_id = model_id
        self.model = model
        self.path = path
        self._store = None
        self._last_successful_send = 0

    @property
    def store(self):
        if self.model is None:
            raise ValueError('Storage operations require a model.')
        return self.catalog_store

    @property
    def catalog_store(self):
        if self._store is None:
            self._store = ApplicationStore(self.path)
        return self._store

    def close(self):
        if self._store is not None:
            self._store.close()

    @property
    def model_id(self):
        if self._model_id is None and self.model is not None:
            self._model_id = self.store.bind_model(self.model)
        return self._model_id

    def dialog_catalog(self):
        active_id = self.model_id
        catalog, ids = self.catalog_store.connection_catalog(with_ids=True)
        return catalog, ids, active_id

    def rename_model(self, model_id, previous, name):
        active_id = self.model_id
        self.catalog_store.rename_model(model_id, previous, name)
        if active_id == model_id:
            self.model = name

    def model_settings(self):
        return self.store.model_settings(self.model_id)

    def remove_model(self, name):
        if self.model is not None and self.catalog_store.model_id(name) == self.model_id:
            raise ValueError('The model open in this browser cannot be deleted.')
        self.catalog_store.remove_model(name)

    def open_model(self):
        self.store.remember_open_model(self.model_id)
        return self.startup_sql()

    def startup_sql(self):
        """Read local preferences only; never open the browsed database."""
        return self.store.startup_sql(self.model_id)

    def custom_relationships(self):
        return self.store.relationships(self.model_id)

    def relationship_keys(self):
        return tuple(replace(record.relationship, relationship_id=record.id)
                     for record in self.custom_relationships())

    def write_relationship(self, identifier, key):
        return self.store.save_relationship(self.model_id, StoredRelationship(identifier, key))

    def delete_custom_relationship(self, identifier):
        self.store.delete_relationship(self.model_id, identifier)

    def save_startup_sql(self, text):
        self.store.set_startup_sql(self.model_id, text)

    def remember_send(self, number, sql):
        if number > self._last_successful_send:
            self._last_successful_send = number
            self.save_startup_sql(sql)

    def editable_preferences(self, ref):
        saved = {}
        try:
            selected = self.store.selected_columns(self.model_id, ref)
            if selected:
                saved['columns'] = selected
        except ValueError as exc:
            saved['columns'] = ()
            saved['columns_error'] = str(exc)
        try:
            order = self.store.sort_order(self.model_id, ref)
            if order:
                saved['order_by'] = order
        except ValueError as exc:
            saved['order_by'] = ()
            saved['order_by_error'] = str(exc)
        return saved

    def defaults_for(self, ref):
        key = (self.model, ref.schema, ref.name)
        direction = self.store.default_direction(self.model_id, ref)
        saved = {} if direction is None else {'default_direction': direction}
        records = self.store.default_relationships(self.model_id, ref)
        for record in records:
            saved[f'default_{record.direction}_link'] = record
        return key, saved

    def save_default_for(self, ref, direction, link):
        if direction not in ('child', 'parent'):
            raise ValueError('Unknown navigation direction.')
        if link is None:
            self.store.set_default_direction(self.model_id, ref, direction)
        else:
            owner = link.relationship.child_table if direction == 'parent' else link.relationship.parent_table
            if direction != link.direction or owner != ref:
                raise ValueError('Selected relationship does not match this table and direction.')
            self.store.save_navigation_default(self.model_id, ref, link.selection)

    def write_preference(self, ref, property_name, choices):
        if property_name == 'columns':
            self.store.set_selected_columns(self.model_id, ref, choices)
        elif property_name == 'order_by':
            self.store.set_sort_order(self.model_id, ref, choices)
        else:
            raise ValueError('Unsupported table preference.')

    def query_options(self, ref):
        return self.store.selected_columns(self.model_id, ref), self.store.sort_order(self.model_id, ref)


class _PostgresSession:
    """PostgreSQL operations. The worker receives any required model settings as values."""

    def __init__(self, data_access, metadata):
        self.data_access = data_access
        self.metadata = metadata

    def resolve(self, name: str) -> TableRef:
        return self.data_access.resolve(name)

    def list_tables(self) -> tuple[TableSummary, ...]:
        return self.data_access.list_tables()

    def table_completions(self, generation):
        """Pair catalog names with their qualified PostgreSQL identifiers."""
        names = []
        for table in self.metadata.list_tables(self, generation):
            try:
                sql = qualified_table(table.ref.name, table.ref.schema)
            except ValueError:
                continue  # The catalog can include names requiring SQL quotes.
            names.append((table.ref.schema, table.ref.name, sql))
        return tuple(names)

    def table(self, ref: TableRef) -> Table:
        return self.data_access.table(ref)

    def details(self, ref):
        return self.data_access.details(ref)

    def source_attributes(self, oid, generation):
        return self.metadata.source_attributes(self.data_access, oid, generation)

    def resolve_ref(self, table, generation):
        return self.metadata.resolve_table(self, table, generation)

    def describe(self, target, generation):
        ref = self.source_attributes(target, generation)[0] if isinstance(target, int) else target
        table = self.metadata.table(self, ref, generation)
        return self.metadata.description(self.data_access, table, generation)

    def table_details(self, table, generation):
        ref = table if isinstance(table, TableRef) else self.resolve_ref(table, generation)
        return self.metadata.details(self, ref, generation)

    def navigation_links(self, table, generation):
        return navigation_links(self.table_details(table, generation))

    def primary_key(self, table, schema, generation):
        ref = TableRef(schema, table) if schema else self.metadata.resolve_table(self, table, generation)
        return self.metadata.table(self, ref, generation).primary_key

    def relationship_diagram(self, table, generation):
        """Build the one-hop diagram, reading only table metadata for its endpoints."""
        return self.diagram_for_details(self.table_details(table, generation), generation)

    def diagram_for_details(self, details, generation):
        ref = details.table.ref
        links = navigation_links(details)
        master = (ref.schema, ref.name)
        endpoints = {master: ref}
        participants = {master: []}
        for link in links:
            key = (link.schema, link.table)
            endpoints.setdefault(key, link.ref)
            participants.setdefault(key, []).extend(link.columns)
            participants[master].extend(link.selected_columns)

        columns = {}
        for key, endpoint in endpoints.items():
            snapshot = details.table if key == master else self.metadata.table(self, endpoint, generation)
            seen, selected = set(), []
            for names, is_primary in ((snapshot.primary_key, True), (participants[key], False)):
                for name in names:
                    if name not in seen:
                        selected.append((name, is_primary))
                        seen.add(name)
            columns[key] = tuple(selected)
        return (ref.schema, ref.name), links, columns

    def query(self, sql, limit, parameters=()):
        return self.data_access.query(sql, limit, parameters)

    def _columns(self, ref, generation):
        table = self.metadata.table(self.data_access, ref, generation)
        return tuple(column.name for column in table.columns)

    def column_completions(self, table, generation):
        schema, name = parse_table(table)
        try:
            ref = TableRef(schema, name) if schema else self.resolve_ref(name, generation)
            columns = self._columns(ref, generation)
        except TableNotFoundError:
            return ()  # The editor can contain an unfinished table name.
        names = []
        for column in columns:
            try:
                names.append(postgres_identifier(column))
            except ValueError:
                continue
        return tuple(names)

    def relationship_columns(self, schema, table):
        """Fresh, read-only endpoint discovery, independent of cached navigation metadata."""
        if not isinstance(table, str) or not table or '\0' in table:
            raise ValueError('Enter a table name without NUL.')
        name = qualified_table(table, schema or None)
        ref = self.data_access.resolve(name)
        qualified_table(ref.name, ref.schema)
        table = self.table(ref)
        return ref.schema, ref.name, tuple(column.name for column in table.columns)

    def relationship_endpoints(self, child, parent):
        return self.relationship_columns(*child), self.relationship_columns(*parent)

    def validated_relationship(self, key):
        validate_relationship(key)
        endpoints = []
        for schema, table, columns in ((key.child_table.schema, key.child_table.name, key.child_key),
                                       (key.parent_table.schema, key.parent_table.name, key.parent_key)):
            schema, table, available = self.relationship_columns(schema, table)
            for column in columns:
                if column not in available:
                    raise ValueError(f'Column {column!r} no longer exists in {schema}.{table}. Reload columns.')
            endpoints.append(TableRef(schema, table))
        child, parent = endpoints
        return replace(key, child_table=child, parent_table=parent)

    def _validate(self, columns, selected, order):
        for names in (selected, tuple(name for name, _ in order)):
            if len(names) != len(set(names)):
                raise ValueError('Choose each column only once.')
            for name in names:
                if name not in columns:
                    raise ValueError(f'Column {name!r} no longer exists. Use “Columns…” or “Sort…”.')
                postgres_identifier(name)
        if any(direction not in ('ASC', 'DESC') for _, direction in order):
            raise ValueError('Sort direction must be ASC or DESC.')

    def validate_preference(self, ref, property_name, choices):
        if property_name not in ('columns', 'order_by'):
            raise ValueError('Unsupported table preference.')
        generation = self.metadata.generation
        if choices is None:
            choices = ()
        else:
            if isinstance(choices, str):
                raise ValueError('Supply column choices as a sequence.')
            choices = tuple(choices)
            if not choices:
                raise ValueError('Choose at least one column.')
            selected, order = (choices, ()) if property_name == 'columns' else ((), choices)
            self._validate(self._columns(ref, generation), selected, order)
        return choices

    def _table_options(self, ref, options):
        columns, order = options
        if columns or order:
            self._validate(self._columns(ref, self.metadata.generation), columns, order)
        return options

    def table_query(self, ref, limit, options):
        qualified_table(ref.name, ref.schema)
        table = self.metadata.table(self.data_access, ref, self.metadata.generation)
        selected, order = self._table_options(ref, options)
        return QueryGenerator().query_for_table(table, columns=selected, order=order, limit=limit)

    def navigation_query(self, link, row, limit, options):
        selected, order = self._table_options(link.ref, options)
        source = link.relationship.child_table if link.direction == 'parent' else link.relationship.parent_table
        return QueryGenerator().query_for_relationship(
            source, row, link, columns=selected, order=order, limit=limit)

    def row_navigation_query(self, link, row, limit, options):
        selected, order = self._table_options(link.ref, options)
        table = self.metadata.table(self.data_access, link.ref, self.metadata.generation)
        return QueryGenerator().query_for_primary_key(
            table, row, table.primary_key, columns=selected, order=order, limit=limit)


class NavigationSession(_PostgresSession, _SettingsSession):
    """Synchronous navigation for callers that own both resources on their calling thread."""

    def __init__(self, data_access: PostgreSQLDataAccess, model, path, *, metadata=None):
        validate_configuration(model, path)
        _PostgresSession.__init__(self, data_access, metadata if metadata is not None else MetadataCache())
        _SettingsSession.__init__(self, model, path)

    def details(self, ref: TableRef) -> TableDetails:
        details = self.data_access.details(ref)
        if self.model is None:
            return details
        return merge_relationships(details, self.relationship_keys())

    def _destination(self, link, generation):
        if isinstance(link, TableRef):
            return link
        table = qualified_table(link.table, link.schema)
        return self.metadata.resolve_table(self.data_access, table, generation)

    def save_custom_relationship(self, identifier, key: Relationship):
        return self.write_relationship(identifier, self.validated_relationship(key))

    def table_preferences(self, link):
        # Keep stale or invalid choices editable without validating against metadata.
        generation = self.metadata.generation
        ref = self._destination(link, generation)
        return self._columns(ref, generation), self.editable_preferences(ref)

    def navigation_defaults(self, table):
        return self.defaults_for(self.data_access.resolve(table))

    def save_navigation_default(self, table, direction, link=None):
        self.save_default_for(self.data_access.resolve(table), direction, link)

    def save_preference(self, link, property_name, choices):
        ref = self._destination(link, self.metadata.generation)
        self.write_preference(ref, property_name, self.validate_preference(ref, property_name, choices))

    def table_query(self, ref, limit):
        options = self.query_options(ref) if self.model else ((), ())
        return super().table_query(ref, limit, options)

    def _link_options(self, link):
        if self.model is None:
            return (), ()
        return self.query_options(self._destination(link, self.metadata.generation))

    def navigation_query(self, link, row, limit):
        return super().navigation_query(link, row, limit, self._link_options(link))

    def row_navigation_query(self, link, row, limit):
        return super().row_navigation_query(link, row, limit, self._link_options(link))
