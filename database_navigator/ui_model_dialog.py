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


"""Inspect saved model settings independently of the current browser visit."""

import tkinter as tk
from tkinter import ttk

from .ui_sql_syntax import SqlEditor
from .ui_table import add_scrollbars, show_relationship_rows


class ModelDialog(tk.Toplevel):
    def __init__(self, parent, model, load, edit, manage, *, load_links, sql_font, current_profile, open_connections):
        super().__init__(parent)
        self.title(f'Model settings — {model}')
        self.transient(parent.winfo_toplevel())
        self.geometry('860x540')
        self.minsize(640, 420)
        self.bind('<Escape>', lambda event: self.destroy())
        self.load = load
        self.load_links = load_links
        self.revision = 0
        self.tables = ()
        self.profile_names = ()
        self.current_profile = current_profile
        self.relationships = {}
        self.database_links = {}
        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        self.tabs = ttk.Notebook(body)
        self.tabs.pack(fill='both', expand=True)
        model_tab = ttk.Frame(self.tabs, padding=8)
        self.table_tab = table_tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(model_tab, text='Model settings')
        self.tabs.add(table_tab, text='Table settings')

        model_tab.columnconfigure(0, weight=1)
        model_tab.rowconfigure((1, 3, 5), weight=1, uniform='sections')
        ttk.Label(model_tab, text='Startup SQL (last successful Send)').grid(row=0, column=0, sticky='w')
        self.startup = self.text_area(model_tab, row=1, widget_type=SqlEditor, font=sql_font)

        header = ttk.Frame(model_tab)
        header.grid(row=2, column=0, sticky='ew', pady=(6, 0))
        self.relationship_heading = ttk.Label(header, text='Custom relationships')
        self.relationship_heading.pack(side='left')
        self.relationships_button = ttk.Button(header, text='Manage relationships…', command=lambda: manage(self.selected_relationship()))
        self.relationships_button.pack(side='right')
        frame = ttk.Frame(model_tab)
        frame.grid(row=3, column=0, sticky='nsew')
        self.mappings = ttk.Treeview(frame, columns=('relationship',), show='headings',
                                     selectmode='browse', height=2)
        self.mappings.heading('relationship', text='Relationship', anchor='w')
        add_scrollbars(frame, self.mappings)

        connections = ttk.Frame(model_tab)
        connections.grid(row=4, column=0, sticky='ew', pady=(6, 0))
        self.connection_heading = ttk.Label(connections, text='Connections')
        self.connection_heading.pack(side='left')
        self.connect_button = ttk.Button(connections, text='Connect…',
                                         command=lambda: open_connections(self.selected_profile()))
        self.connect_button.pack(side='right')
        frame = ttk.Frame(model_tab)
        frame.grid(row=5, column=0, sticky='nsew')
        self.profiles = tk.Listbox(frame, exportselection=False, width=1, height=2)
        add_scrollbars(frame, self.profiles)

        table_tab.rowconfigure(1, weight=1)
        table_tab.columnconfigure(0, weight=1, uniform='panes')
        table_tab.columnconfigure(1, weight=2, uniform='panes')
        ttk.Label(table_tab, text='Tables').grid(row=0, column=0, sticky='w')
        self.heading = ttk.Label(table_tab)
        self.heading.grid(row=0, column=1, sticky='w')
        frame = ttk.Frame(table_tab)
        frame.grid(row=1, column=0, sticky='nsew', padx=(0, 8))
        self.items = tk.Listbox(frame, exportselection=False, width=1, height=1)
        add_scrollbars(frame, self.items)
        self.details = self.text_area(table_tab, row=1, column=1)
        self.items.bind('<<ListboxSelect>>', self.show)
        self.tabs.bind('<<NotebookTabChanged>>', self.load_selected_links)
        actions = ttk.Frame(table_tab)
        actions.grid(row=2, column=1, sticky='w', pady=(6, 0))
        self.edit_buttons = []
        for label, name in (('Choose columns…', 'columns'), ('Set sort order…', 'order_by')):
            button = ttk.Button(actions, text=label, state='disabled',
                                command=lambda n=name: edit(self, self.selected_table(), n))
            button.pack(side='left')
            self.edit_buttons.append(button)
        footer = ttk.Frame(body)
        footer.pack(fill='x', pady=(8, 0))
        ttk.Button(footer, text='Close', command=self.destroy).pack(side='right')
        ttk.Button(footer, text='Refresh', command=self.reload).pack(side='right')
        self.status = tk.StringVar()
        ttk.Label(footer, textvariable=self.status, wraplength=430).pack(side='left')
        self.reload()

    def text_area(self, parent, row, column=0, *, widget_type=tk.Text, **options):
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=column, sticky='nsew')
        widget = widget_type(frame, wrap='none', state='disabled', width=1, height=1, **options)
        add_scrollbars(frame, widget)
        return widget

    @staticmethod
    def set_text(widget, text):
        widget.configure(state='normal')
        widget.delete('1.0', 'end')
        widget.insert('1.0', text)
        widget.configure(state='disabled')

    def destroy(self):
        super().destroy()
        self.status = None

    def reload(self):
        self.revision += 1
        revision = self.revision
        self.status.set('Loading model settings…')
        self.load(completed=self.loaded, failed=lambda exc: self.status.set(str(exc)),
                  current=lambda: self.winfo_exists() and self.revision == revision)

    def selected_table(self):
        indexes = self.items.curselection()
        return self.tables[indexes[0]].table if indexes else None

    def selected_profile(self):
        indexes = self.profiles.curselection()
        return self.profile_names[indexes[0]] if indexes else None

    def show_profiles(self, names):
        previous = self.selected_profile()
        current = self.current_profile()
        selected = previous if previous in names else current
        self.profile_names = names
        self.profiles.delete(0, 'end')
        for i, name in enumerate(names):
            self.profiles.insert('end', f'{name} (Current)' if name == current else name)
            if name == selected:
                self.profiles.selection_set(i)
                self.profiles.see(i)
        self.connection_heading.configure(text='Connections' if names else 'No saved connections')

    def selected_relationship(self):
        selected = self.mappings.selection()
        return int(selected[0]) if selected else None

    def show_relationships(self, records):
        selected = self.selected_relationship()
        rows = [(record.id, record.relationship.notation()) for record in records]
        self.relationships = {f'custom:{identifier}': notation for identifier, notation in rows}
        show_relationship_rows(self.mappings, rows)
        if selected is not None and self.mappings.exists(str(selected)):
            self.mappings.selection_set(str(selected))
            self.mappings.focus(str(selected))
            self.mappings.see(str(selected))
        self.relationship_heading.configure(text='Custom relationships' if records else 'No custom relationships')

    def loaded(self, result):
        previous = self.selected_table()
        (sql, self.tables, records), profiles = result
        self.show_profiles(profiles)
        self.database_links = {}
        self.show_relationships(records)
        startup_text = sql or 'No startup SQL saved.'
        if self.startup.get('1.0', 'end-1c') != startup_text:
            self.set_text(self.startup, startup_text)
            if sql:
                self.startup.schedule_highlight()
        self.items.delete(0, 'end')
        index = 0
        for i, setting in enumerate(self.tables):
            self.items.insert('end', setting.table.display_table)
            if setting.table == previous:
                index = i
        if self.tables:
            self.items.selection_set(index)
            self.items.activate(index)
            self.items.see(index)
        self.status.set('')
        self.show()

    def load_selected_links(self, event=None):
        indexes = self.items.curselection()
        if not indexes or self.tabs.select() != str(self.table_tab):
            return
        setting = self.tables[indexes[0]]
        mappings = self.database_links
        if setting.table in mappings or not any(link.relationship_name.startswith('pg:') for link in setting.links):
            return
        mappings[setting.table] = None

        def loaded(links):
            mappings[setting.table] = {link.selection: link.notation() for link in links
                                       if link.relationship.origin == 'database'}
            if self.selected_table() == setting.table:
                self.show()

        self.load_links(setting.table, completed=loaded, failed=lambda exc: loaded(()),
                        current=lambda: self.winfo_exists() and mappings is self.database_links)

    def show(self, event=None):
        indexes = self.items.curselection()
        for button in self.edit_buttons:
            button.configure(state='normal' if indexes else 'disabled')
        if indexes:
            setting = self.tables[indexes[0]]
            self.heading.configure(text=setting.table.display_table)
            links = {}
            mappings = self.database_links.get(setting.table)
            for saved in setting.links:
                if saved.relationship_name.startswith('pg:'):
                    declaring = saved.child_table or setting.table
                    constraint = saved.relationship_name.removeprefix('pg:')
                    label = f'Foreign key {constraint} on {declaring.display_table}'
                    name = label if mappings is None else mappings.get(saved, f'{label} (mapping unavailable)')
                else:
                    name = self.relationships[saved.relationship_name]
                links[saved.direction] = name
            text = '\n\n'.join((
                'Selected columns (display order)\n' + (setting.columns_error or ', '.join(setting.columns) or 'All columns'),
                'Row sort order\n' + (setting.order_error or ', '.join(f'{n} {d}' for n, d in setting.order) or 'No sort order'),
                'Default direction\n' + (setting.direction or 'Automatic').title(),
                'Parent relationship\n' + links.get('parent', 'No saved selection'),
                'Child relationship\n' + links.get('child', 'No saved selection')))
        else:
            self.heading.configure(text='Table settings')
            text = 'Select a table.' if self.tables else 'No tables with saved settings.'
        self.set_text(self.details, text)
        self.load_selected_links()
