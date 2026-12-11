CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('admin', 'analyst', 'viewer')),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    salt BLOB NOT NULL,
    digest BLOB NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    locked_until INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sessions (
    digest BLOB PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_account ON sessions(account_id);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT OR IGNORE INTO settings VALUES ('default_seed', '42'), ('default_method', 'DBSCAN');

CREATE TABLE IF NOT EXISTS employees (
    user TEXT PRIMARY KEY COLLATE NOCASE,
    registered_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS experiments (
    seed INTEGER PRIMARY KEY,
    first_day TEXT NOT NULL,
    last_day TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS observations (
    seed INTEGER NOT NULL REFERENCES experiments(seed),
    user TEXT NOT NULL REFERENCES employees(user),
    day INTEGER NOT NULL,
    observed_at TEXT NOT NULL,
    hour REAL NOT NULL,
    files INTEGER NOT NULL,
    failures INTEGER NOT NULL,
    new_device INTEGER NOT NULL CHECK (new_device IN (0, 1)),
    duration REAL NOT NULL,
    scenario TEXT NOT NULL,
    label INTEGER NOT NULL CHECK (label IN (0, 1)),
    Baseline INTEGER CHECK (Baseline IN (0, 1)),
    Baseline_score REAL,
    DBSCAN INTEGER CHECK (DBSCAN IN (0, 1)),
    DBSCAN_score REAL,
    LOF INTEGER CHECK (LOF IN (0, 1)),
    LOF_score REAL,
    PRIMARY KEY (seed, user, day)
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY,
    occurred_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'Журнал аудита допускает только добавление'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'Журнал аудита допускает только добавление'); END;
