use anyhow::{Context, Result};
use rusqlite::Connection;
use std::path::Path;
use std::sync::{Arc, Mutex};

const SCHEMA_SQL: &str = include_str!("schema.sql");

#[derive(Clone)]
pub struct Database {
    conn: Arc<Mutex<Connection>>,
}

impl Database {
    pub fn open<P: AsRef<Path>>(path: P) -> Result<Self> {
        let path_ref = path.as_ref();
        if let Some(parent) = path_ref.parent() {
            std::fs::create_dir_all(parent)
                .with_context(|| format!("Failed to create parent directory {:?}", parent))?;
        }

        let conn = Connection::open(path_ref)
            .with_context(|| format!("Failed to open SQLite database at {:?}", path_ref))?;

        // Configure WAL mode and robust pragmas
        conn.busy_timeout(std::time::Duration::from_millis(5000))
            .context("Failed to set busy timeout")?;
        conn.pragma_update(None, "foreign_keys", "ON")
            .context("Failed to enable foreign keys")?;
        let _: String = conn
            .query_row("PRAGMA journal_mode = WAL", [], |r| r.get(0))
            .context("Failed to set WAL mode")?;
        conn.pragma_update(None, "synchronous", "NORMAL")
            .context("Failed to set synchronous mode")?;

        // Hooks open the database on every tool call, so the ~50 CREATE IF NOT EXISTS
        // statements only run while the schema is behind (new or upgraded databases).
        // A schema.sql change therefore must bump LATEST_SCHEMA_VERSION with a migration.
        if schema_version(&conn) < LATEST_SCHEMA_VERSION {
            conn.execute_batch(SCHEMA_SQL)
                .context("Failed to execute database schema")?;
            run_migrations(&conn).context("Failed to migrate database schema")?;
        }

        Ok(Self {
            conn: Arc::new(Mutex::new(conn)),
        })
    }

    pub fn open_in_memory() -> Result<Self> {
        let conn = Connection::open_in_memory().context("Failed to open in-memory SQLite")?;
        conn.busy_timeout(std::time::Duration::from_millis(5000))?;
        conn.pragma_update(None, "foreign_keys", "ON")?;
        conn.execute_batch(SCHEMA_SQL)
            .context("Failed to execute schema in memory")?;
        run_migrations(&conn).context("Failed to migrate database schema")?;

        Ok(Self {
            conn: Arc::new(Mutex::new(conn)),
        })
    }

    pub fn conn(&self) -> std::sync::MutexGuard<'_, Connection> {
        // A panic in another thread poisons the mutex but leaves the SQLite handle
        // intact; keep serving instead of cascading the panic through the daemon.
        self.conn
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// Snapshot the live database to `dest` with `VACUUM INTO` (compact + defragmented copy).
    pub fn backup_to<P: AsRef<Path>>(&self, dest: P) -> Result<()> {
        let dest_ref = dest.as_ref();
        if let Some(parent) = dest_ref.parent() {
            std::fs::create_dir_all(parent)
                .with_context(|| format!("Failed to create backup directory {:?}", parent))?;
        }
        // VACUUM INTO requires a fresh target file.
        let _ = std::fs::remove_file(dest_ref);
        let dest_str = dest_ref.to_string_lossy().to_string();
        self.conn()
            .execute("VACUUM INTO ?1", [dest_str])
            .with_context(|| format!("Failed to back up database to {:?}", dest_ref))?;
        Ok(())
    }
}

fn schema_version(conn: &Connection) -> i32 {
    conn.query_row("PRAGMA user_version", [], |r| r.get(0)).unwrap_or(0)
}

/// Newest schema version; bump with each new `if version < N` step below.
const LATEST_SCHEMA_VERSION: i32 = 24;

/// Runs pending migrations atomically. Hooks are separate processes that may all
/// open the database on first use after an upgrade, so the work happens under
/// `BEGIN IMMEDIATE` and the version is bumped only if every step succeeded.
fn run_migrations(conn: &Connection) -> rusqlite::Result<()> {
    let version: i32 = conn.query_row("PRAGMA user_version", [], |r| r.get(0))?;
    if version >= LATEST_SCHEMA_VERSION {
        return Ok(());
    }
    conn.execute_batch("BEGIN IMMEDIATE")?;
    let result = apply_migrations(conn);
    conn.execute_batch(if result.is_ok() { "COMMIT" } else { "ROLLBACK" })?;
    result
}

/// One migration statement. A repeated `ADD COLUMN` is fine (the step already ran);
/// any other failure aborts the whole migration instead of being swallowed.
fn step(conn: &Connection, sql: &str, _no_params: [i32; 0]) -> rusqlite::Result<()> {
    match conn.execute_batch(sql) {
        Ok(()) => Ok(()),
        Err(e) if e.to_string().contains("duplicate column name") => Ok(()),
        Err(e) => Err(e),
    }
}

fn apply_migrations(conn: &Connection) -> rusqlite::Result<()> {
    let version: i32 = conn
        .query_row("PRAGMA user_version", [], |r| r.get(0))
        .unwrap_or(0);

    if version < 2 {
        step(
            conn,
            "ALTER TABLE tracked_documents ADD COLUMN category TEXT DEFAULT 'general'",
            [],
        )?;
        step(
            conn,
            "ALTER TABLE tracked_documents ADD COLUMN title TEXT DEFAULT ''",
            [],
        )?;
        step(
            conn,
            "ALTER TABLE tracked_documents ADD COLUMN remote_synced_hash TEXT",
            [],
        )?;
        step(
            conn,
            "ALTER TABLE tracked_documents ADD COLUMN l0_abstract TEXT",
            [],
        )?;
        step(
            conn,
            "ALTER TABLE tracked_documents ADD COLUMN l1_overview TEXT",
            [],
        )?;
        step(
            conn,
            "CREATE INDEX IF NOT EXISTS idx_tool_events_timestamp ON tool_events(timestamp)",
            [],
        )?;
        step(conn, 
            "CREATE INDEX IF NOT EXISTS idx_tool_events_proj_time ON tool_events(project_id, timestamp)",
            [],
        )?;
        step(conn, 
            "CREATE INDEX IF NOT EXISTS idx_memories_scope_summary ON memories(scope, summary, project_id)",
            [],
        )?;
        // Deduplicate existing redundant active memories in the same scope
        step(
            conn,
            r#"
            DELETE FROM memories WHERE id NOT IN (
                SELECT id FROM (
                    SELECT id, ROW_NUMBER() OVER (
                        PARTITION BY COALESCE(project_id, ''), scope, summary
                        ORDER BY updated_at DESC, created_at DESC
                    ) as rn
                    FROM memories
                    WHERE status = 'active'
                ) WHERE rn = 1
            ) AND status = 'active'
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 2", [])?;
    }

    if version < 3 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS leases (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                agent TEXT NOT NULL,
                session_id TEXT NOT NULL,
                scope TEXT NOT NULL,
                scope_type TEXT NOT NULL DEFAULT 'file',
                goal TEXT NOT NULL,
                ttl_seconds INTEGER NOT NULL DEFAULT 300,
                acquired_at TEXT NOT NULL,
                heartbeat_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_leases_scope ON leases(project_id, scope);
            CREATE INDEX IF NOT EXISTS idx_leases_expires ON leases(expires_at);
            CREATE INDEX IF NOT EXISTS idx_leases_session ON leases(session_id);
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 3", [])?;
    }

    if version < 4 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS decisions (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                topic TEXT NOT NULL,
                decision TEXT NOT NULL,
                reason TEXT NOT NULL,
                alternatives TEXT NOT NULL DEFAULT '[]',
                dissent TEXT,
                agent TEXT NOT NULL,
                symbols TEXT NOT NULL DEFAULT '[]',
                evidence TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'active',
                superseded_by TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_decisions_topic ON decisions(project_id, topic);
            CREATE INDEX IF NOT EXISTS idx_decisions_status ON decisions(status);
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 4", [])?;
    }

    if version < 5 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS batons (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                from_session TEXT NOT NULL,
                to_session TEXT,
                agent TEXT NOT NULL,
                packet TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_batons_pickup ON batons(project_id, to_session, created_at);
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 5", [])?;
    }

    if version < 6 {
        for ddl in [
            "ALTER TABLE tasks ADD COLUMN spec TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE tasks ADD COLUMN symbols TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE tasks ADD COLUMN owner_session TEXT",
            "ALTER TABLE tasks ADD COLUMN result TEXT",
            "CREATE INDEX IF NOT EXISTS idx_tasks_status_created ON tasks(status, created_at)",
            "CREATE INDEX IF NOT EXISTS idx_tasks_owner ON tasks(owner_session)",
        ] {
            step(conn, ddl, [])?;
        }
        step(conn, "PRAGMA user_version = 6", [])?;
    }

    if version < 7 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS reviews (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                task_id TEXT,
                author_session TEXT NOT NULL,
                title TEXT NOT NULL,
                diff TEXT NOT NULL,
                test_command TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                reviewer_session TEXT,
                tests_passed INTEGER,
                verdict TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reviews_queue ON reviews(project_id, status, created_at);
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 7", [])?;
    }

    if version < 8 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS rooms (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                topic TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'open',
                members TEXT NOT NULL DEFAULT '[]',
                turn_holder TEXT,
                round INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS room_posts (
                id TEXT PRIMARY KEY,
                room_id TEXT NOT NULL,
                author_session TEXT NOT NULL,
                kind TEXT NOT NULL,
                body TEXT NOT NULL,
                evidence TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY(room_id) REFERENCES rooms(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_rooms_turn ON rooms(project_id, state, turn_holder);
            CREATE INDEX IF NOT EXISTS idx_room_posts_room ON room_posts(room_id, created_at);
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 8", [])?;
    }

    if version < 9 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS sync_kv (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 9", [])?;
    }

    if version < 10 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS workspace_snapshots (
                session_id TEXT PRIMARY KEY,
                project_id TEXT,
                taken_at TEXT NOT NULL,
                in_flight INTEGER NOT NULL DEFAULT 1,
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS lock_coverage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                project_id TEXT,
                session_id TEXT NOT NULL,
                path TEXT NOT NULL,
                source TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_lock_coverage_ts ON lock_coverage(ts);
            CREATE TABLE IF NOT EXISTS lock_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                project_id TEXT,
                path TEXT NOT NULL,
                holder_agent TEXT NOT NULL,
                holder_session TEXT NOT NULL,
                message TEXT NOT NULL
            );
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 10", [])?;
    }

    if version < 11 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS session_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                ts TEXT NOT NULL,
                text TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_session_notes_session ON session_notes(session_id);
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 11", [])?;
    }

    if version < 12 {
        step(
            conn,
            "CREATE TABLE IF NOT EXISTS hook_claims (key TEXT PRIMARY KEY, ts INTEGER NOT NULL, output TEXT);",
            [],
        )?;
        step(conn, "PRAGMA user_version = 12", [])?;
    }

    if version < 13 {
        step(
            conn,
            "CREATE TABLE IF NOT EXISTS project_keys (project_id TEXT PRIMARY KEY, project_key TEXT NOT NULL UNIQUE);",
            [],
        )?;
        step(conn, "PRAGMA user_version = 13", [])?;
    }

    if version < 14 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS memory_vectors (
                memory_id TEXT NOT NULL,
                model TEXT NOT NULL,
                dimensions INTEGER NOT NULL,
                embedding BLOB NOT NULL,
                content_hash TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (memory_id, model),
                FOREIGN KEY(memory_id) REFERENCES memories(id) ON DELETE CASCADE
            );
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 14", [])?;
    }

    if version < 15 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS brief_items (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                kind TEXT NOT NULL,
                text TEXT NOT NULL,
                reason TEXT,
                ref_id TEXT,
                origin TEXT NOT NULL,
                author TEXT NOT NULL,
                session TEXT,
                state TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_brief_project ON brief_items(project_id, status, updated_at DESC);
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 15", [])?;
    }

    if version < 16 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS chat_sessions (
                id TEXT PRIMARY KEY,
                agent TEXT NOT NULL,
                native_id TEXT NOT NULL,
                project_id TEXT,
                title TEXT,
                messages INTEGER NOT NULL DEFAULT 0,
                started_at TEXT,
                last_at TEXT,
                cursor TEXT,
                imported_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                role TEXT NOT NULL,
                ts TEXT,
                text TEXT NOT NULL,
                UNIQUE(session_id, seq)
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS chat_fts USING fts5(text, tokenize='unicode61');
            CREATE INDEX IF NOT EXISTS idx_chat_sessions_project ON chat_sessions(project_id, last_at DESC);
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 16", [])?;
    }

    if version < 17 {
        step(
            conn,
            r#"
            CREATE TABLE IF NOT EXISTS library_files (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                path TEXT NOT NULL,
                origin TEXT NOT NULL,
                author TEXT NOT NULL,
                scope TEXT NOT NULL DEFAULT 'project',
                size INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                content TEXT NOT NULL,
                l0 TEXT NOT NULL,
                l1 TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(project_id, path)
            );
            CREATE TABLE IF NOT EXISTS library_revisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id TEXT NOT NULL,
                rev INTEGER NOT NULL,
                sha256 TEXT NOT NULL,
                content TEXT NOT NULL,
                author TEXT NOT NULL,
                origin TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(file_id, rev)
            );
            CREATE TABLE IF NOT EXISTS library_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                heading TEXT NOT NULL,
                text TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS library_fts USING fts5(text, tokenize='unicode61');
            CREATE INDEX IF NOT EXISTS idx_library_chunks_file ON library_chunks(file_id);
            "#,
            [],
        )?;
        step(conn, "PRAGMA user_version = 17", [])?;
    }

    if version < 18 {
        // A file kept in sync where it is (global config `[library] files`), as opposed to one copied into the library.
        step(conn, "ALTER TABLE library_files ADD COLUMN link INTEGER NOT NULL DEFAULT 0", [])?;
        step(conn, "PRAGMA user_version = 18", [])?;
    }

    if version < 19 {
        for ddl in [
            "ALTER TABLE rooms ADD COLUMN rounds INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE rooms ADD COLUMN parent_room TEXT",
            "ALTER TABLE rooms ADD COLUMN turn_started_at TEXT",
            "ALTER TABLE tasks ADD COLUMN room_id TEXT",
            "ALTER TABLE tasks ADD COLUMN position INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE tasks ADD COLUMN assigned_agent TEXT",
            "ALTER TABLE tasks ADD COLUMN files TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE tasks ADD COLUMN check_cmd TEXT",
            "ALTER TABLE tasks ADD COLUMN check_status TEXT",
            "ALTER TABLE tasks ADD COLUMN cancelled INTEGER NOT NULL DEFAULT 0",
            "CREATE INDEX IF NOT EXISTS idx_tasks_room ON tasks(room_id, position)",
        ] {
            step(conn, ddl, [])?;
        }
        step(conn, "PRAGMA user_version = 19", [])?;
    }

    if version < 20 {
        // AutoMemory no longer builds its own code index (the codebase-memory server answers symbol questions); the tables were derived data.
        step(conn, "DROP TABLE IF EXISTS graph_edges", [])?;
        step(conn, "DROP TABLE IF EXISTS graph_entities", [])?;
        step(conn, "PRAGMA user_version = 20", [])?;
    }
    if version < 21 {
        // Sync v2: the devices that may write to the vault, each with its signing key (new table only).
        step(
            conn,
            "CREATE TABLE IF NOT EXISTS sync_devices (
                device_id TEXT PRIMARY KEY, pubkey TEXT NOT NULL, enc_pubkey TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active', epoch INTEGER NOT NULL DEFAULT 0,
                added_at TEXT NOT NULL, revoked_at TEXT)",
            [],
        )?;
        step(conn, "PRAGMA user_version = 21", [])?;
    }
    if version < 22 {
        // `memory_links` was created but nothing ever read or wrote it.
        step(conn, "DROP TABLE IF EXISTS memory_links", [])?;
        step(conn, "PRAGMA user_version = 22", [])?;
    }
    if version < 23 {
        // File locks and write tracking moved to Tracewise (docs/specs/tracewise-companion.md). Leases were short-lived; the other three were derived data.
        for t in ["leases", "workspace_snapshots", "lock_coverage", "lock_alerts"] {
            step(conn, &format!("DROP TABLE IF EXISTS {t}"), [])?;
        }
        step(conn, "PRAGMA user_version = 23", [])?;
    }
    if version < 24 {
        // A decision an agent recorded was saved as a verified fact (tier 2). Nothing had checked it: it is the agent's claim (tier 4).
        // Only rows that name their agent and are not a person's; a person's decision keeps its tier.
        step(
            conn,
            "UPDATE memories SET confidence = MIN(confidence, 0.7),
                    metadata = json_set(metadata, '$.trust_tier', 4, '$.saved_by', json_extract(metadata, '$.agent'))
             WHERE memory_type = 'decision' AND json_extract(metadata, '$.decision_id') IS NOT NULL
               AND json_extract(metadata, '$.trust_tier') = 2
               AND json_extract(metadata, '$.agent') IS NOT NULL AND json_extract(metadata, '$.agent') NOT IN ('human', 'room')",
            [],
        )?;
        step(conn, "PRAGMA user_version = 24", [])?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_backup_to_creates_snapshot() {
        let db = Database::open_in_memory().expect("in-memory db open failed");
        let dest =
            std::env::temp_dir().join(format!("automemory-test-backup-{}.db", std::process::id()));
        let _ = std::fs::remove_file(&dest);
        db.backup_to(&dest).expect("backup_to failed");
        assert!(dest.exists(), "backup file must exist");
        let size = dest.metadata().expect("backup metadata").len();
        assert!(size > 0, "backup must be non-empty");
        let _ = std::fs::remove_file(&dest);
    }

    #[test]
    fn migration_step_tolerates_repeat_add_column_but_not_other_errors() {
        let conn = Connection::open_in_memory().unwrap();
        conn.execute_batch("CREATE TABLE t (a INTEGER)").unwrap();
        step(&conn, "ALTER TABLE t ADD COLUMN b TEXT", []).unwrap();
        step(&conn, "ALTER TABLE t ADD COLUMN b TEXT", []).unwrap(); // already applied
        assert!(step(&conn, "ALTER TABLE missing ADD COLUMN c TEXT", []).is_err());
    }

    #[test]
    fn upgrading_a_database_with_leases_drops_the_lock_tables_and_keeps_the_rest() {
        let db = Database::open_in_memory().unwrap();
        {
            let c = db.conn();
            c.execute_batch(
                "CREATE TABLE leases (id TEXT PRIMARY KEY, scope TEXT); INSERT INTO leases VALUES ('l1', 'src/a.rs');
                 CREATE TABLE lock_alerts (id INTEGER PRIMARY KEY); CREATE TABLE lock_coverage (id INTEGER PRIMARY KEY);
                 CREATE TABLE workspace_snapshots (session_id TEXT PRIMARY KEY);
                 PRAGMA user_version = 22;",
            )
            .unwrap();
            run_migrations(&c).unwrap();
            for t in ["leases", "lock_alerts", "lock_coverage", "workspace_snapshots"] {
                let n: i64 = c.query_row("SELECT COUNT(*) FROM sqlite_master WHERE name = ?1", [t], |r| r.get(0)).unwrap();
                assert_eq!(n, 0, "{t} should be gone");
            }
            assert_eq!(schema_version(&c), LATEST_SCHEMA_VERSION);
        }
        // what stays: the hook replay guard and session notes
        db.push_note("s1", "hello");
        assert_eq!(db.drain_notes("s1"), vec!["hello".to_string()]);
    }

    #[test]
    fn upgrading_turns_an_agents_old_verified_decision_into_a_claim_and_leaves_a_persons() {
        let db = Database::open_in_memory().unwrap();
        let c = db.conn();
        let row = |id: &str, agent: &str| {
            c.execute(
                "INSERT INTO memories (id, scope, memory_type, content, summary, confidence, importance, freshness, status, source_kind, created_at, updated_at, tags, entities, metadata)
                 VALUES (?1, 'global', 'decision', 'c', 's', 0.98, 0.9, 1.0, 'active', 'agent', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', '[]', '[]', ?2)",
                rusqlite::params![id, format!(r#"{{"decision_id":"d-{id}","trust_tier":2,"agent":"{agent}"}}"#)],
            )
            .unwrap();
        };
        row("by-agent", "codex");
        row("by-person", "human");
        c.execute_batch("PRAGMA user_version = 23").unwrap();
        run_migrations(&c).unwrap();
        let get = |id: &str| -> (String, f64) {
            c.query_row("SELECT metadata, confidence FROM memories WHERE id = ?1", [id], |r| Ok((r.get(0)?, r.get(1)?))).unwrap()
        };
        let (m, conf) = get("by-agent");
        assert!(m.contains(r#""trust_tier":4"#) && m.contains(r#""saved_by":"codex""#) && conf <= 0.7, "{m} {conf}");
        let (m, conf) = get("by-person");
        assert!(m.contains(r#""trust_tier":2"#) && conf > 0.9, "{m} {conf}");
    }

    #[test]
    fn a_fresh_database_reports_the_latest_schema_version() {
        // If this fails, schema.sql or a migration changed without bumping LATEST_SCHEMA_VERSION:
        // existing databases would then skip the new schema.
        let db = Database::open_in_memory().unwrap();
        assert_eq!(schema_version(&db.conn()), LATEST_SCHEMA_VERSION);
    }
}
