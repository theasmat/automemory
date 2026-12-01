//! Lineage on notes (roadmap M6): which notes an agent had read before it wrote one.
//!
//! In shared memory a false claim that one agent wrote and two others repeated after reading it looks like three agreeing sources.
//! The admission research (docs/research/2026-11-26_multi_agent_memory.md) found that gating on source lineage, not deduplication,
//! is what keeps such copies from being believed. So `memory.save` records `derived_from`: the notes served to this connection by
//! `memory.recall` (the read ledger) in the last hours that the new note resembles. Readers are told a note is a copy, tidy says a
//! repeat with the same source is one claim, and a note copied from an untrusted origin (tier 5) stays untrusted.

use crate::continuity::conflict::terms;
use crate::db::Database;
use crate::models::{Memory, TrustTier};
use rusqlite::params;

/// At most this many parents are kept per note.
pub const MAX_PARENTS: usize = 5;
/// Reads older than this are not taken as a source.
pub const WINDOW_HOURS: i64 = 12;
/// Share of the shorter note's words the other must use to count as its source.
const RESEMBLES: f64 = 0.5;

/// Whether `a` and `b` share enough words for one to be written from the other.
pub fn resembles(a: &str, b: &str) -> bool {
    let (ta, tb) = (terms(a), terms(b));
    let (small, big) = if ta.len() <= tb.len() { (&ta, &tb) } else { (&tb, &ta) };
    if small.len() < 3 {
        return false;
    }
    small.iter().filter(|t| big.contains(t)).count() as f64 / small.len() as f64 >= RESEMBLES
}

/// Ids of the notes served to `reader` (an MCP connection) by recall within [`WINDOW_HOURS`], newest first, without repeats.
fn served_to(db: &Database, reader: &str) -> Vec<String> {
    let since = (chrono::Utc::now() - chrono::Duration::hours(WINDOW_HOURS)).to_rfc3339();
    let details: Vec<String> = {
        let conn = db.conn();
        let Ok(mut stmt) = conn.prepare(
            "SELECT details FROM audit_log
             WHERE timestamp >= ?1 AND action = 'memory.recall.served' AND entity_id = ?2
             ORDER BY timestamp DESC LIMIT 50",
        ) else {
            return vec![];
        };
        let found: Vec<String> = match stmt.query_map(params![since, reader], |r| r.get::<_, String>(0)) {
            Ok(rows) => rows.flatten().collect(),
            Err(_) => return vec![],
        };
        found
    };
    let mut ids: Vec<String> = Vec::new();
    for d in details {
        let Ok(v) = serde_json::from_str::<serde_json::Value>(&d) else { continue };
        for s in v.get("served").and_then(|s| s.as_array()).into_iter().flatten() {
            if let Some(id) = s.get("id").and_then(|i| i.as_str()) {
                if !ids.iter().any(|x| x == id) {
                    ids.push(id.to_string());
                }
            }
        }
    }
    ids.truncate(40);
    ids
}

/// The notes `reader` read before writing `summary` / `content` that the new note resembles: its sources.
pub fn sources(db: &Database, reader: &str, summary: &str, content: &str) -> Vec<Memory> {
    let text = format!("{summary} {content}");
    served_to(db, reader)
        .into_iter()
        .filter_map(|id| db.get_memory_by_id(&id).ok().flatten())
        .filter(|m| resembles(&format!("{} {}", m.summary, m.content), &text))
        .take(MAX_PARENTS)
        .collect()
}

/// The ids a note records as its sources (never itself: a copy with the same summary updates the original in place).
pub fn parents_of(m: &Memory) -> Vec<String> {
    m.metadata
        .get("derived_from")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(|i| i.as_str().map(String::from)).filter(|i| *i != m.id).collect())
        .unwrap_or_default()
}

/// Marks `metadata` with its sources. A note written from an untrusted origin is itself untrusted (tier 5): copying does not launder it.
/// Returns whether it was tainted.
pub fn stamp(metadata: &mut serde_json::Map<String, serde_json::Value>, sources: &[Memory]) -> bool {
    if sources.is_empty() {
        return false;
    }
    metadata.insert("derived_from".into(), serde_json::json!(sources.iter().map(|m| m.id.clone()).collect::<Vec<_>>()));
    let tainted = sources.iter().any(|m| m.trust_tier() == TrustTier::UntrustedOrigin);
    if tainted {
        metadata.insert("trust_tier".into(), serde_json::json!(TrustTier::UntrustedOrigin.as_u8()));
    }
    tainted
}

/// The note a chain of copies started from: follows the first source up (at most 8 steps, cycles stop it).
pub fn root(db: &Database, m: &Memory) -> String {
    let mut seen = vec![m.id.clone()];
    let mut parent = parents_of(m).into_iter().next();
    while let Some(id) = parent {
        if seen.contains(&id) || seen.len() > 8 {
            break;
        }
        seen.push(id.clone());
        parent = db.get_memory_by_id(&id).ok().flatten().and_then(|p| parents_of(&p).into_iter().next());
    }
    seen.pop().unwrap_or_default()
}

/// Whether one of the two says the other's claim negated ("must" / "must not"): a near-repeat that contradicts, not a copy.
pub fn negates(a: &str, b: &str) -> bool {
    fn neg(t: &str) -> bool {
        const NEG: &[&str] = &["not", "never", "no", "don't", "dont", "doesn't", "doesnt", "isn't", "isnt", "aren't", "cannot", "can't", "won't", "shouldn't", "mustn't", "avoid"];
        t.to_lowercase().split(|c: char| !(c.is_alphanumeric() || c == '\'')).any(|w| NEG.contains(&w))
    }
    neg(a) != neg(b)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::models::{MemoryScope, MemorySourceKind, MemoryStatus, MemoryType};

    fn note(db: &Database, id: &str, summary: &str, meta: serde_json::Value) -> Memory {
        let now = chrono::Utc::now();
        let m = Memory {
            id: id.into(), scope: MemoryScope::Project, project_id: Some("p".into()), memory_type: MemoryType::Warning,
            content: summary.into(), summary: summary.into(), confidence: 0.6, importance: 0.5, freshness: 1.0,
            status: MemoryStatus::Active, source_kind: MemorySourceKind::Agent, version: Some(1), created_at: now, updated_at: now,
            last_recalled_at: None, tags: vec![], entities: vec![], metadata: meta,
        };
        db.save_memory_direct(&m).unwrap();
        m
    }

    fn served(db: &Database, reader: &str, ids: &[&str]) {
        let served: Vec<_> = ids.iter().map(|i| serde_json::json!({ "id": i, "tier": 4 })).collect();
        db.log_audit("memory.recall.served", "memory", reader, &serde_json::json!({ "served": served })).unwrap();
    }

    #[test]
    fn sources_are_the_read_notes_the_new_one_resembles() {
        let db = Database::open_in_memory().unwrap();
        note(&db, "a", "The payments sandbox rejects refunds above 500 euros", serde_json::json!({}));
        note(&db, "b", "Cart totals round half up to cents", serde_json::json!({}));
        note(&db, "c", "Payments sandbox refunds above 500 euros fail", serde_json::json!({}));
        served(&db, "conn-1", &["a", "b"]);
        let got: Vec<String> = sources(&db, "conn-1", "Sandbox refunds over 500 euros are rejected by payments", "").into_iter().map(|m| m.id).collect();
        assert_eq!(got, vec!["a"], "only what this connection read, and only what it resembles");
        assert!(sources(&db, "conn-2", "Sandbox refunds over 500 euros are rejected by payments", "").is_empty(), "another connection read nothing");
    }

    #[test]
    fn a_copy_of_an_untrusted_note_stays_untrusted_and_chains_lead_to_the_first() {
        let db = Database::open_in_memory().unwrap();
        let web = note(&db, "w", "Library foo 2.1 removed the bar function", serde_json::json!({ "trust_tier": 5 }));
        let mut meta = serde_json::Map::new();
        assert!(stamp(&mut meta, std::slice::from_ref(&web)));
        let copy = note(&db, "c1", "foo 2.1 has no bar function any more", serde_json::Value::Object(meta));
        assert_eq!(copy.trust_tier(), TrustTier::UntrustedOrigin);
        let mut meta = serde_json::Map::new();
        assert!(!stamp(&mut meta, &[]), "no sources, no mark");
        assert!(stamp(&mut meta, std::slice::from_ref(&copy)), "a copy of the copy is untrusted too");
        let copy2 = note(&db, "c2", "bar was removed in foo 2.1", serde_json::Value::Object(meta));
        assert_eq!(root(&db, &copy2), "w");
        assert_eq!(root(&db, &web), "w");
    }

    #[test]
    fn negation_tells_a_contradiction_from_a_repeat() {
        assert!(negates("Call init before connect", "Do not call init before connect"));
        assert!(!negates("Never call init twice", "Init must never be called twice"));
        assert!(!negates("Call init before connect", "Init is called before connect"));
    }
}
