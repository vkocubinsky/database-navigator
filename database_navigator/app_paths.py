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

"""Locate the desktop application's local settings database."""

import os
from pathlib import Path
import sys


__all__ = ["DEFAULT_DATABASE", "application_database_path"]

DEFAULT_DATABASE = "database-navigator.sqlite"


def _platform_base_directory() -> Path:
    if sys.platform == 'win32':
        local = os.environ.get('LOCALAPPDATA')
        return Path(local) if local else Path.home() / 'AppData' / 'Local'
    if sys.platform == 'linux':
        config = Path(os.environ.get('XDG_CONFIG_HOME', ''))
        if config.is_absolute():
            return config
    return Path.home() / '.config'


def application_database_path(directory: str | None = None) -> Path:
    """Create the selected data directory if needed and return its database path."""
    if directory == '':
        raise ValueError('The data directory must have a nonempty path.')
    if directory is None:
        folder = _platform_base_directory() / 'database-navigator'
    else:
        folder = Path(directory).expanduser()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder / DEFAULT_DATABASE
