from importlib.resources import files

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

DEFAULT_DSN = "postgresql://runledger:runledger@127.0.0.1:55432/runledger"


def configured_dsn(dsn: str) -> str:
    options = conninfo_to_dict(dsn)
    options.setdefault("connect_timeout", "5")
    return make_conninfo(**options)


def _scripts():
    scripts = sorted(
        (path for path in files("runledger").joinpath("migrations").iterdir()
         if path.name.endswith(".sql")),
        key=lambda path: path.name,
    )
    return {int(script.name.split("_", 1)[0]): script for script in scripts}


def schema_is_current(dsn: str) -> bool:
    try:
        with psycopg.connect(dsn) as conn:
            applied = {row[0] for row in conn.execute(
                "SELECT version FROM runledger_migrations"
            )}
    except psycopg.errors.UndefinedTable:
        return False
    return applied == _scripts().keys()


def migrate(dsn: str, *, target: int | None = None) -> None:
    with psycopg.connect(dsn) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(782354170091232406)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS runledger_migrations (
                version integer PRIMARY KEY
            )
        """)
        applied = {row[0] for row in conn.execute(
            "SELECT version FROM runledger_migrations"
        )}

        for version, script in _scripts().items():
            if version in applied or (target is not None and version > target):
                continue
            conn.execute(script.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO runledger_migrations (version) VALUES (%s)",
                (version,),
            )
