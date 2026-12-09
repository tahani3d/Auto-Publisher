"""Versioned SQLite migrations. Append new entries only; never edit old ones.

Existing data (e.g. publish history) must survive upgrades, so every change is
an additive migration applied inside a transaction.
"""

MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "core content tables",
        """
        CREATE TABLE folders (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            path        TEXT NOT NULL UNIQUE,
            recursive   INTEGER NOT NULL DEFAULT 1,
            enabled     INTEGER NOT NULL DEFAULT 1,
            added_at    TEXT NOT NULL,
            last_scan_at TEXT
        );

        CREATE TABLE contents (
            id            TEXT PRIMARY KEY,              -- UUID4, independent ID per file
            folder_id     INTEGER REFERENCES folders(id) ON DELETE SET NULL,
            file_name     TEXT NOT NULL,
            file_path     TEXT NOT NULL UNIQUE,          -- normalized absolute path
            media_type    TEXT NOT NULL CHECK (media_type IN ('image','video')),
            extension     TEXT NOT NULL,
            size_bytes    INTEGER NOT NULL,
            sha256        TEXT NOT NULL UNIQUE,          -- same bytes => same content
            width         INTEGER,
            height        INTEGER,
            added_at      TEXT NOT NULL,
            sort_order    INTEGER NOT NULL,
            status        TEXT NOT NULL DEFAULT 'pending',
            enabled       INTEGER NOT NULL DEFAULT 1,    -- 0 = publishing disabled for this item
            file_missing  INTEGER NOT NULL DEFAULT 0,
            error_message TEXT
        );
        CREATE INDEX idx_contents_order ON contents(sort_order);
        CREATE INDEX idx_contents_folder ON contents(folder_id);

        CREATE TABLE settings (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE error_log (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            source     TEXT NOT NULL,
            user_message TEXT NOT NULL,
            technical_details TEXT,
            content_id TEXT
        );
        """,
    ),
]
