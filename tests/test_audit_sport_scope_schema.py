import sqlite3

from omegaplus_engine.data.sport_scope_audit import audit_sport_scope


def test_audit_classifies_scoped_legacy_and_non_domain_tables():
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE fixture_observations (id INTEGER PRIMARY KEY, sport_id TEXT NOT NULL DEFAULT 'football');
        CREATE TABLE match_observations (id INTEGER PRIMARY KEY, match_id TEXT NOT NULL);
        CREATE TABLE identity_mapping_decisions (id INTEGER PRIMARY KEY, sport_id TEXT NOT NULL);
        CREATE TABLE reviewer_accounts (id INTEGER PRIMARY KEY, username TEXT NOT NULL);
    """)
    report = audit_sport_scope(db)
    assert report["table_count"] == 4
    assert report["counts"]["sport_scoped_with_football_default"] == 1
    assert report["counts"]["legacy_unscoped"] == 1
    assert report["counts"]["sport_scoped"] == 1
    assert report["counts"]["not_sport_scoped_domain"] == 1
    assert report["legacy_unscoped_tables"] == ["match_observations"]
    assert report["football_default_tables"] == ["fixture_observations"]


def test_audit_never_mutates_database_schema_or_rows():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE fixtures (id INTEGER PRIMARY KEY, fixture_id TEXT)")
    before = db.execute("SELECT sql FROM sqlite_master WHERE name='fixtures'").fetchone()[0]
    audit_sport_scope(db)
    after = db.execute("SELECT sql FROM sqlite_master WHERE name='fixtures'").fetchone()[0]
    assert before == after
    assert db.execute("SELECT COUNT(*) FROM fixtures").fetchone()[0] == 0


def test_audit_handles_empty_database():
    report = audit_sport_scope(sqlite3.connect(":memory:"))
    assert report["table_count"] == 0
    assert report["legacy_unscoped_tables"] == []
