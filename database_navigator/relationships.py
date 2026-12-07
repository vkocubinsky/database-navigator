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

"""Relationship traversal, merging, and remembered link selection."""

from dataclasses import dataclass
from typing import Literal

from .metadata_models import Relationship, TableDetails
from .storage_models import NavigationDefault


__all__ = ["NavigationLink", "navigation_links", "default_link_index", "merge_relationships"]


@dataclass(frozen=True)
class NavigationLink:
    """A structural relationship viewed from one endpoint for browsing."""

    relationship: Relationship
    direction: Literal['parent', 'child']

    def __post_init__(self):
        if self.direction not in ('parent', 'child'):
            raise ValueError('Unknown navigation direction.')

    @property
    def ref(self):
        return self.relationship.parent_table if self.direction == 'parent' else self.relationship.child_table

    @property
    def table(self):
        return self.ref.name

    @property
    def schema(self):
        return self.ref.schema

    @property
    def columns(self):
        key = self.relationship
        return key.parent_key if self.direction == 'parent' else key.child_key

    @property
    def selected_columns(self):
        key = self.relationship
        return key.child_key if self.direction == 'parent' else key.parent_key

    @property
    def selection(self) -> NavigationDefault:
        key = self.relationship
        if key.origin == 'database':
            if not key.name:
                raise ValueError('A database relationship requires a constraint name.')
            name = f'pg:{key.name}'
        else:
            name = f'custom:{key.relationship_id}'
        return NavigationDefault(self.direction, name, key.child_table if self.direction == 'child' else None)

    @property
    def display_table(self):
        # Labels are not SQL; display even names rejected by query generation.
        return self.ref.display_table

    def notation(self, selected_table=None):
        """Both traversal directions display the same resolved foreign-key mapping."""
        return self.relationship.notation()


def navigation_links(details):
    """Project table relationships into parent/child navigation choices."""
    links = [NavigationLink(key, 'parent') for key in details.parent_relationships]
    links += [NavigationLink(key, 'child') for key in details.child_relationships]
    # Database constraints take precedence over additional local declarations.
    return sorted(links, key=lambda link: link.relationship.origin != 'database')


def default_link_index(links, value):
    """Restore a saved identifier against the current table's discovered links."""
    if not isinstance(value, NavigationDefault):
        return None
    return next((index for index, link in enumerate(links) if link.selection == value), None)


def merge_relationships(details, keys):
    """Merge local declarations without duplicating database constraints."""
    def signature(key):
        return key.child_table, key.parent_table, key.child_key, key.parent_key

    parent_relationships, child_relationships = list(details.parent_relationships), list(details.child_relationships)
    seen = {signature(key) for key in (*parent_relationships, *child_relationships)}
    selected = details.table.ref
    for key in keys:
        sig = signature(key)
        if sig in seen:
            continue
        if key.child_table == selected:
            parent_relationships.append(key)
        if key.parent_table == selected:
            child_relationships.append(key)
        seen.add(sig)
    return TableDetails(details.table, tuple(parent_relationships), tuple(child_relationships))
