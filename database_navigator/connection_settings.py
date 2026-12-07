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

"""Validation shared by local connection profiles and PostgreSQL connection tests."""


__all__ = ["profile_conninfo", "connection_fields", "fields_conninfo"]


def profile_conninfo(text):
    from psycopg import ProgrammingError
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    if not isinstance(text, str) or not text.strip() or '\0' in text:
        raise ValueError('Enter a PostgreSQL connection string.')
    try:
        options = conninfo_to_dict(text)
    except (ProgrammingError, ValueError):
        raise ValueError('Invalid PostgreSQL URL or libpq connection options.') from None
    if not options:
        raise ValueError('Enter at least one PostgreSQL connection option.')
    if options.keys() & {'password', 'sslpassword', 'oauth_client_secret'}:
        raise ValueError('Remove embedded credentials from the connection string. Enter a login password in the Password field.')
    dbname = options.get('dbname', '')
    if '=' in dbname or dbname.startswith(('postgres://', 'postgresql://')):
        raise ValueError('Specify connection options directly, outside the database name.')
    return make_conninfo(**options)


def connection_fields(text):
    """Return basic fields only when they can represent the entire profile."""
    from psycopg.conninfo import conninfo_to_dict

    options = conninfo_to_dict(profile_conninfo(text))
    return options if options.keys() <= {'host', 'port', 'dbname', 'user'} else None


def fields_conninfo(fields):
    from psycopg.conninfo import make_conninfo

    if any('\0' in value for value in fields.values()):
        raise ValueError('Connection fields cannot contain NUL.')
    return profile_conninfo(make_conninfo(**{key: value for key, value in fields.items() if value}))
