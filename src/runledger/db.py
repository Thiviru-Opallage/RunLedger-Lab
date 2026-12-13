from importlib.resources import files

import psycopg

DEFAULT_DSN = "postgresql://runledger:runledger@127.0.0.1:55432/runledger"


def migrate(dsn: str, *, target: int | None = None) -> None:
    scripts = sorted(
        (path for path in files("runledger").joinpath("migrations").iterdir()
         if path.name.endswith(".sql")),
        key=lambda path: path.name,
    )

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

        for script in scripts:
            version = int(script.name.split("_", 1)[0])
            if version in applied or (target is not None and version > target):
                continue
            conn.execute(script.read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO runledger_migrations (version) VALUES (%s)",
                (version,),
            )
