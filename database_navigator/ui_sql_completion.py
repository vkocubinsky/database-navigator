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

"""Table and column suggestions for the Free SQL editor."""

from collections import Counter
from dataclasses import dataclass
import re
import tkinter as tk
from tkinter import ttk

from .ui_sql_syntax import SQL_KEYWORDS, quoted_regions


__all__ = ['TableCompletion']


_NAME = r'[^\W\d][\w$]*'
_TABLE_POSITION = re.compile(
    rf'(?<![\w$])(?:from|join)\s+(?P<token>(?:(?P<schema>{_NAME})\.)?(?P<name>{_NAME})?)\Z',
    re.IGNORECASE)
_SOURCE = re.compile(rf'(?<![\w$])(?:from|join)\s+({_NAME}(?:\.{_NAME})?)', re.IGNORECASE)
_ALIAS = re.compile(rf'\s+(?:as\s+)?({_NAME})', re.IGNORECASE)
_COLUMN_POSITION = re.compile(
    rf'(?:(?<![\w$])(?:select|distinct|where|on|by|and|or|having)\s+|[,()=<>+*/%-]\s*)'
    rf'(?:(?P<qualifier>{_NAME}(?:\.{_NAME})?)\.)?(?P<name>{_NAME})?\Z', re.IGNORECASE)


@dataclass(frozen=True)
class _Context:
    start: str
    end: str
    qualifier: str
    prefix: str
    sources: tuple[tuple[str, str], ...] = ()  # (table name, SQL qualifier) for column suggestions

    @property
    def lookups(self):
        # None selects the table catalog. Each table name selects its column list.
        return tuple(table for table, _ in self.sources) or (None,)


def _table_prefix(before):
    """Recognize a bare table prefix at the caret, outside literals and comments."""
    match = _TABLE_POSITION.search(before)
    if not match or not match['token']:
        return None
    if any(start <= match.start() < end for _, start, end in quoted_regions(before)):
        return None
    return match['token'], (match['schema'] or '').lower(), (match['name'] or '').lower()


def _column_prefix(before, after):
    """Find direct FROM/JOIN sources in a simple SELECT on either side of the caret."""
    match = _COLUMN_POSITION.search(before)
    if not match or not (match['qualifier'] or match['name']):
        return None
    sql = before + after
    pieces = []
    pos = 0
    for kind, start, end in quoted_regions(sql):
        if start <= match.start() < end or start < len(before) <= end:
            return None
        pieces.extend((sql[pos:start], (' ' if kind == 'comment' else '?') * (end - start)))
        pos = end
    code = ''.join(pieces) + sql[pos:]
    start = code.rfind(';', 0, len(before)) + 1
    statement = code[start:].split(';', 1)[0]
    if not re.match(r'\s*select\b', statement, re.I) or len(re.findall(r'\bselect\b', statement, re.I)) != 1:
        return None
    qualifier = (match['qualifier'] or '').lower()
    sources = []
    for source in _SOURCE.finditer(statement):
        table = source[1].lower()
        alias_match = _ALIAS.match(statement, source.end())
        alias = alias_match[1] if alias_match and alias_match[1].upper() not in SQL_KEYWORDS else None
        label = alias.lower() if alias else table
        if not qualifier or qualifier == label or (not alias and qualifier == table.rsplit('.', 1)[-1]):
            sources.append((table, label))
    if sources:
        return (match['name'] or '').lower(), qualifier, tuple(sources)


def _column_matches(context, columns):
    candidates = [(label, name) for table, label in context.sources for name in columns[table]
                  if name.startswith(context.prefix)]
    counts = Counter(name for _, name in candidates)
    return [f'{label}.{name}' if not context.qualifier and counts[name] > 1 else name
            for label, name in candidates]


class TableCompletion(tk.Toplevel):
    """A non-activating suggestion window. Keyboard focus stays in Text."""

    def __init__(self, parent, editor, load, load_columns, modified_shortcut, report_error):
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
        self.load_columns = load_columns
        self.modified_shortcut = modified_shortcut
        self.report_error = report_error
        self.context = self.scheduled = None
        self.cache = {}
        self.pending = {}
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
        self.cache.clear()
        self.pending.clear()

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
        before = self.editor.get('1.0', 'insert')
        prefix = _table_prefix(before)
        sources = ()
        if prefix:
            token, qualifier, name = prefix
        else:
            column = _column_prefix(before, self.editor.get('insert', 'end-1c'))
            if not column:
                return None
            token, qualifier, sources = column
            name = token
        tail = self.editor.get('insert', 'insert lineend')
        suffix = re.match(r'[\w$]*', tail)[0]
        if not tail[len(suffix):].startswith('.'):
            start = self.editor.index(f'insert - {len(token)} chars')
            end = self.editor.index(f'insert + {len(suffix)} chars')
            return _Context(start, end, qualifier, name, sources)

    def refresh(self):
        self.scheduled = None
        self.context = self.caret_context()
        if self.context is None:
            self.dismiss()
            return
        missing = [key for key in self.context.lookups if key not in self.cache]
        if missing:
            self.withdraw()
            for key in missing:
                if key not in self.pending:
                    self.request(key)
        else:
            self.show_matches()

    def request(self, table):
        request = self.pending[table] = object()

        def loaded(names):
            del self.pending[table]
            self.cache[table] = names
            if (self.context and table in self.context.lookups
                    and all(key in self.cache for key in self.context.lookups)
                    and self.context == self.caret_context()):
                self.show_matches()

        def failed(error):
            del self.pending[table]
            if self.context and table in self.context.lookups:
                self.dismiss()
                self.report_error(f'SQL completion unavailable: {error}')

        callbacks = dict(completed=loaded, failed=failed, current=lambda: self.pending.get(table) is request)
        if table is None:
            self.load(**callbacks)
        else:
            self.load_columns(table, **callbacks)

    def show_matches(self):
        context = self.context
        if context.sources:
            matches = _column_matches(context, self.cache)
        else:
            matches = [sql for namespace, name, sql in self.cache[None]
                       if (not context.qualifier or context.qualifier == namespace) and name.startswith(context.prefix)]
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
        sql = self.names.get(self.names.curselection()[0])
        self.editor.edit_separator()
        self.editor.replace(context.start, context.end, sql)
        self.editor.mark_set('insert', f'{context.start} + {len(sql)} chars')
        self.editor.edit_separator()
        self.editor.see('insert')
        return True
