//! What other sessions changed since this session's last prompt, told at prompt time (roadmap M3).
//!
//! A running agent is shown the resume pack once; a decision another agent records five minutes later reaches it only if it happens
//! to ask. Research on agents sharing a codebase found that what one agent did must reach the other before its next edit, and that
//! a third of sent messages are never read (docs/research/2026-11-26_multi_agent_memory.md). So the prompt hook hands over a short
//! digest: decisions recorded on this project since the last prompt, and new notes about files this session touched, from anyone but
//! this session. Nothing is said when nothing changed. No model is called.
//!
//! Agents that never call the MCP tools leave no decision or note to tell, yet their edits are recorded by the hooks. So the digest
//! also says when another session edited a file this session read or edited (the first eval run: B kept calling a function A had
//! renamed in a file B had read). Paths are compared from the root of each file's checkout, so two worktrees of one repository match.

use crate::actor::canonical_agent;
use crate::db::queries::decisions::is_person_author;
use crate::db::Database;
use crate::models::{Decision, Memory, MemoryStatus, TrustTier};
use rusqlite::params;
use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};

/// At most this many lines per prompt; the rest is counted, not shown.
pub const MAX_LINES: usize = 5;

fn watermark_key(session_id: &str) -> String {
    format!("since_at:{session_id}")
}

/// The digest for this prompt, or `None` when nothing changed. The first call of a session only sets the mark: the resume pack
/// shown at that prompt already carries the project's decisions.
pub fn since_last_prompt(db: &Database, project_id: Option<&str>, session_id: &str, agent: &str) -> Option<String> {
    since_last_prompt_besides(db, project_id, session_id, agent, "")
}

/// The same, leaving out edits to files that `told` (what Tracewise already says at this prompt) names.
pub fn since_last_prompt_besides(db: &Database, project_id: Option<&str>, session_id: &str, agent: &str, told: &str) -> Option<String> {
    let project_id = project_id?;
    if session_id.is_empty() || session_id == "unknown-session" {
        return None;
    }
    let now = chrono::Utc::now().to_rfc3339();
    let prev = db.sync_kv_get(&watermark_key(session_id));
    db.sync_kv_set(&watermark_key(session_id), &now);
    let since = prev?;
    let lines = changes_between(db, project_id, session_id, agent, &since, &now, told);
    if lines.is_empty() {
        return None;
    }
    let more = lines.len().saturating_sub(MAX_LINES);
    let shown: Vec<String> = lines.into_iter().take(MAX_LINES).collect();
    let tail = if more > 0 { format!(" (+{more} more: decision.get or memory.list)") } else { String::new() };
    Some(format!("[AutoMemory] Since your last prompt, other sessions changed: {}.{tail}", shown.join("; ")))
}

/// Every line for changes in `(since, until]`, decisions first.
fn changes_between(db: &Database, project_id: &str, session_id: &str, agent: &str, since: &str, until: &str, told: &str) -> Vec<String> {
    let me = canonical_agent(agent);
    let mut lines = decision_lines(db, project_id, session_id, &me, since, until);
    lines.extend(file_lines(db, project_id, session_id, since, until, told));
    lines.extend(note_lines(db, project_id, session_id, &me, since, until));
    lines
}

fn who(agent: &str) -> String {
    if is_person_author(agent) {
        "a person".to_string()
    } else {
        format!("{agent} (agent)")
    }
}

fn clip(s: &str, n: usize) -> String {
    let one_line = s.split_whitespace().collect::<Vec<_>>().join(" ");
    if one_line.chars().count() <= n {
        one_line
    } else {
        format!("{}…", one_line.chars().take(n).collect::<String>())
    }
}

/// Whether one of this session's recorded tool calls mentions `needle` in its input and, in its name or input, every word of
/// `all` and at least one of `any` (empty: no condition). Decisions and notes do not store the hook's session id, so this is how a
/// change this session made, or a decision it read, is told apart from the work of another session of the same agent.
fn session_mentions(db: &Database, session_id: &str, all: &[&str], any: &[&str], needle: &str) -> bool {
    let needle = needle.trim().to_lowercase();
    if needle.is_empty() {
        return false;
    }
    let texts: Vec<String> = {
        let conn = db.conn();
        let Ok(mut stmt) = conn.prepare(
            "SELECT lower(coalesce(tool_name, '') || ' ' || coalesce(tool_input, '')) FROM tool_events
             WHERE session_id = ?1 AND instr(lower(coalesce(tool_input, '')), ?2) > 0
             ORDER BY timestamp DESC LIMIT 50",
        ) else {
            return false;
        };
        let found: Vec<String> = match stmt.query_map(params![session_id, needle], |r| r.get::<_, String>(0)) {
            Ok(r) => r.flatten().collect(),
            Err(_) => return false,
        };
        found
    };
    texts.iter().any(|t| all.iter().all(|w| t.contains(w)) && (any.is_empty() || any.iter().any(|w| t.contains(w))))
}

/// This session recorded a decision on `topic` (MCP `decision.record`, or `automemory decision record` from its shell).
fn recorded_topic(db: &Database, session_id: &str, topic: &str) -> bool {
    session_mentions(db, session_id, &["decision"], &["record"], topic)
}

/// This session fetched the decision on `topic` (MCP `decision.get`, or `automemory decision get` from its shell).
fn read_topic(db: &Database, session_id: &str, topic: &str) -> bool {
    session_mentions(db, session_id, &["decision"], &["decision_get", "decision.get", "decision get"], topic)
}

fn decision_lines(db: &Database, project_id: &str, session_id: &str, me: &str, since: &str, until: &str) -> Vec<String> {
    let fresh: Vec<Decision> = {
        let conn = db.conn();
        let Ok(mut stmt) = conn.prepare(
            "SELECT id, project_id, topic, decision, reason, alternatives, dissent, agent,
                    symbols, evidence, status, superseded_by, created_at, updated_at
             FROM decisions
             WHERE (project_id = ?1 OR project_id IS NULL) AND created_at > ?2 AND created_at <= ?3
             ORDER BY created_at ASC LIMIT 30",
        ) else {
            return vec![];
        };
        let rows = stmt.query_map(params![project_id, since, until], Database::row_to_decision);
        match rows {
            Ok(r) => r.flatten().collect(),
            Err(_) => return vec![],
        }
    };
    // A decision this session read and someone else changed comes first: the session may be acting on the old one.
    let (mut changed_under_you, mut lines) = (Vec::new(), Vec::new());
    for d in &fresh {
        if canonical_agent(&d.agent) == me && recorded_topic(db, session_id, &d.topic) {
            continue;
        }
        let you_read = read_topic(db, session_id, &d.topic);
        let standing = d.superseded_by.as_deref().and_then(|id| db.get_decision_by_id(id).ok().flatten());
        match (d.status.to_string().as_str(), standing) {
            ("active", _) => {
                let old = replaced_by(db, &d.id);
                let replaced = old.as_deref().map(|o| format!(", replacing \"{}\"", clip(o, 60))).unwrap_or_default();
                let line = format!("decision \"{}\" by {}: {}{replaced} [{}]", d.topic, who(&d.agent), clip(&d.decision, 100), d.id);
                if you_read && old.is_some() {
                    changed_under_you.push(format!("a decision you read changed: {line}; check work that relied on the old one"));
                } else {
                    lines.push(line);
                }
            }
            // Born overruled: an agent's decision on a topic a person decided waits in the Inbox.
            (_, Some(s)) if s.created_at <= d.created_at && is_person_author(&s.agent) => {
                lines.push(format!(
                    "{} proposed on \"{}\": {} [{}]; a person's decision stays in force until approved in the Inbox",
                    who(&d.agent),
                    d.topic,
                    clip(&d.decision, 80),
                    d.id
                ));
            }
            // Born overruled by a live session's hold on the topic (M5): the holder is asked; everyone else learns who holds it.
            (_, Some(s)) if s.created_at <= d.created_at => {
                let hold = db.topic_hold(d.project_id.as_deref(), &d.topic);
                let holder_is_me = hold.as_ref().and_then(|h| h.session.as_deref()) == Some(session_id)
                    || (canonical_agent(&s.agent) == me && recorded_topic(db, session_id, &d.topic));
                let line = if holder_is_me {
                    format!(
                        "{} proposes on \"{}\" (you hold this topic, your \"{}\" stays in force): {} [{}]; if you agree, record it with decision.record, otherwise a person decides in the Inbox",
                        who(&d.agent),
                        d.topic,
                        clip(&s.decision, 50),
                        clip(&d.decision, 80),
                        d.id
                    )
                } else {
                    format!("{} proposed on \"{}\": {} [{}]; {}'s live session holds the topic", who(&d.agent), d.topic, clip(&d.decision, 80), d.id, s.agent)
                };
                if holder_is_me {
                    changed_under_you.push(line);
                } else {
                    lines.push(line);
                }
            }
            // Recorded and replaced again since the last prompt: the replacement's line says what holds.
            _ => {}
        }
    }
    changed_under_you.extend(lines);
    changed_under_you
}

fn replaced_by(db: &Database, id: &str) -> Option<String> {
    let conn = db.conn();
    conn.query_row(
        "SELECT decision FROM decisions WHERE superseded_by = ?1 ORDER BY updated_at DESC LIMIT 1",
        params![id],
        |r| r.get::<_, String>(0),
    )
    .ok()
}

fn memory_files(m: &Memory) -> Vec<String> {
    m.metadata
        .get("files_modified")
        .or_else(|| m.metadata.get("files"))
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(|v| v.as_str().map(str::to_string)).collect())
        .unwrap_or_default()
}

/// One path names the other: equal, or one is the other's tail at a `/` (notes keep repository paths, hooks see absolute ones).
fn same_file(a: &str, b: &str) -> bool {
    let (a, b) = (a.trim_start_matches("./"), b.trim_start_matches("./"));
    let tail = |long: &str, short: &str| long.len() > short.len() && long.ends_with(short) && long[..long.len() - short.len()].ends_with('/');
    a == b || tail(a, b) || tail(b, a)
}

/// The file a tool call names and whether it changed it, by the rules the session digest uses (each agent names the argument
/// differently). `None` for calls that name no file.
fn touched_file(tool: &str, category: &str, input: &str) -> Option<(String, bool)> {
    let tool = tool.to_lowercase();
    let input: serde_json::Value = serde_json::from_str(input).ok()?;
    let is_edit = category == "file_write" || category == "edit" || ["write", "replace", "edit"].iter().any(|w| tool.contains(w));
    let is_read = category == "file_read" || ["view", "read", "grep", "list", "search"].iter().any(|w| tool.contains(w));
    if tool.contains("automemory") || !(is_edit || is_read) {
        return None;
    }
    let keys: &[&str] = if is_edit {
        &["TargetFile", "AbsolutePath", "Path", "file_path", "path", "target_file", "notebook_path", "file"]
    } else {
        &["AbsolutePath", "Path", "file_path", "path", "file"]
    };
    let f = keys.iter().find_map(|k| input.get(*k).and_then(|v| v.as_str()))?;
    Some((f.to_string(), is_edit))
}

/// `path` from the root of the checkout it is in (the nearest directory holding `.git`, a worktree's `.git` file included), so
/// `/w/a/shop/users.py` and `/w/b/shop/users.py` in two worktrees are both `shop/users.py`, and that root (`None` for a relative
/// path, kept as it is, or one outside any checkout).
fn repo_split(path: &str, roots: &mut HashMap<PathBuf, Option<PathBuf>>) -> (String, Option<PathBuf>) {
    let p = Path::new(path);
    if !p.is_absolute() {
        return (path.trim_start_matches("./").to_string(), None);
    }
    let Some(dir) = p.parent() else { return (path.to_string(), None) };
    let root = roots
        .entry(dir.to_path_buf())
        .or_insert_with(|| dir.ancestors().find(|a| a.join(".git").exists()).map(Path::to_path_buf))
        .clone();
    match root.as_ref().and_then(|r| p.strip_prefix(r).ok().map(|x| x.to_string_lossy().to_string())) {
        Some(rel) if !rel.is_empty() => (rel, root),
        _ => (path.to_string(), None),
    }
}

/// A path from its checkout's root, and that root.
type Located = (String, Option<PathBuf>);

/// Files another session edited since the last prompt that this session read or edited: one line per other session.
fn file_lines(db: &Database, project_id: &str, session_id: &str, since: &str, until: &str, told: &str) -> Vec<String> {
    type Row = (String, String, String, String, String);
    let query = |sql: &str, a: &str, b: &str, c: Option<&str>| -> Vec<Row> {
        let conn = db.conn();
        let Ok(mut stmt) = conn.prepare(sql) else { return vec![] };
        let map = |r: &rusqlite::Row| {
            Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?, r.get::<_, Option<String>>(2)?.unwrap_or_default(),
                r.get::<_, Option<String>>(3)?.unwrap_or_default(), r.get::<_, Option<String>>(4)?.unwrap_or_default()))
        };
        let rows = match c {
            Some(c) => stmt.query_map(params![a, b, c, until], map),
            None => stmt.query_map(params![a, b], map),
        };
        rows.map(|r| r.flatten().collect()).unwrap_or_default()
    };
    let theirs = query(
        "SELECT session_id, agent_adapter, tool_name, tool_category, tool_input FROM tool_events
         WHERE project_id = ?1 AND session_id != ?2 AND timestamp > ?3 AND timestamp <= ?4 AND status = 'success'
         ORDER BY timestamp ASC LIMIT 500",
        project_id,
        session_id,
        Some(since),
    );
    let mut roots = HashMap::new();
    // session -> (agent, files it edited: from the checkout root, and that checkout's root)
    let mut edited: BTreeMap<String, (String, Vec<Located>)> = BTreeMap::new();
    for (sess, agent, tool, cat, input) in &theirs {
        if let Some((f, true)) = touched_file(tool, cat, input) {
            let f = repo_split(&f, &mut roots);
            let entry = edited.entry(sess.clone()).or_insert_with(|| (agent.clone(), Vec::new()));
            if !entry.1.iter().any(|(g, _)| *g == f.0) {
                entry.1.push(f);
            }
        }
    }
    if edited.is_empty() {
        return vec![];
    }
    let mine = query(
        "SELECT session_id, agent_adapter, tool_name, tool_category, tool_input FROM tool_events
         WHERE session_id = ?1 AND project_id = ?2 ORDER BY timestamp DESC LIMIT 500",
        session_id,
        project_id,
        None,
    );
    // file -> whether this session edited it (else only read it), and the root of this session's checkout
    let mut mine_files: Vec<(String, bool)> = Vec::new();
    let mut my_root: Option<PathBuf> = None;
    for (_, _, tool, cat, input) in &mine {
        if let Some((f, e)) = touched_file(tool, cat, input) {
            let (f, root) = repo_split(&f, &mut roots);
            my_root = my_root.or(root);
            match mine_files.iter_mut().find(|(g, _)| *g == f) {
                Some(m) => m.1 |= e,
                None => mine_files.push((f, e)),
            }
        }
    }
    let mut lines = Vec::new();
    for (_, (agent, files)) in edited {
        let hits: Vec<&Located> = files.iter().filter(|(f, _)| mine_files.iter().any(|(g, _)| same_file(f, g)) && !told.split_whitespace().any(|w| w == f)).collect();
        if hits.is_empty() {
            continue;
        }
        let named: Vec<String> = hits
            .iter()
            .take(3)
            .map(|(f, _)| {
                let e = mine_files.iter().find(|(g, _)| same_file(f, g)).is_some_and(|(_, e)| *e);
                format!("{f} (you {} it)", if e { "edited" } else { "read" })
            })
            .collect();
        let more = if hits.len() > 3 { format!(" and {} more", hits.len() - 3) } else { String::new() };
        // In another checkout (a worktree), re-reading your own copy shows nothing new: say where theirs is.
        let theirs_root = hits.iter().find_map(|(_, r)| r.clone()).filter(|r| my_root.as_ref() != Some(r));
        let advice = match theirs_root {
            Some(r) => format!(
                "their change is in their own checkout at {}, not in yours until the two are merged; compare with `git diff --no-index` or read it there",
                r.display()
            ),
            None => "read it again before relying on what you saw".to_string(),
        };
        lines.push(format!("{} in another session edited {}{more}; {advice}", who(&canonical_agent(&agent)), named.join(", ")));
    }
    lines
}

fn tier_label(m: &Memory) -> &'static str {
    match m.trust_tier() {
        TrustTier::Pinned => "pinned",
        TrustTier::Verified => "verified",
        TrustTier::UserStatement => "a person's",
        TrustTier::AgentClaim => "unchecked",
        TrustTier::UntrustedOrigin => "untrusted",
    }
}

fn note_lines(db: &Database, project_id: &str, session_id: &str, me: &str, since: &str, until: &str) -> Vec<String> {
    let candidates: Vec<Memory> = {
        let conn = db.conn();
        // updated_at >= created_at, so the updated_at bound only narrows the scan (it is indexed).
        let Ok(mut stmt) = conn.prepare(
            "SELECT id, scope, project_id, memory_type, content, summary, confidence, importance, freshness,
                    status, source_kind, created_at, updated_at, last_recalled_at, tags, entities, metadata
             FROM memories
             WHERE project_id = ?1 AND updated_at > ?2 AND created_at > ?2 AND created_at <= ?3
               AND status IN ('active', 'pinned')
               AND memory_type NOT IN ('decision', 'skill', 'preference')
             ORDER BY created_at ASC LIMIT 30",
        ) else {
            return vec![];
        };
        let rows = stmt.query_map(params![project_id, since, until], Database::row_to_memory);
        match rows {
            Ok(r) => r.flatten().filter(|m: &Memory| !memory_files(m).is_empty()).collect(),
            Err(_) => return vec![],
        }
    };
    if candidates.is_empty() {
        return vec![];
    }
    // The session's files are read only when a new note names files at all.
    let touched: Vec<String> = match crate::extraction::TimeSpanDigestEngine::new(db).generate_session_digest(session_id) {
        Ok(d) => d.files_modified.into_iter().chain(d.files_inspected).collect(),
        Err(_) => return vec![],
    };
    if touched.is_empty() {
        return vec![];
    }
    let mut lines = Vec::new();
    for m in candidates {
        if !matches!(m.status, MemoryStatus::Active | MemoryStatus::Pinned) {
            continue;
        }
        let own_session = m.metadata.get("session_id").and_then(|v| v.as_str()) == Some(session_id);
        let author = m.metadata.get("saved_by").and_then(|v| v.as_str()).unwrap_or("").to_string();
        let summary_head: String = m.summary.chars().take(30).collect();
        if own_session || (canonical_agent(&author) == me && session_mentions(db, session_id, &["memory"], &[], &summary_head)) {
            continue;
        }
        let files: Vec<String> = memory_files(&m).into_iter().filter(|f| touched.iter().any(|t| same_file(f, t))).collect();
        if files.is_empty() {
            continue;
        }
        let by = if author.is_empty() { String::new() } else { format!(" by {}", who(&author)) };
        lines.push(format!(
            "{} {}{by} on {}: {} [{}]",
            tier_label(&m),
            m.memory_type,
            files.iter().take(2).cloned().collect::<Vec<_>>().join(", "),
            clip(&m.summary, 90),
            m.id
        ));
    }
    lines
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::models::DecisionRecordArgs;

    fn rec(db: &Database, topic: &str, decision: &str, agent: &str) -> Decision {
        db.record_decision(DecisionRecordArgs {
            project_id: Some("p1"),
            topic,
            decision,
            reason: "because",
            alternatives: &[],
            dissent: None,
            agent,
            symbols: &[],
            evidence: &[],
        })
        .unwrap()
    }

    #[test]
    fn the_first_prompt_only_sets_the_mark_and_a_quiet_project_says_nothing() {
        let db = Database::open_in_memory().unwrap();
        rec(&db, "auth", "Use server sessions", "codex");
        assert_eq!(since_last_prompt(&db, Some("p1"), "s-a", "claude"), None, "first prompt: the resume pack covers it");
        assert_eq!(since_last_prompt(&db, Some("p1"), "s-a", "claude"), None, "nothing changed since");
        assert_eq!(since_last_prompt(&db, None, "s-a", "claude"), None, "no project, nothing to say");
        assert_eq!(since_last_prompt(&db, Some("p1"), "unknown-session", "claude"), None);
    }

    #[test]
    fn another_agents_decision_reaches_this_session_on_its_next_prompt_once() {
        let db = Database::open_in_memory().unwrap();
        let first = rec(&db, "auth", "Use server sessions", "claude");
        since_last_prompt(&db, Some("p1"), "s-a", "claude");
        let jwt = rec(&db, "auth", "Use JWT", "codex");
        let told = since_last_prompt(&db, Some("p1"), "s-a", "claude").expect("B's decision reaches A");
        assert!(told.contains("decision \"auth\" by codex (agent): Use JWT"), "{told}");
        assert!(told.contains("replacing \"Use server sessions\""), "{told}");
        assert!(told.contains(&jwt.id), "{told}");
        assert!(!told.contains(&first.id), "{told}");
        assert_eq!(since_last_prompt(&db, Some("p1"), "s-a", "claude"), None, "told once");
    }

    #[test]
    fn this_sessions_own_decision_is_not_echoed_but_a_same_agent_sibling_is() {
        let db = Database::open_in_memory().unwrap();
        since_last_prompt(&db, Some("p1"), "s-a", "claude");
        rec(&db, "cache", "Use Redis", "claude");
        db.conn()
            .execute(
                "INSERT INTO tool_events (event_id, event_type, session_id, project_id, agent_adapter, tool_name, tool_input, status, sensitivity, timestamp)
                 VALUES ('e1', 'claude.post-tool', 's-a', 'p1', 'claude', 'mcp__automemory__decision_record', '{\"topic\":\"cache\"}', 'success', 'redacted', ?1)",
                params![chrono::Utc::now().to_rfc3339()],
            )
            .unwrap();
        assert_eq!(since_last_prompt(&db, Some("p1"), "s-a", "claude"), None, "its own decision");
        rec(&db, "queue", "Use SQS", "claude");
        let told = since_last_prompt(&db, Some("p1"), "s-a", "claude").expect("another Claude session's decision");
        assert!(told.contains("\"queue\""), "{told}");
    }

    fn tool_call(db: &Database, session: &str, tool: &str, input: &str) {
        db.conn()
            .execute(
                "INSERT INTO tool_events (event_id, event_type, session_id, project_id, agent_adapter, tool_name, tool_input, artifacts, status, sensitivity, timestamp)
                 VALUES (?1, 'claude.post-tool', ?2, 'p1', 'claude', ?3, ?4, '[]', 'success', 'redacted', ?5)",
                params![uuid::Uuid::now_v7().to_string(), session, tool, input, chrono::Utc::now().to_rfc3339()],
            )
            .unwrap();
    }

    #[test]
    fn a_decision_this_session_read_and_another_changed_comes_first() {
        let db = Database::open_in_memory().unwrap();
        rec(&db, "auth", "Use server sessions", "codex");
        since_last_prompt(&db, Some("p1"), "s-a", "claude");
        tool_call(&db, "s-a", "mcp__automemory__decision_get", r#"{"topic":"auth"}"#);
        rec(&db, "logging", "Use tracing", "codex");
        rec(&db, "auth", "Use JWT", "codex");
        let told = since_last_prompt(&db, Some("p1"), "s-a", "claude").unwrap();
        let first = told.find("a decision you read changed: decision \"auth\"").expect(&told);
        assert!(first < told.find("\"logging\"").unwrap(), "the changed read comes first: {told}");
        assert!(told.contains("replacing \"Use server sessions\""), "{told}");
        assert!(!told.contains("you read changed: decision \"logging\""), "{told}");
    }

    #[test]
    fn reading_a_topic_does_not_hide_a_same_agent_siblings_change_to_it() {
        let db = Database::open_in_memory().unwrap();
        rec(&db, "auth", "Use server sessions", "claude");
        since_last_prompt(&db, Some("p1"), "s-a", "claude");
        tool_call(&db, "s-a", "Bash", r#"{"command":"automemory decision get auth"}"#);
        rec(&db, "auth", "Use JWT", "claude");
        let told = since_last_prompt(&db, Some("p1"), "s-a", "claude").expect("another Claude session changed what this one read");
        assert!(told.contains("a decision you read changed: decision \"auth\" by claude (agent): Use JWT"), "{told}");
    }

    #[test]
    fn a_proposal_on_a_held_topic_is_put_to_the_holder_first() {
        let db = Database::open_in_memory().unwrap();
        let args = |topic, decision, agent| DecisionRecordArgs {
            project_id: Some("p1"), topic, decision, reason: "r", alternatives: &[], dissent: None, agent, symbols: &[], evidence: &[],
        };
        db.record_decision_held(args("auth", "Use server sessions", "claude"), Some("conn-a")).unwrap();
        db.link_hold(Some("p1"), "auth", "claude", "s-a");
        since_last_prompt(&db, Some("p1"), "s-a", "claude");
        since_last_prompt(&db, Some("p1"), "s-b", "agy");
        rec(&db, "logging", "Use tracing", "codex");
        db.record_decision_held(args("auth", "Use JWT", "codex"), Some("conn-b")).unwrap();
        let holder = since_last_prompt(&db, Some("p1"), "s-a", "claude").unwrap();
        assert!(holder.starts_with("[AutoMemory] Since your last prompt, other sessions changed: codex (agent) proposes on \"auth\" (you hold this topic"), "{holder}");
        assert!(holder.contains("record it with decision.record"), "{holder}");
        let other = since_last_prompt(&db, Some("p1"), "s-b", "agy").unwrap();
        assert!(other.contains("codex (agent) proposed on \"auth\": Use JWT") && other.contains("claude's live session holds the topic"), "{other}");
    }

    #[test]
    fn an_agents_override_of_a_persons_decision_is_told_as_a_proposal() {
        let db = Database::open_in_memory().unwrap();
        rec(&db, "auth", "Use server sessions", "human");
        since_last_prompt(&db, Some("p1"), "s-a", "claude");
        rec(&db, "auth", "Use JWT", "codex");
        let told = since_last_prompt(&db, Some("p1"), "s-a", "claude").unwrap();
        assert!(told.contains("codex (agent) proposed on \"auth\": Use JWT"), "{told}");
        assert!(told.contains("stays in force"), "{told}");
    }

    #[test]
    fn at_most_five_lines_and_the_rest_is_counted() {
        let db = Database::open_in_memory().unwrap();
        since_last_prompt(&db, Some("p1"), "s-a", "claude");
        for i in 0..7 {
            rec(&db, &format!("t{i}"), "x", "codex");
        }
        let told = since_last_prompt(&db, Some("p1"), "s-a", "claude").unwrap();
        assert_eq!(told.matches("decision \"t").count(), MAX_LINES, "{told}");
        assert!(told.contains("(+2 more"), "{told}");
    }

    fn note(db: &Database, summary: &str, file: &str, by: &str) -> Memory {
        let now = chrono::Utc::now();
        let m = Memory {
            id: uuid::Uuid::now_v7().to_string(),
            scope: crate::models::MemoryScope::Project,
            project_id: Some("p1".into()),
            memory_type: crate::models::MemoryType::Warning,
            content: summary.into(),
            summary: summary.into(),
            confidence: 0.6,
            importance: 0.5,
            freshness: 1.0,
            status: MemoryStatus::Active,
            source_kind: crate::models::MemorySourceKind::Agent,
            version: Some(1),
            created_at: now,
            updated_at: now,
            last_recalled_at: None,
            tags: vec![],
            entities: vec![],
            metadata: serde_json::json!({ "files_modified": [file], "saved_by": by }),
        };
        db.save_memory(&m).unwrap();
        m
    }

    #[test]
    fn another_agents_note_on_a_file_this_session_touched_is_told_others_are_not() {
        let db = Database::open_in_memory().unwrap();
        db.conn()
            .execute(
                "INSERT INTO tool_events (event_id, event_type, session_id, project_id, agent_adapter, tool_name, tool_category, tool_input, artifacts, status, sensitivity, timestamp)
                 VALUES ('e1', 'claude.post-tool', 's-a', 'p1', 'claude', 'Edit', 'edit', '{\"file_path\":\"/work/shop/src/auth.rs\"}', '[]', 'success', 'redacted', ?1)",
                params![chrono::Utc::now().to_rfc3339()],
            )
            .unwrap();
        since_last_prompt(&db, Some("p1"), "s-a", "claude");
        let hit = note(&db, "Token refresh races the logout handler", "src/auth.rs", "codex");
        let miss = note(&db, "Cart totals round half up", "src/cart.rs", "codex");
        let told = since_last_prompt(&db, Some("p1"), "s-a", "claude").expect("a note on a touched file");
        assert!(told.contains("unchecked warning by codex (agent) on src/auth.rs: Token refresh races"), "{told}");
        assert!(told.contains(&hit.id), "{told}");
        assert!(!told.contains(&miss.id), "{told}");
    }

    fn tool_call_at(db: &Database, session: &str, agent: &str, tool: &str, category: &str, input: &str) {
        db.conn()
            .execute(
                "INSERT INTO tool_events (event_id, event_type, session_id, project_id, agent_adapter, tool_name, tool_category, tool_input, artifacts, status, sensitivity, timestamp)
                 VALUES (?1, 'post-tool', ?2, 'p1', ?3, ?4, ?5, ?6, '[]', 'success', 'redacted', ?7)",
                params![uuid::Uuid::now_v7().to_string(), session, agent, tool, category, input, chrono::Utc::now().to_rfc3339()],
            )
            .unwrap();
    }

    #[test]
    fn another_sessions_edit_to_a_file_this_session_read_is_told_across_worktrees() {
        let root = std::env::temp_dir().join(format!("am-since-{}", uuid::Uuid::now_v7()));
        for wt in ["wa", "wb"] {
            std::fs::create_dir_all(root.join(wt).join("shop")).unwrap();
            std::fs::write(root.join(wt).join(".git"), "gitdir: elsewhere").unwrap();
        }
        let path = |wt: &str, f: &str| root.join(wt).join(f).to_string_lossy().to_string();
        let input = |p: String| serde_json::json!({ "file_path": p }).to_string();
        let db = Database::open_in_memory().unwrap();
        tool_call_at(&db, "s-b", "claude", "Read", "file_read", &input(path("wb", "shop/users.py")));
        tool_call_at(&db, "s-b", "claude", "Edit", "edit", &input(path("wb", "shop/orders.py")));
        since_last_prompt(&db, Some("p1"), "s-b", "claude");
        tool_call_at(&db, "s-a", "claude", "Edit", "edit", &input(path("wa", "shop/users.py")));
        tool_call_at(&db, "s-a", "claude", "Write", "file_write", &input(path("wa", "shop/orders.py")));
        tool_call_at(&db, "s-a", "claude", "Edit", "edit", &input(path("wa", "shop/cart.py")));
        tool_call_at(&db, "s-a", "claude", "Read", "file_read", &input(path("wa", "shop/money.py")));
        let told = since_last_prompt(&db, Some("p1"), "s-b", "claude").expect("A's edits to files B used");
        assert!(told.contains("claude (agent) in another session edited shop/users.py (you read it), shop/orders.py (you edited it)"), "{told}");
        assert!(told.contains(&format!("their own checkout at {}", root.join("wa").display())), "a worktree says where theirs is: {told}");
        assert!(!told.contains("cart.py") && !told.contains("money.py"), "files B never touched, and reads, are not told: {told}");
        assert_eq!(since_last_prompt(&db, Some("p1"), "s-b", "claude"), None, "told once");
        // a file Tracewise already named at this prompt is not told again; the others are
        tool_call_at(&db, "s-a", "claude", "Edit", "edit", &input(path("wa", "shop/users.py")));
        tool_call_at(&db, "s-a", "claude", "Write", "file_write", &input(path("wa", "shop/orders.py")));
        let notice = "Tracewise: since your last prompt, other actors changed files you work on:\nclaude modify shop/users.py [01X]";
        let rest = since_last_prompt_besides(&db, Some("p1"), "s-b", "claude", notice).expect("orders.py is still news");
        assert!(rest.contains("shop/orders.py") && !rest.contains("shop/users.py"), "{rest}");
        // this session's own edits are never echoed
        tool_call_at(&db, "s-b", "claude", "Edit", "edit", &input(path("wb", "shop/users.py")));
        assert_eq!(since_last_prompt(&db, Some("p1"), "s-b", "claude"), None);
        std::fs::remove_dir_all(&root).ok();
    }

    #[test]
    fn paths_match_by_whole_tail() {
        assert!(same_file("/work/shop/src/auth.rs", "src/auth.rs"));
        assert!(same_file("./src/auth.rs", "src/auth.rs"));
        assert!(!same_file("/work/shop/src/oauth.rs", "auth.rs"));
    }
}
