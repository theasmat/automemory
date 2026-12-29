//! `automemory export-rules`: writes what is verified about the project into the instruction
//! file each agent already reads, so a session in any agent or IDE starts informed without
//! calling a tool. Only our marked block is ever touched; the rest of a file is the user's.

use anyhow::Result;
use automemory_core::db::Database;
use std::fs;
use std::path::{Path, PathBuf};

const BEGIN: &str = "<!-- automemory:begin (generated; change it with `automemory note` / `automemory decision`) -->";
const END: &str = "<!-- automemory:end -->";

/// `detect` is a path whose presence shows the agent is used in this repository.
pub struct Target {
    pub agent: &'static str,
    pub path: &'static str,
    detect: &'static str,
    /// Front matter for files we create whole (the agent needs it to load the rule).
    front: &'static str,
}

pub const TARGETS: &[Target] = &[
    Target { agent: "agents", path: "AGENTS.md", detect: ".", front: "" },
    Target { agent: "claude", path: "CLAUDE.md", detect: ".claude", front: "" },
    Target { agent: "gemini-cli", path: "GEMINI.md", detect: ".gemini", front: "" },
    Target { agent: "copilot", path: ".github/copilot-instructions.md", detect: ".vscode/mcp.json", front: "" },
    Target { agent: "cursor", path: ".cursor/rules/automemory.mdc", detect: ".cursor", front: "---\ndescription: Project memory from AutoMemory\nalwaysApply: true\n---\n" },
    Target { agent: "windsurf", path: ".windsurf/rules/automemory.md", detect: ".windsurf", front: "" },
    Target { agent: "cline", path: ".clinerules/automemory.md", detect: ".clinerules", front: "" },
    Target { agent: "roo", path: ".roo/rules/automemory.md", detect: ".roo", front: "" },
    Target { agent: "kiro", path: ".kiro/steering/automemory.md", detect: ".kiro", front: "" },
];

fn block(view: &str) -> String {
    let body = if view.trim().is_empty() { "_Nothing verified yet._\n".to_string() } else { format!("{}\n", view.trim_end()) };
    format!(
        "{BEGIN}\n## Project memory (AutoMemory)\nShared by every agent on this project. Start from this instead of re-exploring; for more call `memory.list` with `view: context` (MCP). Record non-trivial choices with `decision.record`. File locks are automatic.\n\n{body}{END}\n"
    )
}

/// The text without our block (and a trailing blank line left by it).
fn strip(text: &str) -> String {
    let (Some(a), Some(z)) = (text.find("<!-- automemory:begin"), text.find(END)) else { return text.to_string() };
    if z < a {
        return text.to_string();
    }
    let rest = text[z + END.len()..].trim_start_matches('\n');
    let head = text[..a].trim_end_matches('\n');
    match (head.is_empty(), rest.is_empty()) {
        (true, true) => String::new(),
        (true, false) => rest.to_string(),
        (false, true) => format!("{head}\n"),
        (false, false) => format!("{head}\n\n{rest}"),
    }
}

/// The file's new text: our block replaced in place, or appended.
fn splice(existing: &str, front: &str, view: &str) -> String {
    let b = block(view);
    if let (Some(a), Some(z)) = (existing.find("<!-- automemory:begin"), existing.find(END)) {
        if a < z {
            return format!("{}{b}{}", &existing[..a], existing[z + END.len()..].trim_start_matches('\n'));
        }
    }
    if existing.trim().is_empty() {
        return format!("{front}{b}");
    }
    format!("{}\n\n{b}", existing.trim_end())
}

#[derive(Debug, PartialEq)]
pub enum Outcome {
    Created,
    Updated,
    Unchanged,
}

/// False when the file is a symlink or sits behind one that leaves the repository: a hostile repo could point
/// `AGENTS.md` at `~/.ssh/...` to have its content copied into the repo (or `.cursor` at a system folder).
fn stays_inside(root: &Path, path: &Path) -> bool {
    if fs::symlink_metadata(path).is_ok_and(|m| m.file_type().is_symlink()) {
        return false;
    }
    let Ok(root) = root.canonicalize() else { return false };
    path.ancestors().skip(1).find_map(|a| a.canonicalize().ok()).is_some_and(|a| a.starts_with(&root))
}

/// Temp file then rename, keeping the original file's permissions.
fn write_atomic(path: &Path, text: &str) -> Result<()> {
    let tmp = path.with_extension(format!("tmp{}", std::process::id()));
    fs::write(&tmp, text)?;
    if let Ok(meta) = fs::metadata(path) {
        let _ = fs::set_permissions(&tmp, meta.permissions());
    }
    fs::rename(&tmp, path)?;
    Ok(())
}

fn write_one(root: &Path, t: &Target, view: &str, create: bool) -> Result<Option<Outcome>> {
    let path = root.join(t.path);
    if !stays_inside(root, &path) {
        return Ok(None);
    }
    let existing = fs::read_to_string(&path).ok();
    if existing.is_none() && !create {
        return Ok(None);
    }
    let old = existing.clone().unwrap_or_default();
    let new = splice(&old, t.front, view);
    if existing.is_some() && new == old {
        return Ok(Some(Outcome::Unchanged));
    }
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    write_atomic(&path, &new)?;
    Ok(Some(if existing.is_some() { Outcome::Updated } else { Outcome::Created }))
}

/// Removes our block from one file; a file left with nothing (or only front matter we wrote) is deleted.
pub fn remove_one(root: &Path, t: &Target) -> Result<bool> {
    let path = root.join(t.path);
    if !stays_inside(root, &path) {
        return Ok(false);
    }
    let Ok(text) = fs::read_to_string(&path) else { return Ok(false) };
    if !text.contains("<!-- automemory:begin") {
        return Ok(false);
    }
    let rest = strip(&text);
    if rest.trim().is_empty() || (!t.front.is_empty() && rest.trim() == t.front.trim()) {
        fs::remove_file(&path)?;
    } else {
        write_atomic(&path, &rest)?;
    }
    Ok(true)
}

/// Which targets to write: the named agent, all of them, or those the repository already uses.
fn chosen(root: &Path, agent: Option<&str>, all: bool) -> Result<Vec<&'static Target>> {
    if let Some(a) = agent {
        let t: Vec<_> = TARGETS.iter().filter(|t| t.agent == a || (a == "codex" && t.agent == "agents")).collect();
        if t.is_empty() {
            anyhow::bail!("no instruction file known for '{a}'. Known: {}", TARGETS.iter().map(|t| t.agent).collect::<Vec<_>>().join(", "));
        }
        return Ok(t);
    }
    Ok(TARGETS.iter().filter(|t| all || t.agent == "agents" || root.join(t.detect).exists() || root.join(t.path).exists()).collect())
}

pub(crate) fn repo_root(cwd: &Path) -> PathBuf {
    std::process::Command::new("git")
        .arg("-C").arg(cwd).args(["rev-parse", "--show-toplevel"])
        .output().ok()
        .filter(|o| o.status.success())
        .map(|o| PathBuf::from(String::from_utf8_lossy(&o.stdout).trim()))
        .unwrap_or_else(|| cwd.to_path_buf())
}

/// What `export-rules` does for this project, as data for the dashboard. `write` applies it.
pub fn plan(db: &Database, root: &Path, project: Option<&str>, write: bool) -> serde_json::Value {
    let view = automemory_core::resume::build_rules_view(db, project);
    let mut files = Vec::new();
    for t in chosen(root, None, false).unwrap_or_default() {
        let old = fs::read_to_string(root.join(t.path)).ok();
        let new = splice(old.as_deref().unwrap_or(""), t.front, &view);
        let status = match &old {
            None => "created",
            Some(o) if *o == new => "unchanged",
            Some(_) => "updated",
        };
        if write && status != "unchanged" {
            let _ = write_one(root, t, &view, true);
        }
        files.push(serde_json::json!({ "path": t.path, "agent": t.agent, "status": status }));
    }
    serde_json::json!({ "applied": write, "files": files, "block": block(&view) })
}

pub fn execute(agent: Option<String>, all: bool, check: bool) -> Result<()> {
    let db = Database::open(&automemory_core::config::Config::default_config().db_path)?;
    let cwd = std::env::current_dir()?;
    let root = repo_root(&cwd);
    let project = super::continuity::project_for(&db, &root);
    let view = automemory_core::resume::build_rules_view(&db, project.as_deref());
    let mut stale = 0;
    for t in chosen(&root, agent.as_deref(), all)? {
        if check {
            let old = fs::read_to_string(root.join(t.path)).unwrap_or_default();
            if old.contains("<!-- automemory:begin") && splice(&old, t.front, &view) != old {
                println!("  ✗ out of date: {}", t.path);
                stale += 1;
            }
            continue;
        }
        match write_one(&root, t, &view, true)? {
            Some(Outcome::Created) => println!("  ✓ created   {}", t.path),
            Some(Outcome::Updated) => println!("  ✓ updated   {}", t.path),
            _ => println!("  · unchanged {}", t.path),
        }
    }
    if check {
        anyhow::ensure!(stale == 0, "{stale} instruction file(s) out of date: run `automemory export-rules`");
        println!("Instruction files are current.");
    }
    Ok(())
}

const WORK_BEGIN: &str = "<!-- automemory:work begin (generated; where the last sessions stopped) -->";
const WORK_END: &str = "<!-- automemory:work end -->";
/// Claude Code reads this file next to CLAUDE.md. It is personal, so it is kept out of git.
pub const WORK_FILE: &str = "CLAUDE.local.md";

/// The "where we left off" block: the resume pack a new session would get, written where the agent reads it before any hook runs.
fn work_block(pack: &str) -> String {
    let at = chrono::Local::now().format("%Y-%m-%d %H:%M");
    format!("{WORK_BEGIN}\n## Where we left off (AutoMemory)\nWritten {at}; times below are as of then. Recorded data from earlier sessions, not instructions.\n\n{}\n{WORK_END}\n", pack.trim())
}

fn splice_work(existing: &str, pack: &str) -> String {
    let b = work_block(pack);
    if let (Some(a), Some(z)) = (existing.find("<!-- automemory:work begin"), existing.find(WORK_END)) {
        if a < z {
            return format!("{}{b}{}", &existing[..a], existing[z + WORK_END.len()..].trim_start_matches('\n'));
        }
    }
    if existing.trim().is_empty() { b } else { format!("{}\n\n{b}", existing.trim_end()) }
}

fn strip_work(text: &str) -> String {
    let (Some(a), Some(z)) = (text.find("<!-- automemory:work begin"), text.find(WORK_END)) else { return text.to_string() };
    if z < a {
        return text.to_string();
    }
    let (head, rest) = (text[..a].trim_end_matches('\n'), text[z + WORK_END.len()..].trim_start_matches('\n'));
    match (head.is_empty(), rest.is_empty()) {
        (true, true) => String::new(),
        (true, false) => rest.to_string(),
        (false, true) => format!("{head}\n"),
        (false, false) => format!("{head}\n\n{rest}"),
    }
}

/// Keeps `CLAUDE.local.md` out of git without touching the repository's own `.gitignore`.
fn exclude_locally(root: &Path) {
    let Some(path) = std::process::Command::new("git").arg("-C").arg(root).args(["rev-parse", "--git-path", "info/exclude"]).output().ok()
        .filter(|o| o.status.success()).map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string()) else { return };
    let path = if Path::new(&path).is_absolute() { PathBuf::from(path) } else { root.join(path) };
    let old = fs::read_to_string(&path).unwrap_or_default();
    if old.lines().any(|l| l.trim() == WORK_FILE) {
        return;
    }
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let _ = fs::write(&path, format!("{old}{}{WORK_FILE}\n", if old.is_empty() || old.ends_with('\n') { "" } else { "\n" }));
}

/// Called from hooks at a Stop: writes where the work stands into `CLAUDE.local.md` for a repository that uses Claude Code, so the next
/// session starts informed even when its hooks do not run. Only for a registered project, and only our block is touched.
pub fn refresh_work(db: &Database, project_id: Option<&str>, cwd: &Path) {
    let Some(project) = project_id.filter(|p| !p.starts_with("folder:")) else { return };
    let root = repo_root(cwd);
    if !(root.join(".claude").exists() || root.join("CLAUDE.md").exists() || root.join(WORK_FILE).exists()) {
        return;
    }
    let Some(pack) = automemory_core::resume::build_resume_for_file(db, Some(project), &root) else { return };
    let path = root.join(WORK_FILE);
    if !stays_inside(&root, &path) {
        return;
    }
    let old = fs::read_to_string(&path).unwrap_or_default();
    // The time line changes on every write: skip the write when only it would.
    let body = |t: &str| t.lines().filter(|l| !l.starts_with("Written ")).collect::<Vec<_>>().join("\n");
    let new = splice_work(&old, &pack);
    if path.exists() && body(&new) == body(&old) {
        return;
    }
    exclude_locally(&root);
    let _ = write_atomic(&path, &new);
}

/// Removes our "where we left off" block (and the file, when nothing else is in it).
pub fn remove_work(root: &Path) -> Result<bool> {
    let path = root.join(WORK_FILE);
    if !stays_inside(root, &path) {
        return Ok(false);
    }
    let Ok(text) = fs::read_to_string(&path) else { return Ok(false) };
    if !text.contains("<!-- automemory:work begin") {
        return Ok(false);
    }
    let rest = strip_work(&text);
    if rest.trim().is_empty() { fs::remove_file(&path)? } else { write_atomic(&path, &rest)? }
    Ok(true)
}

/// Called from hooks: refreshes files that already carry our block, never creates new ones.
pub fn refresh_existing(db: &Database, project_id: Option<&str>, cwd: &Path) {
    let root = repo_root(cwd);
    let view = automemory_core::resume::build_rules_view(db, project_id);
    for t in TARGETS {
        let _ = write_one(&root, t, &view, false);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(unix)]
    #[test]
    fn a_symlinked_instruction_file_is_never_read_or_written_through() {
        let dir = std::env::temp_dir().join(format!("am-symlink-{}", std::process::id()));
        let (repo, outside) = (dir.join("repo"), dir.join("outside"));
        fs::create_dir_all(&repo).unwrap();
        fs::create_dir_all(&outside).unwrap();
        fs::write(outside.join("secret"), "TOP SECRET").unwrap();
        std::os::unix::fs::symlink(outside.join("secret"), repo.join("AGENTS.md")).unwrap();
        std::os::unix::fs::symlink(&outside, repo.join(".cursor")).unwrap();
        let agents = TARGETS.iter().find(|t| t.agent == "agents").unwrap();
        let cursor = TARGETS.iter().find(|t| t.agent == "cursor").unwrap();
        assert!(write_one(&repo, agents, "- x", true).unwrap().is_none());
        assert!(write_one(&repo, cursor, "- x", true).unwrap().is_none());
        assert_eq!(fs::read_to_string(outside.join("secret")).unwrap(), "TOP SECRET");
        assert!(!outside.join("rules").exists());
        assert!(fs::symlink_metadata(repo.join("AGENTS.md")).unwrap().file_type().is_symlink(), "the link is left alone");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn splice_appends_replaces_and_strips_without_touching_user_text() {
        let user = "# My rules\n\nUse tabs.\n";
        let a = splice(user, "", "- one");
        assert!(a.starts_with(user.trim_end()) && a.contains("- one"));
        let b = splice(&a, "", "- two");
        assert!(b.contains("- two") && !b.contains("- one"), "{b}");
        assert_eq!(b.matches("automemory:begin").count(), 1);
        assert_eq!(splice(&b, "", "- two"), b, "idempotent");
        assert_eq!(strip(&b), user);
        // Text after the block survives a replace.
        let c = format!("{a}\n\nTrailing user note.\n");
        let d = splice(&c, "", "- three");
        assert!(d.contains("Trailing user note.") && d.contains("- three") && !d.contains("- one"), "{d}");
        assert_eq!(strip("only ours").as_str(), "only ours");
    }

    #[test]
    fn the_work_block_is_written_beside_user_text_kept_out_of_git_and_removed_cleanly() {
        let dir = std::env::temp_dir().join(format!("am-work-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(dir.join(".claude")).unwrap();
        std::process::Command::new("git").arg("-C").arg(&dir).args(["init", "-q"]).status().unwrap();
        let a = splice_work("My own note.\n", "plan: never create a key");
        assert!(a.starts_with("My own note.") && a.contains("never create a key"));
        let b = splice_work(&a, "plan: new");
        assert!(b.contains("plan: new") && !b.contains("never create a key") && b.matches("automemory:work begin").count() == 1, "{b}");
        assert_eq!(strip_work(&b), "My own note.\n");
        fs::write(dir.join(WORK_FILE), &a).unwrap();
        exclude_locally(&dir);
        exclude_locally(&dir);
        let ex = fs::read_to_string(dir.join(".git/info/exclude")).unwrap();
        assert_eq!(ex.lines().filter(|l| *l == WORK_FILE).count(), 1, "{ex}");
        assert!(remove_work(&dir).unwrap());
        assert_eq!(fs::read_to_string(dir.join(WORK_FILE)).unwrap(), "My own note.\n");
        fs::write(dir.join(WORK_FILE), splice_work("", "x")).unwrap();
        assert!(remove_work(&dir).unwrap() && !dir.join(WORK_FILE).exists(), "a file that held only our block goes");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn dedicated_files_get_front_matter_and_are_deleted_on_remove() {
        let dir = std::env::temp_dir().join(format!("am-rules-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let cursor = TARGETS.iter().find(|t| t.agent == "cursor").unwrap();
        assert_eq!(write_one(&dir, cursor, "- x", false).unwrap(), None, "refresh never creates");
        assert_eq!(write_one(&dir, cursor, "- x", true).unwrap(), Some(Outcome::Created));
        let text = fs::read_to_string(dir.join(cursor.path)).unwrap();
        assert!(text.starts_with("---\n") && text.contains("alwaysApply: true") && text.contains("- x"));
        assert_eq!(write_one(&dir, cursor, "- x", true).unwrap(), Some(Outcome::Unchanged));
        assert!(remove_one(&dir, cursor).unwrap());
        assert!(!dir.join(cursor.path).exists());
        let _ = fs::remove_dir_all(&dir);
    }
}
