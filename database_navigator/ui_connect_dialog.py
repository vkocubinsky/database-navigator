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

"""Manage named model connections independently of the active browser."""

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from .connection_settings import connection_fields, fields_conninfo, profile_conninfo
from .ui_table import add_scrollbars


__all__ = ["ConnectDialog"]


class ConnectDialog(tk.Toplevel):
    def __init__(self, parent, active_model, controller, *, profile=None, connected=None,
                 initial_model=None, error=None, close=None, profile_changed=None, model_changed=None):
        super().__init__(parent)
        self.title('Connect…')
        self.transient(parent.winfo_toplevel())
        self.geometry('760x520')
        self.minsize(650, 440)
        self.active_model = active_model
        self.controller = controller
        self.catalog = {}
        self.busy = False
        self.connected = connected
        self.model_changed = model_changed
        self.model_ids = {}
        self.profile_changed = profile_changed
        self.close_action = close or self.destroy
        self.connecting = False
        self.requested_profile = None
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda event: self.close())
        body = ttk.Frame(self, padding=12)
        body.pack(fill='both', expand=True)
        body.columnconfigure((0, 1), weight=1, uniform='lists')
        body.rowconfigure(0, weight=1)
        models = ttk.LabelFrame(body, text='Models', padding=5)
        models.grid(row=0, column=0, sticky='nsew', padx=(0, 4))
        profiles = ttk.LabelFrame(body, text='Connections', padding=5)
        profiles.grid(row=0, column=1, sticky='nsew', padx=(4, 0))
        self.models = self.name_list(models, self.show_model)
        self.profiles = self.name_list(profiles, self.show_profile)
        self.add_model = self.button(models, 'New model…', self.create_model)
        self.rename = self.button(models, 'Rename…', self.rename_model)
        self.delete_model = self.button(models, 'Delete…', self.remove_model)
        self.add_profile = self.button(profiles, 'New connection', self.new_profile)
        self.rename_profile = self.button(profiles, 'Rename…', self.edit_profile_name)
        self.delete_profile = self.button(profiles, 'Delete…', self.remove_profile)

        editor = ttk.Frame(body)
        editor.grid(row=1, column=0, columnspan=2, sticky='ew', pady=(8, 0))
        editor.columnconfigure(1, weight=1)
        ttk.Label(editor, text='Connection name').grid(row=0, column=0, sticky='w', padx=(0, 8))
        self.name = ttk.Entry(editor)
        self.name.grid(row=0, column=1, sticky='ew')
        self.advanced = tk.BooleanVar(self, value=False)
        self.toggle = ttk.Checkbutton(editor, text='Advanced connection string', variable=self.advanced,
                                      command=self.change_mode)
        self.toggle.grid(row=1, column=1, sticky='w', pady=3)
        self.basic = ttk.Frame(editor)
        self.basic.grid(row=2, column=0, columnspan=2, sticky='ew')
        self.fields = {}
        for index, (key, label) in enumerate((('host', 'Host'), ('port', 'Port'),
                                               ('dbname', 'Database'), ('user', 'User'))):
            row, col = divmod(index, 2)
            col *= 2
            ttk.Label(self.basic, text=label).grid(row=row, column=col, sticky='w', padx=(0, 8))
            entry = ttk.Entry(self.basic, width=16)
            entry.grid(row=row, column=col + 1, sticky='ew', padx=(0, 8))
            self.basic.columnconfigure(col + 1, weight=1)
            self.fields[key] = entry
        self.details = ttk.Frame(editor)
        self.details.grid(row=2, column=0, columnspan=2, sticky='ew')
        field = ttk.Frame(self.details)
        field.pack(fill='x')
        self.conninfo = tk.Text(field, height=2, width=1, wrap='none', undo=False)
        add_scrollbars(field, self.conninfo)
        ttk.Label(self.details, text='host=localhost port=5432 dbname=shop user=reader\n'
                  'postgresql://reader@localhost/shop   or   service=staging').pack(anchor='w')
        self.details.grid_remove()
        ttk.Label(editor, text='Password').grid(row=3, column=0, sticky='w', padx=(0, 8))
        self.password = ttk.Entry(editor, show='•', exportselection=False)
        self.password.grid(row=3, column=1, sticky='ew', pady=(4, 0))
        ttk.Label(editor, text='Optional. Used for this session only.').grid(row=4, column=1, sticky='w')
        actions = ttk.Frame(body)
        actions.grid(row=2, column=0, columnspan=2, sticky='ew', pady=(10, 0))
        self.test = self.button(actions, 'Test connection', self.test_profile)
        self.save = self.button(actions, 'Save connection', self.save_profile)
        self.refresh = self.button(actions, 'Refresh', self.reload)
        dialog_actions = ttk.Frame(actions)
        dialog_actions.pack(side='right')
        self.connect = self.button(dialog_actions, 'Connect', self.open_profile)
        self.button(dialog_actions, 'Close', self.close)
        self.status = ttk.Label(body, anchor='w', wraplength=510)
        self.status.grid(row=3, column=0, columnspan=2, sticky='ew', pady=(5, 0))
        self.reload(initial_model or active_model, profile, error=error)

    def close(self):
        if not self.connecting:
            self.close_action()

    def destroy(self):
        super().destroy()
        self.advanced = None

    def show_mode(self):
        if self.advanced.get():
            self.basic.grid_remove()
            self.details.grid()
        else:
            self.details.grid_remove()
            self.basic.grid()

    def fill_fields(self, values):
        for key, entry in self.fields.items():
            entry.configure(state='normal')
            entry.delete(0, 'end')
            entry.insert(0, values.get(key, ''))

    def basic_text(self):
        return fields_conninfo({key: entry.get() for key, entry in self.fields.items()})

    def change_mode(self):
        try:
            if self.advanced.get():
                text = self.basic_text() if any(entry.get() for entry in self.fields.values()) else ''
                self.conninfo.delete('1.0', 'end')
                self.conninfo.insert('1.0', text)
            else:
                text = self.conninfo.get('1.0', 'end-1c')
                fields = connection_fields(text) if text.strip() else {}
                if fields is None:
                    raise ValueError('This profile uses advanced options. Edit them in the connection string.')
                self.fill_fields(fields)
        except ValueError as exc:
            self.advanced.set(not self.advanced.get())
            self.status.configure(text=str(exc))
        self.show_mode()

    @staticmethod
    def button(parent, title, action):
        button = ttk.Button(parent, text=title, command=action)
        button.pack(side='left')
        return button

    @staticmethod
    def name_list(parent, selected):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True)
        widget = tk.Listbox(frame, exportselection=False, width=1, height=3)
        add_scrollbars(frame, widget)
        widget.bind('<<ListboxSelect>>', lambda event: selected())
        return widget

    @staticmethod
    def selection(widget):
        indices = widget.curselection()
        return widget.get(indices[0]) if indices else None

    @staticmethod
    def populate(widget, names, selected):
        widget.delete(0, 'end')
        for index, name in enumerate(names):
            widget.insert('end', name)
            if name == selected:
                widget.selection_set(index)
                widget.see(index)

    def update_controls(self):
        model = self.selection(self.models)
        profile = self.selection(self.profiles)
        for widget, enabled in ((self.add_model, True), (self.rename, model), (self.delete_model, model and model != self.active_model),
                                (self.add_profile, model), (self.rename_profile, profile), (self.delete_profile, profile),
                                (self.save, model), (self.connect, model and self.connected), (self.test, model), (self.refresh, True),
                                (self.name, model), (self.password, model), (self.toggle, model), (self.conninfo, model),
                                *((entry, model) for entry in self.fields.values())):
            widget.configure(state='normal' if enabled and not self.busy else 'disabled')
        for widget in (self.models, self.profiles):
            widget.configure(state='disabled' if self.busy else 'normal')

    def run(self, operation, args, message, done):
        self.busy = True
        self.status.configure(text=message)
        self.update_controls()

        def finish(callback, result):
            if not self.winfo_exists():
                return
            self.busy = self.connecting = False
            self.update_controls()
            callback(result)
            if self.requested_profile and not self.busy:
                target = self.requested_profile
                self.requested_profile = None
                self.select_profile(*target)

        operation(*args, completed=lambda result: finish(done, result),
                  failed=lambda exc: finish(lambda error: self.status.configure(text=str(error)), exc))

    def select_profile(self, model, profile):
        if self.busy:
            self.requested_profile = (model, profile)
        elif (self.selection(self.models), self.selection(self.profiles)) != (model, profile):
            self.reload(model, profile)

    def reload(self, model=None, profile=None, *, error=None, saved_conninfo=None):
        model = model or self.selection(self.models) or self.active_model
        if model == self.selection(self.models) and profile is None:
            profile = self.selection(self.profiles)

        selected_id = self.model_ids.get(model)

        def loaded(result):
            catalog, self.model_ids, active_id = result
            self.catalog = catalog
            selected = model if model in catalog else next(iter(catalog), None)
            for name, identifier in self.model_ids.items():
                if identifier == selected_id:
                    selected = name
                if active_id == identifier and name != self.active_model:
                    if model == self.active_model and selected_id is None:
                        selected = name
                    self.set_active_model(name)
            self.populate(self.models, catalog, selected)
            # Keep the entered password across Save only for the profile just written.
            keep_password = (saved_conninfo is not None and selected == model
                             and catalog[selected].get(profile) == saved_conninfo)
            self.show_model(profile, keep_password=keep_password)
            if error:
                self.status.configure(text=str(error))

        self.run(self.controller.connection_catalog, (), 'Loading connections…', loaded)

    def show_model(self, profile=None, *, keep_password=False):
        profiles = self.catalog.get(self.selection(self.models), {})
        self.populate(self.profiles, profiles, profile)
        self.show_profile(keep_password=keep_password)

    def show_profile(self, *, keep_password=False):
        if not keep_password:
            self.password.configure(state='normal')
            self.password.delete(0, 'end')
        name = self.selection(self.profiles)
        profiles = self.catalog.get(self.selection(self.models), {})
        self.name.configure(state='normal')
        self.conninfo.configure(state='normal')
        self.name.delete(0, 'end')
        self.conninfo.delete('1.0', 'end')
        text = profiles[name] if name is not None else ''
        if name is not None:
            self.name.insert(0, name)
        self.conninfo.insert('1.0', text)
        try:
            values = connection_fields(text) if text else {}
        except ValueError:
            values = None
        self.advanced.set(values is None)
        self.fill_fields(values or {})
        self.show_mode()
        self.status.configure(text='')
        self.update_controls()

    def new_profile(self):
        self.profiles.selection_clear(0, 'end')
        self.show_profile()
        self.name.focus_set()

    def create_model(self):
        name = simpledialog.askstring('New model', 'Model name', parent=self)
        if name is not None:
            self.run(self.controller.create_model, (name,), 'Creating model…', lambda _: self.reload(name))

    def rename_model(self):
        previous = self.selection(self.models)
        name = simpledialog.askstring('Rename model', 'Model name', initialvalue=previous, parent=self)
        if name is None or name == previous:
            return
        profile = self.selection(self.profiles)
        def renamed(_):
            if self.active_model == previous:
                self.set_active_model(name)
            self.reload(name, profile)

        self.connecting = True
        self.run(self.controller.rename_model, (self.model_ids[previous], previous, name),
                 'Renaming model…', renamed)

    def set_active_model(self, name):
        self.active_model = name
        if self.model_changed:
            self.model_changed(name)

    def edit_profile_name(self):
        self.name.focus_set()
        self.name.selection_range(0, 'end')

    def remove_model(self):
        model = self.selection(self.models)
        if model and model != self.active_model and messagebox.askyesno(
                'Delete model', f'Delete “{model}” and all its connections, saved SQL, table settings, '
                'and custom relationships?', parent=self, default='no'):
            self.run(self.controller.remove_model, (self.model_ids[model],), 'Deleting model…', lambda _: self.reload(self.active_model))

    def previous_profile(self, model):
        name = self.selection(self.profiles)
        return (name, self.catalog[model][name]) if name is not None else None

    def save_profile(self):
        self.submit_profile(connect=False)

    def open_profile(self):
        self.submit_profile(connect=True)

    def entered_text(self):
        return self.conninfo.get('1.0', 'end-1c') if self.advanced.get() else self.basic_text()

    def submit_profile(self, *, connect):
        model = self.selection(self.models)
        name = self.name.get()
        previous = self.previous_profile(model)
        try:
            text = profile_conninfo(self.entered_text())
        except ValueError as exc:
            self.status.configure(text=str(exc))
            return
        args = (self.model_ids[model], name, text, previous)
        if connect:
            self.connecting = True
            self.run(self.controller.connect_profile, (*args, self.password.get()), 'Connecting…', lambda _: self.connected())
        else:
            self.run(self.controller.save_connection, args, 'Saving connection…',
                     lambda _: self.saved_profile(model, previous, name, saved_conninfo=text))

    def saved_profile(self, model, previous, name, *, saved_conninfo=None):
        if self.profile_changed:
            self.profile_changed(model, previous[0] if previous else None, name)
        self.reload(model, name, saved_conninfo=saved_conninfo)

    def remove_profile(self):
        model = self.selection(self.models)
        previous = self.previous_profile(model)
        if previous and messagebox.askyesno('Delete connection', f'Delete “{previous[0]}” from “{model}”?',
                                            parent=self, default='no'):
            self.run(self.controller.remove_connection, (self.model_ids[model], previous), 'Deleting connection…',
                     lambda _: self.saved_profile(model, previous, None))

    def test_profile(self):
        try:
            text = self.entered_text()
        except ValueError as exc:
            self.status.configure(text=str(exc))
            return
        self.run(self.controller.test_connection, (text, self.password.get()), 'Testing connection…',
                 lambda _: self.status.configure(text='Connection succeeded.'))
