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
On first launch, **Connect…** opens. A new settings database starts with a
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

### Options and file locations

```sh
./launch.sh --help
./launch.sh --application-database /absolute/path/preferences.sqlite
```

The launcher forwards all arguments to the app and runs from the cloned project
directory, even when invoked from elsewhere. Relative paths are resolved there.
By default, model preferences are stored in `database-navigator.sqlite` in that
directory. This file must be separate from the database being browsed. Keep it
private: it can contain saved SQL and database relationship details.
If Navigator reports an old relationship schema, use `--application-database`
with a new file path to start with fresh preferences.

To upgrade saved relationship selections from either previous format,
close Navigator and run `python migration.py` from the directory containing
the script and the default settings file. For a different file, pass its path
as the argument. New settings files use the current format automatically.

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

Select a master row and a relationship to see related rows. **Parent** follows the row’s foreign key. **Child** shows rows that refer to it.
New visits use the saved direction for the table. Without one, they show **Child**
if the table has child relationships and **Parent** otherwise. **Open table** and **Open row** move
related data into the master view; **Back** and **Forward** navigate history.

- Composite foreign keys and relationships across PostgreSQL schemas are supported.
- **Model…** shows saved startup SQL, custom relationships, and connection profiles.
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
