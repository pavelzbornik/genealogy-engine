"""Fresh SQLite databases for report tests."""
import sqlite3

from engine.core.db import SCHEMA_SQL


def report_db(path):
    con = sqlite3.connect(str(path))
    con.row_factory = sqlite3.Row
    # executescript would otherwise commit each DDL statement separately.
    try:
        con.executescript(f"BEGIN;\n{SCHEMA_SQL}\nCOMMIT;")
    except BaseException:
        con.close()  # Rolls back any unfinished schema.
        raise
    return con
