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

"""Caret-local table suggestions for the Free SQL editor."""

import re
import tkinter as tk
from tkinter import ttk

from .ui_sql_syntax import quoted_regions


__all__ = ['TableCompletion']


_NAME = r'[^\W\d][\w$]*'
_TABLE_POSITION = re.compile(
    rf'(?<![\w$])(?:from|join)\s+(?P<token>(?:(?P<schema>{_NAME})\.)?(?P<name>{_NAME})?)\Z',
    re.IGNORECASE)


def _table_prefix(before):
    """Recognize a bare table prefix at the caret, outside literals and comments."""
    match = _TABLE_POSITION.search(before)
    if not match or not match['token']:
        return None
    if any(start <= match.start() < end for _, start, end in quoted_regions(before)):
        return None
    return match['token'], (match['schema'] or '').lower(), (match['name'] or '').lower()


class TableCompletion(tk.Toplevel):
    """A non-activating suggestion window. Keyboard focus stays in Text."""

    def __init__(self, parent, editor, load, modified_shortcut, report_error):
        super().__init__(parent, relief='solid', borderwidth=1, takefocus=False)
        self.withdraw()
        self.overrideredirect(True)
        self.window = parent.winfo_toplevel()
        self.transient(self.window)
        if self.tk.call('tk', 'windowingsystem') == 'aqua':
            # Use the same non-activating window style as Tk-based tooltips.
            if tk.TkVersion >= 9.1:
                self.update_idletasks()
                self.wm_attributes('-stylemask', 'docmodal')
            else:
                self.tk.call('::tk::unsupported::MacWindowStyle', 'style', self._w, 'help', 'noActivates')
        self.editor = editor
        self.load = load
        self.modified_shortcut = modified_shortcut
        self.report_error = report_error
        self.catalog = self.loading = self.context = self.scheduled = None
        self.names = tk.Listbox(self, font=editor.cget('font'), exportselection=False, takefocus=False,
                                selectmode='browse', activestyle='none', highlightthickness=0)
        self.names.grid(row=0, column=0, sticky='nsew')
        self.vertical = ttk.Scrollbar(self, orient='vertical', command=self.names.yview)
        self.horizontal = ttk.Scrollbar(self, orient='horizontal', command=self.names.xview)
        self.names.configure(xscrollcommand=self.horizontal.set, yscrollcommand=self.vertical.set)
        self.names.bind('<ButtonPress-1>', self.click)
        editor.bind('<KeyPress>', self.key, add=True)
        editor.bind('<<Paste>>', self.schedule, add=True)
        for event in ('<FocusOut>', '<ButtonPress-1>', '<Configure>', '<Unmap>', '<MouseWheel>'):
            editor.bind(event, self.dismiss, add=True)
        if tk.TkVersion >= 9:
            editor.bind('<TouchpadScroll>', self.dismiss, add=True)
        if self.tk.call('tk', 'windowingsystem') == 'x11':
            for event in ('<Button-4>', '<Button-5>'):
                editor.bind(event, self.dismiss, add=True)
        self.outside_binding = self.window.bind('<ButtonPress-1>', self.outside_click, add=True)
        self.configure_binding = self.window.bind('<Configure>', self.window_configured, add=True)

    def outside_click(self, event):
        # Clicks inside the suggestion window have their own toplevel bindtag.
        if self.context:
            self.dismiss()

    def window_configured(self, event):
        if event.widget is self.window and self.context:
            self.dismiss()

    def destroy(self):
        self.reset()
        self.window.unbind('<ButtonPress-1>', self.outside_binding)
        self.window.unbind('<Configure>', self.configure_binding)
        super().destroy()

    def dismiss(self, event=None):
        if self.scheduled is not None:
            self.after_cancel(self.scheduled)
            self.scheduled = None
        self.context = None
        self.withdraw()

    def reset(self):
        self.dismiss()
        self.catalog = self.loading = None

    def schedule(self, event=None):
        if self.scheduled is not None:
            self.after_cancel(self.scheduled)
        # Let the native Text binding finish editing and place the caret first.
        self.scheduled = self.after_idle(self.refresh)

    def key(self, event):
        key = event.keysym
        if key in ('Shift_L', 'Shift_R'):
            return
        if not self.modified_shortcut(event):
            if self.winfo_ismapped() and not event.state & 1:
                if key in ('Up', 'Down'):
                    index = self.names.curselection()[0] + (1 if key == 'Down' else -1)
                    self.select(max(0, min(index, self.names.size() - 1)))
                    return 'break'
                if key in ('Tab', 'Return') and self.accept():
                    return 'break'
            if (key in ('BackSpace', 'Delete') or event.char.isalnum()
                    or event.char in ('.', '_', '$')):
                self.schedule()
                return
        self.dismiss()

    def caret_context(self):
        if self.editor.focus_get() is not self.editor or self.editor.tag_ranges('sel'):
            return None
        prefix = _table_prefix(self.editor.get('1.0', 'insert'))
        if prefix:
            token, schema, name = prefix
            tail = self.editor.get('insert', 'insert lineend')
            suffix = re.match(r'[\w$]*', tail)[0]
            if not tail[len(suffix):].startswith('.'):
                start = self.editor.index(f'insert - {len(token)} chars')
                end = self.editor.index(f'insert + {len(suffix)} chars')
                return start, end, schema, name
        return None

    def refresh(self):
        self.scheduled = None
        self.context = self.caret_context()
        if self.context is None:
            self.dismiss()
            return
        if self.catalog is not None:
            self.show_matches()
        elif self.loading is None:
            request = self.loading = object()
            self.load(completed=self.loaded, failed=self.failed, current=lambda: self.loading is request)

    def loaded(self, catalog):
        self.loading = None
        self.catalog = catalog
        if self.context is not None and self.context == self.caret_context():
            self.show_matches()

    def failed(self, error):
        self.loading = None
        if self.context is not None:
            self.dismiss()
            self.report_error(f'Table completion unavailable: {error}')

    def show_matches(self):
        _, _, schema, prefix = self.context
        matches = [sql for namespace, name, sql in self.catalog
                   if (not schema or schema == namespace) and name.startswith(prefix)]
        box = self.editor.bbox('insert')
        if not matches or not box:
            self.dismiss()
            return
        width = max(map(len, matches))
        self.names.configure(height=min(len(matches), 8), width=min(max(12, width), 48))
        self.names.delete(0, 'end')
        self.names.insert('end', *matches)
        self.names.xview_moveto(0)
        self.select(0)
        if len(matches) > 8:
            self.vertical.grid(row=0, column=1, sticky='ns')
        else:
            self.vertical.grid_remove()
        if width > 48:
            self.horizontal.grid(row=1, column=0, sticky='ew')
        else:
            self.horizontal.grid_remove()
        self.update_idletasks()
        x = self.editor.winfo_rootx() - self.master.winfo_rootx() + box[0]
        y = self.editor.winfo_rooty() - self.master.winfo_rooty() + box[1]
        below = y + box[3]
        top = below if below + self.winfo_reqheight() <= self.master.winfo_height() else y - self.winfo_reqheight()
        left = max(0, min(x, self.master.winfo_width() - self.winfo_reqwidth()))
        self.geometry(f'+{self.master.winfo_rootx() + left}+{self.master.winfo_rooty() + max(0, top)}')
        if not self.winfo_ismapped():
            self.deiconify()
            self.lift()

    def select(self, index):
        self.names.selection_clear(0, 'end')
        self.names.selection_set(index)
        self.names.see(index)

    def click(self, event):
        self.select(self.names.nearest(event.y))
        self.accept()
        return 'break'

    def accept(self):
        context = self.context
        current = self.caret_context()
        self.dismiss()
        if context is None or current != context:
            return False
        start, end, _, _ = context
        sql = self.names.get(self.names.curselection()[0])
        self.editor.edit_separator()
        self.editor.replace(start, end, sql)
        self.editor.mark_set('insert', f'{start} + {len(sql)} chars')
        self.editor.edit_separator()
        self.editor.see('insert')
        return True
