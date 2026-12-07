# Copyright (C) 2026 vkocubinsky
# SPDX-License-Identifier: GPL-3.0-or-later
"""Migrate saved relationship selections in an existing Navigator settings file."""

import argparse
from contextlib import closing
from pathlib import Path
import re
import sqlite3

from database_navigator.storage import DEFAULT_DATABASE, MODEL_RELATIONSHIP_INDEX, RELATIONSHIP_SELECTION_SCHEMA


def _target(row):
    """Return the type, local ID and constraint name, or None for a legacy SQLite link."""
    if 'relationship_name' in row.keys():
        qualified = row['relationship_name']
        if isinstance(qualified, str):
            kind, _, name = qualified.partition(':')
            if kind == 'pg' and name:
                return kind, None, name
            if kind == 'custom' and re.fullmatch(r'[1-9][0-9]{0,18}', name):
                identifier = int(name)
                if identifier <= 2**63 - 1:
                    return kind, identifier, None
        raise ValueError('Invalid remembered relationship name.')
    if row['origin'] == 'user_defined':
        return 'custom', row['relationship_id'], None
    if row['origin'] == 'database':
        if row['constraint_name'] is None:
            return None
        return 'pg', None, row['constraint_name']
    raise ValueError('Unknown relationship origin.')


def migrate(path: Path) -> tuple[int, int] | None:
    """Return (converted, obsolete SQLite selections), or None if already current."""
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=rw', uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        db.execute('BEGIN IMMEDIATE')
        old = {row['name'] for row in db.execute('PRAGMA table_info(table_navigation_default)')}
        current = {row['name'] for row in db.execute('PRAGMA table_info(table_relationship_selection)')}
        key = {'model', 'schema_name', 'table_name', 'direction'}
        if current:
            if not old and current == key | {'relationship_type', 'relationship_id', 'constraint_name',
                                             'declaring_schema', 'declaring_table'}:
                return None
            raise ValueError('Conflicting or unrecognized relationship selection schema.')
        common = key | {'child_schema', 'child_table'}
        if old not in (common | {'relationship_name'}, common | {'origin', 'relationship_id', 'constraint_name'}):
            raise ValueError('Unrecognized settings schema.')
        db.execute(MODEL_RELATIONSHIP_INDEX)
        db.execute(RELATIONSHIP_SELECTION_SCHEMA)
        converted = skipped = 0
        for row in db.execute('SELECT * FROM table_navigation_default'):
            target = _target(row)
            if target is None:
                skipped += 1
                continue
            kind, identifier, name = target
            direction = row['direction']
            model, schema, table = row['model'], row['schema_name'], row['table_name']
            declaring_schema, declaring_table = row['child_schema'], row['child_table']
            if kind == 'custom':
                declaration = db.execute("""
                    SELECT 1 FROM model_relationship
                    WHERE model = ? AND relationship_id = ?
                      AND ((? = 'child' AND parent_schema = ? AND parent_table = ?)
                        OR (? = 'parent' AND child_schema = ? AND child_table = ?))
                """, (model, identifier, direction, schema, table, direction, schema, table)).fetchone()
                if declaration is None:
                    raise ValueError('A remembered custom relationship has a missing or mismatched declaration.')
                declaring_schema = declaring_table = None
            db.execute("""
                INSERT INTO table_relationship_selection
                    (model, schema_name, table_name, direction, relationship_type, relationship_id,
                     constraint_name, declaring_schema, declaring_table)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (model, schema, table, direction, kind, identifier, name, declaring_schema, declaring_table))
            converted += 1
        db.execute('DROP TABLE table_navigation_default')
        return converted, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path, nargs='?', default=Path(DEFAULT_DATABASE))
    try:
        result = migrate(parser.parse_args().path)
    except (ValueError, sqlite3.Error) as exc:
        parser.exit(1, f'Migration failed: {exc}\n')
    if result is None:
        print('Relationship defaults are already current.')
    else:
        converted, skipped = result
        print(f'Migrated {converted} relationship selections. Omitted {skipped} obsolete SQLite selections.')


if __name__ == '__main__':
    main()
