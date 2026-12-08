//! What git says about the checkout an agent is working in.

use std::error::Error;
use std::path::{Path, PathBuf};
use std::process::Command;

pub struct Repo {
    root: PathBuf,
    pub remote: String,
    /// Empty when no branch is checked out.
    pub branch: String,
}

impl Repo {
    pub fn around(dir: &Path) -> Result<Repo, Box<dyn Error>> {
        Ok(Repo {
            root: PathBuf::from(git(dir, &["rev-parse", "--show-toplevel"])?),
            remote: without_credentials(&git(dir, &["remote", "get-url", "origin"])?),
            branch: git(dir, &["branch", "--show-current"])?,
        })
    }

    /// A file's path from the repo root with forward slashes, or nothing for a file outside the repo.
    pub fn relative(&self, cwd: &Path, file: &Path) -> Option<String> {
        let file = cwd.join(file);
        let inside = match file.strip_prefix(&self.root) {
            Ok(inside) => inside.to_path_buf(),
            // git reports the root with symlinks resolved; the agent may not.
            Err(_) => {
                let folder = file.parent()?.canonicalize().ok()?;
                let resolved = folder.join(file.file_name()?);
                resolved.strip_prefix(&self.root).ok()?.to_path_buf()
            }
        };
        Some(inside.to_string_lossy().replace('\\', "/"))
    }
}

/// A remote's URL may carry a user name and a password or token
/// (`https://ada:token@host/...`). The server has no use for them.
fn without_credentials(remote: &str) -> String {
    let Some((scheme, rest)) = remote.split_once("://") else {
        return remote.to_string();
    };
    let host_ends = rest.find('/').unwrap_or(rest.len());
    match rest[..host_ends].rfind('@') {
        Some(at) => format!("{scheme}://{}", &rest[at + 1..]),
        None => remote.to_string(),
    }
}

fn git(dir: &Path, args: &[&str]) -> Result<String, Box<dyn Error>> {
    let output = Command::new("git").arg("-C").arg(dir).args(args).output()?;
    if !output.status.success() {
        return Err(format!("git {} failed in {}", args.join(" "), dir.display()).into());
    }
    Ok(String::from_utf8(output.stdout)?.trim().to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn files_are_named_from_the_repo_root() {
        let repo = Repo {
            root: PathBuf::from("/work/shop"),
            remote: String::new(),
            branch: String::new(),
        };
        let cwd = Path::new("/work/shop/src");
        let absolute = repo.relative(cwd, Path::new("/work/shop/src/pay.ts"));
        assert_eq!(absolute.as_deref(), Some("src/pay.ts"));
        let relative = repo.relative(cwd, Path::new("lib/money.ts"));
        assert_eq!(relative.as_deref(), Some("src/lib/money.ts"));
        assert_eq!(repo.relative(cwd, Path::new("/etc/hosts")), None);
    }

    #[test]
    fn a_password_in_the_remote_is_not_passed_on() {
        let plain = "https://github.com/acme/shop.git";
        assert_eq!(without_credentials(plain), plain);
        assert_eq!(
            without_credentials("https://ada:ghp_secret@github.com/acme/shop.git"),
            plain
        );
        assert_eq!(
            without_credentials("ssh://git@github.com:22/acme/shop.git"),
            "ssh://github.com:22/acme/shop.git"
        );
        for kept in ["git@github.com:acme/shop.git", "https://host/a@b/shop.git"] {
            assert_eq!(without_credentials(kept), kept);
        }
    }
}
