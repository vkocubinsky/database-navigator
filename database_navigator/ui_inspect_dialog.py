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

"""Inspect the projected fields of a fetched row in result order."""

import tkinter as tk
from tkinter import ttk
from weakref import ref

from .ui_table import add_scrollbars


__all__ = ['InspectDialog']


class InspectDialog(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.transient(parent.winfo_toplevel())
        self.geometry('720x490')
        self.minsize(400, 300)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda event: self.close())
        self.fields = ()
        self.origin = None

        body = ttk.Frame(self, padding=10)
        body.pack(fill='both', expand=True)
        filter_bar = ttk.Frame(body)
        filter_bar.pack(fill='x', pady=(0, 8))
        ttk.Label(filter_bar, text='Filter columns').pack(side='left', padx=(0, 8))
        self.pattern = tk.StringVar(self)
        self.filter_entry = ttk.Entry(filter_bar, textvariable=self.pattern)
        self.filter_entry.pack(side='left', fill='x', expand=True)

        panes = ttk.Panedwindow(body, orient='vertical')
        panes.pack(fill='both', expand=True)
        list_frame = ttk.Frame(panes)
        panes.add(list_frame, weight=2)
        self.tree = ttk.Treeview(list_frame, columns=('column', 'value'), show='headings',
                                 selectmode='browse', height=9)
        self.tree.heading('column', text='Column')
        self.tree.heading('value', text='Value')
        self.tree.column('column', width=190, minwidth=120)
        self.tree.column('value', width=430, minwidth=260)
        add_scrollbars(list_frame, self.tree)
        self.tree.bind('<<TreeviewSelect>>', self.show_value)

        value_area = ttk.Frame(panes)
        panes.add(value_area, weight=1)
        self.value_label = ttk.Label(value_area, text='Full value')
        self.value_label.pack(anchor='w', pady=(4, 3))
        value_frame = ttk.Frame(value_area)
        value_frame.pack(fill='both', expand=True)
        self.value = tk.Text(value_frame, height=5, width=1, wrap='none', font='TkFixedFont',
                             state='disabled', exportselection=False)
        add_scrollbars(value_frame, self.value)
        actions = ttk.Frame(body)
        actions.pack(fill='x', pady=(8, 0))
        ttk.Button(actions, text='Close', command=self.close).pack(side='right')
        self.copy = ttk.Button(actions, text='Copy value', command=self.copy_value, state='disabled')
        self.copy.pack(side='right', padx=6)
        self.status = ttk.Label(actions)
        self.status.pack(side='left')
        self.trace = self.pattern.trace_add('write', self.filter_columns)

    def display(self, grid, index, pane, table):
        self.origin = ref(grid)
        self.fields = tuple((name, None if value is None else str(value))
                            for name, value in zip(grid.columns, grid.rows[index], strict=True))
        source = f'{table.display_table} · ' if table is not None else ''
        self.title(f'Inspect — {source}{pane} row {index + 1}')
        self.tree.selection_remove(*self.tree.selection())
        self.pattern.set('')
        self.deiconify()
        self.lift()
        self.filter_entry.focus_set()

    def filter_columns(self, *_):
        selected = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        pattern = self.pattern.get().casefold()
        for index, (name, text) in enumerate(self.fields):
            if pattern not in name.casefold():
                continue
            if text is None:
                summary = '⟨SQL NULL⟩'
            elif text == '':
                summary = '⟨empty string⟩'
            else:
                summary = text[:180].replace('\r', '␍').replace('\n', '↵')
                if len(text) > 180:
                    summary += '…'
            self.tree.insert('', 'end', iid=str(index), values=(name, summary))
        visible = self.tree.get_children()
        if visible:
            item = selected[0] if selected and self.tree.exists(selected[0]) else visible[0]
            self.tree.selection_set(item)
            self.tree.focus(item)
            self.tree.see(item)
        self.status.configure(text='' if visible else 'No matching columns.')
        self.show_value()

    def show_value(self, event=None):
        selected = self.tree.selection()
        text = None
        label = 'Full value'
        if selected:
            name, text = self.fields[int(selected[0])]
            label = f'Full value · {name}'
            if text is None:
                label += ' · SQL NULL'
            elif text == '':
                label += ' · empty string'
        self.value_label.configure(text=label)
        self.value.configure(state='normal')
        self.value.replace('1.0', 'end', text or '')
        self.value.configure(state='disabled')
        self.value.xview_moveto(0)
        self.value.yview_moveto(0)
        self.copy.configure(state='normal' if text is not None else 'disabled')

    def copy_value(self):
        selected = self.tree.selection()
        if selected:
            _, text = self.fields[int(selected[0])]
            if text is not None:
                self.clipboard_clear()
                self.clipboard_append(text)

    def close(self):
        origin = self.origin() if self.origin is not None else None
        self.destroy()
        if origin is not None and origin.winfo_exists() and origin.winfo_ismapped():
            origin.focus_set()

    def destroy(self):
        self.pattern.trace_remove('write', self.trace)
        super().destroy()
        self.pattern = None
        self.fields = ()
