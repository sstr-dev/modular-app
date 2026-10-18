# DataStore

DataStore stores JSON values in the application's database. Core components and modules
can use it without creating their own tables. After the normal Alembic setup, it is ready
to use with SQLite or PostgreSQL.

Each value has a **namespace** and a **key**. A namespace groups related data; a key
identifies one item. Saving an item creates its namespace automatically.

## Using it in code

Import `DataStore` from `app.core.database.datastore` and pass it the shared `Database`.
In API handlers, use `get_container(request.app).datastore`. All methods are async.

| Method | Purpose |
| --- | --- |
| `set_item(namespace, key, value)` | Create or replace a JSON value |
| `get_item(namespace, key)` | Read a value; raises `KeyError` if missing |
| `delete_item(namespace, key)` | Delete an item; return the deleted count |
| `get_namespace(namespace)` | Read all items as a key/value mapping |
| `list_namespaces()` | List namespace names |
| `register_namespace(namespace)` | Create an empty namespace if needed |
| `delete_item(namespace)` | Clear a namespace but keep its name |
| `delete_namespace(namespace)` | Remove a namespace and its items |

Each call commits its own transaction. Names and keys are case-sensitive, cannot be blank
or contain NUL, and have a maximum length of 255 characters. JSON null is a valid value.

## Browser and API

Open **DataStore** (`/tools/datastore`) to select a namespace and view, edit or delete its
items. To create a namespace, enter its name and save the first item.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/datastore/list` | List namespaces |
| `GET /api/v1/datastore/item` | Read an item or a whole namespace |
| `POST /api/v1/datastore/item` | Save a JSON body with `namespace`, `key` and `value` |
| `DELETE /api/v1/datastore/item` | Delete an item or clear a namespace |

For GET and DELETE, supply `namespace` and optionally `key` as query parameters.
Omitting `key` addresses the whole namespace. Namespaces organize data; they do not
provide separate access permissions.

## Menu settings

The menu editor lets you change names and icons for built-in pages and menu groups.
DataStore keeps these settings in two namespaces:

- `navigation.defaults`: standard icons supplied by the application setup.
- `navigation.overrides`: your saved changes, identified by page path or original group path.

An explicit override takes priority over the stored default, followed by the module's
`FrontendPage.icon` and finally a generic link icon. Restoring defaults removes only the
override. Changes remain stored when a module is disabled and return when it is enabled.
