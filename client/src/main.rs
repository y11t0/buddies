mod api;
mod config;
mod hook;
mod repo;
mod setup;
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

/// Connects your coding agents to your team's Buddies server.
#[derive(Parser)]
#[command(name = "buddies", version)]
struct Cli {
    #[command(subcommand)]
    command: Option<Command>,
}

#[derive(Subcommand)]
enum Command {
    /// Save your team's server and your member token on this machine.
    Login {
        /// Address of your team's server.
        #[arg(long)]
        server: Option<String>,
    },
    /// Check the server and who you are signed in as.
    Status,
    /// See what agents are working on in this repo right now.
    Who,
    /// Connect a coding agent: add the hook and register the MCP server.
    Setup { agent: setup::Agent },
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
        Some(Command::Login { server }) => login(server),
        Some(Command::Status) => status(),
        Some(Command::Who) => who(),
        Some(Command::Setup { agent }) => connect(agent),
        Some(Command::Hook) => {
            hook::run();
            ExitCode::SUCCESS
        }
        Some(Command::Headers) => headers(),
    }
}

fn login(server: Option<String>) -> ExitCode {
    let mut config = Config::load();
    config.server = Some(server.unwrap_or_else(|| config.server().to_string()));
    let token = read_token().unwrap_or_default();
    if token.is_empty() {
        let hint = "Whoever runs the server creates one with: buddies-server member add NAME";
        return fail("no token given", hint);
    }
    config.token = Some(token);

    let server = config.server().to_string();
    match Server::new(&config, TIMEOUT).whoami() {
        Ok(me) => match config.save() {
            Ok(file) => {
                let message = format!("signed in to {server} as {}", describe(&me));
                done(&message, &format!("saved in {}", file.display()))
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
    let up = format!("{} is up, server {}", config.server(), health.version);
    if config.token.is_none() {
        return done(&up, "You are not signed in. Run: buddies login");
    }
    match server.whoami() {
        Ok(me) => done(&up, &format!("signed in as {}", describe(&me))),
        Err(_) => {
            print!("{}", ui::ok(&up));
            fail("the saved token was not accepted", "Run: buddies login")
        }
    }
}

fn who() -> ExitCode {
    let repo = match Repo::around(Path::new(".")) {
        Ok(repo) => repo,
        Err(error) => return fail("this is not a git repo with an origin", &error.to_string()),
    };
    let config = Config::load();
    let work = match Server::new(&config, TIMEOUT).working(&repo.remote) {
        Ok(work) => work,
        Err(ureq::Error::StatusCode(401)) => {
            return fail("you are not signed in", "Run: buddies login");
        }
        Err(error) => {
            return fail(
                &format!("cannot ask {}", config.server()),
                &error.to_string(),
            );
        }
    };
    if work.is_empty() {
        print!(
            "{}",
            ui::entry("No agent is working in this repo right now.", &[])
        );
    }
    for each in work {
        let name = if each.yours { "you" } else { &each.member };
        let title = format!("{name} · {}", ui::ago(each.minutes));
        let doing = match (each.summary, each.branch) {
            (Some(summary), _) => format!("working on: {summary}"),
            (None, Some(branch)) if !branch.is_empty() => format!("changing files on {branch}"),
            _ => "changing files".to_string(),
        };
        print!("{}", ui::entry(&title, &[doing, listed(&each.paths)]));
    }
    ExitCode::SUCCESS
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
    if !outcome.registered {
        let by_hand = format!("Run: {}", outcome.register);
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

fn headers() -> ExitCode {
    match Config::load().token {
        Some(token) => {
            println!("{}", json!({"Authorization": format!("Bearer {token}")}));
            ExitCode::SUCCESS
        }
        None => {
            eprintln!("buddies: not signed in; run `buddies login`");
            ExitCode::FAILURE
        }
    }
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
