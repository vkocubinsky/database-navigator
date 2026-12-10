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

"""UI-owned browsing state, usable without creating Tk widgets."""

from dataclasses import dataclass, field

from .metadata_models import TableRef
from .query import Query
from .relationships import NavigationLink


__all__ = ["BrowsingState", "Visit", "NavigationDefaults", "DEFAULT_LIMIT"]


DEFAULT_LIMIT = 50


class NavigationDefaults:
    """Main-thread view of confirmed preferences plus ordered pending saves."""

    def __init__(self, saved):
        self._saved = dict(saved)
        self._pending = {}

    def refresh(self, saved):
        self._saved = dict(saved)

    def get(self, name, default=None):
        for updates in reversed(tuple(self._pending.values())):
            if name in updates:
                return updates[name]
        return self._saved.get(name, default)

    def stage(self, updates):
        token = object()
        self._pending[token] = dict(updates)
        return token

    def complete(self, token, *, succeeded):
        updates = self._pending.pop(token)
        if succeeded:
            self._saved.update(updates)


@dataclass
class Visit:
    query: Query
    limit: int
    columns: tuple = ()
    rows: list | None = None
    links: list | None = None
    selected_index: int | None = 0
    related_index: int | None = 0
    search: str = ''
    direction: str = 'Parent'
    error: str | None = None
    restore_link: NavigationLink | None = None
    defaults: NavigationDefaults | None = None
    defaults_applied: bool = False
    origins: tuple[tuple[int, int], ...] = ()
    source_table: TableRef | None = None
    source_columns: tuple[str | None, ...] = ()
    master_fetch_seconds: float = 0.0
    error_sqlstate: str | None = None

    def relationship_row(self, link, index):
        """Read only direct source columns, by position regardless of their output labels."""
        if message := self.relationship_key_hint():
            raise ValueError(message)
        values = {}
        for name in link.selected_columns:
            positions = [i for i, column in enumerate(self.source_columns) if column == name]
            if len(positions) != 1:
                raise ValueError(f'Return {self.source_table.display_table}.{name} only once to browse this relationship.')
            values[name] = self.rows[index][positions[0]]
        if any(value is None for value in values.values()):
            raise ValueError(f'This row has no linked {link.display_table} row because its relationship key contains NULL.')
        return values

    def relationship_key_hint(self):
        """All links for this visit contribute keys, including links hidden by a filter."""
        needed = dict.fromkeys(name for link in self.links or () for name in link.selected_columns)
        available = set(self.source_columns)
        missing = [f'{self.source_table.display_table}.{name}' for name in needed if name not in available]
        return f"Include {', '.join(missing)} in your SELECT to browse relationships." if missing else ''


@dataclass
class BrowsingState:
    history: list[Visit] = field(default_factory=list)
    history_index: int = -1
    request_revision: int = 0
    selection_revision: int = 0
    open_revision: int = 0
    defaults: dict = field(default_factory=dict)

    @property
    def visit(self):
        return self.history[self.history_index] if self.history_index >= 0 else None
