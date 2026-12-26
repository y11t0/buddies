//! Which repos the server keeps memory for.
//!
//! A company's server can be for the company's repos alone. Whether a repo is
//! one of them is looked up here, before anything is sent, so that the server
//! does not even hear the name of a developer's own project.

use crate::api::Server;
use crate::config::Config;
use crate::kept;

const KIND: &str = "scope";

/// Keep what the server said it is for.
pub fn keep(config: &Config, repos: &[String]) {
    kept::put(KIND, config.server(), repos).ok();
}

/// What the server is for: as it last said, or as it says now if that was too
/// long ago. While it is left alone after a failure, what it last said stands.
pub fn of(
    config: &Config,
    server: &Server,
    left_alone: bool,
) -> Result<Option<Vec<String>>, ureq::Error> {
    match kept::get(KIND, config.server()) {
        Some(kept) if kept.fresh || left_alone => return Ok(Some(kept.value)),
        None if left_alone => return Ok(None),
        _ => {}
    }
    let repos = server.whoami()?.repos;
    keep(config, &repos);
    Ok(Some(repos))
}

/// Whether a repo is in the scope, or below something that is. Without a scope
/// every repo is. The server answers the same way, in `identity.py`.
pub fn covers(scope: &[String], remote: &str) -> bool {
    let within = |name: String| {
        let name = format!("{name}/").to_lowercase();
        let holds = |entry: &String| name.starts_with(&format!("{entry}/").to_lowercase());
        scope.iter().any(holds)
    };
    scope.is_empty() || name(remote).is_some_and(within)
}

/// Any spelling of a remote as `host/owner/name`: `git@github.com:acme/shop.git`,
/// `ssh://git@github.com:22/acme/shop`, `https://github.com/acme/shop/`.
fn name(remote: &str) -> Option<String> {
    let remote = remote.trim();
    let (host, path) = match remote.split_once("://") {
        Some((_, rest)) => {
            let (host, path) = rest.split_once('/')?;
            (host.split_once(':').map_or(host, |(host, _)| host), path)
        }
        None => remote.split_once([':', '/'])?,
    };
    let host = host.rsplit_once('@').map_or(host, |(_, host)| host);
    let path = path.trim_matches('/');
    let path = path.strip_suffix(".git").unwrap_or(path);
    (!host.is_empty() && !path.is_empty()).then(|| format!("{host}/{path}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_repo_is_covered_below_what_the_scope_names() {
        let scope = ["github.com/acme", "github.com/ada/shop", "git.acme.dev"].map(String::from);
        for ours in [
            "git@github.com:Acme/shop.git",
            "https://github.com/acme/shop",
            "https://GitHub.com/acme/shop/",
            "ssh://git@git.acme.dev:2222/platform/tools/ci.git",
            "git@github.com:ada/shop.git",
        ] {
            assert!(covers(&scope, ours), "{ours}");
        }
        for theirs in [
            "https://github.com/ada/diary.git",
            "git@github.com:acme-labs/shop.git",
            "git@github.com:ada/shop-notes.git",
            "https://evil.dev/github.com/acme/shop",
            "/srv/git/shop.git",
            "",
        ] {
            assert!(!covers(&scope, theirs), "{theirs}");
            assert!(covers(&[], theirs));
        }
    }
}
