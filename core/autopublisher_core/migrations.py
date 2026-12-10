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

MIGRATIONS.append((
    2,
    "ai engine: caption profiles, captions, provider state",
    """
    CREATE TABLE caption_profiles (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL UNIQUE,
        config      TEXT NOT NULL,
        is_default  INTEGER NOT NULL DEFAULT 0,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    );

    ALTER TABLE folders ADD COLUMN profile_id INTEGER REFERENCES caption_profiles(id) ON DELETE SET NULL;
    ALTER TABLE contents ADD COLUMN caption_review TEXT NOT NULL DEFAULT 'none';

    CREATE TABLE captions (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        content_id  TEXT REFERENCES contents(id) ON DELETE SET NULL,  -- history survives content removal
        profile_id  INTEGER,
        text        TEXT NOT NULL,        -- final text (body + contact + hashtags)
        body_text   TEXT NOT NULL,        -- AI-written body only (used for repetition checks)
        provider    TEXT NOT NULL,
        model       TEXT,
        similarity  REAL,
        review_status TEXT NOT NULL DEFAULT 'suggested',
        is_selected INTEGER NOT NULL DEFAULT 0,
        note        TEXT,
        created_at  TEXT NOT NULL
    );
    CREATE INDEX idx_captions_content ON captions(content_id);

    CREATE TABLE ai_providers (
        name          TEXT PRIMARY KEY,
        blocked_until REAL,
        block_reason  TEXT,
        permanent     INTEGER NOT NULL DEFAULT 0,
        updated_at    REAL
    );

    CREATE TABLE ai_usage (
        id       INTEGER PRIMARY KEY AUTOINCREMENT,
        provider TEXT NOT NULL,
        ts       REAL NOT NULL
    );
    CREATE INDEX idx_ai_usage ON ai_usage(provider, ts);

    CREATE TABLE generation_log (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        content_id TEXT,
        provider   TEXT,
        success    INTEGER NOT NULL,
        message    TEXT
    );
    """,
))
