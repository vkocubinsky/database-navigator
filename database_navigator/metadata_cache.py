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

"""Per-window immutable metadata snapshots shared by worker-owned sessions."""

from threading import Lock


__all__ = ["MetadataCache"]


class MetadataCache:
    def __init__(self):
        self._lock = Lock()
        self._generation = 0
        self._attributes = {}
        self._aliases = {}
        self._table_list = {}
        self._tables = {}
        self._descriptions = {}
        self._details = {}
        self._declarations = {}

    @property
    def generation(self):
        with self._lock:
            return self._generation

    def reset(self):
        with self._lock:
            self._generation += 1
            self._attributes.clear()
            self._aliases.clear()
            self._table_list.clear()
            self._tables.clear()
            self._descriptions.clear()
            self._details.clear()
            self._declarations.clear()

    def _read(self, cache, key, generation, discover):
        with self._lock:
            value = cache.get(key) if generation == self._generation else None
        if value is None:
            # Never hold the shared cache lock during database I/O.
            value = discover()
            with self._lock:
                if generation == self._generation:
                    cache[key] = value
        return value

    def source_attributes(self, data_access, oid, generation):
        return self._read(self._attributes, oid, generation, lambda: data_access.source_attributes(oid))

    def list_tables(self, session, generation):
        return self._read(self._table_list, None, generation, session.list_tables)

    def declarations(self, settings, generation):
        return self._read(self._declarations, None, generation, settings.relationship_keys)

    def resolve_table(self, session, table, generation):
        return self._read(self._aliases, table, generation, lambda: session.resolve(table))

    def cached_ref(self, table):
        with self._lock:
            return self._aliases.get(table)

    def table(self, session, ref, generation):
        return self._read(self._tables, ref, generation,
                          lambda: session.table(ref))

    def details(self, session, ref, generation):
        key = ref
        details = self._read(self._details, key, generation, lambda: session.details(ref))
        with self._lock:
            if generation == self._generation:
                self._tables[key] = details.table
        return details

    def description(self, data_access, table, generation):
        return self._read(self._descriptions, table.ref, generation, lambda: data_access.describe(table))
