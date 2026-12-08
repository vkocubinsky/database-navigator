# Database Navigator

A Python desktop application for exploring PostgreSQL databases
through their relationships. Run a SELECT query, select a row, and follow parent
or child links to inspect related records.

Browsed databases are read-only. A separate local SQLite database stores
application preferences and custom relationship declarations.

## Screenshots

Browse customers and their rentals, with the generated relationship query visible:

![Sakila customers, related rentals, and generated SQL in Database Navigator](images/sakila-browsing.png)

See a table's direct parents and children, including the columns linking them:

![Relationship diagram for Sakila's customer table, linking address, store, payment, and rental](images/sakila-relationships.png)

These screenshots show the Sakila sample database in an earlier version of Navigator on macOS. Demo data comes from
[Bradley Grant's SQLite port of Sakila](https://github.com/bradleygrant/sakila-sqlite3/tree/9394b42d13888c3d3d3d56cd7e9c84fadafb71c7),
originally developed by the MySQL team, with port credits to jOOQ and DB Software
Laboratory. The upstream repository contains its license and source notices.

## Setup

Install Python 3.14 or newer with tkinter available from your Python/system
installation. Use the `.sh` scripts on macOS/Linux (Bash required), or the `.bat`
scripts in Windows Command Prompt.

Clone the repository, optionally with only its latest history. Replace
`<repository-url>` with this repository's Git clone URL:

```sh
git clone --depth 1 <repository-url> database-navigator
cd database-navigator
```

On macOS/Linux:

```sh
./setup-env.sh
```

On Windows, ensure Python is on PATH, then use Command Prompt:

```bat
setup-env.bat
```

Setup creates or reuses `.venv` and installs psycopg 3 and its connection pool.
It does not install Python or tkinter. To select a particular Python executable:

```sh
PYTHON=python3.14 ./setup-env.sh
```

In Windows Command Prompt, `PYTHON` can be an executable path (without additional
arguments):

```bat
set "PYTHON=C:\Path\To\Python314\python.exe"
setup-env.bat
```

Run setup again after updating the application if its dependencies change.
There is no need to activate the environment: both launchers use `.venv` directly.

## Launch

Run `./launch.sh` on macOS or Linux, or `launch.bat` in Windows Command Prompt.
To reuse profiles saved in the project directory, add `--data .`. See [Data directory](#data-directory).
On first launch with an empty data directory, **Connect…** opens. A new settings database starts with a
model named `default`. You can also pick an existing model or create your own.

1. Enter a connection name, host, port, database, and user. Leave optional
   fields blank to use your libpq defaults. If your database asks for a password,
   enter it in **Password**. It is used for this session only. **Advanced connection string**
   also accepts a PostgreSQL URL or a service such as `service=staging`.
2. Choose **Connect** to open the browser and remember this profile for the
   next launch. **Save connection** saves it offline. **Test connection**
   checks the entered details without changing the active or remembered profile.
3. Use **Connect…** in the browser to switch databases. A successful switch
   opens a fresh browsing history and loads that model’s startup SQL. If a
   connection fails, the dialog lets you correct it or select another one.

Connections under the same model share saved SQL, table preferences and custom
relationships. Deleting a model also deletes its profiles and preferences.
For automatic password authentication on future launches, you can configure a
libpq password file such as `.pgpass`. Prepare any required VPN or proxy.
PostgreSQL browsing and connection checks are read-only.

When upgrading from a command that supplied a connection and model, open
Navigator without those arguments and choose the corresponding model and profile.
Enter the connection details once if you previously kept them only in a launcher.

### Choose a connection at startup

Navigator normally reconnects to the last successfully used profile. To choose
a connection first, run `./launch.sh --choose-connection` on macOS or Linux,
or `launch.bat --choose-connection` on Windows. **Connect…** opens with the
remembered model and profile selected. Closing the dialog preserves that choice.
A successful **Connect** remembers the selected profile for the next ordinary
launch. Combine the flag with `--data .` to choose from project-local profiles.

### Data directory

Navigator saves connection profiles, model preferences, and custom relationships
in `database-navigator.sqlite`. It creates the selected directory, including
missing parent folders, and opens or creates the database there.

| Platform | Default directory |
| --- | --- |
| macOS | `~/.config/database-navigator` |
| Linux | `~/.config/database-navigator`, or `$XDG_CONFIG_HOME/database-navigator` when `XDG_CONFIG_HOME` is an absolute path |
| Windows | `%LOCALAPPDATA%\database-navigator`, falling back to `%USERPROFILE%\AppData\Local\database-navigator` |

Pass a folder to `--data DIRECTORY` to override the default. The filename is
always `database-navigator.sqlite`. Both launchers resolve relative folders
from the directory containing the launcher.

| To open | macOS or Linux | Windows Command Prompt |
| --- | --- | --- |
| The per-user database | `./launch.sh` | `launch.bat` |
| The existing database in the project directory | `./launch.sh --data .` | `launch.bat --data .` |
| A separate database in a folder named `demo settings` | `./launch.sh --data "demo settings"` | `launch.bat --data "demo settings"` |

**Upgrading from `--application-database FILE`.** This release requires a
settings file with stable model IDs. Files from 0.11.0 and earlier require
conversion. To keep an older file and start fresh, choose a separate folder
with `--data`. If your compatible settings file is already named
`database-navigator.sqlite`, pass its parent directory to `--data` on each
launch. If it has a custom filename, close Navigator and place the file in its
own folder under the name `database-navigator.sqlite`, then pass that folder
to `--data`. Starting with an empty folder gives you a fresh `default` model.

For the full list of startup options, run `./launch.sh --help` or `launch.bat --help`.

Keep the settings database private. It can contain saved SQL and relationship details.

In **Connect…**, select a model and choose **Rename…** to change its name.
Its connections, saved SQL, table preferences, and relationships follow the new name.
To rename a saved connection, select it, choose **Rename…**, edit the name, and
click **Save connection**. Both operations work offline.

## Browse data

Click **From table…** beside **Send** in Free SQL to choose a table or view. Search by
part of a name or a case-insensitive pattern such as `customer*`, `public.*`, or
`pu*.cus*`; `*`, `?`, and bracket patterns are supported. **Open** fills Free SQL
and runs the query with the saved columns, sort order, and current row limit. Enter or
double-click opens the selected table; Escape cancels. **Reset cache** refreshes
the table list. Saved startup SQL is unchanged.

**Free SQL** colors keywords, strings, numbers, and comments as you type.
Start typing a table or view name after `FROM` or `JOIN` to see suggestions.
For example, `FROM public.fil` suggests names starting with `fil` in that
PostgreSQL schema. Use ↑ or ↓ to select a match, then Tab or Enter to insert
it. Escape dismisses the suggestions. Click **Send** when the query is ready.
Free SQL remembers the last query you ran successfully with **Send** or its
keyboard shortcuts. The next time you open the same model, the editor displays
that SQL and waits for you to run it.

The row limit starts at 50 per result. Use the arrows to step by 10 or type
any whole number from 1 to 10,000. Navigator remembers the limit for each
model across connections and restarts.

Select a master row and a relationship to see related rows. **Parent** follows the row’s foreign key. **Child** shows rows that refer to it.
New visits use the saved direction for the table. Without one, they show **Child**
if the table has child relationships and **Parent** otherwise. **Open table** and **Open row** move
related data into the master view; **Back** and **Forward** navigate history.

- Composite foreign keys and relationships across PostgreSQL schemas are supported.
- **Model…** shows the model’s default row limit, saved startup SQL, custom relationships, and connection profiles.
  The current profile is marked **Current**. Select a profile and click **Connect…**
  to review it before switching. **Manage relationships…** opens the relationship editor.
- **View diagram** shows the current table's direct relationships.
- **Choose columns…** and **Set sort order…** customize related-table queries for a model.
- **Generated SQL** is always visible below the detail rows. It shows the current
  related query, including the selected columns and sort order. Drag the divider
  to resize the preview.
- **Help** lists keyboard shortcuts.

Return navigation key columns under their original names. For complex SQL, a
comment such as `-- derived: public.orders` identifies the navigation table.
Generated PostgreSQL SQL requires unquoted lowercase identifiers. **Open row**
requires a declared primary key; views can have custom relationships but cannot
use Open row.

## Version

To check your installed version:

```sh
./launch.sh --version
```

On Windows:

```bat
launch.bat --version
```

These commands print the version without opening a window or connecting to a
database. The window title also shows the version.

See [changelog.md](changelog.md) for release history.

## License

Database Navigator is licensed under the GNU General Public License,
version 3 or (at your option) any later version (`GPL-3.0-or-later`).
See [LICENSE](LICENSE) for the full terms.
