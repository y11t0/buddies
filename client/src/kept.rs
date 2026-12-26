//! What the server said, kept on this machine for a while, so that a hook does
//! not have to ask it every time.

use std::path::PathBuf;
use std::time::Duration;
use std::{fs, io, process};

use serde::Serialize;
use serde::de::DeserializeOwned;

use crate::config;

/// It is asked for again after this long, so what is new still arrives.
const FRESH: Duration = Duration::from_secs(10 * 60);

pub struct Kept<T> {
    pub value: T,
    pub fresh: bool,
}

/// What was last kept of a kind (`triggers`, `scope`) for a repo or a server.
pub fn get<T: DeserializeOwned>(kind: &str, of: &str) -> Option<Kept<T>> {
    let file = file(kind, of).ok()?;
    let at = fs::metadata(&file).and_then(|meta| meta.modified()).ok()?;
    let value = serde_json::from_str(&fs::read_to_string(file).ok()?).ok()?;
    let fresh = at.elapsed().is_ok_and(|age| age <= FRESH);
    Some(Kept { value, fresh })
}

/// Hooks run side by side, so the file is put in place whole.
pub fn put<T: Serialize + ?Sized>(kind: &str, of: &str, value: &T) -> io::Result<()> {
    let file = file(kind, of)?;
    fs::create_dir_all(file.parent().unwrap_or(&file))?;
    let writing = file.with_extension(process::id().to_string());
    fs::write(&writing, serde_json::to_string(value)?)?;
    fs::rename(writing, file)
}

fn file(kind: &str, of: &str) -> io::Result<PathBuf> {
    let plain = |c: char| c.is_ascii_alphanumeric() || c == '-' || c == '.';
    let name: String = of.chars().map(|c| if plain(c) { c } else { '_' }).collect();
    Ok(config::cache()?.join(kind).join(name))
}
