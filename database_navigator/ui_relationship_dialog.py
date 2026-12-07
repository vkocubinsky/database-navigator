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

"""Custom relationship editor. Database work is supplied as asynchronous callbacks."""

import tkinter as tk
from tkinter import messagebox, ttk

from .ui_table import show_relationship_rows
from .metadata_models import Relationship, TableRef


__all__ = ["RelationshipDialog"]


class RelationshipDialog(tk.Toplevel):
    def __init__(self, parent, controller, *, selected=None):
        super().__init__(parent)
        self.withdraw()
        self.controller = controller
        self.records = {}
        self.identifier = None
        self.busy = False
        self.loaded = False
        self.columns = ((), ())
        self.controls = []
        self.title(f'Custom relationships — {controller.model}')
        owner = parent.winfo_toplevel()
        self.transient(owner)
        self.protocol('WM_DELETE_WINDOW', self.cancel)
        self.bind('<Escape>', lambda event: self.cancel())
        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(2, weight=1)
        body.rowconfigure(4, weight=1)
        ttk.Label(body, text=f'Custom relationships for model: {controller.model}',
                  font=('TkDefaultFont', 12, 'bold')).grid(row=0, column=0, sticky='w')
        ttk.Label(body, text='Stored locally and used in both directions. Database foreign keys are unchanged.'
                  ).grid(row=1, column=0, sticky='w', pady=(4, 8))
        self.relationships = self.tree(body, ('relationship',), ('Relationship',), height=5, row=2)
        actions = ttk.Frame(body)
        actions.grid(row=3, column=0, sticky='ew', pady=6)
        self.button(actions, 'Add', self.new)
        self.edit_button = self.button(actions, 'Edit', self.edit)
        self.delete_button = self.button(actions, 'Delete', self.delete)
        self.button(actions, 'Reload list', self.reload)
        self.relationships.bind('<<TreeviewSelect>>', lambda event: self.update_controls())
        self.relationships.bind('<Double-1>', lambda event: self.edit())

        self.editor_title = tk.StringVar()
        editor = ttk.LabelFrame(body, text='Relationship definition', padding=10)
        editor.grid(row=4, column=0, sticky='nsew', pady=6)
        editor.columnconfigure(0, weight=1)
        editor.rowconfigure(3, weight=1)
        ttk.Label(editor, textvariable=self.editor_title).grid(row=0, column=0, sticky='w')
        endpoints = ttk.Frame(editor)
        endpoints.grid(row=1, column=0, sticky='ew', pady=6)
        self.endpoints = []
        self._endpoint_traces = []
        for index, label in enumerate(('Child table', 'Parent table')):
            frame = ttk.Frame(endpoints)
            frame.grid(row=0, column=index, sticky='ew', padx=(0, 12) if index == 0 else 0)
            endpoints.columnconfigure(index, weight=1)
            ttk.Label(frame, text=label).grid(row=0, column=0, columnspan=2, sticky='w')
            variables = []
            for row, name in enumerate(('Schema', 'Table'), 1):
                ttk.Label(frame, text=name).grid(row=row, column=0, sticky='w', padx=(0, 6))
                variable = tk.StringVar()
                entry = ttk.Entry(frame, textvariable=variable)
                entry.grid(row=row, column=1, sticky='ew', pady=2)
                self.controls.append((entry, 'normal'))
                trace = variable.trace_add('write', self.invalidate_columns)
                self._endpoint_traces.append((variable, trace))
                variables.append(variable)
            frame.columnconfigure(1, weight=1)
            self.endpoints.append(variables)
        load_bar = ttk.Frame(editor)
        load_bar.grid(row=2, column=0, sticky='ew')
        self.button(load_bar, 'Load columns', self.load_columns)
        ttk.Label(load_bar, text='Blank schema uses the connection search path.'
                  ).pack(side='left', padx=6)
        self.pairs = self.tree(editor, ('child', 'parent'), ('Child column', 'Parent column'), height=4, row=3)
        selectors = ttk.Frame(editor)
        selectors.grid(row=4, column=0, sticky='ew', pady=6)
        self.column_vars = [tk.StringVar(), tk.StringVar()]
        self.combos = []
        for variable in self.column_vars:
            combo = ttk.Combobox(selectors, textvariable=variable, state='readonly', width=24)
            combo.pack(side='left', fill='x', expand=True, padx=(0, 6))
            self.combos.append(combo)
        self.pair_add = self.button(selectors, 'Add pair', self.add_pair)
        self.pair_update = self.button(selectors, 'Update pair', self.update_pair)
        pair_actions = ttk.Frame(editor)
        pair_actions.grid(row=5, column=0, sticky='ew')
        self.button(pair_actions, 'Remove pair', self.remove_pair)
        self.button(pair_actions, 'Move up', lambda: self.move_pair(-1))
        self.button(pair_actions, 'Move down', lambda: self.move_pair(1))
        self.pairs.bind('<<TreeviewSelect>>', self.select_pair)
        self.error = tk.StringVar()
        ttk.Label(body, textvariable=self.error, wraplength=820).grid(row=5, column=0, sticky='ew', pady=6)
        footer = ttk.Frame(body)
        footer.grid(row=6, column=0, sticky='ew')
        self.save_button = self.button(footer, 'Save relationship', self.save)
        self.button(footer, 'Close', self.cancel)
        self.new()
        self._place_over(owner)
        self.reload(selected)
        self.grab_set()

    def _place_over(self, owner):
        self.update_idletasks()
        if owner.state() == 'zoomed':
            # The maximized owner gives us the work area on its own monitor.
            left, top = owner.winfo_x(), owner.winfo_y()
            max_width, max_height = owner.winfo_width(), owner.winfo_height()
        else:
            left, top = self.winfo_vrootx(), self.winfo_vrooty()
            max_width, max_height = self.maxsize()
        self.minsize(min(720, max_width), min(600, max_height))
        width = min(max(880, self.winfo_reqwidth()), max_width)
        height = min(max(600, self.winfo_reqheight()), max_height)
        x = owner.winfo_x() + (owner.winfo_width() - width) // 2
        y = owner.winfo_y() + (owner.winfo_height() - height) // 2
        x = max(left, min(x, left + max_width - width))
        y = max(top, min(y, top + max_height - height))
        self.geometry(f'{width}x{height}+{x}+{y}')
        self.deiconify()

    @staticmethod
    def tree(parent, columns, headings, height, row):
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=0, sticky='nsew', pady=(6, 0))
        tree = ttk.Treeview(frame, columns=columns, show='headings', selectmode='browse', height=height)
        for column, heading in zip(columns, headings):
            tree.heading(column, text=heading)
        vertical = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        return tree

    def button(self, parent, text, command):
        button = ttk.Button(parent, text=text, command=command)
        button.pack(side='left', padx=(0, 6))
        self.controls.append((button, 'normal'))
        return button

    def update_controls(self):
        for widget, normal in self.controls:
            widget.configure(state='disabled' if self.busy else normal)
        selected = bool(self.relationships.selection())
        for button in (self.edit_button, self.delete_button):
            button.configure(state='normal' if selected and not self.busy else 'disabled')
        for widget in (*self.combos, self.pair_add, self.pair_update, self.save_button):
            widget.configure(state=('readonly' if widget in self.combos else 'normal')
                             if self.loaded and not self.busy else 'disabled')

    def run(self, operation, args, completed, message):
        self.busy = True
        self.error.set(message)
        self.update_controls()
        def ready(result):
            self.busy = False
            self.error.set('')
            self.update_controls()
            completed(result)
        operation(*args, completed=ready, failed=self.failed, current=self.winfo_exists)

    def failed(self, error):
        self.busy = False
        self.error.set(str(error))
        self.update_controls()

    def reload(self, selected=None):
        if self.busy:
            return
        def ready(records):
            self.records = {record.id: record for record in records}
            show_relationship_rows(self.relationships, ((r.id, r.relationship.notation()) for r in records))
            if selected in self.records:
                self.relationships.selection_set(str(selected))
                self.relationships.focus(str(selected))
                self.relationships.see(str(selected))
            self.update_controls()
        self.run(self.controller.list_relationships, (), ready, 'Loading custom relationships…')

    def invalidate_columns(self, *args):
        self.loaded = False
        # Traces can run while the form is being constructed.
        if hasattr(self, 'save_button'):
            self.update_controls()

    def new(self):
        if self.busy:
            return
        self.identifier = None
        self.editor_title.set('New relationship')
        schema, table = self.controller.child
        self.endpoints[0][0].set(schema or '')
        self.endpoints[0][1].set(table)
        self.endpoints[1][0].set(schema or '')
        self.endpoints[1][1].set('')
        self.pairs.delete(*self.pairs.get_children())
        for variable in self.column_vars:
            variable.set('')
        self.error.set('Enter both tables, then load columns and add column pairs.')
        self.update_controls()

    def edit(self):
        selected = self.relationships.selection()
        if self.busy or not selected:
            return
        self.identifier = int(selected[0])
        key = self.records[self.identifier].relationship
        self.editor_title.set('Editing custom relationship')
        for variables, values in zip(self.endpoints, ((key.child_table.schema, key.child_table.name),
                                                      (key.parent_table.schema, key.parent_table.name))):
            for variable, value in zip(variables, values):
                variable.set(value)
        self.pairs.delete(*self.pairs.get_children())
        for pair in zip(key.child_key, key.parent_key, strict=True):
            self.pairs.insert('', 'end', values=pair)
        self.load_columns()

    def load_columns(self):
        if self.busy:
            return
        endpoints = [tuple(variable.get() for variable in variables) for variables in self.endpoints]
        if any(not table for _, table in endpoints):
            self.error.set('Enter both table names first.')
            return
        self.loaded = False
        def ready(resolved):
            for variables, (schema, table, _) in zip(self.endpoints, resolved):
                variables[0].set(schema)
                variables[1].set(table)
            self.columns = tuple(columns for _, _, columns in resolved)
            for combo, variable, columns in zip(self.combos, self.column_vars, self.columns):
                combo.configure(values=columns)
                variable.set(columns[0] if columns else '')
            self.loaded = True
            self.update_controls()
            self.error.set('Choose column pairs in order, then save.')
        self.run(self.controller.load_columns, endpoints, ready, 'Loading relationship columns…')

    def select_pair(self, event=None):
        if self.busy:
            return
        selected = self.pairs.selection()
        if selected:
            for variable, value in zip(self.column_vars, self.pairs.item(selected[0], 'values')):
                variable.set(value)

    def add_pair(self, item=None):
        if self.busy or not self.loaded:
            return
        pair = tuple(variable.get() for variable in self.column_vars)
        if any(value not in columns for value, columns in zip(pair, self.columns)):
            self.error.set('Choose an available column on each side.')
            return
        for child in self.pairs.get_children():
            if child != item:
                existing = self.pairs.item(child, 'values')
                if any(a == b for a, b in zip(pair, existing)):
                    self.error.set('Use each child and parent column only once.')
                    return
        if item is None:
            item = self.pairs.insert('', 'end', values=pair)
        else:
            self.pairs.item(item, values=pair)
        self.pairs.selection_set(item)
        self.pairs.see(item)
        self.error.set('')

    def update_pair(self):
        selected = self.pairs.selection()
        if selected:
            self.add_pair(selected[0])

    def remove_pair(self):
        if not self.busy:
            self.pairs.delete(*self.pairs.selection())

    def move_pair(self, offset):
        selected = self.pairs.selection()
        if selected and not self.busy:
            item = selected[0]
            index = max(0, min(len(self.pairs.get_children()) - 1, self.pairs.index(item) + offset))
            self.pairs.move(item, '', index)
            self.pairs.see(item)

    def save(self):
        if self.busy or not self.loaded:
            return
        pairs = [self.pairs.item(item, 'values') for item in self.pairs.get_children()]
        if not pairs:
            self.error.set('Add at least one column pair.')
            return
        try:
            child, parent = (TableRef(*(variable.get() for variable in endpoint))
                             for endpoint in self.endpoints)
            key = Relationship(
                parent_table=parent,
                child_table=child,
                parent_key=tuple(pair[1] for pair in pairs),
                child_key=tuple(pair[0] for pair in pairs),
                origin='user_defined',
            )
        except ValueError as exc:
            self.error.set(str(exc))
            return
        def saved(record):
            self.identifier = record.id
            self.editor_title.set('Editing custom relationship')
            self.reload(record.id)
        self.run(self.controller.save, (self.identifier, key),
                 saved, 'Validating and saving relationship…')

    def delete(self):
        selected = self.relationships.selection()
        if self.busy or not selected:
            return
        identifier = int(selected[0])
        if not messagebox.askyesno('Delete custom relationship',
                                  f'Delete this declaration from the current model?\n\n'
                                  f'{self.records[identifier].relationship.notation()}', parent=self):
            return
        def deleted(_):
            if self.identifier == identifier:
                self.new()
            self.reload()
        self.run(self.controller.delete, (identifier,), deleted, 'Deleting custom relationship…')

    def cancel(self):
        if not self.busy:
            self.destroy()

    def destroy(self):
        for variable, trace in self._endpoint_traces:
            variable.trace_remove('write', trace)
        self._endpoint_traces.clear()
        super().destroy()
        self.endpoints.clear()
        self.column_vars.clear()
        self.editor_title = self.error = None
