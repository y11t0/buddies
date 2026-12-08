use std::path::PathBuf;
use std::{env, fs, io};

use etcetera::BaseStrategy;
use serde::{Deserialize, Serialize};

const DEFAULT_SERVER: &str = "http://127.0.0.1:8090";

/// Where the server is and who we are to it. `buddies login` saves it; the
/// BUDDIES_SERVER and BUDDIES_TOKEN environment variables win over the file.
#[derive(Default, Serialize, Deserialize)]
pub struct Config {
    pub server: Option<String>,
    pub token: Option<String>,
}

impl Config {
    pub fn load() -> Config {
        let saved = file().and_then(fs::read_to_string);
        let mut config: Config = saved
            .ok()
            .and_then(|text| serde_json::from_str(&text).ok())
            .unwrap_or_default();
        config.server = variable("BUDDIES_SERVER").or(config.server);
        config.token = variable("BUDDIES_TOKEN").or(config.token);
        config
    }

    pub fn server(&self) -> &str {
        let server = self.server.as_deref().unwrap_or(DEFAULT_SERVER);
        server.trim_end_matches('/')
    }

    /// Write the file so that only its owner can read it, since it holds the token.
    pub fn save(&self) -> io::Result<PathBuf> {
        let file = file()?;
        fs::create_dir_all(file.parent().unwrap_or(&file))?;
        fs::write(&file, serde_json::to_string_pretty(self)? + "\n")?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&file, fs::Permissions::from_mode(0o600))?;
        }
        Ok(file)
    }
}

pub fn cache() -> io::Result<PathBuf> {
    Ok(dirs()?.cache_dir().join("buddies"))
}

pub fn home() -> io::Result<PathBuf> {
    Ok(dirs()?.home_dir().to_path_buf())
}

fn file() -> io::Result<PathBuf> {
    Ok(dirs()?.config_dir().join("buddies").join("config.json"))
}

fn dirs() -> io::Result<impl BaseStrategy> {
    etcetera::choose_base_strategy().map_err(io::Error::other)
}

fn variable(name: &str) -> Option<String> {
    env::var(name).ok().filter(|value| !value.is_empty())
}
