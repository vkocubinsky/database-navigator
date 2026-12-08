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
from tkinter import font, ttk

from .ui_sql_syntax import SqlEditor
from .ui_table import add_scrollbars, show_relationship_rows


_TABLE_SETTING_LABELS = ('Selected columns (display order)', 'Row sort order', 'Default direction',
                         'Parent relationship', 'Child relationship')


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

        model_tab.columnconfigure(1, weight=1)
        model_tab.rowconfigure((0, 2, 4), weight=1, uniform='sections')
        for row, label in ((0, 'Startup SQL'), (1, 'Default row limit'),
                           (2, 'Custom relationships'), (4, 'Connections')):
            ttk.Label(model_tab, text=label).grid(row=row, column=0, sticky='nw', padx=(0, 12))
        self.startup = self.text_area(model_tab, row=0, column=1, widget_type=SqlEditor, font=sql_font)
        self.startup.master.grid_configure(pady=(0, 8))
        self.row_limit_label = ttk.Label(model_tab)
        self.row_limit_label.grid(row=1, column=1, sticky='nw', pady=(0, 8))

        relationship_actions = ttk.Frame(model_tab)
        relationship_actions.grid(row=3, column=1, sticky='ew', pady=(2, 8))
        self.relationship_empty = ttk.Label(relationship_actions)
        self.relationship_empty.pack(side='left')
        self.relationships_button = ttk.Button(relationship_actions, text='Manage relationships…', command=lambda: manage(self.selected_relationship()))
        self.relationships_button.pack(side='right')
        frame = ttk.Frame(model_tab)
        frame.grid(row=2, column=1, sticky='nsew')
        self.mappings = ttk.Treeview(frame, columns=('relationship',), show='headings',
                                     selectmode='browse', height=2)
        self.mappings.heading('relationship', text='Relationship', anchor='w')
        add_scrollbars(frame, self.mappings)

        connections = ttk.Frame(model_tab)
        connections.grid(row=5, column=1, sticky='ew', pady=(2, 0))
        self.connection_empty = ttk.Label(connections)
        self.connection_empty.pack(side='left')
        self.connect_button = ttk.Button(connections, text='Connect…',
                                         command=lambda: open_connections(self.selected_profile()))
        self.connect_button.pack(side='right')
        frame = ttk.Frame(model_tab)
        frame.grid(row=4, column=1, sticky='nsew')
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
        detail_font = font.nametofont('TkDefaultFont', root=self)
        value_offset = max(detail_font.measure(label) for label in _TABLE_SETTING_LABELS) + 12
        self.details = self.text_area(table_tab, row=1, column=1, font=detail_font, tabs=(value_offset,),
                                      tabstyle='wordprocessor', padx=6, pady=6, spacing3=8)
        self.items.bind('<<ListboxSelect>>', self.show)
        self.tabs.bind('<<NotebookTabChanged>>', self.load_selected_links)
        self.edit_buttons = []
        for label, name in (('Choose columns…', 'columns'), ('Set sort order…', 'order_by')):
            button = ttk.Button(self.details, text=label,
                                command=lambda n=name: edit(self, self.selected_table(), n))
            self.bind_detail_scrolling(button)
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

    def bind_detail_scrolling(self, button):
        # Embedded buttons receive the gesture. Let Text handle its native axes and modifiers.
        def forward(event, sequence):
            options = {'state': event.state}
            if 'Wheel' in sequence or 'Scroll' in sequence:
                options['delta'] = event.delta
            self.details.event_generate(sequence, **options)
            return 'break'

        for sequence in self.details.bind_class('Text'):
            if ('MouseWheel' in sequence or 'TouchpadScroll' in sequence
                    or 'Button-4' in sequence or 'Button-5' in sequence):
                button.bind(sequence, lambda event, seq=sequence: forward(event, seq))

    def display_table_values(self, values):
        details = self.details
        details.configure(state='normal')
        # Detach the buttons before deleting their lines so Tk keeps the widgets alive.
        for window in details.window_names():
            details.window_configure(window, window='')
        details.delete('1.0', 'end')
        if values:
            for i, (label, value) in enumerate(zip(_TABLE_SETTING_LABELS, values, strict=True)):
                if i:
                    details.insert('end', '\n')
                details.insert('end', f'{label}\t{value}')
                if i < len(self.edit_buttons):
                    details.insert('end', '\n\t')
                    details.window_create('end', window=self.edit_buttons[i])
        else:
            details.insert('end', 'Select a table.' if self.tables else 'No tables with saved settings.')
        details.configure(state='disabled')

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
        self.connection_empty.configure(text='' if names else 'No saved connections')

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
        self.relationship_empty.configure(text='' if records else 'No custom relationships')

    def loaded(self, result):
        previous = self.selected_table()
        (sql, self.tables, records), profiles, limit = result
        self.row_limit_label.configure(text=str(limit))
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
            values = (
                setting.columns_error or ', '.join(setting.columns) or 'All columns',
                setting.order_error or ', '.join(f'{n} {d}' for n, d in setting.order) or 'No sort order',
                (setting.direction or 'Automatic').title(),
                links.get('parent', 'No saved selection'),
                links.get('child', 'No saved selection'),
            )
        else:
            self.heading.configure(text='Table settings')
            values = ()
        self.display_table_values(values)
        self.load_selected_links()
