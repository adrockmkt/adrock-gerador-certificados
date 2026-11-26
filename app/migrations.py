"""Explicit additive upgrades. Run with the application and workers stopped."""

from sqlalchemy import inspect, text
from app.models import Base, EmailTemplate, EmailDispatch, EmailDelivery, EmailAttempt, EmailAction, EmailWorkerState


def upgrade_database(engine):
    if engine.dialect.name != "sqlite":
        raise ValueError("Migração disponível apenas para SQLite. Revise antes de usar outro banco.")
    with engine.begin() as conn:
        Base.metadata.create_all(conn)
        conn.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations (version VARCHAR(100) PRIMARY KEY)"))
        version = "001_participant_email"
        if not conn.execute(text("SELECT version FROM schema_migrations WHERE version=:v"), {"v": version}).first():
            if "email" not in {c["name"] for c in inspect(conn).get_columns("participants")}:
                conn.execute(text("ALTER TABLE participants ADD COLUMN email VARCHAR(254)"))
            conn.execute(text("INSERT INTO schema_migrations (version) VALUES (:v)"), {"v": version})
        version = "002_email_templates"
        if not conn.execute(text("SELECT version FROM schema_migrations WHERE version=:v"), {"v": version}).first():
            EmailTemplate.__table__.create(conn, checkfirst=True)
            conn.execute(text("INSERT INTO schema_migrations (version) VALUES (:v)"), {"v": version})
        version = "003_email_dispatches"
        if not conn.execute(text("SELECT version FROM schema_migrations WHERE version=:v"), {"v": version}).first():
            EmailDispatch.__table__.create(conn, checkfirst=True)
            EmailDelivery.__table__.create(conn, checkfirst=True)
            conn.execute(text("INSERT INTO schema_migrations (version) VALUES (:v)"), {"v": version})
        version = '004_email_worker'
        if not conn.execute(text('SELECT version FROM schema_migrations WHERE version=:v'), {'v': version}).first():
            columns = {c['name'] for c in inspect(conn).get_columns('email_deliveries')}
            additions = {
                'attempts': 'INTEGER NOT NULL DEFAULT 0', 'cycle_attempts': 'INTEGER NOT NULL DEFAULT 0',
                'next_attempt_at': 'FLOAT NOT NULL DEFAULT 0', 'sender': 'VARCHAR(254)',
                'reply_to': 'VARCHAR(254)', 'message_id': 'VARCHAR(200)', 'last_error': 'VARCHAR(64)'}
            for name, definition in additions.items():
                if name not in columns:
                    conn.execute(text(f'ALTER TABLE email_deliveries ADD COLUMN {name} {definition}'))
            for model in (EmailAttempt, EmailAction, EmailWorkerState):
                model.__table__.create(conn, checkfirst=True)
            conn.execute(text('INSERT INTO schema_migrations (version) VALUES (:v)'), {'v': version})
