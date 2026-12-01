"""Clear local appointment/call history after backing up the database."""
import argparse
from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import socket
import sqlite3


# whatsapp_verifications is durable configuration evidence, preserved with settings.
HISTORY_TABLES = ("saturday_call_plans", "confirmed_whatsapp_rows", "confirmed_whatsapp_batches", "whatsapp_attempts", "whatsapp_reminders", "manual_appointments", "retry_plans", "events", "appointment_rows", "batches", "calls", "audio_jobs", "generated_audio")


def clean_database(folder):
    database = Path(folder).resolve() / "calls.sqlite3"
    if not database.is_file():
        raise ValueError("Database does not exist; nothing was changed.")
    with closing(sqlite3.connect(database, isolation_level=None)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            active = conn.execute("SELECT count(*) FROM calls WHERE status IN "
                                  "('submitting','submitted','awaiting-connect','awaiting-entry','closing')").fetchone()[0]
            if active:
                raise ValueError("Calls are still active. Let them finish before cleaning.")
            present = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'whatsapp_reminders' in present and conn.execute(
                    "SELECT 1 FROM whatsapp_reminders WHERE state='submitting' LIMIT 1").fetchone():
                raise ValueError('WhatsApp messages are still submitting. Let them finish before cleaning.')
            counts = {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                      for table in HISTORY_TABLES if table in present}
            backup_dir = database.parent / "backups" / datetime.now().strftime("cleanup-%Y%m%d-%H%M%S-%f")
            backup_dir.mkdir(parents=True)
            backup = backup_dir / database.name
            # A separate reader can copy the committed database while our write
            # lock prevents changes between the backup and the deletion.
            with closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(backup)) as destination:
                source.backup(destination)
                if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Backup verification failed; history was not cleared.")
            for table in counts:
                conn.execute(f"DELETE FROM {table}")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        conn.execute("VACUUM")
    return backup, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="Confirm clearing history with a backup")
    args = parser.parse_args()
    if not args.yes:
        parser.error("Use --yes to clear history. Settings, PIN, credentials and recording files are kept.")
    port = int(os.environ.get("PORT", "8787"))
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            parser.error("The app is running. Use .\\clean-database.ps1 to stop, clean and restart it.")
    backup, counts = clean_database(Path(__file__).resolve().parent / "data")
    print("History cleared:", counts)
    print("Backup:", backup)
    print("Settings, credentials, admin PIN and recording files were kept.")


if __name__ == "__main__":
    main()
