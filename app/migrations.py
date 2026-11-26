"""Explicit additive upgrades. Run with the application and workers stopped."""

from sqlalchemy import inspect, text


def upgrade_database(engine):
    if engine.dialect.name != "sqlite":
        raise ValueError("Migração disponível apenas para SQLite. Revise antes de usar outro banco.")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations (version VARCHAR(100) PRIMARY KEY)"))
        version = "001_participant_email"
        if conn.execute(text("SELECT version FROM schema_migrations WHERE version=:v"), {"v": version}).first():
            return
        if "email" not in {c["name"] for c in inspect(conn).get_columns("participants")}:
            conn.execute(text("ALTER TABLE participants ADD COLUMN email VARCHAR(254)"))
        conn.execute(text("INSERT INTO schema_migrations (version) VALUES (:v)"), {"v": version})
