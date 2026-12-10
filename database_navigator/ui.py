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

"""Tkinter query results and navigation through directly related tables."""

import argparse
import tkinter as tk
import time
from tkinter import font, ttk

from . import __version__
from .ui_table import DataTable, show_relationship_rows
from .ui_state import BrowsingState, DEFAULT_LIMIT
from .controller import NavigationController
from .app_paths import application_database_path
from .navigation import Navigation
from .query import validate_limit
from .ui_connect_dialog import ConnectDialog
from .ui_model_dialog import ModelDialog
from .ui_columns_dialog import ColumnsDialog
from .ui_order_dialog import OrderDialog
from .ui_relationship_dialog import RelationshipDialog
from .ui_diagram_dialog import DiagramDialog
from .ui_describe_dialog import DescribeDialog
from .ui_inspect_dialog import InspectDialog
from .ui_table_dialog import TableDialog
from .ui_sql_completion import TableCompletion
from .ui_sql_syntax import SqlEditor


__all__ = ["Navigator", "main"]


MISSING_KEYS_DETAIL = 'Related rows are unavailable because the master query is missing columns.'


def _show_detail_message(parent, message):
    label = ttk.Label(parent, text=message, anchor='w', justify='left', width=1, wraplength=440)
    label.pack(fill='x', pady=5)
    label.bind('<Configure>', lambda event: label.configure(wraplength=max(1, event.width - 4)))


class MessageArea(ttk.Frame):
    """Show short messages on one line and keep long explanations scrollable."""

    def __init__(self, parent, status):
        super().__init__(parent)
        self.status = status
        style = ttk.Style(self)
        self.text = tk.Text(self, width=1, height=1, wrap='word', font='TkDefaultFont',
                            background=style.lookup('TFrame', 'background'),
                            foreground=style.lookup('TLabel', 'foreground'),
                            borderwidth=0, highlightthickness=0, padx=0, pady=0,
                            state='disabled', takefocus=False, exportselection=False)
        self.scroll = ttk.Scrollbar(self, orient='vertical', command=self.text.yview)
        self.text.configure(yscrollcommand=self.scroll.set)
        self.text.pack(side='left', fill='x', expand=True)
        self.text.bind('<Configure>', self.fit_height)
        self.display([status.get()])

    def display(self, messages):
        message = '\n'.join(messages)
        self.status.set(message)
        if self.text.get('1.0', 'end-1c') == message:
            return
        self.text.configure(state='normal')
        self.text.replace('1.0', 'end', message)
        line = 1
        for part in messages:
            if part.startswith('Error:'):
                self.text.tag_add('error_prefix', f'{line}.0', f'{line}.5')
            line += part.count('\n') + 1
        self.text.configure(state='disabled')
        self.text.yview_moveto(0)
        self.fit_height()

    def fit_height(self, event=None):
        if self.text.winfo_width() <= 1:
            return
        lines = self.text.count('1.0', 'end', 'displaylines', return_ints=True)
        height = max(1, min(lines, 4))
        if int(self.text.cget('height')) != height:
            self.text.configure(height=height)
        if lines > height:
            self.scroll.pack(side='right', fill='y')
        else:
            self.scroll.pack_forget()


class RelatedContent(ttk.Frame):
    """Content for the single selected relationship."""

    def __init__(self, parent, link):
        super().__init__(parent)
        self.link = link
        self.loading = False
        self.requested_limit = None
        self.primary_key = None
        self.primary_key_error = None
        self.grid = None
        self.row_selection = None
        self.row_selection_revision = 0
        self.content = ttk.Frame(self)
        self.content.pack(fill="both", expand=True)

    def clear(self, message=None):
        self.loading = False
        self.grid = None
        self.row_selection = None
        self.row_selection_revision += 1
        for widget in self.content.winfo_children():
            widget.destroy()
        if message:
            _show_detail_message(self.content, message)

    def show_result(self, result, limit):
        self.clear()
        columns, rows = result
        grid = self.grid = DataTable(self.content, height=12)
        grid.pack(fill="both", expand=True, pady=5)
        grid.show(columns, rows)
        ttk.Label(self.content, text=f"{len(rows)} rows fetched · limit {limit}").pack(anchor="w")


def _wrap_control_groups(container, first, second, *, align):
    """Keep control groups on separate rows when their full labels need space."""
    container.columnconfigure(0, weight=1)
    first.grid(row=0, column=0, sticky=align)
    second.grid(row=0, column=1, sticky='e', padx=(8, 0))

    def arrange(event):
        narrow = event.width < first.winfo_reqwidth() + second.winfo_reqwidth() + 8
        second.grid_configure(row=1 if narrow else 0, column=0 if narrow else 1,
                              padx=0 if narrow else (8, 0), pady=(6, 0) if narrow else 0)

    container.bind('<Configure>', arrange)


class Navigator(ttk.Frame):
    @property
    def rows(self):
        return self.results.rows

    def __init__(self, root, navigation, *, connected=None):
        super().__init__(root, padding=12)
        self.navigation = navigation
        self.state = BrowsingState()
        self.controller = NavigationController(navigation, self.state,
                                               before_metadata_reset=self.capture_visit,
                                               metadata_reset=self.show_reset_metadata)
        self.connected = connected
        self.database_name = navigation.database_name
        self.profile_name = navigation.profile_name
        self.model = navigation.model
        self.connect_dialog = None
        self.model_dialog = None
        self.property_dialog = None
        self.table_dialog = None
        self.relationship_dialog = None
        self.help_dialog = None
        self.diagram_dialog = None
        self.describe_dialog = None
        self.inspect_dialog = None
        self._links_ready = False
        self._relationship_error = None
        self._startup_save_error = None
        self.related_content = None
        self.related_index = None
        self._last_selection = None
        self._stage = "Ready. Press Send to execute the query."
        self._status_text = self._stage
        self._stage_started = time.monotonic()
        self._open_row_reason = 'Select a linked table first.'
        self._open_row_feedback = None
        self.links = []
        self.pack(fill="both", expand=True)
        root.title(f"Database Navigator {__version__} — {navigation.label} (read-only)")
        root.geometry("1200x800")
        root.minsize(800, 550)
        # Ask the window manager for its usable desktop area, preserving the
        # Dock/taskbar and menu bar instead of entering native full-screen mode.
        try:
            if root.tk.call('tk', 'windowingsystem') in ('aqua', 'win32'):
                root.state('zoomed')
            else:
                root.attributes('-zoomed', True)
        except tk.TclError:
            # Keep the normal, resizable geometry if maximization is unsupported.
            pass

        toolbar = ttk.Frame(self)
        toolbar.pack(fill="x", pady=(0, 6))
        browsing_controls = ttk.Frame(toolbar)
        tool_controls = ttk.Frame(toolbar)
        self.back_button = ttk.Button(browsing_controls, text="Back", state="disabled", command=lambda: self.move_history(-1))
        self.back_button.pack(side="left", padx=(12, 4))
        self.forward_button = ttk.Button(browsing_controls, text="Forward", state="disabled", command=lambda: self.move_history(1))
        self.forward_button.pack(side="left")
        self.reset_metadata_button = ttk.Button(browsing_controls, text="Reset cache", command=self.reset_metadata)
        self.reset_metadata_button.pack(side="left", padx=8)
        self.connect_button = ttk.Button(tool_controls, text='Connect…', command=self.show_connect,
                                         state='normal' if self.model else 'disabled')
        self.connect_button.pack(side='left', padx=(0, 8))
        self.model_button = ttk.Button(tool_controls, text='Model…', command=self.show_model,
                                       state='normal' if self.model else 'disabled')
        self.model_button.pack(side='left', padx=(0, 8))
        self.help_button = ttk.Button(tool_controls, text='Help', command=self.show_help)
        self.help_button.pack(side='left')
        self.limit = tk.StringVar(value=str(DEFAULT_LIMIT))
        self._limit_revision = self._saved_limit_revision = 0
        self._limit_save = None
        self.limit.trace_add('write', self.limit_edited)
        self.limit_box = ttk.Spinbox(tool_controls, from_=1, to=10000, increment=10, width=6,
                                     textvariable=self.limit, command=self.change_limit)
        self.limit_box.pack(side="right", padx=8)
        self.limit_box.bind("<Return>", self.change_limit)
        self.limit_box.bind("<FocusOut>", self.change_limit)
        limit_label = ttk.Label(tool_controls, text="Row limit")
        limit_label.pack(side="right")
        self._bind_limit_hint(limit_label)
        _wrap_control_groups(toolbar, browsing_controls, tool_controls, align='w')
        status_bar = ttk.Frame(self)
        status_bar.pack(side='bottom', fill='x')
        self.connection_bar = ttk.Label(
            status_bar, text=f"Database: {navigation.database_name or 'Unknown'}    |    Model: {self.model or 'None'}",
            anchor='w', padding=(0, 3))
        self.connection_bar.pack(side='left', fill='x', expand=True)
        self.missing_columns_message = ''
        self._status_error = ''
        self.error_status = ttk.Frame(status_bar)
        self.error_prefix = ttk.Label(self.error_status, text='Error: ', padding=0, takefocus=False)
        self.error_prefix.pack(side='left')
        self.error_label = ttk.Label(self.error_status, padding=0, takefocus=False)
        self.error_label.pack(side='left')
        ttk.Separator(self).pack(side='bottom', fill='x', pady=(4, 0))
        self.status = tk.StringVar(value=self._stage)
        self.message_area = MessageArea(self, self.status)
        self.message_area.pack(side='bottom', fill='x', pady=(6, 0))
        self.update_error_color()
        for event in ('<<ThemeChanged>>', '<<LightAqua>>', '<<DarkAqua>>'):
            self.error_prefix.bind(event, self.update_error_color)

        panes = self.main_panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)
        panes.bind('<Map>', self.initialize_main_split)
        left = ttk.Frame(panes)
        right = ttk.Frame(panes)
        panes.add(left, weight=2)
        panes.add(right, weight=3)
        master = ttk.Panedwindow(left, orient="vertical")
        master.pack(fill="both", expand=True)
        query_pane = ttk.Frame(master)
        master.add(query_pane, weight=0)
        query_header = ttk.Frame(query_pane)
        query_header.pack(fill="x", pady=(0, 6))
        self.send_button = ttk.Button(query_header, text="Send", width=-4, command=self.send_from_button)
        self.send_button.pack(side="right", padx=(0, 16))
        self.choose_table_button = ttk.Button(query_header, text='From table…', width=-1, command=self.choose_table)
        self.choose_table_button.pack(side='right', padx=(0, 6))
        ttk.Label(query_header, text="Free SQL", font=("TkDefaultFont", 12, "bold")).pack(side='left')
        editor_frame = ttk.Frame(query_pane)
        editor_frame.pack(fill="both", expand=True)
        self._editor_font = font.nametofont('TkFixedFont', root=root).copy()
        self._editor_font.configure(size=self._editor_font.actual('size') + 2)
        self.editor = SqlEditor(editor_frame, height=8, width=1, wrap="none", undo=True, font=self._editor_font)
        editor_y = ttk.Scrollbar(editor_frame, orient="vertical", command=self.editor.yview)
        editor_x = ttk.Scrollbar(editor_frame, orient="horizontal", command=self.editor.xview)
        self.editor.configure(yscrollcommand=editor_y.set, xscrollcommand=editor_x.set)
        self.editor.grid(row=0, column=0, sticky="nsew")
        editor_y.grid(row=0, column=1, sticky="ns")
        editor_x.grid(row=1, column=0, sticky="ew")
        editor_frame.rowconfigure(0, weight=1)
        editor_frame.columnconfigure(0, weight=1)
        self._editor_revision = self._editor_focus_revision = 0
        self.editor.edit_modified(False)
        self.editor.bind('<<Modified>>', self.editor_modified)
        self.editor.bind('<FocusOut>', self.editor_focus_out)
        self.editor.bind("<Control-Return>", self.send)
        self.editor.bind("<Command-Return>", self.send)
        browse_shortcut = '<Option-Return>' if root.tk.call('tk', 'windowingsystem') == 'aqua' else '<Alt-Return>'
        self.editor.bind(browse_shortcut, lambda event: self.send(event, focus_results=True))
        self.completion = TableCompletion(self, self.editor, self.controller.table_completions,
                                          self.controller.column_completions, self.grid_shortcut_modified,
                                          self._set_stage)
        rows_pane = ttk.Frame(master)
        master.add(rows_pane, weight=1)
        rows_header = ttk.Frame(rows_pane)
        rows_header.pack(fill="x", pady=(8, 0))
        rows_label = ttk.Label(rows_header, text="Master rows", font=("TkDefaultFont", 12, "bold"))
        row_actions = ttk.Frame(rows_header)
        self.diagram_button = ttk.Button(row_actions, text="Diagram…", width=-1, state="disabled", command=self.show_diagram)
        self.diagram_button.pack(side="right", padx=(0, 16))
        self.describe_button = ttk.Button(row_actions, text='Describe…', width=-1, state='disabled',
                                          command=self.show_description)
        self.describe_button.pack(side='right', padx=(0, 6))
        self.inspect_button = ttk.Button(row_actions, text='Inspect…', width=-1, state='disabled',
                                         command=self.inspect_row)
        self.inspect_button.pack(side='right', padx=(0, 6))
        _wrap_control_groups(rows_header, rows_label, row_actions, align='w')
        self.results = DataTable(rows_pane, height=20)
        self.results.pack(fill="both", expand=True, pady=(8, 0))
        self.results.bind_event("<<TreeviewSelect>>", self.select_row)
        self.bind_grid_shortcuts(self.results)
        details = self.detail_panes = ttk.Panedwindow(right, orient="vertical")
        details.pack(fill="both", expand=True)
        navigation = ttk.Frame(details)
        details.add(navigation, weight=2)

        def size_detail_panes():
            height = details.winfo_height()
            details.sashpos(0, max(2 * height // 5, navigation.winfo_reqheight()))
            details.sashpos(1, 4 * height // 5)

        # Wait for the toolbar to wrap before measuring one visible relationship row.
        # Once a user grabs a divider, Tk's pane weights handle subsequent resizes.
        details.bind('<Configure>', lambda event: details.after_idle(size_detail_panes))
        details.bind('<ButtonPress-1>', lambda event: details.unbind('<Configure>'))
        direction_bar = ttk.Frame(navigation)
        direction_bar.pack(fill="x")
        ttk.Label(direction_bar, text="Linked tables", font=("TkDefaultFont", 12, "bold")).pack(
            side="left", padx=(0, 16))
        action_bar = ttk.Frame(navigation)
        action_bar.pack(fill='x', pady=(8, 0))
        query_controls = ttk.Frame(action_bar)
        open_controls = ttk.Frame(action_bar)
        self.open_button = ttk.Button(open_controls, text="Open table", state="disabled",
                                      command=lambda: self.open_related(self.related_content))
        self.open_button.pack(side="right", padx=(6, 0))
        self.open_row_button = ttk.Button(open_controls, text='Open row', state='disabled',
                                          command=self.open_row)
        self.open_row_button.pack(side='right', padx=(6, 0))
        self.detail_inspect_button = ttk.Button(open_controls, text='Inspect…', width=-1, state='disabled',
                                                command=lambda: self.inspect_row(details=True))
        self.detail_inspect_button.pack(side='right', padx=(6, 0))
        self.open_row_button.bind('<Enter>', lambda event: self.show_open_row_feedback('hover'))
        self.open_row_button.bind('<Leave>', lambda event: self.show_open_row_feedback(None))
        self.columns_button = ttk.Button(query_controls, text='Columns…', width=-1, state='disabled',
                                         command=lambda: self.edit_property('columns'))
        self.columns_button.pack(side='right', padx=(6, 0))
        self.order_button = ttk.Button(query_controls, text='Sort…', width=-1, state='disabled',
                                       command=lambda: self.edit_property('order_by'))
        self.order_button.pack(side='right', padx=(6, 0))
        self.detail_diagram_button = ttk.Button(query_controls, text='Diagram…', width=-1, state='disabled',
                                               command=lambda: self.show_diagram(details=True))
        self.detail_diagram_button.pack(side='right', padx=(6, 0))
        self.detail_describe_button = ttk.Button(query_controls, text='Describe…', width=-1, state='disabled',
                                                 command=lambda: self.show_description(details=True))
        self.detail_describe_button.pack(side='right', padx=(6, 0))
        _wrap_control_groups(action_bar, query_controls, open_controls, align='e')
        ttk.Label(direction_bar, text="Show:").pack(side="left", padx=(0, 6))
        self.related_direction = tk.StringVar(value="Parent")
        self.direction_buttons = []
        for direction in ("Parent", "Child"):
            button = ttk.Radiobutton(direction_bar, text=direction, value=direction,
                                     variable=self.related_direction, state='disabled')
            button.pack(side="left", padx=(0, 6))
            self.direction_buttons.append(button)
        self.related_direction.trace_add("write", self.change_direction)
        search_bar = ttk.Frame(navigation)
        search_bar.pack(fill="x", pady=(4, 0))
        ttk.Label(search_bar, text="Search tables").pack(side="left", padx=(0, 6))
        self.related_search = tk.StringVar()
        self.search_entry = ttk.Entry(search_bar, textvariable=self.related_search)
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.related_search.trace_add("write", self.filter_related)
        list_frame = ttk.Frame(navigation)
        list_frame.pack(fill="both", expand=True, pady=(4, 0))
        self.related_list = ttk.Treeview(list_frame, columns=("relationship",),
                                         show="headings", selectmode="browse", height=1)
        self.related_list.heading("relationship", text="Relationship")
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.related_list.yview)
        horizontal = ttk.Scrollbar(list_frame, orient='horizontal', command=self.related_list.xview)
        self.related_list.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
        self.related_list.grid(row=0, column=0, sticky='nsew')
        scrollbar.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        list_frame.rowconfigure(0, weight=1)
        list_frame.columnconfigure(0, weight=1)
        self.related_list.bind("<<TreeviewSelect>>", self.select_related)
        # Check before the Treeview class binding changes the selection. A new
        # selection saves through <<TreeviewSelect>>; a repeated click confirms it here.
        self.related_list.bind('<ButtonPress-1>', self.confirm_related_selection)
        self.related_list.bind('<Return>', self.confirm_related_selection)
        self.bind_grid_shortcuts(self.related_list)
        detail_area = ttk.Frame(details, padding=8, relief="groove", borderwidth=1)
        details.add(detail_area, weight=2)
        self.detail_title = ttk.Label(detail_area, text="Detail rows", width=1, anchor="w")
        self.detail_title.pack(fill="x")
        self.sections = ttk.Frame(detail_area)
        self.sections.pack(fill="both", expand=True, pady=(6, 0))
        self.generated_pane = ttk.Frame(details, padding=(8, 0, 8, 8))
        self.generated_sql = SqlEditor(self.generated_pane, height=6, width=1, wrap="none",
                                       state="disabled", font=self._editor_font)
        sql_y = ttk.Scrollbar(self.generated_pane, orient="vertical", command=self.generated_sql.yview)
        sql_x = ttk.Scrollbar(self.generated_pane, orient="horizontal", command=self.generated_sql.xview)
        self.generated_sql.configure(yscrollcommand=sql_y.set, xscrollcommand=sql_x.set)
        self.generated_sql.grid(row=0, column=0, sticky="nsew")
        sql_y.grid(row=0, column=1, sticky="ns")
        sql_x.grid(row=1, column=0, sticky="ew")
        self.generated_pane.rowconfigure(0, weight=1)
        self.generated_pane.columnconfigure(0, weight=1)
        details.add(self.generated_pane, weight=1)
        self._poll_id = self.after(40, self._poll)
        if self.model:
            self._set_stage(f'Loading startup SQL for {self.model}…')
            self.controller.load_startup_sql(completed=self.startup_sql_ready, failed=self.startup_sql_failed)
            self.controller.load_row_limit(completed=self.display_limit,
                                           failed=lambda exc: self._set_stage(f'Could not load row limit: {exc}'),
                                           current=lambda: self._limit_revision == 0)
        self.editor.focus_set()

    def inspect_row(self, *, details=False):
        if details:
            section = self.related_content
            if section is None or section.grid is None:
                return
            grid, pane, table = section.grid, 'Detail', section.link.ref
        else:
            grid, pane, table = self.results, 'Master', self.controller.current_table
        index = grid.selected_index()
        if index is None:
            return
        if self.inspect_dialog is None or not self.inspect_dialog.winfo_exists():
            self.inspect_dialog = InspectDialog(self)
        self.inspect_dialog.display(grid, index, pane, table)

    def inspect_shortcut(self, event):
        if self.grid_shortcut_modified(event):
            return
        if event.widget is self.results:
            self.inspect_row()
        elif self.related_content is not None and event.widget is self.related_content.grid:
            self.inspect_row(details=True)
        return 'break'

    def show_description(self, *, details=False):
        if self.describe_dialog is None or not self.describe_dialog.winfo_exists():
            self.describe_dialog = DescribeDialog(self, self.controller.load_description)
        self.describe_dialog.details = details
        self.update_describe()
        self.describe_dialog.lift()

    def selected_detail_table(self):
        if self._links_ready and self.related_index is not None:
            return self.links[self.related_index].ref
        return None

    def update_describe(self):
        master = self.controller.describe_master_target
        detail = self.selected_detail_table()
        self.describe_button.configure(state='normal' if master else 'disabled')
        self.detail_describe_button.configure(state='normal' if detail else 'disabled')
        dialog = self.describe_dialog
        if dialog is not None and dialog.winfo_exists():
            dialog.display(detail if dialog.details else master)

    def update_table_tools(self, message=None):
        self.update_describe()
        self.update_diagram(message)

    def show_diagram(self, *, details=False):
        if not self._links_ready or (details and self.related_index is None):
            return
        if self.diagram_dialog is None or not self.diagram_dialog.winfo_exists():
            self.diagram_dialog = DiagramDialog(self, self.select_diagram_link)
        if self.diagram_dialog.details != details:
            self.diagram_dialog.snapshot = None
            self.diagram_dialog.set_details(details)
        self.diagram_dialog.lift()
        self.update_diagram()

    def update_diagram(self, message=None):
        self.diagram_button.configure(state='normal' if self._links_ready else 'disabled')
        detail_table = self.selected_detail_table()
        self.detail_diagram_button.configure(state='normal' if detail_table else 'disabled')
        dialog = self.diagram_dialog
        if dialog is None or not dialog.winfo_exists():
            return
        table = detail_table if dialog.details else self.controller.current_table
        if not self._links_ready or table is None:
            dialog.snapshot = None
            dialog.title('Relationship diagram')
            dialog.message(message or ('Select a linked table to view its diagram.' if self._links_ready
                                       else 'Loading the current table’s relationships…'))
            return
        if dialog.snapshot and dialog.snapshot[0] is self.links and dialog.snapshot[1] == table:
            if not dialog.details:
                dialog.highlight(self.related_index)
            return
        snapshot = (self.links, table)
        dialog.snapshot = snapshot
        dialog.title(f'Relationship diagram — {table.display_table}')
        dialog.message('Loading relationships…')

        def loaded(result):
            dialog.show(*result, None if dialog.details else self.related_index)

        def failed(exc):
            dialog.snapshot = None
            dialog.message(f'Could not load diagram: {exc}')

        self.controller.load_diagram(table, completed=loaded, failed=failed,
                                    current=lambda: dialog.winfo_exists() and dialog.snapshot is snapshot)

    def select_diagram_link(self, index):
        if not self._links_ready or not 0 <= index < len(self.links):
            return
        # A diagram always shows both directions. Reveal a clicked link even if
        # the list's temporary search or direction filter currently hides it.
        if not self.related_list.exists(str(index)):
            self._links_ready = False
            direction = self.links[index].direction.title()
            self.related_direction.set(direction)
            self.controller.set_filters(direction=direction, search='')
            self.related_search.set('')
            self._links_ready = True
            self.populate_related()
        self.related_list.selection_set(str(index))
        self.related_list.focus(str(index))
        self.related_list.see(str(index))
        self.save_navigation_default(self.links[index])
        if self.related_index != index:
            self.select_related()

    def show_help(self):
        if self.help_dialog is not None and self.help_dialog.winfo_exists():
            self.help_dialog.lift()
            self.help_dialog.focus_set()
            return
        dialog = self.help_dialog = tk.Toplevel(self)
        dialog.title('Keyboard shortcuts')
        dialog.transient(self.winfo_toplevel())
        dialog.resizable(False, False)
        dialog.bind('<Escape>', lambda event: dialog.destroy())
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill='both', expand=True)
        mac = self.tk.call('tk', 'windowingsystem') == 'aqua'
        groups = (
            ('Master rows, Relationships, Details', (
                ('n / ↓', 'Next row'),
                ('p / ↑', 'Previous row'),
                ('c', 'Next pane: Master rows → Relationships → Details → Master rows'),
                ('Shift+C', 'Previous pane in the same cycle'),
                ('b', 'Back in navigation history'),
                ('f', 'Forward in navigation history'),
                ('e', 'Return to Free SQL at the current cursor position'),
            )),
            ('Master and Detail rows', (('i', 'Inspect the selected row'),)),
            ('Details only', (
                ('o', 'Open the selected row using its primary key'),
                ('Ctrl+o / Command+o' if mac else 'Ctrl+o',
                 'Open table using the current relationship'),
            )),
            ('Free SQL', (
                ('↑ / ↓, Tab or Enter', 'Choose and insert a suggested table name. Escape dismisses the list.'),
                ('Ctrl+Enter / Command+Enter' if mac else 'Ctrl+Enter',
                 'Execute SQL and stay in the editor'),
                ('Option+Enter' if mac else 'Alt+Enter',
                 'Execute SQL and focus Master rows when results arrive'),
            )),
        )
        row = 0
        for title, shortcuts in groups:
            ttk.Label(body, text=title, font=('TkDefaultFont', 12, 'bold')).grid(
                row=row, column=0, columnspan=2, sticky='w', pady=(12 if row else 0, 6))
            row += 1
            for keys, description in shortcuts:
                ttk.Label(body, text=keys).grid(row=row, column=0, sticky='nw', padx=(0, 20), pady=3)
                ttk.Label(body, text=description, wraplength=350, justify='left').grid(
                    row=row, column=1, sticky='w', pady=3)
                row += 1
        ttk.Label(body, text='Letter shortcuts apply only in the grids; text fields keep normal typing.\n'
                  'Open row requires a selected row with all primary-key columns available.',
                  wraplength=580, justify='left').grid(
                      row=row, column=0, columnspan=2, sticky='w', pady=(14, 10))
        close = ttk.Button(body, text='Close', command=dialog.destroy)
        close.grid(row=row + 1, column=0, columnspan=2, sticky='e')
        close.focus_set()

    def editor_modified(self, event=None):
        if self.editor.edit_modified():
            self._editor_revision += 1
            self.editor.edit_modified(False)
            self.editor.schedule_highlight()

    def editor_focus_out(self, event):
        self._editor_focus_revision += 1

    def bind_grid_shortcuts(self, tree):
        bind = tree.bind_event if isinstance(tree, DataTable) else tree.bind
        if isinstance(tree, DataTable):
            bind('<Key-i>', self.inspect_shortcut)
        for key in ('c', 'C', 'e'):
            bind(f'<Key-{key}>', self.move_grid_focus)
        for key in ('n', 'p'):
            bind(f'<Key-{key}>', self.move_grid_row)
        for key in ('b', 'f'):
            bind(f'<Key-{key}>', self.move_grid_history)

    def move_grid_history(self, event):
        if self.grid_shortcut_modified(event):
            return
        button = self.back_button if event.keysym == 'b' else self.forward_button
        button.invoke()
        return 'break'

    def grid_shortcut_modified(self, event):
        # Leave modified shortcuts alone; Mod2 is Num Lock outside macOS.
        modifiers = 0x4 | 0x8 | 0x40 | 0x80
        if self.tk.call('tk', 'windowingsystem') == 'aqua':
            modifiers |= 0x10 | 0x20
            if event.keysym in ('Up', 'Down'):
                # Native arrow events carry function (Mod4) and often keypad (Mod3) flags.
                modifiers &= ~(0x40 | 0x20)
        return bool(event.state & modifiers)

    def move_grid_row(self, event):
        if self.grid_shortcut_modified(event):
            return
        event.widget.event_generate('<Down>' if event.keysym == 'n' else '<Up>')
        return 'break'

    def move_grid_focus(self, event):
        if self.grid_shortcut_modified(event):
            return
        if event.keysym == 'e':
            self.editor.focus_set()
            return 'break'
        direction = 1 if event.keysym == 'c' else -1
        section = self.related_content
        detail_tree = section.grid if section is not None and section.grid is not None else None
        panes = (self.results, self.related_list, detail_tree)
        if event.widget in panes:
            index = panes.index(event.widget)
            for step in range(1, len(panes) + 1):
                target = panes[(index + step * direction) % len(panes)]
                if isinstance(target, DataTable):
                    if target.can_focus():
                        if target is detail_tree:
                            target.focus_selection()
                        else:
                            target.focus_set()
                        break
                elif (target is not None and target.winfo_ismapped()
                      and not target.instate(['disabled']) and target.get_children()):
                    target.focus_set()
                    break
        return 'break'

    def bind_detail_shortcuts(self, tree):
        tree.bind_event('<Key-o>', self.open_from_details)
        tree.bind_event('<Control-o>', lambda event: self.open_from_details(event, row=False))
        if self.tk.call('tk', 'windowingsystem') == 'aqua':
            tree.bind_event('<Command-o>', lambda event: self.open_from_details(event, row=False))

    def open_from_details(self, event, *, row=True):
        if row and self.grid_shortcut_modified(event):
            return
        section = self.related_content
        if section is not None and section.grid is not None and event.widget is section.grid:
            if row:
                self.open_row()
            else:
                self.open_button.invoke()
        return 'break'

    def startup_sql_ready(self, text):
        if (self._editor_revision == 0 and not self.editor.edit_modified()
                and self.controller.visit is None and not self.editor.get('1.0', 'end-1c')):
            self.editor.insert('1.0', text)
            self.editor.edit_reset()
        if self.controller.visit is None:
            self._set_stage('Ready. Press Send to execute the query.')

    def startup_sql_failed(self, error):
        self._set_stage(f'Could not load startup SQL: {error}')

    def startup_save_failed(self, error):
        self._startup_save_error = f'Could not save startup SQL: {error}'
        self._show_status()

    def initialize_main_split(self, event):
        # Pane weights govern resizing, but initial widths otherwise come from
        # each pane's requested size. Set the first sash after layout is mapped.
        self.main_panes.unbind('<Map>')
        self.after_idle(lambda: self.main_panes.sashpos(0, self.main_panes.winfo_width() * 2 // 5))

    @property
    def busy(self):
        return self.controller.busy

    def _set_stage(self, text, *, timed=True):
        self._stage = text
        self._stage_started = time.monotonic() if timed else None
        if self._open_row_feedback == 'shortcut':
            self._open_row_feedback = None
        self._show_status(text)

    def show_open_row_feedback(self, source):
        self._open_row_feedback = source
        self._show_status()

    def _show_status(self, status_text=None):
        if status_text is not None:
            self._status_text = status_text
        text = self._status_text
        if self._open_row_feedback and self._open_row_reason:
            text = f'Open row: {self._open_row_reason}'
        error = self._status_error
        messages = [text] if text != error else []
        if self._startup_save_error:
            messages.append(self._startup_save_error)
        if error:
            messages.append(error)
        self.message_area.display(messages)

    def _poll(self):
        self.controller.poll()
        if self.busy and self._stage_started is not None:
            elapsed = time.monotonic() - self._stage_started
            self._show_status(f"{self._stage} ({elapsed:.1f}s)")
        self._poll_id = self.after(40, self._poll)

    def destroy(self):
        if not self.controller.closed:
            self.after_cancel(self._poll_id)
            self.controller.close()
        super().destroy()

    def _bind_limit_hint(self, label):
        hint = ttk.Label(self, text='Maximum rows fetched from each table.',
                         padding=(6, 3), relief='solid', borderwidth=1, takefocus=False)
        timer = None

        def show():
            nonlocal timer
            timer = None
            hint.place(in_=self.limit_box, relx=1, rely=1, y=2, anchor='ne')
            hint.lift()

        def hide(event):
            nonlocal timer
            if timer is not None:
                self.after_cancel(timer)
                timer = None
            if hint.winfo_exists():
                hint.place_forget()

        def schedule(event):
            nonlocal timer
            hide(event)
            timer = self.after(500, show)

        for widget in (label, self.limit_box):
            widget.bind('<Enter>', schedule, add=True)
            for event in ('<Leave>', '<ButtonPress>', '<KeyPress>', '<Unmap>', '<Destroy>'):
                widget.bind(event, hide, add=True)

    def row_limit(self):
        try:
            limit = int(self.limit.get())
        except ValueError:
            raise ValueError("Row limit must be an integer between 1 and 10000.") from None
        validate_limit(limit)
        return limit

    def limit_edited(self, *_):
        self._limit_revision += 1

    def display_limit(self, limit):
        if limit is not None:
            self.limit.set(str(limit))
            self._saved_limit_revision = self._limit_revision

    def save_edited_limit(self, limit):
        revision = self._limit_revision
        if self.model is None or revision == self._saved_limit_revision:
            return
        self._saved_limit_revision = revision

        def failed(exc):
            if self._limit_save is not save:
                return
            if self._limit_revision == revision:
                self._saved_limit_revision = -1
            self._set_stage(f'Could not save row limit: {exc}')

        def saved(_):
            if self._limit_save is save:
                self.refresh_model()

        save = self.controller.save_row_limit(limit, completed=saved, failed=failed)
        self._limit_save = save

    def finish_limit_edit(self, then):
        """Finish a valid edit before this browser's SQLite worker shuts down."""
        try:
            self.save_edited_limit(self.row_limit())
        except ValueError:
            pass

        def finish():
            if self._limit_save is not None and not self._limit_save.done():
                self.after(20, finish)
            else:
                then()

        finish()

    def show_generated_sql(self, query=None):
        text = query.text if query is not None else ''
        self.generated_sql.configure(state='normal')
        self.generated_sql.delete('1.0', 'end')
        self.generated_sql.insert('1.0', text)
        self.generated_sql.configure(state='disabled')
        if text:
            self.generated_sql.schedule_highlight()

    def clear_content(self):
        self.detail_title.configure(text='Detail rows')
        self.show_generated_sql()
        self.open_button.configure(state="disabled")
        self.columns_button.configure(state='disabled')
        self.order_button.configure(state='disabled')
        if self.related_content is not None:
            self.related_content = None
            self.controller.change_selection()
        self.update_open_row()
        for widget in self.sections.winfo_children():
            widget.destroy()

    def clear_sections(self):
        for button in self.direction_buttons:
            button.configure(state='disabled')
        self.clear_content()
        self.related_index = None
        self.related_list.delete(*self.related_list.get_children())

    def capture_visit(self):
        selected = self.results.selected_index()
        try:
            limit = self.row_limit()
            self.save_edited_limit(limit)
        except ValueError:
            limit = None
        self.controller.capture_visit(
            search=self.related_search.get(), direction=self.related_direction.get(),
            selected_index=selected,
            related_index=self.related_index, links_ready=self._links_ready, limit=limit)

    def history_buttons(self):
        self.back_button.configure(state="normal" if self.controller.can_move(-1) else "disabled")
        self.forward_button.configure(state="normal" if self.controller.can_move(1) else "disabled")

    def move_history(self, offset):
        if not self.controller.can_move(offset):
            return
        self.capture_visit()
        self._show_opened_visit(self.controller.move_history(offset))

    def _before_open(self, limit):
        self.editor_modified()
        editor_revision = self._editor_revision

        def check_and_capture():
            if self._editor_revision != editor_revision or self.editor.edit_modified():
                raise ValueError('Open cancelled because Free SQL changed. Choose Open to try again.')
            if self.row_limit() != limit:
                raise ValueError('Row limit changed. Choose Open to try again.')
            self.capture_visit()

        return check_and_capture

    def _show_opened_visit(self, visit):
        if self.editor.get('1.0', 'end-1c') != visit.query.text:
            self.editor.delete('1.0', 'end')
            self.editor.insert('1.0', visit.query.text)
        self.activate_visit(visit)
        self.results.focus_set()

    def open_related(self, section):
        selected = self.results.selected_index()
        if section is None or selected is None or not self.rows:
            self._set_stage("Select a row before opening a related table.")
            return
        try:
            row = self.controller.visit.relationship_row(section.link, selected)
            limit = self.row_limit()
        except ValueError as exc:
            self._set_stage(f"Error: {exc}")
            return
        self._set_stage(f'Preparing {section.link.display_table}…')
        self.controller.open_link(section.link, row, limit, current=lambda: section is self.related_content,
                                  before_open=self._before_open(limit), opened=self._show_opened_visit,
                                  failed=lambda exc: self._set_stage(f'Error: {exc}'))

    def _row_unavailable_reason(self, section, selected):
        if self.missing_columns_message:
            return 'The master query is missing relationship columns.'
        if section is None:
            return 'Select a linked table first.'
        if section.primary_key_error:
            return section.primary_key_error
        if section.primary_key is None:
            return 'Reading primary key…'
        if not section.primary_key:
            return 'This table has no declared primary key.'
        if selected is None:
            return 'Select a related row to open it.'
        try:
            self.controller.validate_row_key(section.primary_key, section.grid.selected_row())
        except ValueError as exc:
            return str(exc)
        return ''

    def update_open_row(self, event=None):
        section = self.related_content
        selected = section.grid.selected_index() if section is not None and section.grid is not None else None
        self.detail_inspect_button.configure(state='normal' if selected is not None else 'disabled')
        if section is not None and selected != section.row_selection:
            section.row_selection = selected
            section.row_selection_revision += 1
        self._open_row_reason = self._row_unavailable_reason(section, selected)
        self.open_row_button.configure(state='disabled' if self._open_row_reason else 'normal')
        if self._open_row_feedback == 'shortcut':
            self._open_row_feedback = None
        self._show_status()

    def load_primary_key(self, section):
        current = lambda: section is self.related_content

        def ready(key):
            section.primary_key = key
            self.update_open_row()

        def failed(exc):
            section.primary_key_error = f'Could not read primary key: {exc}'
            self.update_open_row()

        self.controller.load_primary_key(section.link, completed=ready, failed=failed, current=current)

    def open_row(self):
        section = self.related_content
        self.update_open_row()
        if self._open_row_reason:
            if self._open_row_feedback != 'hover':
                self.show_open_row_feedback('shortcut')
            return
        selected = section.grid.selected_index()
        try:
            row = section.grid.selected_row()
            limit = self.row_limit()
        except ValueError as exc:
            self._set_stage(f'Error: {exc}')
            return
        row_revision = section.row_selection_revision
        current = lambda: (section is self.related_content and row_revision == section.row_selection_revision
                           and section.grid is not None and section.grid.selected_index() == selected)

        self._set_stage(f'Preparing selected row from {section.link.display_table}…')
        self.controller.open_link(section.link, row, limit, by_primary_key=True, current=current,
                                  before_open=self._before_open(limit), opened=self._show_opened_visit,
                                  failed=lambda exc: self._set_stage(f'Error: {exc}'))

    def choose_table(self):
        if self.table_dialog is not None and self.table_dialog.winfo_exists():
            self.table_dialog.lift()
            return

        def load(dialog):
            self.controller.list_tables(completed=dialog.loaded, failed=dialog.load_failed,
                                        current=dialog.current_request())

        self.table_dialog = TableDialog(self, load, self.open_chosen_table)

    def open_chosen_table(self, dialog, ref):
        try:
            limit = self.row_limit()
        except ValueError as exc:
            dialog.open_failed(exc)
            return

        def opened(visit):
            dialog.destroy()
            self._show_opened_visit(visit)

        self.controller.open_table(ref, limit, current=dialog.current_request(), before_open=self._before_open(limit),
                                   opened=opened, failed=dialog.open_failed)

    def show_connect(self, profile=None, *, select_model=False):
        if self.connect_dialog is not None and self.connect_dialog.winfo_exists():
            self.connect_dialog.lift()
            if select_model:
                self.connect_dialog.select_profile(self.model, profile or self.profile_name)
            return
        self.connect_dialog = ConnectDialog(self, self.model, self.controller, profile=profile or self.profile_name,
                                            connected=self.connected, profile_changed=self.profile_changed,
                                            model_changed=self.model_changed)

    def model_changed(self, name):
        self.model = name
        database = self.database_name or 'Unknown'
        self.connection_bar.configure(text=f'Database: {database}    |    Model: {name}')
        label = self.controller.update_model_name(name)
        self.winfo_toplevel().title(f'Database Navigator {__version__} — {label} (read-only)')
        if self.model_dialog is not None and self.model_dialog.winfo_exists():
            self.model_dialog.title(f'Model settings — {name}')
        if self.relationship_dialog is not None and self.relationship_dialog.winfo_exists():
            self.relationship_dialog.title(f'Custom relationships — {name}')

    def profile_changed(self, model, previous, name):
        if model != self.model:
            return
        if previous is not None and previous == self.profile_name:
            self.profile_name = name
            label = self.controller.update_profile_name(name)
            self.winfo_toplevel().title(f'Database Navigator {__version__} — {label} (read-only)')

        self.refresh_model()

    def show_model(self):
        if self.model_dialog is not None and self.model_dialog.winfo_exists():
            self.model_dialog.lift()
            self.model_dialog.reload()
            return
        self.model_dialog = ModelDialog(self, self.model, self.controller.load_model_overview,
                                       self.edit_model_property, self.manage_relationships,
                                       load_links=self.controller.load_model_links, sql_font=self._editor_font,
                                       current_profile=lambda: self.profile_name,
                                       open_connections=lambda name: self.show_connect(name, select_model=True))

    def refresh_model(self):
        if self.model_dialog is not None and self.model_dialog.winfo_exists():
            self.model_dialog.reload()

    def edit_model_property(self, dialog, table, name):
        if table is None:
            return

        def refresh():
            section = self.related_content
            if section and section.link.ref == table:
                self.select_row()

        editor = self.controller.settings_editor(table, name, current=lambda: (
            dialog.winfo_exists() and dialog.tabs.select() == str(dialog.table_tab) and dialog.selected_table() == table), refresh=refresh)
        self.open_property_dialog(dialog, table, name, editor, lambda: dialog.status.set(''),
                                  lambda exc: dialog.status.set(str(exc)))

    def manage_relationships(self, selected=None):
        if not self.model:
            return
        if self.relationship_dialog is not None and self.relationship_dialog.winfo_exists():
            self.relationship_dialog.lift()
            return
        self.relationship_dialog = RelationshipDialog(self.model_dialog, self.controller.relationship_editor(),
                                                      selected=selected)

    def edit_property(self, property_name):
        section = self.related_content
        if not self.model or section is None:
            return
        if self.property_dialog is not None and self.property_dialog.winfo_exists():
            self.property_dialog.lift()
            return
        editor = self.controller.table_preference_editor(
            section.link, property_name, current=lambda: section is self.related_content, refresh=self.select_row)
        self._set_stage(f'Loading columns for {section.link.display_table}…')

        self.open_property_dialog(self, section.link, property_name, editor, self.related_status,
                                  lambda exc: self._set_stage(f'Error: {exc}'))

    def open_property_dialog(self, parent, target, property_name, editor, loaded, failed):
        def ready(columns, selected, error):
            loaded()
            dialog_type = {'columns': ColumnsDialog, 'order_by': OrderDialog}[property_name]
            self.property_dialog = dialog_type(parent, target, columns, selected, save, error=error)

        def save(dialog, choices):
            def saved():
                dialog.destroy()
                self.refresh_model()

            editor.save(choices, completed=saved, failed=dialog.failed, current=dialog.winfo_exists)

        editor.load(completed=ready, failed=failed)

    def send_from_button(self):
        self.editor.focus_set()
        return self.send()

    def send(self, event=None, *, focus_results=False):
        self.completion.dismiss()
        try:
            limit = self.row_limit()
            query = self.controller.query_for_text(self.editor.get("1.0", "end-1c"))
        except ValueError as exc:
            self._set_stage(f"Error: {exc}")
            return "break"
        self.capture_visit()
        visit = self.controller.add_visit(query, limit)
        self.activate_visit(visit, focus_results=focus_results, remember_sql=True)
        return "break"

    def reset_metadata(self):
        self.controller.reset_metadata()

    def show_reset_metadata(self, visit):
        if self.describe_dialog is not None and self.describe_dialog.winfo_exists():
            self.describe_dialog.display(None, force=True)
        self.refresh_model()
        self.completion.reset()
        if visit is not None and visit.rows is not None:
            self.activate_visit(visit)
        elif visit is None:
            self._set_stage("Metadata cache cleared. Press Send to execute the query.")
        if self.table_dialog is not None and self.table_dialog.winfo_exists():
            self.table_dialog.reload()

    def activate_visit(self, visit, *, focus_results=False, remember_sql=False):
        self.completion.dismiss()
        self.controller.begin_visit()
        self._last_selection = None
        self.missing_columns_message = ''
        self._status_error = ''
        self.error_status.pack_forget()
        self.clear_sections()
        self.links = []
        self._links_ready = False
        self.update_table_tools()
        self.related_search.set(visit.search)
        self.related_direction.set(visit.direction)
        self._relationship_error = None
        self._startup_save_error = None
        self.results.show((), [])
        self.inspect_button.configure(state='disabled')
        self.display_limit(visit.limit)
        self.history_buttons()
        self.related_list.heading("relationship", text="Relationship")
        self.editor_modified()
        editor_revision, focus_revision = self._editor_revision, self._editor_focus_revision

        def metadata_failed(exc):
            self._relationship_error = f"Relationship discovery failed: {exc}"
            self._set_stage(self._relationship_error)
            self.clear_sections()
            ttk.Label(self.sections, text=self._relationship_error, wraplength=440).pack(anchor="w")
            self.update_table_tools(self._relationship_error)

        def metadata_ready(links):
            if visit.source_table is None:
                self._relationship_error = ('Error: No source table could be identified from the result columns. '
                                            'Include a column directly from the table you want to browse.')
                self.set_error_status('No source table', self._relationship_error)
                self.clear_sections()
                ttk.Label(self.sections, text=self._relationship_error, wraplength=440).pack(anchor='w')
                self._set_stage(self._relationship_error, timed=False)
                self.update_table_tools(self._relationship_error)
                return
            self.related_list.heading('relationship', text=f'Relationships for {visit.source_table.display_table}')
            if hint := visit.relationship_key_hint():
                count = len(visit.rows)
                summary = f"{count} master {'row' if count == 1 else 'rows'} fetched ({visit.master_fetch_seconds:.1f}s)."
                self.missing_columns_message = f'Error: {hint} {summary}'
                self.set_error_status('Missing column', self.missing_columns_message)
            self.links = links
            self._links_ready = True
            self.clear_sections()
            self.populate_related()
            for button in self.direction_buttons:
                button.configure(state='normal')
            if visit.related_index is not None:
                candidate = str(visit.related_index)
                self.related_list.selection_set(candidate)
                self.related_list.focus(candidate)
                self.related_list.see(candidate)
            self.select_related()

        def rows_ready(result):
            self.results.show(*result)
            if not self.rows:
                self._set_stage("Query returned no rows.")
                ttk.Label(self.sections, text="No rows selected.").pack(anchor="w")
                self.update_table_tools('No rows found. Relationships were not loaded.')
                return
            if visit.selected_index is not None:
                index = min(visit.selected_index, len(self.rows) - 1)
                self.results.select(index)
                if (focus_results and self.focus_get() is self.editor
                        and focus_revision == self._editor_focus_revision
                        and editor_revision == self._editor_revision and not self.editor.edit_modified()):
                    self.results.focus_set()

        def query_failed(exc):
            labels = {'42601': 'SQL syntax', '42703': 'Unknown column'}
            message = f'Error: {exc}'
            self.set_error_status(labels.get(visit.error_sqlstate, 'Query failed'), message)
            self._set_stage(message, timed=False)
            self.update_table_tools(f'Query failed: {exc}')

        self.controller.load_visit(
            visit, rows_ready=rows_ready, links_ready=metadata_ready,
            defaults_ready=self.related_direction.set, source_ready=self.update_describe,
            query_failed=query_failed,
            startup_save_failed=self.startup_save_failed if remember_sql else None,
            startup_saved=self.refresh_model,
            metadata_failed=metadata_failed, status=self._set_stage)

    def change_limit(self, event=None):
        try:
            limit = self.row_limit()
            self.save_edited_limit(limit)
        except ValueError as exc:
            self._set_stage(str(exc))
            return
        section = self.related_content
        if section is not None and section.requested_limit != limit:
            self.select_row()

    def select_row(self, event=None):
        selected_index = self.results.selected_index()
        self.inspect_button.configure(state='normal' if selected_index is not None else 'disabled')
        signature = (selected_index, self.related_index, self.limit.get())
        if event is not None and signature == self._last_selection:
            return
        self._last_selection = signature
        self.controller.change_selection()
        if not self._links_ready:
            self.clear_sections()
            if self.results.selected_index() is not None and self.rows:
                text = self._relationship_error or "Discovering relationships…"
                ttk.Label(self.sections, text=text, wraplength=440).pack(anchor="w")
            return
        section = self.related_content
        if section is not None:
            self.open_row_button.configure(state='disabled')
            selected = self.results.selected_index() is not None and self.rows and not self.missing_columns_message
            self.open_button.configure(state="normal" if selected else "disabled")
            self.load_related(section)
        self.related_status(reset_timer=True)

    def populate_related(self):
        visible = self.controller.visible_links(self.links, self.related_search.get(), self.related_direction.get())
        show_relationship_rows(self.related_list, ((index, self.links[index].notation()) for index in visible))

    def filter_related(self, *_):
        self.controller.set_filters(search=self.related_search.get())
        if not self._links_ready or self.controller.closed:
            return
        index = self.related_index
        self.populate_related()
        if index is not None and self.related_list.exists(str(index)):
            self.related_list.selection_set(str(index))
            self.related_list.focus(str(index))
            self.related_list.see(str(index))
        else:
            self.select_related()

    def save_navigation_default(self, link=None):
        self.controller.save_navigation_default(
            self.related_direction.get(), link,
            lambda exc: self._set_stage(f'Could not save navigation default: {exc}'), saved=self.refresh_model)

    def confirm_related_selection(self, event):
        # Clicking the already-highlighted automatic fallback is also a deliberate choice.
        if self.related_index is None:
            return
        if event.keysym != 'Return' and self.related_list.identify_row(event.y) != str(self.related_index):
            return
        self.save_navigation_default(self.links[self.related_index])

    def change_direction(self, *_):
        self.controller.set_filters(direction=self.related_direction.get())
        if not self._links_ready or self.controller.closed:
            return
        if not self.model:
            self.filter_related()
            return
        self.save_navigation_default()
        self.populate_related()
        index = self.controller.preferred_link(
            self.links, self.related_search.get(), self.related_direction.get())
        if index is not None:
            candidate = str(index)
            self.related_list.selection_set(candidate)
            self.related_list.focus(candidate)
            self.related_list.see(candidate)
        self.select_related()

    def select_related(self, event=None):
        if not self._links_ready:
            return
        selected = self.related_list.selection()
        index = int(selected[0]) if selected else None
        if event is not None and index == self.related_index:
            return
        if event is not None and index is not None:
            self.save_navigation_default(self.links[index])
        self.clear_content()
        self.related_index = index
        self.update_table_tools()
        if index is not None:
            self.related_content = RelatedContent(self.sections, self.links[index])
            self.detail_title.configure(text=f'Table: {self.links[index].display_table}')
            self.related_content.pack(fill="both", expand=True)
            if not self.missing_columns_message:
                self.load_primary_key(self.related_content)
            if self.model:
                self.columns_button.configure(state='normal')
                self.order_button.configure(state='normal')
        elif self.missing_columns_message:
            _show_detail_message(self.sections, MISSING_KEYS_DETAIL)
        else:
            message = "Select a linked table." if self.links else "No related tables found."
            if self.links and not self.related_list.get_children():
                message = "No linked tables match your filters."
            _show_detail_message(self.sections, message)
        self.select_row()

    def update_error_color(self, event=None):
        background = ttk.Style(self).lookup('TLabel', 'background')
        red, green, blue = self.error_label.winfo_rgb(background)
        dark = 0.299 * red + 0.587 * green + 0.114 * blue < 32768
        color = '#ffb4ab' if dark else '#9c1c25'
        self.error_prefix.configure(foreground=color)
        self.message_area.text.tag_configure('error_prefix', foreground=color)
        self.message_area.text.tag_raise('sel')

    def set_error_status(self, label, message):
        self._status_error = message
        self.error_label.configure(text=label)
        self.error_status.pack(side='right', before=self.connection_bar)

    def related_status(self, *, reset_timer=False):
        if self.missing_columns_message:
            self._set_stage(self.missing_columns_message, timed=False)
            return
        section = self.related_content
        count = len(self.rows)
        master = f"{count} master {'row' if count == 1 else 'rows'} fetched"
        loading = section is not None and section.loading
        if loading:
            text = f"Loading linked table {section.link.display_table}…"
        elif section is not None and section.grid is not None:
            text = f"{master}. Linked table: {section.link.display_table}."
        elif section is not None:
            text = f"{master}."
        elif self.links:
            text = f"{len(self.rows)} rows fetched. Select a linked table."
        else:
            text = f"{len(self.rows)} rows fetched. No related tables found."
        if reset_timer or not loading:
            self._set_stage(text)
        else:
            self._stage = text
            self._show_status(text)

    def load_related(self, section):
        self.show_generated_sql()
        section.requested_limit = None
        if self.missing_columns_message:
            section.clear(MISSING_KEYS_DETAIL)
            self.update_open_row()
            return
        selected = self.results.selected_index()
        if selected is None or not self.rows:
            section.clear("No row selected.")
            self.update_open_row()
            return
        try:
            limit = self.row_limit()
            row = self.controller.visit.relationship_row(section.link, selected)
        except ValueError as exc:
            section.clear(str(exc))
            self.open_button.configure(state="disabled")
            self.update_open_row()
            return
        # Keep the keyboard in this pane while its focused Treeview is replaced.
        focused_index = focused_row = None
        if section.grid is not None and section.grid.has_keyboard_focus():
            focused_index = section.grid.selected_index()
            if focused_index is not None:
                focused_row = section.grid.rows[focused_index]
            section.focus_set()
        section.clear("Loading…")
        section.requested_limit = limit
        section.loading = True
        self.update_open_row()

        def complete(result=None, error=None):
            if error is not None:
                section.requested_limit = None
                section.clear(str(error))
            else:
                section.show_result(result, limit)
                section.grid.bind_event('<<TreeviewSelect>>', self.update_open_row)
                self.bind_grid_shortcuts(section.grid)
                self.bind_detail_shortcuts(section.grid)
            if section.focus_get() is section:
                if section.grid is not None and section.grid.rows:
                    if (focused_index is not None and focused_index < len(section.grid.rows)
                            and section.grid.rows[focused_index] == focused_row):
                        section.grid.select(focused_index)
                    section.grid.focus_selection()
                else:
                    self.related_list.focus_set()
            self.update_open_row()
            self.related_status()

        self.controller.load_related(
            section.link, row, limit,
            prepared=self.show_generated_sql,
            completed=complete, failed=lambda exc: complete(error=exc), current=lambda: section is self.related_content)


class Desktop:
    """Own one browser session at a time and hand off a verified pool on switch."""

    def __init__(self, root, path, *, choose_connection=False):
        self.root = root
        self.choose_connection = choose_connection
        self.session = Navigation(None, application_database=path)
        self.browser = None
        self.dialog = None
        root.protocol('WM_DELETE_WINDOW', lambda: self.finish_browser(root.destroy))
        root.title(f'Database Navigator {__version__}')
        self.message = ttk.Label(root, text='Loading saved connections…', padding=24)
        self.message.pack()
        self.controller = NavigationController(self.session, BrowsingState())
        self.controller.startup_connection(completed=self.restore, failed=lambda exc: self.choose(None, None, exc))
        self.poll_startup()

    def poll_startup(self):
        if self.controller.closed:
            return
        self.controller.poll()
        self.root.after(40, self.poll_startup)

    def restore(self, selection):
        model_id, model, name, conninfo = selection
        if self.choose_connection or name is None:
            self.choose(model, name)
            return
        self.message.configure(text=f'Connecting to {model} / {name}…')
        self.controller.connect_profile(model_id, name, conninfo, (name, conninfo),
                                        completed=lambda _: self.connected(),
                                        failed=lambda exc: self.choose(model, name, exc))

    def choose(self, model, name, error=None):
        self.message.configure(text='Choose a connection to open the browser.')
        self.dialog = ConnectDialog(self.root, None, self.controller, initial_model=model, profile=name,
                                    error=error, connected=self.connected, close=self.root.destroy)

    def connected(self):
        # Finish the current UI callback before destroying its widgets and timer.
        self.root.after_idle(lambda: self.finish_browser(self.replace_browser))

    def finish_browser(self, then):
        if self.browser is None:
            then()
        else:
            self.browser.finish_limit_edit(then)

    def replace_browser(self):
        if self.browser is None:
            self.controller.close()
            if self.dialog is not None:
                self.dialog.destroy()
                self.dialog = None
        else:
            self.browser.destroy()
            self.browser = None
        self.message.configure(text='Opening browser…')
        self.message.pack()
        self.open_when_ready()

    def open_when_ready(self):
        if not self.session.workers_stopped():
            self.root.after(20, self.open_when_ready)
            return
        self.session = self.session.next_browser()
        self.message.pack_forget()
        self.browser = Navigator(self.root, self.session, connected=self.connected)

    def close(self):
        self.session.close(wait=True)


def main():
    parser = argparse.ArgumentParser(description="Read-only PostgreSQL Database Navigator")
    parser.add_argument("--version", action="version", version=f"Database Navigator {__version__}")
    parser.add_argument('--data', metavar='DIRECTORY',
                        help='Folder for database-navigator.sqlite (created if missing).')
    parser.add_argument('--choose-connection', action='store_true',
                        help='Open the connection dialog before connecting on this launch.')
    # Avoid echoing retired positional connection strings, which can contain credentials.
    args, unknown = parser.parse_known_args()
    if unknown:
        parser.error('Unknown startup argument. Choose a PostgreSQL connection in the Connect dialog.')
    try:
        path = application_database_path(args.data)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    root = tk.Tk()
    desktop = Desktop(root, path, choose_connection=args.choose_connection)
    try:
        root.mainloop()
    finally:
        desktop.close()


if __name__ == "__main__":
    main()
