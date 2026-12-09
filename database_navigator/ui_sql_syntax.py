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

"""SQL highlighting for the editor and preview, and quote recognition for completion."""

from bisect import bisect_right
import re
import tkinter as tk

from .sql_lex import quoted_regions as _quoted_regions


__all__ = ['SqlEditor', 'SQL_KEYWORDS', 'quoted_regions']


SQL_KEYWORDS = frozenset('''
    ALL AND ANY AS ASC BETWEEN BY CASE CAST COLLATE CROSS CURRENT_DATE CURRENT_TIME
    CURRENT_TIMESTAMP DESC DISTINCT ELSE END ESCAPE EXCEPT EXISTS FALSE FETCH FILTER
    FIRST FOLLOWING FROM FULL GROUP GROUPS HAVING ILIKE IN INNER INTERSECT INTO IS
    JOIN LAST LATERAL LEFT LIKE LIMIT MATERIALIZED NATURAL NEXT NOT NULL NULLS OFFSET
    ON ONLY OR ORDER OUTER OVER PARTITION PRECEDING RANGE RECURSIVE RIGHT ROW ROWS
    SELECT THEN TRUE UNBOUNDED UNION USING VALUES WHEN WHERE WINDOW WITH
'''.split())
_CODE_TOKEN = re.compile(
    r'(?P<number>(?<![\w$])(?:0[xX][0-9a-fA-F]+|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)'
    r'(?:[eE][+-]?[0-9]+)?)(?![\w$]))|[^\W\d][\w$]*')


def quoted_regions(sql):
    return _quoted_regions(sql, editor_quotes=True)


def _code_spans(sql, start, end):
    for match in _CODE_TOKEN.finditer(sql, start, end):
        if match.lastgroup == 'number':
            yield 'number', match.start(), match.end()
        elif match[0].upper() in SQL_KEYWORDS:
            yield 'keyword', match.start(), match.end()


def _highlight_spans(sql):
    pos = 0
    for kind, start, end in quoted_regions(sql):
        yield from _code_spans(sql, pos, start)
        if kind != 'identifier':
            yield kind, start, end
        pos = end
    yield from _code_spans(sql, pos, len(sql))


class SqlEditor(tk.Text):
    """A normal Text editor with foreground-only SQL tags."""

    # Each pair gives the foreground on a light and a dark editor background.
    _colors = {'keyword': ('#204fa1', '#94bdff'), 'string': ('#246435', '#a5d79c'),
               'number': ('#813d83', '#e7a6d9'), 'comment': ('#606970', '#abb4bb')}

    def __init__(self, parent, **options):
        super().__init__(parent, **options)
        self._pending_highlight = None
        self._set_colors()
        for event in ('<<ThemeChanged>>', '<<LightAqua>>', '<<DarkAqua>>'):
            self.bind(event, self._set_colors, add=True)

    def _set_colors(self, event=None):
        red, green, blue = self.winfo_rgb(self.cget('background'))
        dark = (0.299 * red + 0.587 * green + 0.114 * blue) < 32768
        for kind, (on_light, on_dark) in self._colors.items():
            self.tag_configure(kind, foreground=on_dark if dark else on_light)
        self.tag_raise('sel')

    def schedule_highlight(self):
        if self._pending_highlight is None:
            self._pending_highlight = self.after_idle(self._highlight)

    def _highlight(self):
        self._pending_highlight = None
        sql = self.get('1.0', 'end-1c')
        lines = [0]
        lines.extend(match.end() for match in re.finditer('\n', sql))

        def index(offset):
            line = bisect_right(lines, offset)
            # Relative character counts also handle non-BMP text on Tk 8.6.
            return f'{line}.0+{offset - lines[line - 1]}c'

        ranges = {kind: [] for kind in self._colors}
        for kind, start, end in _highlight_spans(sql):
            ranges[kind].extend((index(start), index(end)))
        for kind, indices in ranges.items():
            self.tag_remove(kind, '1.0', 'end')
            if indices:
                self.tag_add(kind, *indices)

    def destroy(self):
        if self._pending_highlight is not None:
            self.after_cancel(self._pending_highlight)
        super().destroy()
