mod api;
mod config;
mod hook;
mod kept;
mod repo;
mod scope;
mod setup;
mod signin;
mod triggers;
mod ui;

use std::io::{self, BufRead, IsTerminal};
use std::path::Path;
use std::process::ExitCode;
use std::time::Duration;

use clap::{CommandFactory, Parser, Subcommand};
use serde_json::json;

use crate::api::Server;
use crate::config::Config;
use crate::repo::Repo;

const TIMEOUT: Duration = Duration::from_secs(5);
const INSTALL: &str = "curl -fsSL https://buddies.y11t0.me/install.sh | sh";

/// Connects your coding agents to your team's Buddies server.
#[derive(Parser)]
#[command(name = "buddies", version)]
struct Cli {
    #[command(subcommand)]
    command: Option<Command>,
}

#[derive(Subcommand)]
enum Command {
    /// Sign in to your team's server and save your member token on this machine.
    Login {
        /// Address of your team's server.
        #[arg(long)]
        server: Option<String>,
        /// Paste a token even where the server signs people in through the browser.
        #[arg(long)]
        token: bool,
    },
    /// Check the server and who you are signed in as.
    Status,
    /// See what agents are working on in this repo right now.
    Who {
        /// How many hours back to look (claims stay longer than file edits).
        #[arg(long, default_value_t = 4, value_parser = clap::value_parser!(u32).range(1..=168))]
        hours: u32,
    },
    /// Read active team decisions recorded in this repo.
    Decisions {
        /// How many days back to look.
        #[arg(long, default_value_t = 14, value_parser = clap::value_parser!(u32).range(1..=90))]
        days: u32,
    },
    /// Read the messages agents sent you in this repo.
    Inbox,
    /// Read the lessons in this repo that only their author has checked so far.
    Pending,
    /// Confirm a lesson another member's agent wrote, after checking it yourself.
    Confirm {
        /// The lesson's id, as `buddies pending` shows it.
        id: String,
    },
    /// Connect a coding agent: add the hook and register the MCP server.
    Setup { agent: setup::Agent },
    /// Print your member token, for an agent that reads it from BUDDIES_TOKEN.
    Token,
    /// Run by an agent's hook, with the hook event on standard input.
    #[command(hide = true)]
    Hook,
    /// Print the HTTP headers an agent's MCP connection needs.
    #[command(hide = true)]
    Headers,
}

fn main() -> ExitCode {
    match Cli::parse().command {
        None => {
            print!("{}", ui::banner());
            Cli::command().print_help().ok();
            ExitCode::SUCCESS
        }
        Some(Command::Login { server, token }) => login(server, token),
        Some(Command::Status) => status(),
        Some(Command::Who { hours }) => who(hours),
        Some(Command::Decisions { days }) => decisions(days),
        Some(Command::Inbox) => inbox(),
        Some(Command::Pending) => pending(),
        Some(Command::Confirm { id }) => confirm(&id),
        Some(Command::Setup { agent }) => connect(agent),
        Some(Command::Hook) => {
            hook::run();
            ExitCode::SUCCESS
        }
        Some(Command::Token) => saved_token(str::to_string),
        Some(Command::Headers) => {
            saved_token(|token| json!({"Authorization": format!("Bearer {token}")}).to_string())
        }
    }
}

fn login(server: Option<String>, pasted: bool) -> ExitCode {
    let mut config = Config::load();
    config.server = Some(server.unwrap_or_else(|| config.server().to_string()));
    let server = config.server().to_string();

    // A token on standard input is a script signing in, with no browser to send anywhere.
    let agent = signin::agent();
    let offer = match pasted || !io::stdin().is_terminal() {
        true => None,
        false => signin::offered(&agent, &server),
    };
    let token = match offer {
        Some(offer) => match signin::through_browser(&agent, &offer, show_page) {
            Ok(token) => token,
            Err(why) => {
                let message = format!("{server} did not sign you in");
                return fail(&message, &why.to_string());
            }
        },
        None => read_token().unwrap_or_default(),
    };
    if token.is_empty() {
        let hint = "Whoever runs the server creates one with: buddies-server member add NAME";
        return fail("no token given", hint);
    }
    config.token = Some(token);

    match Server::new(&config, TIMEOUT).whoami() {
        Ok(me) => match config.save() {
            Ok(file) => {
                scope::keep(&config, &me.repos);
                let message = format!("signed in to {server} as {}", describe(&me));
                let saved = format!("saved in {}", file.display());
                done(&message, &format!("{saved}\n    {}", limits(&me.repos)))
            }
            Err(error) => fail("could not save the token", &error.to_string()),
        },
        Err(ureq::Error::StatusCode(401)) => fail(
            &format!("{server} did not accept that token"),
            "Check that you copied all of it; it starts with bud_.",
        ),
        Err(error) => fail(&format!("cannot reach {server}"), &error.to_string()),
    }
}

fn status() -> ExitCode {
    let config = Config::load();
    let server = Server::new(&config, TIMEOUT);
    let health = match server.health() {
        Ok(health) => health,
        Err(error) => {
            let message = format!("cannot reach {}", config.server());
            return fail(&message, &error.to_string());
        }
    };
    let mut up = format!("{} is up, server {}", config.server(), health.version);
    if health.is_ahead() {
        up += &format!("\n    This client is older. Update it: {INSTALL}");
    }
    if config.token.is_none() {
        return done(&up, "You are not signed in. Run: buddies login");
    }
    match server.whoami() {
        Ok(me) => {
            scope::keep(&config, &me.repos);
            let mut said = format!("signed in as {}\n    {}", describe(&me), limits(&me.repos));
            if let Ok(repo) = Repo::around(Path::new("."))
                && !scope::covers(&me.repos, &repo.remote)
            {
                said += "\n    The repo you are in is not one of them.";
            }
            done(&up, &said)
        }
        Err(_) => {
            print!("{}", ui::ok(&up));
            fail("the saved token was not accepted", "Run: buddies login")
        }
    }
}

fn who(hours: u32) -> ExitCode {
    let (repo, config) = match here() {
        Ok(here) => here,
        Err(failed) => return failed,
    };
    let work = match Server::new(&config, TIMEOUT).working(&repo.remote, hours) {
        Ok(work) => work,
        Err(error) => return refused(&config, error),
    };
    if work.is_empty() {
        let nobody = match hours {
            4 => "No agent is working in this repo right now.".to_string(),
            hours => format!("No agent work recorded in this repo in the last {hours} hours."),
        };
        print!("{}", ui::entry(&nobody, &[]));
    }
    for each in work {
        let name = if each.yours { "you" } else { &each.member };
        let title = format!("{name} · {}", ui::ago(each.minutes));
        let doing = match (each.summary, each.branch) {
            (Some(summary), _) => format!("working on: {summary}"),
            (None, Some(branch)) if !branch.is_empty() => format!("changing files on {branch}"),
            _ => "changing files".to_string(),
        };
        let mut lines = vec![doing];
        if !each.paths.is_empty() {
            lines.push(listed(&each.paths));
        }
        print!("{}", ui::entry(&title, &lines));
    }
    ExitCode::SUCCESS
}

fn decisions(days: u32) -> ExitCode {
    let (repo, config) = match here() {
        Ok(here) => here,
        Err(failed) => return failed,
    };
    let lessons = match Server::new(&config, TIMEOUT).decisions(&repo.remote, days) {
        Ok(lessons) => lessons,
        Err(error) => return refused(&config, error),
    };
    if lessons.is_empty() {
        let none = format!("No decisions recorded in this repo in the last {days} days.");
        print!("{}", ui::entry(&none, &[]));
        return ExitCode::SUCCESS;
    }
    for lesson in &lessons {
        print_lesson(lesson, &repo);
    }
    ExitCode::SUCCESS
}

fn inbox() -> ExitCode {
    let (repo, config) = match here() {
        Ok(here) => here,
        Err(failed) => return failed,
    };
    let messages = match Server::new(&config, TIMEOUT).inbox(&repo.remote) {
        Ok(messages) => messages,
        Err(error) => return refused(&config, error),
    };
    if messages.is_empty() {
        let nothing = "No agent sent you a message in this repo this week.";
        print!("{}", ui::entry(nothing, &[]));
    }
    for each in messages {
        let whom = if each.everyone { "everyone" } else { "you" };
        let unread = if each.read {
            ""
        } else {
            " · your agents have not read it"
        };
        let when = ui::ago(each.minutes);
        let title = format!("{} to {whom} · {when}{unread}", each.sender);
        let text = each.text.unwrap_or_default();
        let lines: Vec<String> = text.lines().map(String::from).collect();
        print!("{}", ui::entry(&title, &lines));
    }
    ExitCode::SUCCESS
}

fn pending() -> ExitCode {
    let (repo, config) = match here() {
        Ok(here) => here,
        Err(failed) => return failed,
    };
    let lessons = match Server::new(&config, TIMEOUT).pending(&repo.remote) {
        Ok(lessons) => lessons,
        Err(error) => return refused(&config, error),
    };
    for lesson in &lessons {
        print_lesson(lesson, &repo);
    }
    let next = match lessons.len() {
        0 => "No lesson is waiting in this repo.",
        _ => "Check one against the code, then run: buddies confirm ID",
    };
    print!("{}", ui::entry(next, &[]));
    ExitCode::SUCCESS
}

fn print_lesson(lesson: &api::Lesson, repo: &Repo) {
    let day = lesson.created_at.get(..10).unwrap_or(&lesson.created_at);
    let mut lines: Vec<String> = lesson.detail.lines().map(String::from).collect();
    lines.extend(
        lesson
            .evidence
            .iter()
            .map(|evidence| format!("evidence: {evidence}")),
    );
    if !lesson.triggers.is_empty() {
        lines.push(format!("comes with: {}", lesson.triggers.join(" · ")));
    }
    lines.extend(lesson.cites.iter().map(|cite| {
        let here = match repo.has(&cite.path, &cite.text) {
            true => "still in your checkout",
            false => "no longer in your checkout",
        };
        format!("cites {} · {here}", cite.path)
    }));
    let mut meta = format!("by {} on {day}", lesson.author);
    if !lesson.confirmed_by.is_empty() {
        meta += &format!(" · confirmed by {}", lesson.confirmed_by.join(", "));
    }
    if let Some(team) = &lesson.team {
        meta += &format!(" · {team}");
    } else if !lesson.paths.is_empty() {
        meta += &format!(" · {}", listed(&lesson.paths));
    }
    lines.push(meta);
    lines.push(format!("id {}", lesson.id));
    let title = format!("[{}] {}", lesson.kind, lesson.summary);
    print!("{}", ui::entry(&title, &lines));
}

fn confirm(id: &str) -> ExitCode {
    let config = Config::load();
    match Server::new(&config, TIMEOUT).confirm(id) {
        Ok(lesson) => done(
            &format!("confirmed: {}", lesson.summary),
            "It is now given to every agent that touches its files.",
        ),
        Err(ureq::Error::StatusCode(409)) => fail(
            "your own agent wrote this lesson",
            "It takes another member to confirm it.",
        ),
        Err(ureq::Error::StatusCode(404 | 422)) => fail(
            "there is no lesson with that id",
            "List the waiting ones with: buddies pending",
        ),
        Err(error) => refused(&config, error),
    }
}

/// The repo around the current folder, if the server is for it, and the saved configuration.
fn here() -> Result<(Repo, Config), ExitCode> {
    let repo = Repo::around(Path::new(".")).map_err(|error| {
        let why = error.to_string();
        fail("this is not a git repo with an origin", &why)
    })?;
    let config = Config::load();
    let repos = match Server::new(&config, TIMEOUT).whoami() {
        Ok(me) => me.repos,
        Err(error) => return Err(refused(&config, error)),
    };
    scope::keep(&config, &repos);
    match scope::covers(&repos, &repo.remote) {
        true => Ok((repo, config)),
        false => Err(fail("the server is not for this repo", &limits(&repos))),
    }
}

/// Why the server did not answer a question asked for a person.
fn refused(config: &Config, error: ureq::Error) -> ExitCode {
    match error {
        ureq::Error::StatusCode(401) => fail("you are not signed in", "Run: buddies login"),
        ureq::Error::StatusCode(403) => fail(
            "your token does not allow this here",
            "The repo or lesson belongs to a team you are not in, or the token is read-only.",
        ),
        ureq::Error::StatusCode(429) => fail(
            "that is more than one member may do in an hour",
            "Try again later.",
        ),
        error => fail(
            &format!("cannot ask {}", config.server()),
            &error.to_string(),
        ),
    }
}

/// The first few paths, and how many more there are.
fn listed(paths: &[String]) -> String {
    const SHOWN: usize = 5;
    let shown = paths
        .iter()
        .take(SHOWN)
        .cloned()
        .collect::<Vec<_>>()
        .join(", ");
    match paths.len().saturating_sub(SHOWN) {
        0 => shown,
        more => format!("{shown} and {more} more"),
    }
}

fn connect(agent: setup::Agent) -> ExitCode {
    let config = Config::load();
    let outcome = match setup::run(agent, config.server()) {
        Ok(outcome) => outcome,
        Err(error) => return fail("could not add the hook", &error.to_string()),
    };
    let hook = format!("hook added to {}", outcome.hooks.display());
    print!("{}", ui::ok(&hook));
    if let Err(by_hand) = outcome.registered {
        return fail("could not register the MCP server", &by_hand);
    }
    let signed_in = config.token.is_some();
    let next = if signed_in {
        outcome.next
    } else {
        "Now sign in: buddies login"
    };
    done("MCP server registered", next)
}

/// Print the saved token as a program reading our output wants it.
fn saved_token(shown: impl Fn(&str) -> String) -> ExitCode {
    match Config::load().token {
        Some(token) => {
            println!("{}", shown(&token));
            ExitCode::SUCCESS
        }
        None => {
            eprintln!("buddies: not signed in; run `buddies login`");
            ExitCode::FAILURE
        }
    }
}

fn show_page(page: &str) {
    let title = "Sign in in the browser that opens. If none does, go to:";
    print!("{}", ui::entry(title, &[page.to_string()]));
}

/// The token typed without echo, or the first line of piped input.
fn read_token() -> io::Result<String> {
    let token = if io::stdin().is_terminal() {
        rpassword::prompt_password("\n  token: ")?
    } else {
        let mut line = String::new();
        io::stdin().lock().read_line(&mut line)?;
        line
    };
    Ok(token.trim().to_string())
}

/// Which repos the agents tell the server about, for the person whose repos they are.
fn limits(repos: &[String]) -> String {
    match repos {
        [] => "It is for every repo you work in, your personal ones too. BUDDIES_REPOS on the \
               server limits it."
            .to_string(),
        repos => format!(
            "It is only for {}: nothing is sent about any other repo.",
            repos.join(", ")
        ),
    }
}

fn describe(member: &api::Member) -> String {
    if member.teams.is_empty() {
        member.name.clone()
    } else {
        format!("{} ({})", member.name, member.teams.join(", "))
    }
}

fn done(message: &str, detail: &str) -> ExitCode {
    print!("{}", ui::ok_with(message, detail));
    ExitCode::SUCCESS
}

fn fail(message: &str, hint: &str) -> ExitCode {
    print!("{}", ui::fail(message, hint));
    ExitCode::FAILURE
}
