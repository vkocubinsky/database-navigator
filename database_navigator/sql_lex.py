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

"""Locate quoted SQL and comments without interpreting the statement."""

import re


__all__ = ["quoted_regions"]


_POSTGRES_REGIONS = r"""--[^\r\n]* | /\*
        | "(?:[^"]|"")*+ (?:"|\Z)
        | '(?:[^']|'')*+ (?:'|\Z)
        | (?<![\w$])[Ee]' (?:\\.|[^'\\]|'')*+ (?:'|\\?\Z)
        | (?<![\w$]) (?P<tag>\$(?:[^\W\d]\w*)?\$) .*? (?:(?P=tag)|\Z)
    """
_BLOCK_DELIMITER = re.compile(r'/\*|\*/')
_POSTGRES_PATTERN = re.compile(_POSTGRES_REGIONS, re.VERBOSE | re.DOTALL)
_EDITOR_PATTERN = re.compile(_POSTGRES_REGIONS + r"| `(?:[^`]|``)*+ (?:`|\Z) | \[ [^\]]* (?:\]|\Z)", re.VERBOSE | re.DOTALL)


def quoted_regions(sql, *, editor_quotes=False):
    """Yield (kind, start, end) for SQL literals, quoted identifiers and comments."""
    # The editor also recognizes bracketed and backtick-quoted identifiers.
    pattern = _EDITOR_PATTERN if editor_quotes else _POSTGRES_PATTERN
    end = 0
    while match := pattern.search(sql, end):
        start, end = match.span()
        if sql.startswith('/*', start):
            depth = 1
            for delimiter in _BLOCK_DELIMITER.finditer(sql, end):
                depth += 1 if delimiter[0] == '/*' else -1
                if not depth:
                    end = delimiter.end()
                    break
            else:
                end = len(sql)
            kind = 'comment'
        elif sql.startswith('--', start):
            kind = 'comment'
        elif sql[start] in ('"', '`', '['):
            kind = 'identifier'
        else:
            kind = 'string'
        yield kind, start, end
