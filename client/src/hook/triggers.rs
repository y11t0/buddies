//! Lessons that come by text instead of by file.
//!
//! A lesson about no file in particular, such as "start the database before
//! the tests", names its triggers: a command, or a piece of an error message.
//! The repo's lessons that have triggers are fetched now and then and kept
//! here, and the triggers are looked for on this machine. What an agent runs
//! and what comes out of it are never sent anywhere.

use crate::api::Lesson;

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
