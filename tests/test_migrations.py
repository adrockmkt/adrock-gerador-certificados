import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from app import create_app


class MigrationTests(unittest.TestCase):
    def test_explicit_upgrade_preserves_legacy_rows_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as folder:
            url = f"sqlite:///{Path(folder) / 'legacy.sqlite3'}"
            engine = create_engine(url)
            with engine.begin() as conn:
                conn.execute(text('CREATE TABLE participants (id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL, import_id INTEGER NOT NULL, source_row INTEGER NOT NULL, first_name VARCHAR(200) NOT NULL, last_name VARCHAR(200) NOT NULL)'))
                conn.execute(text("INSERT INTO participants VALUES (7, 1, 1, 2, 'Maria', 'Silva')"))
            engine.dispose()
            app = create_app({'TESTING': True, 'SECRET_KEY': 'test', 'DATABASE_URL': url})
            db_engine = app.extensions['db_engine']
            try:
                self.assertNotIn('email', [c['name'] for c in inspect(db_engine).get_columns('participants')])
                self.assertNotIn('email_templates', inspect(db_engine).get_table_names())
                runner = app.test_cli_runner()
                for _ in range(2):
                    result = runner.invoke(args=['upgrade-db'])
                    self.assertEqual(result.exit_code, 0, result.output)
                with db_engine.connect() as conn:
                    self.assertEqual(conn.execute(text('SELECT id, first_name, email FROM participants')).one(), (7, 'Maria', None))
                    self.assertEqual(conn.execute(text('SELECT count(*) FROM schema_migrations')).scalar(), 3)
                    self.assertEqual(conn.execute(text('SELECT count(*) FROM email_deliveries')).scalar(), 0)
                    self.assertEqual(conn.execute(text('SELECT count(*) FROM email_templates')).scalar(), 0)
            finally:
                db_engine.dispose()
