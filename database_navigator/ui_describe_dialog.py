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


"""Modeless, tabbed display of one PostgreSQL table description."""

import tkinter as tk
from tkinter import ttk

from .ui_table import add_scrollbars


__all__ = ['DescribeDialog']


_SECTIONS = (
    ('Columns', (('Column', 170), ('Type', 190), ('Nullable', 75), ('PK position', 88),
                 ('Collation', 110), ('Default / generation', 240))),
    ('Indexes', (('Index', 190), ('Method', 85), ('Kind', 140), ('Constraint', 160),
                 ('Valid', 65), ('Definition', 420))),
    ('Constraints', (('Constraint', 190), ('Kind', 140), ('Definition', 480))),
    ('Foreign keys', (('Constraint', 190), ('References', 210), ('Definition', 480))),
    ('Referenced by', (('Constraint', 190), ('Referencing table', 210), ('Definition', 480))),
)
_KINDS = {'p': 'Primary key', 'u': 'Unique', 'x': 'Exclusion', 'c': 'Check',
          'n': 'Not null', 't': 'Constraint trigger'}


def _column_default(column):
    if column.identity:
        mode = 'ALWAYS' if column.identity == 'a' else 'BY DEFAULT'
        return f'GENERATED {mode} AS IDENTITY'
    if column.generated:
        storage = 'STORED' if column.generated == 's' else 'VIRTUAL'
        return f'GENERATED ALWAYS AS ({column.default}) {storage}'
    return column.default or ''


def _section_rows(description):
    table = description.table
    positions = {name: i for i, name in enumerate(table.primary_key, 1)}
    columns = [(c.column.name, c.column.data_type, 'Yes' if c.column.nullable else 'No',
                positions.get(c.column.name, ''), c.collation or '', _column_default(c))
               for c in description.columns]
    indexes = [(i.name, i.method, _KINDS.get(i.constraint_type, 'Unique' if i.unique else 'Index'),
                i.constraint or '', 'Yes' if i.valid else 'No', i.definition) for i in description.indexes]
    constraints, outgoing, incoming = [], [], []
    for c in description.constraints:
        if c.kind != 'f':
            constraints.append((c.name, _KINDS.get(c.kind, c.kind), c.definition))
        else:
            if c.table == table.ref:
                outgoing.append((c.name, c.referenced_table.display_table, c.definition))
            if c.referenced_table == table.ref:
                incoming.append((c.name, c.table.display_table, c.definition))
    return columns, indexes, constraints, outgoing, incoming


class DescribeDialog(tk.Toplevel):
    def __init__(self, parent, load):
        super().__init__(parent)
        self.title('Describe table')
        self.transient(parent.winfo_toplevel())
        self.geometry('920x500')
        self.minsize(540, 330)
        self.bind('<Escape>', lambda event: self.destroy())
        self.load = load
        self.details = False
        self.target = None
        self.revision = 0
        body = ttk.Frame(self, padding=10)
        body.pack(fill='both', expand=True)
        self.tabs = ttk.Notebook(body)
        self.tabs.pack(fill='both', expand=True)
        self.trees = []
        for label, fields in _SECTIONS:
            frame = ttk.Frame(self.tabs)
            self.tabs.add(frame, text=label)
            headings = tuple(name for name, _ in fields)
            tree = ttk.Treeview(frame, columns=headings, show='headings', selectmode='browse', height=8)
            for name, width in fields:
                tree.heading(name, text=name)
                tree.column(name, width=width, minwidth=width, stretch=name == headings[-1])
            add_scrollbars(frame, tree)
            tree.bind('<<TreeviewSelect>>', self.show_selection)
            self.trees.append(tree)
        self.tabs.bind('<<NotebookTabChanged>>', self.show_selection)
        preview_frame = ttk.Frame(body)
        preview_frame.pack(fill='x', pady=(8, 0))
        self.preview = tk.Text(preview_frame, height=4, width=1, wrap='none', state='disabled',
                               font='TkFixedFont', exportselection=False)
        add_scrollbars(preview_frame, self.preview)
        buttons = ttk.Frame(body)
        buttons.pack(fill='x', pady=(8, 0))
        ttk.Button(buttons, text='Close', command=self.destroy).pack(side='right')
        self.copy = ttk.Button(buttons, text='Copy', state='disabled', command=self.copy_selection)
        self.copy.pack(side='right', padx=6)
        self.retry = ttk.Button(buttons, text='Retry', command=lambda: self.display(self.target, force=True))
        self.status = ttk.Label(buttons, anchor='w', wraplength=390)
        self.status.pack(side='left', fill='x', expand=True)
        self.rows = None

    def display(self, target, *, force=False):
        if target == self.target and not force:
            return
        self.target = target
        self.revision += 1
        revision = self.revision
        self.rows = None
        self.retry.pack_forget()
        self.tabs.select(0)
        for i, tree in enumerate(self.trees):
            tree.delete(*tree.get_children())
            self.tabs.tab(i, text=_SECTIONS[i][0])
        self.show_selection()
        name = getattr(target, 'display_table', None)
        self.title(f'Describe — {name}' if name else 'Describe table')
        if target is None:
            self.status.configure(text='Select a linked table.' if self.details else 'No source table is available.')
            return
        self.status.configure(text='Loading table definition…')

        def failed(exc):
            self.status.configure(text=f'Could not describe table: {exc}')
            self.retry.pack(side='right')

        self.load(target, completed=self.loaded, failed=failed,
                  current=lambda: self.winfo_exists() and revision == self.revision)

    def loaded(self, description):
        self.title(f'Describe — {description.table.ref.display_table}')
        self.rows = _section_rows(description)
        for i, (tree, rows) in enumerate(zip(self.trees, self.rows)):
            self.tabs.tab(i, text=f'{_SECTIONS[i][0]} ({len(rows)})')
            for n, row in enumerate(rows):
                tree.insert('', 'end', iid=str(n), values=row)
            if rows:
                tree.selection_set('0')
                tree.focus('0')
        self.show_selection()

    def show_selection(self, event=None):
        i = self.tabs.index('current')
        selected = self.trees[i].selection()
        value = ''
        if self.rows is not None:
            self.status.configure(text='' if self.rows[i] else f'No entries in {_SECTIONS[i][0]}.')
            if selected:
                row = self.rows[i][int(selected[0])]
                value = (row[-1] if i else '\n'.join(f'{field}: {item}' for (field, _), item
                                                     in zip(_SECTIONS[i][1], row) if item != ''))
        self.preview.configure(state='normal')
        self.preview.replace('1.0', 'end', value)
        self.preview.configure(state='disabled')
        self.preview.xview_moveto(0)
        self.preview.yview_moveto(0)
        self.copy.configure(state='normal' if value else 'disabled')

    def copy_selection(self):
        self.clipboard_clear()
        self.clipboard_append(self.preview.get('1.0', 'end-1c'))
