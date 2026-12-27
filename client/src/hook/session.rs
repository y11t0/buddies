//! What the hook remembers from one call to the next, for as long as an agent's
//! session lasts.

use std::collections::{HashMap, HashSet};
use std::fs::{self, File, OpenOptions};
use std::hash::{DefaultHasher, Hash, Hasher};
use std::io::{self, Read, Write};
use std::path::Path;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use super::event::{Dialect, Event};
use crate::api::Told;
use crate::config;

/// A file is asked about again after this long, so lessons recorded meanwhile still arrive.
const RECHECK: u64 = 10 * 60;
/// After a failed call the server is left alone for this long.
const BACKOFF: u64 = 2 * 60;
const KEEP_SESSIONS: Duration = Duration::from_secs(7 * 24 * 60 * 60);
/// The server takes no more ids than this in a list; a longer session sends its latest.
const IDS_SENT: usize = 500;

/// What one agent session was already asked and given, kept as a file of
/// appended lines. The file stays locked while a hook works, so the hooks an
/// agent starts together take turns and none repeats a lesson another just gave.
pub struct Session {
    file: File,
    checked: HashMap<String, u64>,
    /// When each command began, by the id of the tool call.
    began: HashMap<String, u64>,
    /// What the session was given: lessons and others' work.
    pub seen: Vec<String>,
    /// The waiting lessons and messages the session was pointed to, without being given them.
    pub noted: Vec<String>,
    /// The commands that failed, each as the hashes of its words.
    tried: Vec<HashSet<u64>>,
    /// Whether the agent was reminded to record what it finds out.
    pub reminded: bool,
    /// Whether the agent was reminded to claim its task before editing.
    pub claim_reminded: bool,
    failed: u64,
}

impl Session {
    /// Cursor also runs the hooks it finds in Claude Code's settings, in the
    /// same session, so what it was told through its own is kept apart.
    pub fn open(dialect: Dialect, id: &str) -> io::Result<Session> {
        let folder = config::cache()?.join("sessions");
        fs::create_dir_all(&folder)?;
        let plain = |c: char| c.is_ascii_alphanumeric() || c == '-';
        let name: String = id.chars().map(|c| if plain(c) { c } else { '_' }).collect();
        let file = folder.join(match dialect {
            Dialect::Claude => name,
            Dialect::Cursor => format!("cursor-{name}"),
            Dialect::Omp => format!("omp-{name}"),
        });
        if !file.exists() {
            forget_old_sessions(&folder);
        }
        Session::read(&file)
    }

    fn read(path: &Path) -> io::Result<Session> {
        let mut file = OpenOptions::new()
            .create(true)
            .read(true)
            .append(true)
            .open(path)?;
        file.lock()?;
        let mut lines = String::new();
        file.read_to_string(&mut lines)?;

        let mut session = Session {
            file,
            checked: HashMap::new(),
            began: HashMap::new(),
            seen: Vec::new(),
            noted: Vec::new(),
            tried: Vec::new(),
            reminded: false,
            claim_reminded: false,
            failed: 0,
        };
        for line in lines.lines() {
            match line.split_once(' ') {
                Some(("seen", id)) => session.seen.push(id.to_string()),
                Some(("noted", id)) => session.noted.push(id.to_string()),
                Some(("tried", words)) => {
                    let words = words.split(' ').filter_map(|word| word.parse().ok());
                    session.tried.push(words.collect());
                }
                Some(("reminded", _)) => session.reminded = true,
                Some(("claim_reminded", _)) => session.claim_reminded = true,
                Some(("failed", at)) => session.failed = at.parse().unwrap_or(0),
                Some(("began", rest)) => {
                    if let Some((at, id)) = rest.split_once(' ') {
                        session
                            .began
                            .insert(id.to_string(), at.parse().unwrap_or(0));
                    }
                }
                Some(("checked", rest)) => {
                    if let Some((at, file)) = rest.split_once(' ') {
                        let at = at.parse().unwrap_or(0);
                        session.checked.insert(file.to_string(), at);
                    }
                }
                _ => {}
            }
        }
        Ok(session)
    }

    /// When the command of this event began, once it has ended. Claude Code and
    /// Codex run the hook before it too, and the time is kept then; Cursor and
    /// omp say how long it took.
    pub fn began(&mut self, event: &Event) -> io::Result<Option<u64>> {
        if let Some(took) = event.took() {
            return Ok(Some(now().saturating_sub((took / 1000.0).ceil() as u64)));
        }
        let Some(id) = &event.tool_use_id else {
            return Ok(None);
        };
        if event.hook_event_name == "PreToolUse" {
            self.append(format!("began {} {id}\n", now()))?;
            return Ok(None);
        }
        Ok(self.began.get(id).copied())
    }

    pub fn is_due(&self, file: &str) -> bool {
        let last = self.checked.get(file).copied().unwrap_or(0);
        now().saturating_sub(last) >= RECHECK
    }

    pub fn is_backing_off(&self) -> bool {
        now().saturating_sub(self.failed) < BACKOFF
    }

    /// The server gives a few lessons at a time, so only an answer without
    /// lessons settles the files; until then the next touch asks for the rest.
    pub fn note(&mut self, files: &[String], told: &Told) -> io::Result<()> {
        let at = now();
        let settled = if told.lessons.is_empty() { files } else { &[] };
        let checked = settled.iter().map(|file| format!("checked {at} {file}\n"));
        let lessons = told.lessons.iter().map(|lesson| &lesson.id);
        let seen = lessons.chain(told.work.iter().map(|work| &work.id));
        let seen = seen.map(|id| format!("seen {id}\n"));
        let noted = told.waiting.iter();
        let noted = noted.chain(told.messages.iter().map(|message| &message.id));
        let noted = noted.map(|id| format!("noted {id}\n"));
        self.append(checked.chain(seen).chain(noted).collect())
    }

    /// Keep a command that failed, to know it again. In a line of several it is
    /// the last that the agent heard about. A command may hold a secret, so
    /// what is written down is the hashes of its words.
    pub fn note_failed(&mut self, line: &str) -> io::Result<()> {
        let failed = commands(line).pop().filter(|_| !self.reminded);
        let Some(failed) = failed else {
            return Ok(());
        };
        let words: Vec<String> = failed.iter().map(u64::to_string).collect();
        self.append(format!("tried {}\n", words.join(" ")))
    }

    /// Whether one of the commands that worked is one that failed before, as it
    /// was or with words added or left out: `uv run pytest -x` after `pytest`.
    pub fn gets_past(&self, line: &str) -> bool {
        commands(line).iter().any(|worked| {
            let same = |tried: &HashSet<u64>| tried.is_subset(worked) || worked.is_subset(tried);
            self.tried.iter().any(same)
        })
    }

    pub fn note_failure(&mut self) -> io::Result<()> {
        self.append(format!("failed {}\n", now()))
    }

    pub fn note_claim_reminded(&mut self) -> io::Result<()> {
        self.claim_reminded = true;
        self.append(format!("claim_reminded {}\n", now()))
    }

    pub fn append(&mut self, lines: String) -> io::Result<()> {
        self.file.write_all(lines.as_bytes())
    }
}

/// The commands of a line, `cd web && npm test; git status`, each as the hashes
/// of its words. A here-document is a script for the moment, not a command
/// that is run again to see it work, so it is left out with the command it is for.
fn commands(line: &str) -> Vec<HashSet<u64>> {
    let hash = |word: &str| {
        let mut hasher = DefaultHasher::new();
        word.hash(&mut hasher);
        hasher.finish()
    };
    let line = line.replace("&&", ";");
    let mut lines = line.lines();
    let mut found = Vec::new();
    while let Some(line) = lines.next() {
        if let Some((_, end)) = line.split_once("<<") {
            let end = end.split_whitespace().next().unwrap_or_default();
            let end = end.trim_matches(['-', '\'', '"']);
            lines.find(|line| line.trim() == end);
            continue;
        }
        let each = line.split([';', '|']);
        found.extend(each.map(|command| command.split_whitespace().map(hash).collect()));
    }
    found.retain(|words: &HashSet<u64>| !words.is_empty());
    found
}

/// The newest ids, as many as the server takes.
pub fn latest(ids: &[String]) -> &[String] {
    &ids[ids.len().saturating_sub(IDS_SENT)..]
}

fn forget_old_sessions(folder: &Path) {
    let Ok(entries) = fs::read_dir(folder) else {
        return;
    };
    for entry in entries.flatten() {
        let age = entry.metadata().and_then(|meta| meta.modified());
        let age = age.ok().and_then(|at| at.elapsed().ok());
        if age.is_some_and(|age| age > KEEP_SESSIONS) {
            fs::remove_file(entry.path()).ok();
        }
    }
}

pub fn now() -> u64 {
    let since_epoch = SystemTime::now().duration_since(UNIX_EPOCH);
    since_epoch.map(|time| time.as_secs()).unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use serde_json::{Value, json};

    use super::super::event::changed_since;
    use super::super::event::tests::command;
    use super::super::learned;
    use super::super::text::tests::{lesson, sent, told};
    use super::*;

    #[test]
    fn the_agent_is_reminded_once_when_a_command_works_that_failed_before() {
        let file = std::env::temp_dir().join(format!("buddies-tried-{}", std::process::id()));
        fs::remove_file(&file).ok();
        let session = || Session::read(&file).unwrap();

        session()
            .note_failed("ls -la; TOKEN=hunter2 pytest")
            .unwrap();
        session()
            .note_failed("python3 - <<'EOF'\nprint(1)\nEOF")
            .unwrap();
        assert_eq!(session().tried.len(), 1);
        assert!(!fs::read_to_string(&file).unwrap().contains("hunter2"));

        let learned = |line: &str| learned(line, &mut session()).unwrap();
        let script = "python3 - <<'EOF'\npytest\nEOF";
        for other in ["npm test", "ls -la", "", script] {
            assert_eq!(learned(other), None);
        }
        let said = learned(&format!(
            "{script}\nTOKEN=hunter2 uv run pytest -x | tail -5"
        ));
        assert!(said.unwrap().contains("`remember`"));
        assert_eq!(learned("TOKEN=hunter2 pytest"), None);
        fs::remove_file(&file).ok();
    }

    #[test]
    fn a_file_written_while_a_command_ran_counts_as_edited() {
        let root = std::env::temp_dir().join(format!("buddies-written-{}", std::process::id()));
        fs::create_dir_all(&root).unwrap();
        let [read, written] = ["read.ts", "written.ts"].map(|file| root.join(file));
        for file in [&read, &written] {
            fs::write(file, "").unwrap();
        }
        let hour_ago = SystemTime::now() - Duration::from_secs(60 * 60);
        let file = File::options().write(true).open(&read).unwrap();
        file.set_modified(hour_ago).unwrap();
        let session = || Session::read(&root.join("session")).unwrap();
        let ran = |event: &str, tool: &str, about: Value| {
            session().began(&command(event, tool, about)).unwrap()
        };

        assert_eq!(
            ran("PreToolUse", "Bash", json!({"tool_use_id": "t1"})),
            None
        );
        let began = ran("PostToolUse", "Bash", json!({"tool_use_id": "t1"}));
        assert!(began.is_some_and(|at| now() - at < 60));
        assert_eq!(
            ran("PostToolUse", "Bash", json!({"tool_use_id": "t2"})),
            None
        );
        let took = ran("postToolUse", "Shell", json!({"duration": 90_000}));
        assert!(took.is_some_and(|at| (90..150).contains(&(now() - at))));

        let files = [read, written.clone(), root.join("gone.ts")];
        assert_eq!(changed_since(began, &files), [written]);
        assert!(changed_since(None, &files).is_empty());
        fs::remove_dir_all(&root).ok();
    }

    #[test]
    fn a_long_session_sends_only_its_latest_ids() {
        let file = std::env::temp_dir().join(format!("buddies-long-{}", std::process::id()));
        let lines: String = (0..IDS_SENT + 3).map(|n| format!("seen {n}\n")).collect();
        fs::write(&file, lines).unwrap();

        let session = Session::read(&file).unwrap();
        assert_eq!(latest(&session.seen).len(), IDS_SENT);
        assert_eq!(latest(&session.seen).first().unwrap(), "3");
        assert!(latest(&session.noted).is_empty());
        fs::remove_file(&file).ok();
    }

    #[test]
    fn a_session_remembers_what_it_was_asked_and_told() {
        let file = std::env::temp_dir().join(format!("buddies-test-{}", std::process::id()));
        fs::remove_file(&file).ok();
        let files = ["src/pay.ts".to_string()];
        let work = json!([{"id": "0194", "member": "grace", "yours": false, "summary": null,
                           "paths": ["src/pay.ts"], "branch": "main", "minutes": 1}]);

        let mut session = Session::read(&file).unwrap();
        assert!(
            session.is_due("src/pay.ts") && !session.is_backing_off() && !session.claim_reminded
        );
        let first = told(json!([lesson(json!(["grace"]))]), json!(["0195"]), work);
        session.note(&files, &first).unwrap();
        session.note_claim_reminded().unwrap();
        drop(session);

        // A lesson was given, so more may be waiting: the file is asked about again.
        let mut session = Session::read(&file).unwrap();
        assert!(session.is_due("src/pay.ts"));
        assert!(session.claim_reminded);
        assert_eq!(session.seen, ["0193", "0194"]);
        assert_eq!(session.noted, ["0195"]);
        let message =
            json!({"id": "0197", "sender": "grace", "everyone": true, "minutes": 0, "read": false});
        session.note(&files, &sent(json!([message]))).unwrap();
        session.note_failure().unwrap();
        drop(session);

        let session = Session::read(&file).unwrap();
        assert!(!session.is_due("src/pay.ts") && session.is_due("src/other.ts"));
        assert_eq!(session.noted, ["0195", "0197"]);
        assert!(session.is_backing_off());
        fs::remove_file(&file).ok();
    }
}
