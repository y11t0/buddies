use std::time::Duration;

use serde::Deserialize;
use ureq::Agent;

use crate::config::Config;

/// The team's Buddies server, as the member in the config.
pub struct Server {
    url: String,
    token: String,
    agent: Agent,
}

#[derive(Deserialize)]
pub struct Health {
    pub version: String,
}

#[derive(Deserialize)]
pub struct Member {
    pub name: String,
    pub teams: Vec<String>,
}

impl Server {
    pub fn new(config: &Config, timeout: Duration) -> Server {
        let agent = Agent::config_builder()
            .timeout_global(Some(timeout))
            .build()
            .into();
        Server {
            url: config.server().to_string(),
            token: config.token.clone().unwrap_or_default(),
            agent,
        }
    }

    pub fn health(&self) -> Result<Health, ureq::Error> {
        let url = format!("{}/health", self.url);
        self.agent.get(url).call()?.body_mut().read_json()
    }

    pub fn whoami(&self) -> Result<Member, ureq::Error> {
        let request = self.agent.get(format!("{}/whoami", self.url));
        let request = request.header("Authorization", self.bearer());
        request.call()?.body_mut().read_json()
    }

    fn bearer(&self) -> String {
        format!("Bearer {}", self.token)
    }
}
