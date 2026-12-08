mod ui;

use std::process::ExitCode;
use std::time::Duration;

use clap::{CommandFactory, Parser, Subcommand};
use serde::Deserialize;

/// Connects your coding agents to your team's Buddies server.
#[derive(Parser)]
#[command(name = "buddies", version)]
struct Cli {
    #[command(subcommand)]
    command: Option<Command>,
}

#[derive(Subcommand)]
enum Command {
    /// Check that the Buddies server is reachable.
    Status {
        /// Address of your team's server.
        #[arg(long, env = "BUDDIES_SERVER", default_value = "http://127.0.0.1:8090")]
        server: String,
    },
}

#[derive(Deserialize)]
struct Health {
    version: String,
}

fn main() -> ExitCode {
    match Cli::parse().command {
        None => {
            print!("{}", ui::banner());
            Cli::command().print_help().ok();
            ExitCode::SUCCESS
        }
        Some(Command::Status { server }) => status(&server),
    }
}

fn status(server: &str) -> ExitCode {
    match health(server) {
        Ok(health) => {
            print!(
                "{}",
                ui::ok(&format!("{server} is up, server {}", health.version))
            );
            ExitCode::SUCCESS
        }
        Err(error) => {
            print!(
                "{}",
                ui::fail(&format!("cannot reach {server}"), &error.to_string())
            );
            ExitCode::FAILURE
        }
    }
}

fn health(server: &str) -> Result<Health, ureq::Error> {
    ureq::get(format!("{}/health", server.trim_end_matches('/')))
        .config()
        .timeout_global(Some(Duration::from_secs(3)))
        .build()
        .call()?
        .body_mut()
        .read_json()
}
