//! `buddies hook`: a coding agent runs this around the files it reads and
//! edits, around the commands it runs, and when a turn starts.
//!
//! About a file it asks the server what teammates' agents recorded and who
//! else is working on it. When a turn starts there is no file yet, and it asks
//! for teammates' active claims, recent or repo-wide decisions, and incoming
//! messages. The answer is printed in the form the agent adds to the model's
//! context. An edit is also reported, so that the others can be told in turn.
//! A session is told each thing once. Nothing here may get in the agent's way:
//! every failure ends quietly, with exit code 0. The prompt itself is never
//! read. About a repo the server is not for, nothing is sent at all.
//!
//! A command, and what it printed, are looked through for the
//! triggers of the repo's lessons, here on this machine: neither is sent to
//! the server. The repo's files that a command names are asked about like any
//! others, since agents often read a file with `cat`; those that changed while
//! it ran are reported as edits, since they often write one that way too. When a
//! command works that failed earlier in the session, the agent is reminded,
//! once, to record what it found out.
//!
//! Claude Code and Codex run it before a tool, and when the user sends a
//! prompt. Cursor takes what a hook says only after a tool has run and when a
//! session starts, so there it runs then. omp runs no commands for its events;
//! `omp.js`, which `buddies setup omp` gives it, runs this after a tool and when
//! the user sends a prompt.
//!
//! What ends up in the model's context was not asked for by the model.
//! Decisions, active claim summaries, and incoming messages arrive directly so
//! teammates' agents stay aligned on uncommitted work; other lessons wait for
//! a second member to confirm them. Everything a teammate's agent wrote is
//! printed as quoted lines under a heading of ours.
//!
//! A lesson may cite the lines of code it depends on. Whether they are still
//! there depends on the reader's branch, so it is looked up here, in the
//! reader's own checkout, and said next to the lesson.

mod event;
mod session;
mod text;
mod triggers;

use std::error::Error;
use std::io;
use std::path::{Path, PathBuf};
use std::time::Duration;

use self::event::{About, EDITING, Event, changed_since, touched};
use self::session::{Session, latest, now};
use self::text::{ABOUT_COMMAND, CLAIM_REMINDER, REMINDER, context, lessons};
use crate::api::{Cite, Lesson, Server, Touch};
use crate::config::Config;
use crate::repo::Repo;
use crate::{kept, scope};

const TIMEOUT: Duration = Duration::from_secs(2);
/// How many lessons a command brings at most.
const GIVEN: usize = 3;

type Failure = Box<dyn Error>;

pub fn run() {
    if let Err(error) = deliver()
        && std::env::var_os("BUDDIES_DEBUG").is_some()
    {
        eprintln!("buddies hook: {error}");
    }
}

fn deliver() -> Result<(), Failure> {
    let event: Event = serde_json::from_reader(io::stdin().lock())?;
    let config = Config::load();
    let (Some((dialect, about)), Some(cwd), Some(id)) =
        (event.kind(), event.folder(), event.session())
    else {
        return Ok(());
    };
    if config.token.is_none() {
        return Ok(());
    }
    let touched = touched(&event, dialect, cwd);
    if about == About::Files && touched.is_empty() {
        return Ok(());
    }
    let (repo, mut session) = (Repo::around(cwd)?, Session::open(dialect, id)?);
    if !is_covered(&repo, &mut session, &config)? {
        return Ok(());
    }
    let found = match about {
        About::Command => {
            let began = session.began(&event)?;
            let fixed = match event.worked() {
                Some(true) => learned(event.command(), &mut session)?,
                Some(false) => session.note_failed(event.command()).map(|()| None)?,
                None => None,
            };
            let by_text = about_command(&event.said(), &repo, &mut session, &config)?;
            let named = event.named(cwd);
            let written = changed_since(began, &named);
            let by_file = match (written.is_empty(), named.is_empty()) {
                (false, _) => about_files(&written, true, cwd, &repo, &mut session, &config)?,
                (true, false) => about_files(&named, false, cwd, &repo, &mut session, &config)?,
                (true, true) => None,
            };
            let said: Vec<String> = [by_text, by_file, fixed].into_iter().flatten().collect();
            (!said.is_empty()).then(|| said.join("\n"))
        }
        About::Files => {
            let editing = EDITING.contains(&event.tool_name.as_str());
            about_files(&touched, editing, cwd, &repo, &mut session, &config)?
        }
        About::Turn => about_files(&[], false, cwd, &repo, &mut session, &config)?,
    };
    if let Some(text) = found {
        println!("{}", dialect.say(&event.hook_event_name, &text));
    }
    Ok(())
}

/// Whether the server is for this repo. When it is not, or it has never said
/// what it is for, it is told nothing, not even the repo's name.
fn is_covered(repo: &Repo, session: &mut Session, config: &Config) -> Result<bool, Failure> {
    let server = Server::new(config, TIMEOUT);
    match scope::of(config, &server, session.is_backing_off()) {
        Ok(scope) => Ok(scope.is_some_and(|scope| scope::covers(&scope, &repo.remote))),
        Err(error) => {
            session.note_failure()?;
            Err(error.into())
        }
    }
}

/// What the server has about the files a tool reads or edits, or with no file,
/// at the start of a turn, who sent the member a message.
fn about_files(
    touched: &[PathBuf],
    editing: bool,
    cwd: &Path,
    repo: &Repo,
    session: &mut Session,
    config: &Config,
) -> Result<Option<String>, Failure> {
    // An edit is always reported; a file that is only read is asked about now and then.
    let files: Vec<String> = touched
        .iter()
        .filter_map(|file| repo.relative(cwd, file))
        .filter(|file| editing || session.is_due(file))
        .collect();
    // Only the start of a turn is about no file at all.
    if (!touched.is_empty() && files.is_empty()) || session.is_backing_off() {
        return Ok(None);
    }

    let ask = Touch {
        repo: &repo.remote,
        branch: &repo.branch,
        files: &files,
        editing,
        seen: latest(&session.seen),
        noted: latest(&session.noted),
    };
    match Server::new(config, TIMEOUT).touch(&ask) {
        Ok(told) => {
            session.note(&files, &told)?;
            let has = |cite: &Cite| repo.has(&cite.path, &cite.text);
            let mut said = Vec::new();
            if let Some(body) = context(&told, &has, files.is_empty()) {
                said.push(body);
            }
            if editing && !files.is_empty() && !told.claimed && !session.claim_reminded {
                session.note_claim_reminded()?;
                said.push(CLAIM_REMINDER.to_string());
            }
            Ok((!said.is_empty()).then(|| said.join("\n")))
        }
        Err(error) => {
            session.note_failure()?;
            Err(error.into())
        }
    }
}

/// The lessons that have a trigger in what a command was or printed, and that
/// the session was not given yet.
fn about_command(
    said: &str,
    repo: &Repo,
    session: &mut Session,
    config: &Config,
) -> Result<Option<String>, Failure> {
    let kept = kept::get::<Vec<Lesson>>("triggers", &repo.remote).filter(|kept| kept.fresh);
    let known = match kept {
        Some(kept) => kept.value,
        None if session.is_backing_off() => return Ok(None),
        None => match Server::new(config, TIMEOUT).triggered(&repo.remote) {
            Ok(fetched) => {
                kept::put("triggers", &repo.remote, &fetched)?;
                fetched
            }
            Err(error) => {
                session.note_failure()?;
                return Err(error.into());
            }
        },
    };
    let new = triggers::among(known, said).filter(|lesson| !session.seen.contains(&lesson.id));
    let given: Vec<Lesson> = new.take(GIVEN).collect();
    let seen = given.iter().map(|lesson| format!("seen {}\n", lesson.id));
    session.append(seen.collect())?;
    session
        .seen
        .extend(given.iter().map(|lesson| lesson.id.clone()));
    let has = |cite: &Cite| repo.has(&cite.path, &cite.text);
    Ok(lessons(&given, &has, ABOUT_COMMAND))
}

/// The reminder to record what was found out, when a command works that failed before.
fn learned(line: &str, session: &mut Session) -> io::Result<Option<String>> {
    if session.reminded || session.is_backing_off() || !session.gets_past(line) {
        return Ok(None);
    }
    session.append(format!("reminded {}\n", now()))?;
    Ok(Some(REMINDER.to_string()))
}
