use crate::db::Database;
use crate::models::{Baton, DecisionStatus};
use anyhow::Result;
use chrono::Utc;
use uuid::Uuid;

/// Hard cap: PRD handoff packets stay under 400 tokens (~4 chars/token).
pub const BATON_CHAR_BUDGET: usize = 1600;

/// The goal line is the user's first prompt of the session (the task), clipped to this many characters; the latest ask to `ASK_CHARS`.
pub const GOAL_CHARS: usize = 600;
pub const ASK_CHARS: usize = 300;

fn goal_key(session: &str) -> String {
    format!("session_goal:{session}")
}

fn ask_key(session: &str) -> String {
    format!("session_ask:{session}")
}

/// The project's sessions that the user spoke to, newest first, with when (unix seconds): a read-only session writes no hand-off, so this
/// is how what the user told it reaches the next session.
fn recent_key(project_id: Option<&str>) -> String {
    format!("recent_asks:{}", project_id.unwrap_or("-"))
}

const RECENT_SESSIONS: usize = 6;

fn recent(db: &Database, project_id: Option<&str>) -> Vec<(String, i64)> {
    db.sync_kv_get(&recent_key(project_id))
        .and_then(|v| serde_json::from_str(&v).ok())
        .unwrap_or_default()
}

/// Kept by the prompt hook: the session's first prompt is its goal, every later one its latest ask. Secrets removed and the home folder
/// shown as `~` before anything is stored; local to this computer until a hand-off carries it.
pub fn remember_prompt(db: &Database, project_id: Option<&str>, session: &str, text: &str, home: &std::path::Path) {
    if session == "unknown-session" {
        return;
    }
    let Some(t) = crate::continuity::import::clean(text, home) else { return };
    if db.sync_kv_get(&goal_key(session)).is_none() {
        db.sync_kv_set(&goal_key(session), &crate::text::clip(&t, GOAL_CHARS));
    } else {
        db.sync_kv_set(&ask_key(session), &crate::text::clip(&t, ASK_CHARS));
    }
    let mut list = recent(db, project_id);
    list.retain(|(s, _)| s != session);
    list.insert(0, (session.to_string(), Utc::now().timestamp()));
    list.truncate(RECENT_SESSIONS);
    db.sync_kv_set(&recent_key(project_id), &serde_json::to_string(&list).unwrap_or_default());
}

/// What the user told the project's other recent sessions, newest first: (when, goal, latest ask), at most `max`, leaving out `skip`.
pub fn recent_words(db: &Database, project_id: Option<&str>, skip: &[&str], max: usize) -> Vec<(i64, String, Option<String>)> {
    recent(db, project_id)
        .into_iter()
        .filter(|(s, _)| !skip.contains(&s.as_str()))
        .filter_map(|(s, at)| {
            let (goal, ask) = session_goal(db, &s);
            goal.map(|g| (at, g, ask))
        })
        .take(max)
        .collect()
}

/// What the user asked `session`: its goal and, when there was a later prompt, the latest ask.
pub fn session_goal(db: &Database, session: &str) -> (Option<String>, Option<String>) {
    (db.sync_kv_get(&goal_key(session)), db.sync_kv_get(&ask_key(session)))
}

/// Builds a handoff packet from ledger facts (exit codes, files, leases,
/// decisions) and the user's own words to the session, never from raw agent reasoning.
pub fn build_packet(
    db: &Database,
    project_id: Option<&str>,
    from_session: &str,
    agent: &str,
    note: Option<&str>,
) -> Result<String> {
    build_packet_in(db, project_id, from_session, agent, note, None)
}

/// `build_packet`, with the checkout the session worked in: a git worktree is not a registered project path, and its files are shown
/// relative to it rather than as absolute paths.
pub fn build_packet_in(
    db: &Database,
    project_id: Option<&str>,
    from_session: &str,
    agent: &str,
    note: Option<&str>,
    checkout: Option<&str>,
) -> Result<String> {
    let mut lines = vec![format!("baton from {from_session} ({agent})")];
    // The task first: without it the next session knows where work stopped, not what the work was (resume eval, 30 Nov 2026).
    let (goal, ask) = session_goal(db, from_session);
    if let Some(g) = &goal {
        lines.push(format!("goal (the user's words): {g}"));
    }
    if let Some(a) = ask.filter(|a| Some(a) != goal.as_ref()) {
        lines.push(format!("latest ask: {a}"));
    }

    // Recent session activity: counts + distinct files + last outcomes.
    let events = db.get_session_events(from_session).unwrap_or_default();
    let recent: Vec<_> = events.iter().rev().take(12).collect();
    if !recent.is_empty() {
        let failed = recent
            .iter()
            .filter(|e| {
                e.tool
                    .as_ref()
                    .is_some_and(|t| t.status != "success" || t.exit_code.is_some_and(|c| c != 0))
            })
            .count();
        let mut files: Vec<String> = Vec::new();
        for e in recent.iter().rev() {
            if let Some(tool) = e.tool.as_ref().and_then(|t| t.input.as_ref()) {
                for f in event_files(tool) {
                    if !files.contains(&f) {
                        files.push(f);
                    }
                }
            }
        }
        lines.push(format!(
            "did: {} tool calls, {} failed",
            recent.len(),
            failed
        ));
        if !files.is_empty() {
            // Relative to the project, so the next agent on another computer sees `shop/refund.py`, not `/Users/me/.../shop/refund.py`.
            let mut roots: Vec<String> = project_id
                .map(|p| db.get_project_paths(p).unwrap_or_default().into_iter().map(|pp| pp.local_path).collect())
                .unwrap_or_default();
            roots.extend(checkout.map(str::to_string));
            let short = |f: &String| roots.iter().find_map(|r| f.strip_prefix(r.trim_end_matches('/')).map(|x| x.trim_start_matches('/').to_string())).unwrap_or_else(|| f.clone());
            lines.push(format!("files: {}", files.iter().take(8).map(short).collect::<Vec<_>>().join(", ")));
        }
        let mut outcomes: Vec<String> = recent
            .iter()
            .take(3)
            .map(|e| match &e.tool {
                Some(t) => format!("{}:{}", short_tool(&t.name), t.status),
                None => e.event_type.clone(),
            })
            .collect();
        outcomes.reverse();
        lines.push(format!("last: {}", outcomes.join(" | ")));
    }

    // Active decisions and unresolved blockers ground the next agent.
    let decisions = db
        .list_decisions(project_id, Some(DecisionStatus::Active), 3)
        .unwrap_or_default();
    for d in decisions {
        lines.push(format!("decision[{}]: {}", d.topic, d.decision));
    }
    let blockers = db
        .list_failures(project_id, Some("unresolved"), 3)
        .unwrap_or_default();
    for f in blockers {
        lines.push(format!("blocker: {}", f.task_title));
    }

    if let Some(n) = note.filter(|n| !n.trim().is_empty()) {
        lines.push(format!("next: {}", n.trim()));
    }

    let mut packet = lines.join("\n");
    if packet.len() > BATON_CHAR_BUDGET {
        let mut idx = BATON_CHAR_BUDGET;
        while !packet.is_char_boundary(idx) {
            idx = idx.saturating_sub(1);
        }
        packet.truncate(idx);
        packet.push_str("\n…[truncated]");
    }
    Ok(packet)
}

pub fn pass_baton(
    db: &Database,
    project_id: Option<&str>,
    from_session: &str,
    to_session: Option<&str>,
    agent: &str,
    note: Option<&str>,
) -> Result<Baton> {
    let packet = build_packet(db, project_id, from_session, agent, note)?;
    let baton = Baton {
        id: Uuid::now_v7().to_string(),
        project_id: project_id.map(str::to_string),
        from_session: from_session.to_string(),
        to_session: to_session.map(str::to_string),
        agent: agent.to_string(),
        packet,
        created_at: Utc::now(),
    };
    db.save_baton(&baton)?;
    Ok(baton)
}

/// File paths touched by one tool input. Mirrors the hook's target
/// extraction keys; kept local so core gains no CLI dependency.
fn event_files(input: &serde_json::Value) -> Vec<String> {
    let mut out = Vec::new();
    for key in [
        "file_path",
        "filePath",
        "path",
        "file",
        "TargetFile",
        "AbsolutePath",
        "relative_path",
        "filename",
    ] {
        if let Some(v) = input.get(key) {
            if let Some(s) = v.as_str() {
                if !s.is_empty() {
                    out.push(s.to_string());
                }
            } else if let Some(arr) = v.as_array() {
                for item in arr.iter().filter_map(|i| i.as_str()).take(3) {
                    out.push(item.to_string());
                }
            }
        }
    }
    out
}

fn short_tool(name: &str) -> &str {
    match name {
        "read" | "read_file" | "view_file" => "read",
        "write" | "write_to_file" | "create_file" => "write",
        "edit" | "edit_file" | "replace_file_content" => "edit",
        "command" | "run_command" => "cmd",
        other => other,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::db::Database;
    use crate::models::FailureRecord;

    #[test]
    fn packet_caps_at_budget_and_carries_note() {
        let db = Database::open_in_memory().unwrap();
        let packet =
            build_packet(&db, None, "sess-a", "claude-code", Some(&"x".repeat(5000))).unwrap();
        assert!(packet.len() <= BATON_CHAR_BUDGET + 20);
        assert!(packet.contains("baton from sess-a"));
        assert!(packet.contains("next:"));
    }

    #[test]
    fn packet_grounds_in_decisions_and_blockers() {
        let db = Database::open_in_memory().unwrap();
        db.record_decision(crate::models::DecisionRecordArgs {
            project_id: None,
            topic: "auth",
            decision: "JWT in cookie",
            reason: "rotation",
            alternatives: &[],
            dissent: None,
            agent: "human",
            symbols: &[],
            evidence: &[],
        })
        .unwrap();
        db.save_failure(&FailureRecord {
            id: "f1".to_string(),
            project_id: None,
            task_title: "flaky redis test".to_string(),
            category: None,
            failed_tool: None,
            error_message: "timeout".to_string(),
            root_cause_hypothesis: None,
            fix_applied: None,
            verification_result: None,
            status: "unresolved".to_string(),
            evidence_event_ids: vec![],
            created_at: Utc::now(),
            updated_at: Utc::now(),
        })
        .unwrap();
        let packet = build_packet(&db, None, "sess-a", "agent", Some("finish auth")).unwrap();
        assert!(packet.contains("decision[auth]: JWT in cookie"));
        assert!(packet.contains("blocker: flaky redis test"));
        assert!(packet.contains("next: finish auth"));
    }

    #[test]
    fn packet_leads_with_the_users_goal_and_latest_ask_scrubbed() {
        let db = Database::open_in_memory().unwrap();
        let home = std::path::Path::new("/Users/alice");
        remember_prompt(&db, None, "sess-a", "Add discount codes in /Users/alice/shop, three steps; key sk-abcdefghijklmnopqrstuvwxyz1234", home);
        let packet = build_packet(&db, None, "sess-a", "claude", None).unwrap();
        let second = packet.lines().nth(1).unwrap();
        assert!(second.starts_with("goal (the user's words): Add discount codes in ~/shop"), "{packet}");
        assert!(!packet.contains("sk-abcdefghijklmnopqrstuvwxyz1234") && !packet.contains("latest ask"), "{packet}");
        remember_prompt(&db, None, "sess-a", "now do step 2", home);
        remember_prompt(&db, None, "sess-a", "   ", home);
        let packet = build_packet(&db, None, "sess-a", "claude", None).unwrap();
        assert!(packet.contains("goal (the user's words): Add discount codes") && packet.contains("latest ask: now do step 2"), "{packet}");
        // another session's prompts are not this one's goal; an unnamed session keeps nothing
        assert!(!build_packet(&db, None, "sess-b", "claude", None).unwrap().contains("goal"));
        remember_prompt(&db, None, "unknown-session", "x", home);
        assert_eq!(session_goal(&db, "unknown-session"), (None, None));
    }
}
