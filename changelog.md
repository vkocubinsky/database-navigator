# Changelog

## 0.20.0

- Updated the Sakila browsing screenshot in the README to show the shorter
  **Row limit** label.

## 0.19.0

- Shortened the toolbar label to **Row limit**. Hover over the label or the
  number field to see that the limit applies to each table.

## 0.18.0

- Refreshed the Sakila screenshots in the README. The browsing example shows
  a film's inventory copies by store and the SQL used to find them. The diagram
  shows how inventory connects to films, stores, and rentals.

## 0.17.0

- The diagram button is now **Diagram…** in both panes. The table preference
  buttons in Details and Model are now **Sort…** and **Columns…**.
- **Inspect…** or **i** opens the selected master or detail row in a separate
  window. Filter by column name and copy full values while browsing other rows.
- **Describe…** in Master and Details shows column types and defaults, all indexes,
  constraints, foreign keys, and tables that reference the selected table.
  Select a definition to copy it, or use **Reset cache** to refresh the metadata.

## 0.16.0

- The status bar identifies SQL syntax errors, unknown columns, and other query
  failures. For syntax errors and unknown columns, the message area shows the
  PostgreSQL explanation, including any detail or hint.
- If a query omits columns needed to browse relationships, the message area
  lists the columns to add. This replaces the Free SQL popover. If no result
  column can be traced to a table, the status bar shows **Error: No source
  table**. In both cases, the master rows stay visible.
- Error details stay available beneath newer feedback and return with their
  query when you use **Back** or **Forward**. Long messages wrap and scroll.
  In both the status bar and the message area, the `Error:` prefix appears
  in red and adapts to light and dark themes.
- Opening tables, following relationships, and declaring custom relationships
  now support schema-qualified tables named with PostgreSQL keywords, such as
  `public.case`.

## 0.15.0

- Free SQL completes column names from tables and views in simple `FROM` and
  `JOIN` clauses. Type an alias followed by a dot to see that table’s columns.
  Typing reuses cached column lists.
- Relationship browsing now uses the first result column PostgreSQL can trace
  to a table. Column aliases work, and the relationship heading names the source
  table. Existing `-- derived:` comments are ordinary SQL comments.
- For Python callers, `Navigation.query_with_origins()` returns column names,
  rows, and PostgreSQL column origins. The SQL-text lookup helpers
  `derived_reference()` and `base_table_for_query()` have been removed.
- Relationship details require every column of the browsing table used by
  any parent or child relationship. If a column is missing, **Send** lists
  the columns to add in a popover over Free SQL. Click **Show missing columns**
  to reopen it. The master rows stay visible, and the status shows their
  row count and fetch time. Expression-only queries still show their results.
- **View diagram** in Details shows the selected linked table’s direct parents
  and children, even when there are no detail rows. Both diagram buttons use
  the same window and preserve your browsing history.
- Clicking from **Row limit** into Details keeps keyboard focus on the table.
  Leaving the limit unchanged preserves the clicked row. If you change the
  limit and move elsewhere while the rows refresh, focus stays where you moved it.

## 0.14.0

- The README setup instructions now include the public repository’s HTTPS clone URL.

## 0.13.0

- The README now shows a customer's rentals and the inventory relationship
  diagram from the PostgreSQL Sakila sample, with a link to the jOOQ dataset.

## 0.12.0

- In **Connect…**, use **Rename…** to change a model’s name. Its connections,
  saved SQL, table settings, and relationships stay together. To rename a
  connection, select it, choose **Rename…**, edit the name, and click **Save connection**.
- **Settings compatibility.** This release uses permanent model IDs. Files
  created by 0.11.0 or earlier require conversion to open in this version.
  To keep an older file and start fresh, launch with `--data` pointing to a new
  directory. The former relationship migration script has been retired.
- Desktop startup now accepts `--data DIRECTORY` in place of
  `--application-database FILE`. Navigator creates the folder and uses
  `database-navigator.sqlite` inside it. Use `--data .` for a compatible
  project-local database. See [Data directory](README.md#data-directory) for
  the macOS, Linux, and Windows defaults.
- Use `--choose-connection` to open **Connect…** on this launch with the last
  model and profile selected. Closing the dialog preserves the remembered
  profile. A successful **Connect** sets the profile for the next ordinary launch.
- A persistent status bar shows the connected database and active model, even
  while progress or error messages are visible.
- Navigator remembers the row limit for each model across connections and
  restarts. The arrows step by 10, and the field accepts 1 through 10,000.
  **Back** and **Forward** restore each visit’s limit.
- **Model…** shows the model’s default row limit beside its startup SQL.
  Both settings tabs display labels alongside their values, with the relevant
  edit buttons directly below the values they change.

## 0.11.0

### Connections and startup

- Run `./launch.sh` or `launch.bat` to reopen the last successfully connected
  profile. Remove `--model`, `--connection`, and positional connection strings
  from existing launch commands. If a connection was defined only in a launcher,
  enter it once in **Connect…**. Existing 0.10.0 models and settings carry over
  automatically. A new application database starts with a model named `default`.
- A model can have several named PostgreSQL profiles that share its startup SQL,
  table settings, and custom relationships. In **Connect…**, create a model or
  add, edit, rename, and delete its profiles. Deleting a model requires
  confirmation and removes its profiles and saved settings together.
- Enter host, port, database, and user separately, or use **Advanced connection
  string** for a PostgreSQL URL or libpq options such as `service=staging`.
  The optional masked **Password** field works in both modes. Entered passwords
  stay in memory for the session. Leave it blank to use existing libpq credentials.
- **Save connection** works offline. **Test connection** runs a read-only check
  while keeping the current session and remembered profile. **Connect**, beside
  **Close**, verifies the new pool, remembers the choice, and closes the dialog.
  A successful switch closes the old pool and starts a fresh history with the
  selected model’s startup SQL. A failed switch preserves the current session.
  If automatic reconnection fails at startup, the dialog opens on the failed profile.

### Model settings and browsing

- Open **Model…** before or after running a query. **Model settings** shows three
  full-width sections in order. **Startup SQL** uses the Free SQL editor’s syntax
  highlighting. **Custom relationships** opens the selected mapping in **Manage
  relationships…**. **Connections** marks this window’s active profile as
  **Current**. Select another profile and click **Connect…** to review it before
  switching.
- **Table settings** shows saved columns in display order, sort keys, and navigation
  defaults. Open the column or sort editor there to repair invalid saved positions.
  The selected table is retained when switching tabs.
- The relationship list shows one selectable `child(columns) → parent(columns)`
  mapping per relationship in either browsing direction. Long composite mappings
  scroll horizontally in the browser and **Manage relationships…**. If a saved
  PostgreSQL mapping cannot be resolved, **Table settings** identifies the
  foreign key and its declaring table.
- **View diagram** moved to the **Master rows** header and opens the diagram for
  the current master table.

### Responsiveness and fixes

- Each browser uses four PostgreSQL workers and one dedicated SQLite settings
  worker with its own connection. Model settings can load while all four query
  workers are busy. **Free SQL** displays results as soon as they arrive while
  SQLite saves the startup query.
- The model overview loads settings in a fixed number of local reads regardless
  of table count. A failed refresh releases its read lock so other windows can
  still save settings. Closing **From table…** or **Manage relationships…** now
  releases the dialog’s data.
- For Python callers, `wait()` and `as_completed()` now receive cancellation
  notifications for queued jobs cancelled at shutdown and jobs submitted after
  shutdown.

## 0.10.0

- Browser status messages now appear at the bottom of the window. The **Open row**
  hint has moved there from Detail rows. Hover over the disabled button or press
  `o` in Detail rows to see why the row cannot be opened.

- **Choose table…** is now **From table…**, immediately to the left of **Send**
  in the Free SQL header.

- The right pane starts at 40% Relationship, 40% Table, and 20% Generated SQL.
  Drag either divider to adjust the split.

- The detail pane shows the linked table name. The full column mapping appears
  in the **Relationship** list.

- **Free SQL** recognizes `-- derived:` only in standalone line comments.
- **Reset cache** preserves the Free SQL caret, selection, scroll position,
  and undo history.
- Clicking a relationship saves the selected default once per click.

- **Generated SQL** is always visible below the detail rows and uses the same
  font size as **Free SQL**. The **Show SQL** and
  **Hide SQL** controls have been removed. Drag the divider to resize the preview.

- Run `python migration.py [settings-file]` once to upgrade existing settings.
  Remembered PostgreSQL and custom relationships now use stable names.
  The migration omits remembered links from browsed SQLite databases.

- The desktop browser now supports PostgreSQL only. Remove `--backend postgresql`
  from existing commands. The temporary metadata CLI has been removed. Navigator
  continues to use the same local SQLite file for preferences, saved queries,
  and custom relationships.
- Python callers can use `PostgreSQLDataAccess` in `database` for metadata
  and read-only queries. `QueryGenerator()` and the settings APIs now use
  PostgreSQL naming rules directly and take no dialect argument.
- Rerun `./setup-env.sh` or `setup-env.bat` when upgrading to install
  `psycopg-pool`. PostgreSQL reads borrow checked, read-only connections on
  demand. An unhealthy idle connection is replaced on checkout. If a query
  fails during execution, Navigator reports the error without replaying it.
- Python integrations using `DatabasePool` should import `DatabaseWorkers`
  from `database_navigator.worker`. Use `PostgreSQLDataAccess.table()` and
  `.details()` for direct metadata reads, and `DiagramDialog(parent, select)`
  when opening the diagram.

## 0.9.0

- **Free SQL** suggests table and view names after `FROM` and `JOIN`, including
  schema-qualified names in PostgreSQL. Use the arrow keys to select a match,
  then press Tab or Enter to insert it. Escape dismisses the list.
- The default layout gives detail rows more space. **Generated SQL** starts
  collapsed. Click **Show SQL** beside the related table to see its query below
  the rows. The preview stays open as you browse until you click **Hide SQL**.
  The preview’s **Copy** button has been removed. **Open table** (Ctrl+O from
  Detail rows) still opens the query in **Free SQL**.
- **Manage relationships** keeps **Save relationship** and **Close** visible
  when the dialog opens and when you resize it.
- **Free SQL** and the **Generated SQL** preview now highlight SQL keywords,
  strings, numbers, and comments. The colors adapt to light and dark backgrounds.
- **Free SQL** and its table-name suggestions now share a monospace font two
  points larger than the system default.
- The **Set as startup** button has been removed. **Free SQL** remembers the
  last query you ran successfully with **Send** or a Send shortcut. The next
  time you open the same model, the editor restores that SQL and waits for Send.

## 0.8.0

- The UI and JSON metadata CLI now accept `--backend sqlite` or
  `--backend postgresql` with `--connection STRING`. For PostgreSQL, a launcher
  can use `--backend postgresql --connection "host=localhost dbname=example"`.
  Existing positional connection strings still work. Both commands reject
  unsupported URL schemes and URLs that conflict with the selected backend
  before opening a connection.

## 0.7.0

- **Open table** and **Open row** cancel a pending open if you change the row
  limit while the query is being prepared. Retry to use the new limit in both
  the SQL and the history entry.
- **Choose columns…** and **Set sort order…** wait for earlier saves before
  showing the current choices. If a saved column list or sort order contains
  a gap in its positions, the editor reports it and lets you reset or replace
  that setting.
- **Manage relationships** loads both tables' column lists together. Saving or
  deleting a relationship refreshes the current visit even if the dialog has
  closed.
- Python callers of `QueryGenerator` now pass column names in display order
  and `(column, direction)` pairs in sort order. The existing application
  database works with this release.
- Custom Python database dialects now implement `reference_from_sql(token)`.
  For catalog reads, diagrams, and metadata resets, use `Navigation`.
  Direct `DatabasePool` callers now supply a session factory and an optional
  worker count. To embed the relationship editor, use
  `RelationshipDialog(parent, controller.relationship_editor())`.

## 0.6.0

- New visits use the table’s saved direction, even when no relationship was
  saved. Without a saved direction, they select **Child** if the table has
  child relationships and **Parent** otherwise.
- Speed up SQLite relationship discovery on large databases by finding all
  tables that reference the current table in one catalog query.
- Keep generated queries tied to the correct table when a selected column
  name contains text such as `"sent from warehouse"`. This also fixes
  relationship navigation when resending the query or returning to it in history.
- Preserve the saved column order when applying **Choose columns…**. Newly
  selected columns follow the retained columns in table order.
- Fix a memory leak when resizing or refreshing the relationship diagram.
- The Python backend API now uses `query()` for related rows. Replace
  `backend.execute_related_query(query, limit)` with
  `backend.query(query.statement, limit, query.parameters)`.

## 0.5.0

- Clarify button labels with **Choose columns…**, **Set sort order…**,
  **Manage relationships**, and **View diagram**. Keep controls visible in
  narrow windows by wrapping them onto a second row.
- Remove the **Any** relationship filter. Choose **Parent** or **Child** to
  navigate in one direction, including for self-referencing tables. New visits
  default to **Parent** for tables without remembered relationships.
- Add **Choose table…** to find tables and views by name or schema patterns, then
  open generated SQL using saved column and sort selections and the row limit.
- Remember Parent and Child selections separately. Editing a custom mapping
  preserves the selection. Moving or deleting the relationship clears selections
  on tables that can no longer reach it.
- Fix a delay when reopening column and sort dialogs.
- Use parent and child tables and ordered keys in the Python metadata API and
  discovery JSON. PostgreSQL callers can request child relationships with
  `direction='child'`.

## 0.4.0

- Rename the Relationships button for consistency with other toolbar buttons.
- Refresh the Sakila screenshots in the README.

## 0.3.0

- License Database Navigator under GPL-3.0-or-later.

## 0.2.0

- Use model `default` when `--model` is omitted, enabling saved startup SQL,
  preferences, and custom relationships without extra launch arguments.

## 0.1.0

Initial release.
