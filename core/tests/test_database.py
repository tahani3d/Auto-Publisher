import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from autopublisher_core import Database
from autopublisher_core.migrations import MIGRATIONS

LATEST = max(v for v, _, _ in MIGRATIONS)
NEXT = LATEST + 1


class DatabaseTests(unittest.TestCase):
    def test_fresh_db_gets_latest_schema(self):
        with closing(Database(":memory:")) as db:
            self.assertEqual(db.current_version(), max(v for v, _, _ in MIGRATIONS))
            tables = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"folders", "contents", "settings", "error_log", "schema_migrations"} <= tables)

    def test_reopen_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.db"
            Database(p).close()
            with closing(Database(p)) as db:
                n = db.query_one("SELECT COUNT(*) c FROM schema_migrations")["c"]
                self.assertEqual(n, len(MIGRATIONS))

    def test_upgrade_keeps_existing_data(self):
        extra = MIGRATIONS + [(NEXT, "add note column", "ALTER TABLE settings ADD COLUMN note TEXT")]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.db"
            db = Database(p)  # old version
            db.execute("INSERT INTO settings(key,value) VALUES ('k','v')")
            db.close()
            with closing(Database(p, migrations=extra)) as db2:
                self.assertEqual(db2.current_version(), NEXT)
                self.assertEqual(db2.query_one("SELECT value FROM settings WHERE key='k'")["value"], "v")

    def test_upgrade_from_stage1_database_keeps_contents(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "old.db"
            v1 = [m for m in MIGRATIONS if m[0] == 1]
            db = Database(p, migrations=v1)
            db.execute("INSERT INTO contents(id,file_name,file_path,media_type,extension,size_bytes,sha256,"
                       "added_at,sort_order) VALUES ('x','a.jpg','/a.jpg','image','.jpg',1,'h','t',1)")
            db.close()
            with closing(Database(p)) as db2:
                self.assertEqual(db2.current_version(), LATEST)
                row = db2.query_one("SELECT file_name, caption_review FROM contents WHERE id='x'")
                self.assertEqual((row["file_name"], row["caption_review"]), ("a.jpg", "none"))

    def test_failed_migration_rolls_back(self):
        bad = MIGRATIONS + [(NEXT, "bad", "CREATE TABLE ok_t(x); INSERT INTO nope VALUES (1)")]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.db"
            Database(p).close()
            with self.assertRaises(sqlite3.Error):
                Database(p, migrations=bad)
            with closing(Database(p)) as db:
                self.assertEqual(db.current_version(), LATEST)
                names = {r["name"] for r in db.query("SELECT name FROM sqlite_master")}
                self.assertNotIn("ok_t", names)


if __name__ == "__main__":
    unittest.main()
