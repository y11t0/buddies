use std::time::Duration;

use serde::{Deserialize, Serialize};
use ureq::Agent;

use crate::config::Config;

const VERSION: &str = env!("CARGO_PKG_VERSION");
/// How every request names this client, for a server that has to treat an older one differently.
pub const CLIENT: &str = concat!("buddies/", env!("CARGO_PKG_VERSION"));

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

impl Health {
    /// Whether the server is from a later release than this client.
    pub fn is_ahead(&self) -> bool {
        let numbers = |version: &str| -> Option<Vec<u64>> {
            version.split('.').map(|part| part.parse().ok()).collect()
        };
        numbers(VERSION)
            .zip(numbers(&self.version))
            .is_some_and(|(client, server)| client < server)
    }
}

#[derive(Deserialize)]
pub struct Member {
    pub name: String,
    pub teams: Vec<String>,
    /// The repos the server is for, by host, owner or name; empty when it is for every repo.
    #[serde(default)]
    pub repos: Vec<String>,
}

/// The files an agent is about to read or edit, and what its session was
/// already given (`seen`) or pointed to (`noted`).
#[derive(Serialize)]
pub struct Touch<'a> {
    pub repo: &'a str,
    pub branch: &'a str,
    pub files: &'a [String],
    pub editing: bool,
    pub seen: &'a [String],
    pub noted: &'a [String],
}

fn default_true() -> bool {
    true
}

/// What the server lets a hook put in front of the model.
#[derive(Deserialize)]
pub struct Told {
    /// Confirmed lessons, the reader's own lessons, and team decisions.
    pub lessons: Vec<Lesson>,
    /// The ids of unconfirmed non-decision lessons: counted, not shown.
    pub waiting: Vec<String>,
    pub work: Vec<Work>,
    /// Incoming messages for the member's agents.
    pub messages: Vec<Message>,
    /// Whether the member already has an active claim in this repo (or is read-only).
    #[serde(default = "default_true")]
    pub claimed: bool,
}

#[derive(Serialize, Deserialize)]
pub struct Lesson {
    pub id: String,
    pub kind: String,
    pub summary: String,
    pub detail: String,
    pub paths: Vec<String>,
    pub evidence: Option<String>,
    pub cites: Vec<Cite>,
    /// Text that brings the lesson to an agent whose command, or what it printed, has it.
    pub triggers: Vec<String>,
    pub author: String,
    pub created_at: String,
    #[serde(default)]
    pub team: Option<String>,
    pub confirmed_by: Vec<String>,
}

/// Lines of code a lesson depends on, as its author copied them from `path`.
#[derive(Serialize, Deserialize)]
pub struct Cite {
    pub path: String,
    pub text: String,
}

#[derive(Deserialize)]
struct Lessons {
    lessons: Vec<Lesson>,
}

#[derive(Deserialize)]
struct Confirmed {
    lesson: Lesson,
}

/// What a member's agent is doing in a repo: work it said it is doing, or
/// files it was seen changing on a branch.
#[derive(Deserialize)]
pub struct Work {
    pub id: String,
    pub member: String,
    pub yours: bool,
    pub summary: Option<String>,
    pub paths: Vec<String>,
    pub branch: Option<String>,
    pub minutes: u64,
}

#[derive(Deserialize)]
struct Working {
    work: Vec<Work>,
}

/// A note a teammate's agent sent to the member's agents, or to everyone
/// working in the repo.
#[derive(Deserialize)]
pub struct Message {
    pub id: String,
    pub sender: String,
    pub everyone: bool,
    pub text: Option<String>,
    pub minutes: u64,
    /// Whether one of the member's agents has read it.
    pub read: bool,
}

#[derive(Deserialize)]
struct Inbox {
    messages: Vec<Message>,
}

impl Server {
    pub fn new(config: &Config, timeout: Duration) -> Server {
        let agent = Agent::config_builder()
            .timeout_global(Some(timeout))
            .user_agent(CLIENT)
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

    pub fn touch(&self, ask: &Touch) -> Result<Told, ureq::Error> {
        let request = self.agent.post(format!("{}/touch", self.url));
        let request = request.header("Authorization", self.bearer());
        request.send_json(ask)?.body_mut().read_json()
    }

    /// The lessons with triggers that the member's agents may be given in the repo.
    pub fn triggered(&self, repo: &str) -> Result<Vec<Lesson>, ureq::Error> {
        let request = self.agent.get(format!("{}/triggered", self.url));
        let request = request.query("repo", repo);
        let request = request.header("Authorization", self.bearer());
        let found: Lessons = request.call()?.body_mut().read_json()?;
        Ok(found.lessons)
    }

    pub fn working(&self, repo: &str, hours: u32) -> Result<Vec<Work>, ureq::Error> {
        let request = self.agent.get(format!("{}/working", self.url));
        let request = request
            .query("repo", repo)
            .query("hours", hours.to_string());
        let request = request.header("Authorization", self.bearer());
        let found: Working = request.call()?.body_mut().read_json()?;
        Ok(found.work)
    }

    /// Active decisions recorded in this repo (and the member's teams) within the last `days` days.
    pub fn decisions(&self, repo: &str, days: u32) -> Result<Vec<Lesson>, ureq::Error> {
        let request = self.agent.get(format!("{}/decisions", self.url));
        let request = request.query("repo", repo).query("days", days.to_string());
        let request = request.header("Authorization", self.bearer());
        let found: Lessons = request.call()?.body_mut().read_json()?;
        Ok(found.lessons)
    }

    /// The repo's lessons that are waiting for a member other than their author.
    pub fn pending(&self, repo: &str) -> Result<Vec<Lesson>, ureq::Error> {
        let request = self.agent.get(format!("{}/pending", self.url));
        let request = request.query("repo", repo);
        let request = request.header("Authorization", self.bearer());
        let found: Lessons = request.call()?.body_mut().read_json()?;
        Ok(found.lessons)
    }

    /// The messages sent to the member in the repo these last days. Looking reads none of them.
    pub fn inbox(&self, repo: &str) -> Result<Vec<Message>, ureq::Error> {
        let request = self.agent.get(format!("{}/inbox", self.url));
        let request = request.query("repo", repo);
        let request = request.header("Authorization", self.bearer());
        let found: Inbox = request.call()?.body_mut().read_json()?;
        Ok(found.messages)
    }

    pub fn confirm(&self, id: &str) -> Result<Lesson, ureq::Error> {
        let request = self.agent.post(format!("{}/confirm", self.url));
        let request = request.header("Authorization", self.bearer());
        let ask = serde_json::json!({ "id": id });
        let confirmed: Confirmed = request.send_json(ask)?.body_mut().read_json()?;
        Ok(confirmed.lesson)
    }

    fn bearer(&self) -> String {
        format!("Bearer {}", self.token)
    }
}

#[cfg(test)]
mod tests {
    use std::io::{BufRead, BufReader, Write};
    use std::net::TcpListener;
    use std::thread;

    use super::*;

    #[test]
    fn a_request_names_the_client_and_its_version() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let config = Config {
            server: Some(format!("http://{}", listener.local_addr().unwrap())),
            ..Config::default()
        };
        let asked = thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let lines = BufReader::new(&stream).lines().map(Result::unwrap);
            let head: Vec<String> = lines.take_while(|line| !line.is_empty()).collect();
            let answer = "HTTP/1.1 200 OK\r\nContent-Length: 19\r\n\r\n{\"version\":\"0.1.0\"}";
            stream.write_all(answer.as_bytes()).unwrap();
            head
        });

        Server::new(&config, Duration::from_secs(5))
            .health()
            .unwrap();

        let named = format!("user-agent: buddies/{VERSION}");
        let head = asked.join().unwrap();
        assert!(
            head.iter().any(|line| line.to_lowercase() == named),
            "{head:?}"
        );
    }

    #[test]
    fn a_server_is_ahead_only_with_a_later_release() {
        let ahead = |version: &str| {
            let version = version.to_string();
            Health { version }.is_ahead()
        };
        let [major, minor, patch] = VERSION
            .split('.')
            .map(|part| part.parse::<u64>().unwrap())
            .collect::<Vec<_>>()[..]
        else {
            panic!("{VERSION} has three parts");
        };

        // Compared as numbers, so 0.1.10 comes after 0.1.9.
        assert!(ahead(&format!("{major}.{minor}.{}", patch + 10)));
        assert!(ahead(&format!("{major}.{}.0", minor + 1)));
        assert!(!ahead(VERSION));
        assert!(!ahead("0.0.99"));
        assert!(!ahead("unknown"));
    }
}
