import sqlite3

import pytest

from clean_database import HISTORY_TABLES, clean_database


def seed(folder, status="terminated"):
    with sqlite3.connect(folder / "calls.sqlite3") as conn:
        for table in HISTORY_TABLES:
            conn.execute(f"CREATE TABLE {table} (status TEXT, state TEXT)")
            conn.execute(f"INSERT INTO {table} VALUES (?,?)", (status,status))
        for table in ("settings", "admin_access"):
            conn.execute(f"CREATE TABLE {table} (value TEXT)")
            conn.execute(f"INSERT INTO {table} VALUES ('keep')")


def test_cleanup_keeps_settings_and_backed_up_history(tmp_path):
    seed(tmp_path)
    backup, counts = clean_database(tmp_path)
    assert all(count == 1 for count in counts.values())
    with sqlite3.connect(tmp_path / "calls.sqlite3") as conn, sqlite3.connect(backup) as old:
        for table in HISTORY_TABLES:
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
            assert old.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 1
        for table in ("settings", "admin_access"):
            assert conn.execute(f"SELECT value FROM {table}").fetchone()[0] == "keep"
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_cleanup_refuses_active_calls(tmp_path):
    seed(tmp_path, "submitted")
    with pytest.raises(ValueError, match="still active"):
        clean_database(tmp_path)
    with sqlite3.connect(tmp_path / "calls.sqlite3") as conn:
        assert conn.execute("SELECT count(*) FROM calls").fetchone()[0] == 1
    assert not (tmp_path / "backups").exists()
