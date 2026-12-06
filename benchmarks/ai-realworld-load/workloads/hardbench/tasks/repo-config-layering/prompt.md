# Config: add an environment-variable layer

`cfgkit` is the configuration package of our inventory service (all six files are below). Today the value of
every key comes from three layers: built-in defaults, an optional JSON file, then `--set key=value` overrides
from the command line. Operators now need to configure the service through environment variables in
Kubernetes. Add an **environment layer** across the package.

## Requirements

1. **Precedence.** `defaults < file < environment < command line`. A layer only replaces the keys it sets;
   the rest of a nested section keeps the value from lower layers.
2. **Naming.** A variable belongs to the layer when its name starts with the prefix (default `APP_`, matched
   case-sensitively). Strip the prefix, lowercase the rest and turn every double underscore `__` into a dot:
   `APP_DB__POOL__MAX` is `db.pool.max`, `APP_LOG__MAX_SIZE_MB` is `log.max_size_mb`. A single underscore is
   part of a name, so `APP_LOG_LEVEL` means a key `log_level`, which does not exist.
3. **Unknown names are ignored.** The environment is shared with other software, so a prefixed variable that
   maps to no key in `SCHEMA` (including section names such as `APP_DB`) is skipped silently. Unknown keys in
   the file or in `--set` stay errors, as today.
4. **Types.** Environment values are strings and go through the same coercion as `--set` (ints, floats,
   booleans, comma lists where an empty string is `[]`, case-insensitive choices). A bad value raises
   `ConfigError` whose message contains the variable's full name, for example `APP_DB__PORT`.
5. **Collisions.** If two variables map to the same key (for example `APP_DB__PORT` and `APP_db__port`), raise
   `ConfigError` naming both variables.
6. **Provenance.** `Config.source(key)` reports `env:<VARIABLE>` for a key set by the environment, e.g.
   `env:APP_DB__PORT`. The other layers keep their names (`default`, `file:<path>`, `cli`).
7. **Validation** still runs once, on the final merged values: an environment value that is only valid together
   with a command-line override must load.
8. **API.** `load(path=None, overrides=(), environ=None, env_prefix="APP_", use_env=True)`. `environ` is any
   mapping; `None` means `os.environ` as it is at the time of the call. `load` must not modify `environ`.
9. **Schema helper.** Add `schema.env_var(key, prefix="APP_")` returning the variable name for a key:
   `env_var("db.pool.max")` is `"APP_DB__POOL__MAX"`. It raises `ConfigError` for an unknown key.
10. **CLI.** `cli.main(argv=None, out=None, environ=None)` gains `--no-env` (skip the layer) and
    `--env-prefix PREFIX`. `--explain KEY` prints one line:
    `db.port = 6000 (env:APP_DB__PORT) [env: APP_DB__PORT]`: the JSON value, the source in parentheses, and in
    square brackets the variable that would set the key under the active prefix. A `ConfigError` still prints
    `config error: <message>` to stderr and returns 2. Secrets stay masked in the dump wherever they came from.

Change only files under `cfgkit/`. Keep every existing behaviour that these rules do not change. Standard
library only.
