use crate::db::Database;
use crate::models::{
    Decision, DecisionQueryResult, DecisionRecordArgs, DecisionStatus, Memory, MemoryScope,
    MemorySourceKind, MemoryStatus, MemoryType, ReviewProposal, TrustTier,
};
use anyhow::{Context, Result};
use chrono::{DateTime, Utc};
use rusqlite::params;
use std::str::FromStr;
use uuid::Uuid;

/// Whether a decision's author is a person: `human` (a terminal or the password) or `room` (a plan a person approved in a planning room).
pub fn is_person_author(agent: &str) -> bool {
    matches!(agent.trim().to_ascii_lowercase().as_str(), "human" | "room")
}

/// How long a session's hold on a decision topic outlives its last sign of life (an MCP call, a hooked tool call).
pub const HOLD_IDLE_SECS: i64 = 30 * 60;

/// A live session's hold on a decision topic (roadmap M5): the MCP connection that recorded the decision in force, and, once the
/// prompt hook has seen that call, the agent session it belongs to. Kept in local state, never synced.
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize, PartialEq)]
pub struct TopicHold {
    pub conn: String,
    pub agent: String,
    pub decision_id: String,
    #[serde(default)]
    pub session: Option<String>,
    /// Unix seconds when the hold was taken.
    pub at: i64,
}

fn hold_key(project_id: Option<&str>, topic: &str) -> String {
    format!("topic_hold:{}:{}", project_id.unwrap_or("global"), topic.trim().to_lowercase())
}

fn kv_get(conn: &rusqlite::Connection, key: &str) -> Option<String> {
    conn.query_row("SELECT value FROM sync_kv WHERE key = ?1", params![key], |r| r.get(0)).ok()
}

fn read_hold(conn: &rusqlite::Connection, project_id: Option<&str>, topic: &str) -> Option<TopicHold> {
    kv_get(conn, &hold_key(project_id, topic)).and_then(|v| serde_json::from_str(&v).ok())
}

/// The newest sign of life of a hold: when it was taken, its connection's last MCP call, its session's last hooked tool call.
fn hold_alive(conn: &rusqlite::Connection, hold: &TopicHold, now: i64) -> bool {
    let seen = kv_get(conn, &format!("mcp_seen:{}", hold.conn)).and_then(|v| v.parse::<i64>().ok()).unwrap_or(0);
    let session = hold
        .session
        .as_deref()
        .and_then(|s| {
            conn.query_row("SELECT max(timestamp) FROM tool_events WHERE session_id = ?1", params![s], |r| r.get::<_, Option<String>>(0))
                .ok()
                .flatten()
        })
        .and_then(|t| DateTime::parse_from_rfc3339(&t).ok())
        .map(|t| t.timestamp())
        .unwrap_or(0);
    now - hold.at.max(seen).max(session) < HOLD_IDLE_SECS
}

impl Database {
    /// Records a decision from no particular connection (a shell, the dashboard, a person): see [`Database::record_decision_held`].
    pub fn record_decision(&self, args: DecisionRecordArgs<'_>) -> Result<Decision> {
        self.record_decision_held(args, None)
    }

    /// Records an architectural decision. Every active decision on the same topic is superseded by it (the history is kept), in one
    /// write transaction, so agents recording one topic at the same moment leave exactly one in force.
    ///
    /// A person's decision (author `human`, or `room` for a plan a person approved) is never overturned by an agent: the agent's decision
    /// is stored as overruled (`superseded`, pointing at the person's decision that stands), is not recalled, and a `decision_override`
    /// proposal asks a person to approve it. Approving brings it into force (see [`Database::activate_decision`]).
    ///
    /// `caller` is the MCP connection recording it. A decision an agent records through a connection holds its topic for that
    /// session while the session is live ([`HOLD_IDLE_SECS`]); another agent's decision on a held topic is stored the same way as an
    /// override of a person's (overruled, with a `decision_override` proposal), so a topic does not flip under a session mid-task.
    /// A person's decision always goes in force and clears the hold.
    pub fn record_decision_held(&self, args: DecisionRecordArgs<'_>, caller: Option<&str>) -> Result<Decision> {
        let (decision_text, reason_text) = (crate::redaction::redact_text(args.decision), crate::redaction::redact_text(args.reason));
        let dissent_text = args.dissent.map(crate::redaction::redact_text);
        let args = DecisionRecordArgs { decision: &decision_text, reason: &reason_text, dissent: dissent_text.as_deref(), ..args };
        let now = Utc::now();
        let now_str = now.to_rfc3339();
        let id = format!("dec-{}", Uuid::new_v4().simple());
        let alternatives_json = serde_json::to_string(args.alternatives)?;
        let symbols_json = serde_json::to_string(args.symbols)?;
        let evidence_json = serde_json::to_string(args.evidence)?;

        let conn = self.conn();
        // IMMEDIATE takes the write lock before the read, so a second writer waits (busy timeout) and then sees this decision.
        conn.execute_batch("BEGIN IMMEDIATE").context("Failed to start the decision transaction")?;
        let written = (|| -> Result<(Vec<String>, Option<Decision>)> {
            let priors: Vec<Decision> = conn
                .prepare(
                    "SELECT id, project_id, topic, decision, reason, alternatives, dissent, agent,
                            symbols, evidence, status, superseded_by, created_at, updated_at
                     FROM decisions
                     WHERE (project_id IS ?1 OR project_id IS NULL OR ?1 IS NULL)
                       AND LOWER(TRIM(topic)) = LOWER(TRIM(?2))
                       AND status = 'active'
                     ORDER BY created_at DESC",
                )?
                .query_map(params![args.project_id, args.topic], Self::row_to_decision)?
                .collect::<std::result::Result<_, _>>()?;
            let by_agent = !is_person_author(args.agent);
            let person = by_agent.then(|| priors.iter().find(|d| is_person_author(&d.agent)).cloned()).flatten();
            // Another live session holds the topic: its decision stays in force while it works.
            let held = || {
                let hold = read_hold(&conn, args.project_id, args.topic)?;
                let other = caller != Some(hold.conn.as_str());
                (other && hold_alive(&conn, &hold, now.timestamp())).then(|| priors.iter().find(|d| d.id == hold.decision_id).cloned()).flatten()
            };
            let standing = person.or_else(|| if by_agent { held() } else { None });
            let (status, superseded_by) = match &standing {
                Some(person) => ("superseded", Some(person.id.clone())),
                None => ("active", None),
            };
            conn.execute(
                "INSERT INTO decisions (
                    id, project_id, topic, decision, reason, alternatives, dissent, agent,
                    symbols, evidence, status, superseded_by, created_at, updated_at
                 ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?13)",
                params![
                    id, args.project_id, args.topic.trim(), args.decision, args.reason, alternatives_json, args.dissent, args.agent,
                    symbols_json, evidence_json, status, superseded_by, now_str,
                ],
            )
            .context("Failed to insert decision")?;
            if standing.is_some() {
                return Ok((Vec::new(), standing));
            }
            let mut retired = Vec::new();
            for prior in &priors {
                conn.execute(
                    "UPDATE decisions SET status = 'superseded', superseded_by = ?1, updated_at = ?2 WHERE id = ?3",
                    params![id, now_str, prior.id],
                )
                .context("Failed to supersede prior decision")?;
                retired.push(prior.id.clone());
            }
            Ok((retired, None))
        })();
        let (retired, standing) = match written {
            Ok(w) => {
                conn.execute_batch("COMMIT").context("Failed to commit the decision")?;
                w
            }
            Err(e) => {
                let _ = conn.execute_batch("ROLLBACK");
                return Err(e);
            }
        };
        drop(conn);

        let decision = Decision {
            id: id.clone(),
            project_id: args.project_id.map(ToString::to_string),
            topic: args.topic.trim().to_string(),
            decision: args.decision.to_string(),
            reason: args.reason.to_string(),
            alternatives: args.alternatives.to_vec(),
            dissent: args.dissent.map(ToString::to_string),
            agent: args.agent.to_string(),
            symbols: args.symbols.to_vec(),
            evidence: args.evidence.to_vec(),
            status: if standing.is_some() { DecisionStatus::Superseded } else { DecisionStatus::Active },
            superseded_by: standing.as_ref().map(|p| p.id.clone()),
            created_at: now,
            updated_at: now,
        };

        let key = hold_key(decision.project_id.as_deref(), &decision.topic);
        match (&standing, caller) {
            (None, _) if !is_person_author(&decision.agent) && caller.is_some() => {
                let hold = TopicHold { conn: caller.unwrap_or_default().to_string(), agent: decision.agent.clone(), decision_id: decision.id.clone(), session: None, at: now.timestamp() };
                self.sync_kv_set(&key, &serde_json::to_string(&hold)?);
            }
            // A person's decision, or one recorded from a shell after the hold lapsed: nobody holds the topic now.
            (None, _) => self.sync_kv_delete(&key),
            (Some(_), _) => {}
        }

        if let Some(standing) = standing.as_ref().filter(|d| !is_person_author(&d.agent)) {
            let clip = |t: &str| t.chars().take(160).collect::<String>();
            self.save_proposal(&ReviewProposal {
                id: format!("override-{}", decision.id),
                project_id: decision.project_id.clone(),
                proposal_type: "decision_override".into(),
                target_id: decision.id.clone(),
                description: format!(
                    "{} proposes on \"{}\": \"{}\" (reason: {}). {}'s live session holds this topic, so its decision \"{}\" stays in force while that session works. Approve to put the proposal in force now.",
                    decision.agent,
                    decision.topic,
                    clip(&decision.decision),
                    clip(&decision.reason),
                    standing.agent,
                    clip(&standing.decision)
                ),
                suggested_action: "Approve to put the proposed decision in force; reject to keep the one in force".into(),
                status: "pending".into(),
                created_at: now,
                decided_at: None,
            })?;
            return Ok(decision);
        }
        if let Some(person) = standing {
            let clip = |t: &str| t.chars().take(160).collect::<String>();
            self.save_proposal(&ReviewProposal {
                id: format!("override-{}", decision.id),
                project_id: decision.project_id.clone(),
                proposal_type: "decision_override".into(),
                target_id: decision.id.clone(),
                description: format!(
                    "{} wants to replace your decision on \"{}\": \"{}\" (reason: {}). Your decision \"{}\" stays in force until you approve.",
                    decision.agent,
                    decision.topic,
                    clip(&decision.decision),
                    clip(&decision.reason),
                    clip(&person.decision)
                ),
                suggested_action: "Approve to put the agent's decision in force; reject to keep yours".into(),
                status: "pending".into(),
                created_at: now,
                decided_at: None,
            })?;
            return Ok(decision);
        }

        for old in &retired {
            self.retire_decision_memory(old);
        }
        self.save_decision_memory(&decision);
        Ok(decision)
    }

    /// The live hold on a topic, if any.
    pub fn topic_hold(&self, project_id: Option<&str>, topic: &str) -> Option<TopicHold> {
        let conn = self.conn();
        read_hold(&conn, project_id, topic).filter(|h| hold_alive(&conn, h, Utc::now().timestamp()))
    }

    /// An MCP connection is alive (called on its tool calls, at most once a minute).
    pub fn mcp_seen(&self, conn_id: &str) {
        self.sync_kv_set(&format!("mcp_seen:{conn_id}"), &Utc::now().timestamp().to_string());
    }

    /// The hook saw `session` record a decision on `topic`: the hold that `agent`'s connection took on it belongs to that session,
    /// so the session's prompt digest can tell it about proposals on its topic. Only a hold with no session yet is linked.
    pub fn link_hold(&self, project_id: Option<&str>, topic: &str, agent: &str, session: &str) {
        let key = hold_key(project_id, topic);
        let Some(mut hold) = self.sync_kv_get(&key).and_then(|v| serde_json::from_str::<TopicHold>(&v).ok()) else { return };
        if hold.session.is_none() && crate::actor::canonical_agent(&hold.agent) == crate::actor::canonical_agent(agent) {
            hold.session = Some(session.to_string());
            if let Ok(v) = serde_json::to_string(&hold) {
                self.sync_kv_set(&key, &v);
            }
        }
    }

    /// A connection closed or a session ended: its topics are free at once.
    pub fn release_holds(&self, conn_id: Option<&str>, session: Option<&str>) {
        let _ = self.conn().execute(
            "DELETE FROM sync_kv WHERE key LIKE 'topic_hold:%'
               AND ((?1 IS NOT NULL AND json_extract(value, '$.conn') = ?1) OR (?2 IS NOT NULL AND json_extract(value, '$.session') = ?2))",
            params![conn_id, session],
        );
    }

    /// Puts an overruled decision in force (a person approved it): every active decision on its topic is superseded by it, in one transaction.
    pub fn activate_decision(&self, id: &str) -> Result<bool> {
        let Some(d) = self.get_decision_by_id(id)? else { return Ok(false) };
        let now = Utc::now().to_rfc3339();
        let conn = self.conn();
        conn.execute_batch("BEGIN IMMEDIATE")?;
        let done = (|| -> Result<Vec<String>> {
            let retired: Vec<String> = conn
                .prepare(
                    "SELECT id FROM decisions
                     WHERE (project_id IS ?1 OR project_id IS NULL OR ?1 IS NULL)
                       AND LOWER(TRIM(topic)) = LOWER(TRIM(?2))
                       AND status = 'active' AND id != ?3",
                )?
                .query_map(params![d.project_id, d.topic, d.id], |r| r.get(0))?
                .collect::<std::result::Result<_, _>>()?;
            for old in &retired {
                conn.execute("UPDATE decisions SET status = 'superseded', superseded_by = ?1, updated_at = ?2 WHERE id = ?3", params![d.id, now, old])?;
            }
            conn.execute("UPDATE decisions SET status = 'active', superseded_by = NULL, updated_at = ?1 WHERE id = ?2", params![now, d.id])?;
            Ok(retired)
        })();
        let retired = match done {
            Ok(r) => {
                conn.execute_batch("COMMIT")?;
                r
            }
            Err(e) => {
                let _ = conn.execute_batch("ROLLBACK");
                return Err(e);
            }
        };
        drop(conn);
        for old in &retired {
            self.retire_decision_memory(old);
        }
        if let Some(active) = self.get_decision_by_id(id)? {
            // A person chose: no session holds the topic any more.
            self.sync_kv_delete(&hold_key(active.project_id.as_deref(), &active.topic));
            self.save_decision_memory(&active);
        }
        Ok(true)
    }

    /// The note that carries a superseded decision to recall stops being returned as a fact in force.
    fn retire_decision_memory(&self, decision_id: &str) {
        let _ = self.conn().execute(
            "UPDATE memories SET status = 'superseded', updated_at = ?1
             WHERE json_extract(metadata, '$.decision_id') = ?2 AND status IN ('active', 'pinned', 'stale', 'changed')",
            params![Utc::now().to_rfc3339(), decision_id],
        );
    }

    /// Carries a decision in force to recall as a Tier 2 verified note (once per decision).
    fn save_decision_memory(&self, d: &Decision) {
        let exists = self
            .conn()
            .query_row("SELECT 1 FROM memories WHERE json_extract(metadata, '$.decision_id') = ?1", params![d.id], |_| Ok(()))
            .is_ok();
        if exists {
            let _ = self.conn().execute(
                "UPDATE memories SET status = 'active', updated_at = ?1 WHERE json_extract(metadata, '$.decision_id') = ?2 AND status = 'superseded'",
                params![Utc::now().to_rfc3339(), d.id],
            );
            return;
        }
        let memory_summary = format!("Decision ({}): {}", d.topic, d.decision);
        let mut memory_content = format!("### Architectural Decision: {}\n\n**Decision**: {}\n\n**Rationale**: {}\n", d.topic, d.decision, d.reason);
        if let Some(dissent_text) = &d.dissent {
            memory_content.push_str(&format!("\n**Preserved Dissent**: {}\n", dissent_text));
        }
        let now = Utc::now();
        // Nothing checked an agent's decision: it is its claim, recalled with its name, not a verified fact.
        let by_person = is_person_author(&d.agent);
        let tier = if by_person { TrustTier::Verified } else { TrustTier::AgentClaim };
        let mut mem = Memory {
            id: format!("mem-{}", Uuid::new_v4().simple()),
            scope: if d.project_id.is_some() { MemoryScope::Project } else { MemoryScope::Global },
            project_id: d.project_id.clone(),
            memory_type: MemoryType::Decision,
            content: memory_content,
            summary: memory_summary,
            confidence: if by_person { 0.98 } else { 0.7 },
            importance: 0.95,
            freshness: 1.0,
            status: MemoryStatus::Active,
            source_kind: MemorySourceKind::Agent,
            version: Some(1),
            created_at: now,
            updated_at: now,
            last_recalled_at: None,
            tags: vec!["decision".to_string(), d.topic.clone()],
            entities: d.symbols.clone(),
            metadata: serde_json::json!({
                "decision_id": d.id,
                "trust_tier": tier.as_u8(),
                "saved_by": d.agent,
                "agent": d.agent,
                "alternatives": d.alternatives,
            }),
        };
        mem.set_trust_tier(tier);
        let _ = self.save_memory(&mem);
    }

    /// Remembers the hashes of the symbols a decision is about, on the memory that carries the decision to recall. PostCommit then
    /// marks that memory `changed` when one of the symbols changes, wherever it lives (no file link is needed).
    pub fn set_decision_symbol_hashes(&self, decision_id: &str, hashes: &serde_json::Map<String, serde_json::Value>) -> Result<bool> {
        if hashes.is_empty() {
            return Ok(false);
        }
        let found: Option<(String, String)> = self
            .conn()
            .query_row(
                "SELECT id, metadata FROM memories WHERE json_extract(metadata, '$.decision_id') = ?1 LIMIT 1",
                params![decision_id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .ok();
        let Some((id, raw)) = found else { return Ok(false) };
        let mut meta: serde_json::Value = serde_json::from_str(&raw).unwrap_or_else(|_| serde_json::json!({}));
        meta["symbol_hashes"] = serde_json::Value::Object(hashes.clone());
        self.conn().execute("UPDATE memories SET metadata = ?1 WHERE id = ?2", params![meta.to_string(), id])?;
        Ok(true)
    }

    /// Fetches the active decision for a topic along with full historical decisions and dissent.
    pub fn get_decision(
        &self,
        project_id: Option<&str>,
        topic: &str,
    ) -> Result<DecisionQueryResult> {
        let conn = self.conn();
        let clean_topic = topic.trim();

        // 1. Fetch active decision
        let mut active_stmt = conn.prepare(
            "SELECT id, project_id, topic, decision, reason, alternatives, dissent, agent,
                    symbols, evidence, status, superseded_by, created_at, updated_at
             FROM decisions
             WHERE (project_id IS ?1 OR project_id IS NULL OR ?1 IS NULL)
               AND LOWER(TRIM(topic)) = LOWER(TRIM(?2))
               AND status = 'active'
             ORDER BY created_at DESC
             LIMIT 1",
        )?;

        let active: Option<Decision> = active_stmt
            .query_row(params![project_id, clean_topic], Self::row_to_decision)
            .ok();

        // 2. Fetch history (superseded or deprecated decisions for topic)
        let mut hist_stmt = conn.prepare(
            "SELECT id, project_id, topic, decision, reason, alternatives, dissent, agent,
                    symbols, evidence, status, superseded_by, created_at, updated_at
             FROM decisions
             WHERE (project_id IS ?1 OR project_id IS NULL OR ?1 IS NULL)
               AND LOWER(TRIM(topic)) = LOWER(TRIM(?2))
               AND status != 'active'
             ORDER BY created_at DESC",
        )?;

        let history = hist_stmt
            .query_map(params![project_id, clean_topic], Self::row_to_decision)?
            .collect::<std::result::Result<Vec<_>, _>>()?;

        Ok(DecisionQueryResult {
            topic: clean_topic.to_string(),
            active,
            history,
        })
    }

    /// Lists decisions filtered by project and optional status.
    pub fn list_decisions(
        &self,
        project_id: Option<&str>,
        status: Option<DecisionStatus>,
        limit: usize,
    ) -> Result<Vec<Decision>> {
        let conn = self.conn();
        let status_str = status.map(|s| s.to_string());

        let mut stmt = conn.prepare(
            "SELECT id, project_id, topic, decision, reason, alternatives, dissent, agent,
                    symbols, evidence, status, superseded_by, created_at, updated_at
             FROM decisions
             WHERE (?1 IS NULL OR project_id = ?1)
               AND (?2 IS NULL OR status = ?2)
             ORDER BY updated_at DESC
             LIMIT ?3",
        )?;

        let decisions = stmt
            .query_map(
                params![project_id, status_str, limit as i64],
                Self::row_to_decision,
            )?
            .collect::<std::result::Result<Vec<_>, _>>()?;

        Ok(decisions)
    }

    /// Fetches one decision by id (used by delta sync; topic queries live in
    /// [`Database::get_decision`]).
    pub fn get_decision_by_id(&self, id: &str) -> Result<Option<Decision>> {
        let conn = self.conn();
        let mut stmt = conn.prepare(
            "SELECT id, project_id, topic, decision, reason, alternatives, dissent, agent,
                    symbols, evidence, status, superseded_by, created_at, updated_at
             FROM decisions WHERE id = ?1",
        )?;
        let mut rows = stmt.query(params![id])?;
        if let Some(row) = rows.next()? {
            Ok(Some(Self::row_to_decision(row)?))
        } else {
            Ok(None)
        }
    }

    /// Upserts one decision by id without touching the supersede chain.
    /// Sync apply path only; human writes go through [`Database::record_decision`].
    pub fn save_decision_direct(&self, d: &Decision) -> Result<()> {
        let conn = self.conn();
        conn.execute(
            "INSERT INTO decisions (
                id, project_id, topic, decision, reason, alternatives, dissent, agent,
                symbols, evidence, status, superseded_by, created_at, updated_at
             ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13, ?14)
             ON CONFLICT(id) DO UPDATE SET
                project_id = excluded.project_id,
                topic = excluded.topic,
                decision = excluded.decision,
                reason = excluded.reason,
                alternatives = excluded.alternatives,
                dissent = excluded.dissent,
                agent = excluded.agent,
                symbols = excluded.symbols,
                evidence = excluded.evidence,
                status = excluded.status,
                superseded_by = excluded.superseded_by,
                updated_at = excluded.updated_at",
            params![
                d.id,
                d.project_id,
                d.topic,
                d.decision,
                d.reason,
                serde_json::to_string(&d.alternatives)?,
                d.dissent,
                d.agent,
                serde_json::to_string(&d.symbols)?,
                serde_json::to_string(&d.evidence)?,
                d.status.to_string(),
                d.superseded_by,
                d.created_at.to_rfc3339(),
                d.updated_at.to_rfc3339(),
            ],
        )?;
        drop(conn);
        if d.status == DecisionStatus::Superseded {
            self.retire_decision_memory(&d.id);
        }
        Ok(())
    }

    pub(crate) fn row_to_decision(row: &rusqlite::Row) -> rusqlite::Result<Decision> {
        let alts_str: String = row.get(5)?;
        let syms_str: String = row.get(8)?;
        let evid_str: String = row.get(9)?;
        let status_str: String = row.get(10)?;
        let created_str: String = row.get(12)?;
        let updated_str: String = row.get(13)?;

        Ok(Decision {
            id: row.get(0)?,
            project_id: row.get(1)?,
            topic: row.get(2)?,
            decision: row.get(3)?,
            reason: row.get(4)?,
            alternatives: serde_json::from_str(&alts_str).unwrap_or_default(),
            dissent: row.get(6)?,
            agent: row.get(7)?,
            symbols: serde_json::from_str(&syms_str).unwrap_or_default(),
            evidence: serde_json::from_str(&evid_str).unwrap_or_default(),
            status: DecisionStatus::from_str(&status_str).unwrap_or(DecisionStatus::Active),
            superseded_by: row.get(11)?,
            created_at: DateTime::parse_from_rfc3339(&created_str)
                .map(|d| d.with_timezone(&Utc))
                .unwrap_or_else(|_| Utc::now()),
            updated_at: DateTime::parse_from_rfc3339(&updated_str)
                .map(|d| d.with_timezone(&Utc))
                .unwrap_or_else(|_| Utc::now()),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_agents_decision_is_an_unverified_claim_and_a_persons_is_not() {
        use crate::verify::{DecayVerifier, Verifier, VerifyStatus};
        let db = Database::open_in_memory().unwrap();
        for (topic, agent) in [("by-agent", "codex"), ("by-person", "human")] {
            db.record_decision(DecisionRecordArgs {
                project_id: None, topic, decision: "d", reason: "r", alternatives: &[], dissent: None, agent, symbols: &[], evidence: &[],
            })
            .unwrap();
        }
        let notes = db.list_memories(None, None, None, 10).unwrap();
        let note = |topic: &str| notes.iter().find(|m| m.summary.contains(topic)).unwrap();
        assert_eq!(note("by-agent").trust_tier(), TrustTier::AgentClaim);
        assert_eq!(note("by-agent").metadata["saved_by"], "codex");
        assert_eq!(DecayVerifier.verify(note("by-agent")), VerifyStatus::Unverifiable);
        assert_eq!(note("by-person").trust_tier(), TrustTier::Verified);
        assert_eq!(DecayVerifier.verify(note("by-person")), VerifyStatus::Verified);
    }

    #[test]
    fn test_record_and_supersede_decision() {
        let db = Database::open_in_memory().expect("in-memory db open");

        // Record first decision
        let d1 = db
            .record_decision(DecisionRecordArgs {
                project_id: Some("proj-test"),
                topic: "authentication",
                decision: "Use HTTP-only JWT cookies",
                reason: "Mitigates XSS attack vector",
                alternatives: &["Server-side sessions".to_string()],
                dissent: Some("Cookie size overhead with complex claims"),
                agent: "claude-code",
                symbols: &["auth::jwt".to_string()],
                evidence: &["SEC-ADR-01".to_string()],
            })
            .expect("record d1");

        assert_eq!(d1.status, DecisionStatus::Active);
        assert_eq!(d1.topic, "authentication");
        assert!(d1.dissent.is_some());

        // Query active decision
        let query1 = db
            .get_decision(Some("proj-test"), "authentication")
            .expect("get_decision");
        assert!(query1.active.is_some());
        assert_eq!(query1.active.unwrap().id, d1.id);
        assert_eq!(query1.history.len(), 0);

        // Record second decision on same topic (superseding d1)
        let d2 = db
            .record_decision(DecisionRecordArgs {
                project_id: Some("proj-test"),
                topic: "authentication",
                decision: "Use JWT in HTTP-only cookies with refresh token rotation",
                reason: "Adds rotation to limit blast radius of stolen tokens",
                alternatives: &["OAuth2 PKCE".to_string()],
                dissent: Some("Increased DB writes for token rotation tracking"),
                agent: "antigravity",
                symbols: &["auth::jwt".to_string(), "auth::refresh".to_string()],
                evidence: &["SEC-ADR-02".to_string()],
            })
            .expect("record d2");

        assert_eq!(d2.status, DecisionStatus::Active);

        // Query decision again: active is d2, history contains d1
        let query2 = db
            .get_decision(Some("proj-test"), "authentication")
            .expect("get_decision 2");
        let active2 = query2.active.expect("active decision must exist");
        assert_eq!(active2.id, d2.id);
        assert_eq!(
            active2.decision,
            "Use JWT in HTTP-only cookies with refresh token rotation"
        );

        assert_eq!(query2.history.len(), 1);
        let prior = &query2.history[0];
        assert_eq!(prior.id, d1.id);
        assert_eq!(prior.status, DecisionStatus::Superseded);
        assert_eq!(prior.superseded_by.as_deref(), Some(d2.id.as_str()));
        assert_eq!(
            prior.dissent.as_deref(),
            Some("Cookie size overhead with complex claims")
        );
    }

    fn rec(db: &Database, agent: &str, topic: &str, decision: &str) -> Decision {
        db.record_decision(DecisionRecordArgs {
            project_id: Some("p"), topic, decision, reason: "r", alternatives: &[], dissent: None, agent, symbols: &[], evidence: &[],
        })
        .unwrap()
    }

    fn rec_via(db: &Database, conn: Option<&str>, agent: &str, topic: &str, decision: &str) -> Decision {
        db.record_decision_held(
            DecisionRecordArgs { project_id: Some("p"), topic, decision, reason: "r", alternatives: &[], dissent: None, agent, symbols: &[], evidence: &[] },
            conn,
        )
        .unwrap()
    }

    fn active_on(db: &Database, topic: &str) -> Option<String> {
        db.get_decision(Some("p"), topic).unwrap().active.map(|d| d.decision)
    }

    fn overrides(db: &Database) -> Vec<ReviewProposal> {
        db.list_pending_proposals(Some("p")).unwrap().into_iter().filter(|p| p.proposal_type == "decision_override").collect()
    }

    #[test]
    fn a_live_sessions_topic_does_not_flip_under_it_another_agent_files_a_proposal() {
        let db = Database::open_in_memory().unwrap();
        let mine = rec_via(&db, Some("conn-a"), "claude", "auth", "Use server sessions");
        assert_eq!(db.topic_hold(Some("p"), "auth").map(|h| h.conn), Some("conn-a".to_string()));
        let theirs = rec_via(&db, Some("conn-b"), "codex", "auth", "Use JWT");
        assert_eq!(theirs.status, DecisionStatus::Superseded);
        assert_eq!(theirs.superseded_by.as_deref(), Some(mine.id.as_str()));
        assert_eq!(active_on(&db, "auth").as_deref(), Some("Use server sessions"), "no silent flip");
        assert_eq!(decision_memory_status(&db, &theirs.id), None, "a proposal is not recalled as a fact");
        let p = overrides(&db);
        assert_eq!(p.len(), 1);
        assert!(p[0].description.contains("claude's live session holds this topic"), "{}", p[0].description);
        // the same agent's shell is not the holder either
        let shell = rec_via(&db, None, "claude", "auth", "Use cookies");
        assert_eq!(shell.status, DecisionStatus::Superseded);
        // the holder changes its own mind freely and keeps the hold
        let again = rec_via(&db, Some("conn-a"), "claude", "auth", "Use JWT after all");
        assert_eq!(again.status, DecisionStatus::Active);
        assert_eq!(db.topic_hold(Some("p"), "auth").map(|h| h.decision_id), Some(again.id));
    }

    #[test]
    fn a_hold_ends_when_the_session_closes_goes_quiet_or_a_person_decides() {
        let db = Database::open_in_memory().unwrap();
        // closed connection
        rec_via(&db, Some("conn-a"), "claude", "auth", "A");
        db.release_holds(Some("conn-a"), None);
        assert_eq!(rec_via(&db, Some("conn-b"), "codex", "auth", "B").status, DecisionStatus::Active);
        // ended session (the hook linked the hold to it)
        rec_via(&db, Some("conn-a"), "claude", "cache", "Redis");
        db.link_hold(Some("p"), "cache", "claude-code", "s-1");
        assert_eq!(db.topic_hold(Some("p"), "cache").and_then(|h| h.session), Some("s-1".to_string()));
        db.release_holds(None, Some("s-1"));
        assert_eq!(rec_via(&db, Some("conn-b"), "codex", "cache", "Memcached").status, DecisionStatus::Active);
        // silence longer than HOLD_IDLE_SECS
        let held = rec_via(&db, Some("conn-a"), "claude", "queue", "SQS");
        let stale = TopicHold { conn: "conn-a".into(), agent: "claude".into(), decision_id: held.id, session: None, at: Utc::now().timestamp() - HOLD_IDLE_SECS - 5 };
        db.sync_kv_set(&hold_key(Some("p"), "queue"), &serde_json::to_string(&stale).unwrap());
        assert!(db.topic_hold(Some("p"), "queue").is_none());
        assert_eq!(rec_via(&db, Some("conn-b"), "codex", "queue", "Kafka").status, DecisionStatus::Active);
        // ...but a recent MCP call keeps it
        let held = rec_via(&db, Some("conn-b"), "codex", "queue", "Kafka 2");
        let old = TopicHold { conn: "conn-b".into(), agent: "codex".into(), decision_id: held.id, session: None, at: Utc::now().timestamp() - HOLD_IDLE_SECS - 5 };
        db.sync_kv_set(&hold_key(Some("p"), "queue"), &serde_json::to_string(&old).unwrap());
        db.mcp_seen("conn-b");
        assert_eq!(rec_via(&db, Some("conn-a"), "claude", "queue", "SQS").status, DecisionStatus::Superseded);
        // a person always goes in force and frees the topic
        let person = rec_via(&db, None, "human", "queue", "Use NATS");
        assert_eq!(person.status, DecisionStatus::Active);
        assert!(db.topic_hold(Some("p"), "queue").is_none());
    }

    #[test]
    fn approving_a_proposal_on_a_held_topic_puts_it_in_force_and_frees_the_topic() {
        let db = Database::open_in_memory().unwrap();
        rec_via(&db, Some("conn-a"), "claude", "auth", "Use server sessions");
        rec_via(&db, Some("conn-b"), "codex", "auth", "Use JWT");
        let p = overrides(&db);
        assert!(db.decide_proposal(&p[0].id, true).unwrap());
        assert_eq!(active_on(&db, "auth").as_deref(), Some("Use JWT"));
        assert!(db.topic_hold(Some("p"), "auth").is_none());
    }

    fn decision_memory_status(db: &Database, decision_id: &str) -> Option<String> {
        db.conn()
            .query_row("SELECT status FROM memories WHERE json_extract(metadata, '$.decision_id') = ?1", params![decision_id], |r| r.get(0))
            .ok()
    }

    #[test]
    fn an_agent_cannot_overturn_a_persons_decision_it_files_a_proposal_instead() {
        let db = Database::open_in_memory().unwrap();
        let person = rec(&db, "human", "auth", "Use server sessions");
        let agent = rec(&db, "codex", "auth", "Use JWT");
        assert_eq!(agent.status, DecisionStatus::Superseded, "the agent's decision is not in force");
        assert_eq!(agent.superseded_by.as_deref(), Some(person.id.as_str()), "it points at the person's decision that stands");
        let now = db.get_decision(Some("p"), "auth").unwrap();
        assert_eq!(now.active.as_ref().map(|d| d.id.as_str()), Some(person.id.as_str()), "the person's decision stays in force");
        assert_eq!(decision_memory_status(&db, &agent.id), None, "an overruled decision is never recalled as a verified fact");
        let pending: Vec<_> = db.list_pending_proposals(Some("p")).unwrap().into_iter().filter(|p| p.proposal_type == "decision_override").collect();
        assert_eq!(pending.len(), 1);
        assert_eq!(pending[0].target_id, agent.id);
        assert!(pending[0].description.contains("Use JWT") && pending[0].description.contains("Use server sessions"), "{}", pending[0].description);

        // a person approves: the agent's decision comes into force and the person's is superseded by it
        assert!(db.decide_proposal(&pending[0].id, true).unwrap());
        let now = db.get_decision(Some("p"), "auth").unwrap();
        assert_eq!(now.active.as_ref().map(|d| d.id.as_str()), Some(agent.id.as_str()));
        let old = db.get_decision_by_id(&person.id).unwrap().unwrap();
        assert_eq!((old.status, old.superseded_by.as_deref()), (DecisionStatus::Superseded, Some(agent.id.as_str())));
        assert_eq!(decision_memory_status(&db, &agent.id).as_deref(), Some("active"), "approved: now recalled");
        assert_eq!(decision_memory_status(&db, &person.id).as_deref(), Some("superseded"), "the replaced decision is no longer recalled as in force");
    }

    #[test]
    fn a_rejected_override_leaves_the_persons_decision_in_force() {
        let db = Database::open_in_memory().unwrap();
        let person = rec(&db, "room", "db", "SQLite");
        let agent = rec(&db, "claude", "db", "Postgres");
        let p = db.list_pending_proposals(Some("p")).unwrap().into_iter().find(|p| p.target_id == agent.id).unwrap();
        assert!(db.decide_proposal(&p.id, false).unwrap());
        assert_eq!(db.get_decision(Some("p"), "db").unwrap().active.map(|d| d.id), Some(person.id), "a plan the person approved in a room counts as theirs");
        assert_eq!(db.get_decision_by_id(&agent.id).unwrap().unwrap().status, DecisionStatus::Superseded);
    }

    #[test]
    fn agents_still_supersede_agents_and_a_person_supersedes_anyone() {
        let db = Database::open_in_memory().unwrap();
        let a = rec(&db, "claude", "cache", "Redis");
        let b = rec(&db, "codex", "cache", "In-process LRU");
        assert_eq!(b.status, DecisionStatus::Active);
        assert_eq!(decision_memory_status(&db, &a.id).as_deref(), Some("superseded"));
        let h = rec(&db, "human", "cache", "No cache yet");
        assert_eq!(h.status, DecisionStatus::Active);
        let h2 = rec(&db, "human", "cache", "Redis after all");
        assert_eq!(db.get_decision(Some("p"), "cache").unwrap().active.map(|d| d.id), Some(h2.id));
        assert!(db.list_pending_proposals(Some("p")).unwrap().iter().all(|p| p.proposal_type != "decision_override"), "nothing to approve here");
        assert_eq!(db.get_decision_by_id(&h.id).unwrap().unwrap().superseded_by.as_deref(), Some(db.get_decision(Some("p"), "cache").unwrap().active.unwrap().id.as_str()));
    }

    #[test]
    fn recording_a_decision_supersedes_every_active_one_on_the_topic() {
        // two computers can each leave one active (sync keeps both for a person to pick); recording one must retire all the others
        let db = Database::open_in_memory().unwrap();
        let mut twin = rec(&db, "claude", "queue", "SQS");
        twin.id = "dec-from-other-computer".into();
        twin.decision = "NATS".into();
        db.save_decision_direct(&twin).unwrap();
        let chosen = rec(&db, "human", "queue", "SQS");
        let actives = db.list_decisions(Some("p"), Some(DecisionStatus::Active), 100).unwrap();
        assert_eq!(actives.iter().filter(|d| d.topic == "queue").map(|d| d.id.clone()).collect::<Vec<_>>(), vec![chosen.id]);
    }

    #[test]
    fn agents_recording_one_topic_at_the_same_moment_leave_exactly_one_in_force() {
        let path = std::env::temp_dir().join(format!("am-decision-race-{}.db", Uuid::new_v4().simple()));
        Database::open(&path).unwrap();
        for round in 0..20 {
            let topic = format!("topic-{round}");
            let writers: Vec<_> = (0..4)
                .map(|i| {
                    let (path, topic) = (path.clone(), topic.clone());
                    std::thread::spawn(move || {
                        let db = Database::open(&path).unwrap();
                        let (agent, decision) = (format!("agent{i}"), format!("choice {i}"));
                        db.record_decision(DecisionRecordArgs {
                            project_id: Some("p"), topic: &topic, decision: &decision, reason: "r", alternatives: &[], dissent: None, agent: &agent, symbols: &[], evidence: &[],
                        })
                        .unwrap();
                    })
                })
                .collect();
            for w in writers {
                w.join().unwrap();
            }
            let db = Database::open(&path).unwrap();
            let all: Vec<_> = db.list_decisions(Some("p"), None, 1000).unwrap().into_iter().filter(|d| d.topic == topic).collect();
            assert_eq!(all.len(), 4);
            assert_eq!(all.iter().filter(|d| d.status == DecisionStatus::Active).count(), 1, "round {round}: {all:?}");
        }
        for ext in ["", "-wal", "-shm"] {
            let _ = std::fs::remove_file(format!("{}{ext}", path.display()));
        }
    }
}
