use crate::db::Database;
use crate::models::{Baton, DecisionStatus};
use anyhow::Result;
use chrono::Utc;
use uuid::Uuid;

/// Hard cap: PRD handoff packets stay under 400 tokens (~4 chars/token).
pub const BATON_CHAR_BUDGET: usize = 1600;

/// The goal line is the user's first prompt of the session (the task), clipped to this many characters; the latest ask to `ASK_CHARS`.
pub const GOAL_CHARS: usize = 1500;
pub const ASK_CHARS: usize = 300;

fn goal_key(session: &str) -> String {
    format!("session_goal:{session}")
}

fn ask_key(session: &str) -> String {
    format!("session_ask:{session}")
}

fn partial_key(session: &str) -> String {
    format!("session_partial:{session}")
}

/// Whether the user told this session something the automatic record lost: a prompt between the first and the latest, or the end of a long
/// one. Only then is a hand-off written by the agent worth the turns it costs.
pub fn record_is_partial(db: &Database, session: &str) -> bool {
    db.sync_kv_get(&partial_key(session)).is_some()
}

/// Kept by the prompt hook: the session's first prompt is its goal, every later one its latest ask. Secrets removed and the home folder
/// shown as `~` before anything is stored; local to this computer until a hand-off carries it.
pub fn remember_prompt(db: &Database, session: &str, text: &str, home: &std::path::Path) {
    if session == "unknown-session" {
        return;
    }
    let Some(t) = crate::continuity::import::clean(text, home) else { return };
    let (goal, ask) = session_goal(db, session);
    let (key, max) = if goal.is_none() { (goal_key(session), GOAL_CHARS) } else { (ask_key(session), ASK_CHARS) };
    let kept = crate::text::clip(&t, max);
    // Antigravity sends the same prompt again at every step
    if ask.as_ref() == Some(&kept) || ask.is_none() && goal.as_deref() == Some(&crate::text::clip(&t, GOAL_CHARS)) {
        return;
    }
    // what is about to be written over (a nudge is no loss), or does not fit
    if ask.is_some_and(|a| a.chars().count() >= crate::resume::ASKED_MIN_CHARS) || t.chars().count() > max {
        db.sync_kv_set(&partial_key(session), "1");
    }
    db.sync_kv_set(&key, &kept);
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
    fn the_record_is_partial_only_when_something_the_user_said_is_lost() {
        let db = Database::open_in_memory().unwrap();
        let home = std::path::Path::new("/nonexistent-home");
        let long = |s: &str| format!("{s}: an unknown discount code raises ValueError and never returns None");
        let say = |session: &str, t: &str| remember_prompt(&db, session, t, home);
        for _ in 0..5 {
            say("a", &long("step 1")); // Antigravity: the same prompt at every step
        }
        assert_eq!(session_goal(&db, "a").1, None, "a repeated prompt is not a second ask");
        say("a", "go on");
        say("a", &long("step 2"));
        assert!(!record_is_partial(&db, "a"), "first and latest are kept, and a nudge is no loss");
        say("a", &long("step 3"));
        assert!(record_is_partial(&db, "a"), "step 2 is gone");
        say("b", &"x".repeat(GOAL_CHARS + 1));
        assert!(record_is_partial(&db, "b"), "the end of a long prompt is gone");
        say("c", &"y".repeat(GOAL_CHARS));
        assert!(!record_is_partial(&db, "c"));
    }

    #[test]
    fn packet_leads_with_the_users_goal_and_latest_ask_scrubbed() {
        let db = Database::open_in_memory().unwrap();
        let home = std::path::Path::new("/Users/alice");
        remember_prompt(&db, "sess-a", "Add discount codes in /Users/alice/shop, three steps; key sk-abcdefghijklmnopqrstuvwxyz1234", home);
        let packet = build_packet(&db, None, "sess-a", "claude", None).unwrap();
        let second = packet.lines().nth(1).unwrap();
        assert!(second.starts_with("goal (the user's words): Add discount codes in ~/shop"), "{packet}");
        assert!(!packet.contains("sk-abcdefghijklmnopqrstuvwxyz1234") && !packet.contains("latest ask"), "{packet}");
        remember_prompt(&db, "sess-a", "now do step 2", home);
        remember_prompt(&db, "sess-a", "   ", home);
        let packet = build_packet(&db, None, "sess-a", "claude", None).unwrap();
        assert!(packet.contains("goal (the user's words): Add discount codes") && packet.contains("latest ask: now do step 2"), "{packet}");
        // another session's prompts are not this one's goal; an unnamed session keeps nothing
        assert!(!build_packet(&db, None, "sess-b", "claude", None).unwrap().contains("goal"));
        remember_prompt(&db, "unknown-session", "x", home);
        assert_eq!(session_goal(&db, "unknown-session"), (None, None));
    }
}
