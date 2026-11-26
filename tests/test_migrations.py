import tempfile
import unittest
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from app import create_app


class MigrationTests(unittest.TestCase):
    def test_worker_upgrade_preserves_pending_email_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            url = f"sqlite:///{Path(folder) / 'queue.sqlite3'}"
            engine = create_engine(url)
            with engine.begin() as conn:
                conn.execute(text('CREATE TABLE email_deliveries (id INTEGER PRIMARY KEY, dispatch_id INTEGER NOT NULL, certificate_id INTEGER NOT NULL, recipient_name VARCHAR(401) NOT NULL, recipient VARCHAR(254) NOT NULL, subject TEXT NOT NULL, html TEXT NOT NULL, file_key VARCHAR(200) NOT NULL, filename VARCHAR(250) NOT NULL, pdf_sha256 VARCHAR(64) NOT NULL, status VARCHAR(30) NOT NULL)'))
                conn.execute(text("INSERT INTO email_deliveries VALUES (1, 1, 1, 'Ana Silva', 'ana@example.com', 'Certificado', '<p>Ana</p>', 'generated/1/a.pdf', 'certificado.pdf', 'abc', 'pending')"))
            engine.dispose()
            app = create_app({'TESTING': True, 'SECRET_KEY': 'test', 'DATABASE_URL': url})
            try:
                for _ in range(2):
                    result = app.test_cli_runner().invoke(args=['upgrade-db'])
                    self.assertEqual(result.exit_code, 0, result.output)
                with app.extensions['db_engine'].connect() as conn:
                    self.assertEqual(conn.execute(text('SELECT recipient, html, status, attempts, cycle_attempts, next_attempt_at, sender FROM email_deliveries')).one(),
                                     ('ana@example.com', '<p>Ana</p>', 'pending', 0, 0, 0, None))
            finally:
                app.extensions['db_engine'].dispose()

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
                    self.assertEqual(conn.execute(text('SELECT count(*) FROM schema_migrations')).scalar(), 4)
                    self.assertEqual(conn.execute(text('SELECT count(*) FROM email_deliveries')).scalar(), 0)
                    self.assertEqual(conn.execute(text('SELECT count(*) FROM email_templates')).scalar(), 0)
            finally:
                db_engine.dispose()
