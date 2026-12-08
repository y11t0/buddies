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
            remote: git(dir, &["remote", "get-url", "origin"])?,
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
}
