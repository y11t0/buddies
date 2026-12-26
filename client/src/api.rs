use std::time::Duration;

use serde::{Deserialize, Serialize};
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

/// What the server lets a hook put in front of the model about those files.
#[derive(Deserialize)]
pub struct Told {
    /// Lessons another member confirmed, or the reader's own.
    pub lessons: Vec<Lesson>,
    /// The ids of lessons only their author stands behind: counted, not shown.
    pub waiting: Vec<String>,
    pub work: Vec<Work>,
    /// Messages the member's agents have yet to read: who sent each and when.
    pub messages: Vec<Message>,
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
/// files it was seen changing on a branch. A hook is never given `summary`.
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
/// working in the repo. A hook is never given `text`.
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

    pub fn working(&self, repo: &str) -> Result<Vec<Work>, ureq::Error> {
        let request = self.agent.get(format!("{}/working", self.url));
        let request = request.query("repo", repo);
        let request = request.header("Authorization", self.bearer());
        let found: Working = request.call()?.body_mut().read_json()?;
        Ok(found.work)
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
