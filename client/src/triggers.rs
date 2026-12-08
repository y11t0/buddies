//! Lessons that come by text instead of by file.
//!
//! A lesson about no file in particular, such as "start the database before
//! the tests", names its triggers: a command, or a piece of an error message.
//! The repo's lessons that have triggers are fetched now and then and kept
//! here, and the triggers are looked for on this machine. What an agent runs
//! and what comes out of it are never sent anywhere.

use std::path::PathBuf;
use std::time::Duration;
use std::{fs, io, process};

use crate::api::Lesson;
use crate::config;

/// The lessons are asked for again after this long, so new ones still arrive.
const KEPT: Duration = Duration::from_secs(10 * 60);

/// The repo's lessons with triggers as they were last fetched, unless that was too long ago.
pub fn kept(remote: &str) -> Option<Vec<Lesson>> {
    let file = file(remote).ok()?;
    let age = fs::metadata(&file).and_then(|meta| meta.modified()).ok()?;
    if age.elapsed().ok()? > KEPT {
        return None;
    }
    serde_json::from_str(&fs::read_to_string(file).ok()?).ok()
}

/// Hooks run side by side, so the file is put in place whole.
pub fn keep(remote: &str, lessons: &[Lesson]) -> io::Result<()> {
    let file = file(remote)?;
    fs::create_dir_all(file.parent().unwrap_or(&file))?;
    let writing = file.with_extension(process::id().to_string());
    fs::write(&writing, serde_json::to_string(lessons)?)?;
    fs::rename(writing, file)
}

/// The lessons one of whose triggers is in what a command was or printed.
pub fn among(lessons: Vec<Lesson>, said: &str) -> impl Iterator<Item = Lesson> {
    let said = plain(said);
    let fits = move |lesson: &Lesson| lesson.triggers.iter().any(|trigger| has(&said, trigger));
    lessons.into_iter().filter(fits)
}

/// Whether the text has the trigger as whole words, whatever the case and the
/// spacing: `npm install` is in `cd web && npm  install`, not in `pnpm install`.
fn has(plain_text: &str, trigger: &str) -> bool {
    let trigger = plain(trigger);
    let ends = |beside: Option<char>| beside.is_none_or(|c| !c.is_alphanumeric());
    let found = plain_text.match_indices(&trigger).any(|(at, found)| {
        let (before, after) = (&plain_text[..at], &plain_text[at + found.len()..]);
        ends(before.chars().next_back()) && ends(after.chars().next())
    });
    !trigger.is_empty() && found
}

fn plain(text: &str) -> String {
    let words: Vec<&str> = text.split_whitespace().collect();
    words.join(" ").to_lowercase()
}

fn file(remote: &str) -> io::Result<PathBuf> {
    let plain = |c: char| c.is_ascii_alphanumeric() || c == '-' || c == '.';
    let name: String = remote
        .chars()
        .map(|c| if plain(c) { c } else { '_' })
        .collect();
    Ok(config::cache()?.join("triggers").join(name))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn mentions(text: &str, trigger: &str) -> bool {
        has(&plain(text), trigger)
    }

    #[test]
    fn a_trigger_is_found_as_whole_words_whatever_the_case_and_spacing() {
        assert!(mentions("cd web && npm   install --save", "npm install"));
        assert!(!mentions("cd web && pnpm install", "npm install"));
        assert!(!mentions("npm installer", "npm install"));
        assert!(mentions("node_modules/npm/bin", "npm"));

        let failed =
            "Exit code 1\nFATAL:  Connection to server at \"localhost\",\n  port 5432 failed";
        assert!(mentions(
            failed,
            "connection to server at \"localhost\", port 5432 failed"
        ));
        assert!(!mentions(failed, "port 543"));
        assert!(mentions("HATA: Bağlantı reddedildi", "bağlantı reddedildi"));
        assert!(!mentions("anything at all", "  "));
    }
}
